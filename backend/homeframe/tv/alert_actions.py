"""A TV's alert popup, answered from the remote: its buttons and its Back.

The TV sends, over its screens socket (tv_api.py):

  alert_action {key, index, service?}  -> alert_result {key, index, ok, error?}
  alert_dismiss {key}
  door_reply {key, index}              -> door_reply_result {key, index, ok, code?, error?}

**A button runs here, not on the TV.** The TV names the chip and which of its
buttons; the service is the one this server (or Home Assistant, through it)
sent that TV for that chip (pubsub.Hub.chips). A TV can therefore only run what
it was offered — Lock on the front door it was told is unlocked — never a
call of its own choosing, and the call is audited and rate-limited as the
walls' are (ha/service.py), under `tv:<id>`. A `room: "tv"` in the data means
that TV's room, as it always has on the chips' reminder buttons.

A remedy (alerts/remedy.py, `resolves`) leaves the chip up: the TV says
"Locking…" and the watcher takes it down everywhere when the door has actually
locked. A jammed lock is then still on the screen, which is the point.

A doorbell's chip with a speaker at the door carries `replies` (#261,
moments/doorbell.py): `door_reply` says the one the TV names, if this server
sent that TV that chip with them, with the walls' limits (`code` "too_soon"
when one was said a moment ago). What was said comes to every TV holding the
chip as `door_said` {key, text}.

A Home Assistant alert's own action button (`house_action`, alerts/house.py)
is run as the walls' tap runs it (`run_action`): the script, then the alert
cleared everywhere.

**Back dismisses with the walls' semantics for that alert.** One of Home
Assistant's alerts (or this server's own, alerts/house.py) is cleared
everywhere — walls, TVs, phones — exactly as the walls' Dismiss does
(`POST /api/alerts/house/{key}/dismiss`). A rule alert is put away on that
screen only, as a wall's Dismiss puts it away on that glass: the door is
still open, and the other screens keep saying so until it closes. A message
for a person or a room (`msg:<id>`, messages/service.py) is seen: it leaves
every screen, as Got it on a wall does.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeframe.alerts.house import HouseActionError
from homeframe.core.logging import get_logger
from homeframe.tv import health
from homeframe.tv.pubsub import hub

log = get_logger(__name__)


class AlertActions:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._tasks: set[asyncio.Task] = set()

    def handle(self, tv: dict[str, Any], msg: dict[str, Any]) -> None:
        """Run it in a task: a lock can take seconds to answer, and the TV's
        socket loop (heartbeats, its HA states) must not wait on it."""
        kind = msg.get("type")
        coro = (self.action(tv, msg) if kind == "alert_action"
                else self.door_reply(tv, msg) if kind == "door_reply" else self.dismiss(tv, msg))
        task = asyncio.get_running_loop().create_task(self._guarded(coro, tv["id"]))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    async def _guarded(coro: Any, tv_id: str) -> None:
        try:
            await coro
        except Exception:  # noqa: BLE001 - one TV's button is not the server's problem
            log.exception("tv_alert_answer_failed", tv=tv_id)

    async def action(self, tv: dict[str, Any], msg: dict[str, Any]) -> dict[str, Any]:
        """Run button `index` of chip `key` as it was sent to this TV."""
        key = str(msg.get("key") or "")[:160]
        index = msg.get("index")
        reply: dict[str, Any] = {"type": "alert_result", "key": key, "index": index}
        act = self._offered(tv["id"], key, index)
        # The TV says which service it meant, so a chip replaced between the
        # press and here cannot turn "Got it" into somebody else's button.
        if act is not None and msg.get("service") and msg.get("service") != act.get("service"):
            act = None
        if act is None:
            log.warning("tv_alert_action_refused", tv=tv["id"], key=key, index=index)
            return await self._reply(tv, {**reply, "ok": False, "error": "That alert has changed"})
        if act.get("house_action"):
            return await self._house_action(tv, key, reply)
        domain, _, service = str(act.get("service") or "").partition(".")
        data = {
            k: ((tv.get("room") or "") if k == "room" and v == "tv" else v)
            for k, v in (act.get("data") or {}).items()
        }
        error = None
        services = getattr(self._ctx, "services", None)
        if services is None:
            error = "Home Assistant is not connected"
        else:
            try:
                result = await services.call(
                    domain, service, service_data=data, caller=f"tv:{tv['id']}"
                )
                error = None if result.ok else (result.error or "Home Assistant said no")
            except Exception as exc:  # noqa: BLE001 - refused before HA (limiter, validation)
                error = str(exc) or "Refused"
        health.log_event(
            tv["id"],
            "alert_action",
            f"{key}: {domain}.{service}" + (f" failed: {error}" if error else ""),
        )
        if error is None and not act.get("resolves"):
            # The TV takes this chip down itself (a reminder's "Done"); Home
            # Assistant's script clears it everywhere else.
            hub.forget_chip(tv["id"], key)
        return await self._reply(
            tv, {**reply, "ok": error is None, **({"error": error} if error else {})}
        )

    async def _house_action(
        self, tv: dict[str, Any], key: str, reply: dict[str, Any]
    ) -> dict[str, Any]:
        """A Home Assistant alert's own action button (alerts/house.py
        `run_action`): run as the walls' tap runs it, and the alert is cleared
        everywhere, this TV's chip with it (the `clear_alert` dismiss sends)."""
        house = getattr(self._ctx, "house", None)
        error = None
        try:
            if house is None:
                raise HouseActionError(404, "That alert has changed")
            await house.run_action(key, caller=f"tv:{tv['id']}")
        except HouseActionError as exc:
            error = exc.message
        health.log_event(
            tv["id"], "alert_action",
            f"{key}: house action" + (f" failed: {error}" if error else ""),
        )
        return await self._reply(
            tv, {**reply, "ok": error is None, **({"error": error} if error else {})}
        )

    async def door_reply(self, tv: dict[str, Any], msg: dict[str, Any]) -> dict[str, Any]:
        """Say quick reply `index` of the doorbell chip `key` at the door."""
        from homeframe.intercom.calls import IntercomError
        from homeframe.moments.doorbell import doorbell_of

        key = str(msg.get("key") or "")[:160]
        index = msg.get("index")
        reply: dict[str, Any] = {"type": "door_reply_result", "key": key, "index": index}
        offered = (hub.chip(tv["id"], key) or {}).get("replies") or []
        code = error = None
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(offered):
            code, error = "bad_reply", "That alert has changed"
        else:
            try:
                await doorbell_of(self._ctx).tv_reply(
                    tv["id"], str(tv.get("name") or tv["id"]), key, index)
            except IntercomError as exc:
                code, error = exc.code, str(exc)
        health.log_event(tv["id"], "door_reply", f"{key}: {index}" + (f" {code}" if code else ""))
        return await self._reply(
            tv, {**reply, "ok": code is None, **({"code": code, "error": error} if code else {})})

    async def dismiss(self, tv: dict[str, Any], msg: dict[str, Any]) -> str:
        """Back on the TV. Returns what it meant: house, rule or local."""
        key = str(msg.get("key") or "")[:160]
        hub.forget_chip(tv["id"], key)
        house = getattr(self._ctx, "house", None)
        if house is not None and key in house.alerts:
            await house.dismiss(key, caller=f"tv:{tv['id']}")
            meaning = "house"
        elif key.startswith("msg:"):
            # A message for a person or a room (messages/service.py): Back on
            # the TV is Got it, and it leaves every other screen too.
            from homeframe.messages.service import messages_of

            meaning = "message" if await messages_of(self._ctx).seen_on_tv(key, tv["id"]) \
                else "local"
        else:
            watcher = getattr(self._ctx, "alert_watcher", None)
            meaning = (
                "rule"
                if watcher is not None and watcher.dismissed_on_tv(key, tv["id"])
                else "local"
            )
        health.log_event(tv["id"], "alert_dismissed", f"{key} ({meaning})")
        return meaning

    def chips_for(self, tv: dict[str, Any]) -> list[dict[str, Any]]:
        """The rule chips up now, for a TV that has just said hello. Marked
        `resend`: a TV already showing one (or that put it away) keeps it as it
        was, and one it missed goes on its home screen without popping up over
        whatever is playing — a Wi-Fi blip is not news."""
        watcher = getattr(self._ctx, "alert_watcher", None)
        chips = watcher.tv_chips() if watcher is not None else []
        return [{**chip, "data": {**chip["data"], "resend": True}} for chip in chips]

    @staticmethod
    def _offered(tv_id: str, key: str, index: Any) -> dict[str, Any] | None:
        chip = hub.chip(tv_id, key)
        actions = (chip or {}).get("actions") or []
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(actions):
            return None
        act = actions[index]
        return act if isinstance(act, dict) and "." in str(act.get("service") or "") else None

    @staticmethod
    async def _reply(tv: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        await hub.send(tv["id"], reply)
        return reply
