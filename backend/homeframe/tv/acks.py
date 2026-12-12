"""Did the TV do it? Each command a TV must put on its screen is answered, waited for, and
brought up another way when it was not.

A TV app that says `"acks": true` in its hello answers every command with a
`command_result` (`shown`, `held`, `done`, `not_shown`, `failed`, and a detail). Every answer
is logged (`tv_command_ack`, `tv_command_held`, `tv_command_failed`), so a silent failure
like 2026-12-02's (the 06:00 brief forwarded, never shown, nothing in the log) cannot happen
again. For the commands in `MUST_SHOW`:

- `not_shown` (the app tried, Android kept it behind another app): the server starts the
  screen over ADB, `am start` of the HOME intent with the screen's name. The shell is never
  subject to Android's background start limits, whatever the version.
- no answer within `ACK_TIMEOUT`: the command is sent again (the TV answers a command it had
  already); still none: it is handed to the app over ADB (`am broadcast` to its
  CommandReceiver), which runs it through the same rules as the socket would, so a video
  somebody is watching is still left alone.
- `held` (somebody is watching; the TV app's ScreenCommands) is respected: logged, nothing more.

A TV that does not say `acks` (an app older than this) is not waited for.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: Commands that must end on the TV's screen (or as a chip over it).
MUST_SHOW = frozenset(
    {
        "show_morning",
        "show_night",
        "show_weather",
        "show_calendar",
        "show_lists",
        "search",
        "go_home",
        "show_alert",
        "show_camera",
        "show_cameras",
        "start_screensaver",
    }
)
#: Seconds to wait for an answer before asking again, and again before ADB.
ACK_TIMEOUT = 10.0
#: Commands remembered for their answer.
RECENT = 200

#: Each screen command as HomeActivity's `screen` extra, for `am start` (None: plain Home).
SCREENS: dict[str, str | None] = {
    "show_morning": "morning",
    "show_night": "night",
    "show_weather": "weather",
    "show_calendar": "calendar",
    "show_lists": "lists",
    "search": "search",
    "go_home": None,
    "show_camera": "cameras",
    "show_cameras": "cameras",
    "start_screensaver": "screensaver",
}

Sender = Callable[[str, dict[str, Any]], Awaitable[bool]]
AdbStep = Callable[[str, dict[str, Any]], Awaitable[str]]


def am_start_args(message: dict[str, Any]) -> list[str]:
    """The extras that bring `message`'s screen up: `--es screen morning --el minutes 200`."""
    action = str(message.get("action") or "")
    data = message.get("data") if isinstance(message.get("data"), dict) else {}
    args: list[str] = []
    screen = SCREENS.get(action)
    if screen:
        args += ["--es", "screen", screen]
    minutes = data.get("minutes")
    timed = action in ("show_morning", "show_night")
    if timed and isinstance(minutes, int | float) and minutes > 0:
        args += ["--el", "minutes", str(int(minutes))]
    camera = data.get("camera")
    if screen == "cameras" and isinstance(camera, str) and camera.replace("_", "").isalnum():
        args += ["--es", "camera", camera]
    return args


def broadcast_payload(message: dict[str, Any]) -> str:
    """The command for the app's CommandReceiver, base64 so no shell quoting can bend it."""
    body = {k: message.get(k) for k in ("id", "action", "data")}
    return base64.b64encode(json.dumps(body, separators=(",", ":")).encode()).decode()


async def _target(tv_id: str) -> str:
    from homeframe.tv import devices, tvs

    return await devices._target(tvs._tv(tv_id), devices.AdbTarget())


async def adb_bring_to_front(tv_id: str, message: dict[str, Any]) -> str:
    from homeframe.tv import adb, migrate

    target = await _target(tv_id)
    package = await migrate.app_package(target)
    cmd = " ".join(
        [
            "am start -a android.intent.action.MAIN -c android.intent.category.HOME",
            "-n",
            adb.home_activity(package),
            *am_start_args(message),
        ]
    )
    return await adb.shell(target, cmd, timeout=20)


async def adb_hand_over(tv_id: str, message: dict[str, Any]) -> str:
    from homeframe.tv import adb, migrate

    target = await _target(tv_id)
    package = await migrate.app_package(target)
    # 0x20 FLAG_INCLUDE_STOPPED_PACKAGES: reaches an app that is not running
    cmd = (
        f"am broadcast -f 0x20 -n {package}/.CommandReceiver "
        f"--es command_b64 {broadcast_payload(message)}"
    )
    return await adb.shell(target, cmd, timeout=20)


class Acks:
    def __init__(self) -> None:
        self.capable: set[str] = set()
        self.pending: dict[tuple[str, str], asyncio.Task[None]] = {}
        # the commands as sent (bounded): a `not_shown` answer brings up the screen it named
        self.recent: dict[tuple[str, str], dict[str, Any]] = {}
        self.timeout = ACK_TIMEOUT
        self.send: Sender | None = None
        self.bring_to_front: AdbStep = adb_bring_to_front
        self.hand_over: AdbStep = adb_hand_over

    def hello(self, tv_id: str, msg: dict[str, Any]) -> None:
        """A TV's hello: whether it answers commands."""
        if msg.get("acks") is True:
            self.capable.add(tv_id)
        else:
            self.capable.discard(tv_id)

    def sent(self, tv_id: str, message: dict[str, Any], delivered: bool) -> None:
        """A command went to `tv_id` (or could not: its socket was closed)."""
        if message.get("type") != "command" or tv_id not in self.capable:
            return
        cid, action = str(message.get("id") or ""), str(message.get("action") or "")
        if not cid or action not in MUST_SHOW:
            return
        key = (tv_id, cid)
        if key in self.pending:
            return
        self.recent[key] = message
        while len(self.recent) > RECENT:
            self.recent.pop(next(iter(self.recent)))
        if not delivered:
            log.warning("tv_command_undelivered", tv=tv_id, action=action, id=cid)
        self.pending[key] = asyncio.get_running_loop().create_task(
            self._watch(tv_id, message, delivered)
        )

    async def _watch(self, tv_id: str, message: dict[str, Any], delivered: bool) -> None:
        cid, action = str(message["id"]), str(message.get("action"))
        try:
            if delivered:
                await asyncio.sleep(self.timeout)
                log.warning(
                    "tv_command_unanswered", tv=tv_id, action=action, id=cid, waited=self.timeout
                )
                if self.send is not None:
                    await self.send(tv_id, message)
                await asyncio.sleep(self.timeout)
            await self._fallback(tv_id, message, "adb_broadcast", self.hand_over)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a watcher must never take the server down
            log.exception("tv_command_watch_failed", tv=tv_id, action=action, id=cid)
        finally:
            self.pending.pop((tv_id, cid), None)

    async def _fallback(
        self, tv_id: str, message: dict[str, Any], method: str, step: AdbStep
    ) -> None:
        cid, action = str(message.get("id") or ""), str(message.get("action") or "")
        try:
            out = await step(tv_id, message)
        except Exception as exc:  # noqa: BLE001 - ADB unreachable, TV unknown, ...
            log.error(
                "tv_command_failed",
                tv=tv_id,
                action=action,
                id=cid,
                result="fallback_failed",
                method=method,
                error=str(exc)[:200],
            )
            return
        refused = "Error" in out or "Exception" in out
        (log.error if refused else log.warning)(
            "tv_command_fallback",
            tv=tv_id,
            action=action,
            id=cid,
            method=method,
            ok=not refused,
            output=out.strip()[-200:],
        )

    def result(self, tv_id: str, msg: dict[str, Any]) -> asyncio.Task[None] | None:
        """The TV's answer. Returns the fallback started for it, if any."""
        cid = str(msg.get("id") or "")[:64]
        action = str(msg.get("action") or "")[:40]
        result = str(msg.get("result") or "")[:20]
        detail = str(msg.get("detail") or "")[:300]
        task = self.pending.pop((tv_id, cid), None)
        late = task is None
        if task is not None:
            task.cancel()
        fields = {"tv": tv_id, "action": action, "id": cid, "result": result, "detail": detail}
        if result in ("shown", "done"):
            log.info("tv_command_ack", late=late, **fields)
        elif result == "held":
            log.info("tv_command_held", **fields)
        else:
            log.warning("tv_command_failed", **fields)
            if result == "not_shown" and action in SCREENS:
                message = self.recent.get((tv_id, cid)) or {
                    "type": "command",
                    "id": cid,
                    "action": action,
                    "data": {},
                }
                return asyncio.get_running_loop().create_task(
                    self._fallback(tv_id, message, "adb_am_start", self.bring_to_front)
                )
        return None

    async def stop(self) -> None:
        for task in list(self.pending.values()):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self.pending.clear()


acks = Acks()
