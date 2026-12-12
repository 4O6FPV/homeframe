"""What a TV asks the server to do in the house: its buttons, music, sleep timer.

The TV sends, over its screens socket (tv_api.py):

  tv_action {id, action, data}  -> action_result {id, action, ok, error?}

and the server does it, over its own Home Assistant connection. The TV app
used to call Home Assistant scripts by fixed names for all of this
(`script.homeframe_action`, `script.homeframe_sleep`, ...), which only a house
with the matching YAML had. Now each action has a built-in that needs nothing
in Home Assistant but the entities the TV is already configured with (its
room's lights and speakers, its entity roles), and a house that wants its own
behavior names a script for it (ha/hooks.py). A hook, when set, is called
instead of the built-in, with the fields the old script took.

- `button` {action}: one of the TV's own one-press buttons, or `tv_off`.
  Built in: `BUTTONS` below. Hook: `tv_action`.
- `music_group` {action: join/unjoin, leader, speaker}. Built in:
  `media_player.join` / `unjoin`. Hook: `tv_music_group`.
- `music_here` {source, target}. Built in: Music Assistant's
  `transfer_queue`, then the old speakers stop. Hook: `tv_music_here`.
- `sleep` {minutes, 0 cancels}. Built in: a timer here, then the TV off.
  Hook: `tv_sleep` (the timer is still kept here, for the TV's countdown).
- `listen`, `plex_search` {query, id}, `plex_action` {rating_key, action}:
  with their hooks (`tv_listen`, `tv_plex_search`, `tv_plex_action`); the two
  Plex ones without a hook too, once Plex is set up (seasons/rows_source.py).

**A TV can only act on what it was given.** A button must be one of its own
one-press buttons (or the cancel of one, or `tv_off`); a speaker must be one of
its music card's. Calls are rate-limited and audited as the walls' are
(ha/service.py), under `tv:<id>`.

**The sleep timer** is held here (and in `sleep-timers.json`, so a restart
keeps it) and sent to the TV as `{type: sleep_timer, ends_at}` (0: none). When
it runs out the TV is turned off as the `tv_off` button turns it off. With a
`tv_sleep` hook the house's script owns the switching off; the timer here only
keeps the TV's countdown.

**Turning a TV off** (`tv_off`, built-in): the box is put to sleep over ADB
(`KEYCODE_SLEEP`), which HDMI-CEC passes on to the TV set.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.seasons.plex import PlexError
from homeframe.tv import adb, config, defaults, health
from homeframe.tv import platform as tv_platform
from homeframe.tv import store as db
from homeframe.tv.pubsub import hub

log = get_logger(__name__)

#: The one-press buttons Homeframe does itself (the TV editor's list).
BUTTONS = (
    "lights_toggle",
    "timer_10",
    "music_resume",
    "music_pause_all",
    "dogs_fed",
    "lock_up",
    "garage_close",
    "laundry_ack",
    "bedtime",
    "bedtime_cancel",
    "bedroom_lights_off_30",
    "lights_off_cancel",
    "tv_off",
)
#: A button's cancel, shown on the TV while its countdown runs.
CANCELS = {"bedtime": "bedtime_cancel", "bedroom_lights_off_30": "lights_off_cancel"}
#: Prefixed buttons: a scene or a script of the house's, by object id.
PREFIXED = ("scene:", "script:")
ACTIONS = ("button", "music_group", "music_here", "sleep", "listen", "plex_search", "plex_action")
HOOK_FOR = {
    "button": "tv_action",
    "music_group": "tv_music_group",
    "music_here": "tv_music_here",
    "sleep": "tv_sleep",
    "listen": "tv_listen",
    "plex_search": "tv_plex_search",
    "plex_action": "tv_plex_action",
}
MAX_SLEEP_MINUTES = 12 * 60


class ActionError(Exception):
    """Said back to the TV as the action's `error`."""


def effective_config(tv: dict[str, Any]) -> dict[str, Any]:
    """The TV's config as it was sent to it: its roles and room settings filled
    from Home Assistant where it has not set them (tv_api.bundle_for)."""
    cfg = json.loads(tv.get("config") or "{}")
    cfg["entities"] = config.effective_entities(cfg.get("entities"), defaults.found_entities())
    return config.effective_settings(cfg, defaults.found_settings(tv.get("room") or ""))


def room_timer(timers: list[str], room: str, chosen: str = "") -> str | None:
    """The TV app's own choice (HouseEntities.roomTimer): the one the TV picked
    (`quick_timer`), else one named for the room, else the house's only timer.
    (A timer with "kitchen" in its name used to win next: one house's naming. It
    is now the editor's suggestion, tv/defaults.py suggested_entities.)"""
    if chosen:
        return chosen
    return next((t for t in timers if room and room in t), None) or (
        timers[0] if len(timers) == 1 else None
    )


#: Each built-in button and the roles it needs, for the editor (GET /api/tv-hub/buttons):
#: the household routines (pets fed, laundry seen, a bedroom lights-off countdown) are
#: presets a house turns on when it has what they press, not buttons every TV assumes.
BUTTON_NEEDS: dict[str, tuple[str, ...]] = {
    "lights_toggle": (),
    "timer_10": ("quick_timer|timers",),
    "music_resume": (),
    "music_pause_all": (),
    "dogs_fed": ("pets_fed",),
    "lock_up": ("front_lock",),
    "garage_close": ("garage_door",),
    "laundry_ack": ("laundry",),
    "bedtime": ("bedtime.timer",),
    "bedtime_cancel": ("bedtime.timer",),
    "bedroom_lights_off_30": ("bedtime.lights_off_timer",),
    "lights_off_cancel": ("bedtime.lights_off_timer",),
    "tv_off": (),
}
PRESETS = ("dogs_fed", "laundry_ack", "bedroom_lights_off_30")


def button_catalogue(entities: dict[str, Any]) -> list[dict[str, Any]]:
    """Every built-in button, whether it is a household preset, the roles it needs
    and which of them this TV's roles leave unset."""
    def has(need: str) -> bool:
        for one in need.split("|"):
            head, _, field = one.partition(".")
            value = entities.get(head)
            if field and isinstance(value, dict):
                value = value.get(field)
            if value:
                return True
        return False

    return [
        {"button": b, "preset": b in PRESETS, "needs": list(needs),
         "missing": [n for n in needs if not has(n)]}
        for b, needs in BUTTON_NEEDS.items()
    ]


def allowed_buttons(cfg: dict[str, Any]) -> set[str]:
    names = {str((qa or {}).get("action") or "") for qa in cfg.get("quick_actions") or []}
    names |= {CANCELS[n] for n in names if n in CANCELS}
    names.add("tv_off")
    return {n for n in names if n}


def speakers(cfg: dict[str, Any]) -> set[str]:
    out = {str(p) for p in cfg.get("music_players") or [] if p}
    if cfg.get("music_player"):
        out.add(str(cfg["music_player"]))
    return out


class TvActions:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._tasks: set[asyncio.Task] = set()
        # tv id -> when its sleep timer runs out (epoch seconds).
        self._sleep: dict[str, float] = {}
        self._sleep_tasks: dict[str, asyncio.Task] = {}

    # --- the socket ---------------------------------------------------------------

    def handle(self, tv: dict[str, Any], msg: dict[str, Any]) -> None:
        """In a task: a lock or an ADB connection can take seconds, and the TV's
        socket loop must not wait on it."""
        task = asyncio.get_running_loop().create_task(self._answer(tv, msg))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _answer(self, tv: dict[str, Any], msg: dict[str, Any]) -> dict[str, Any]:
        action = str(msg.get("action") or "")
        data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
        reply: dict[str, Any] = {"type": "action_result", "id": msg.get("id"), "action": action}
        try:
            await self.run(tv, action, data)
            reply["ok"] = True
        except ActionError as exc:
            reply.update(ok=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001 - one TV's button is not the server's problem
            log.exception("tv_action_failed", tv=tv["id"], action=action)
            reply.update(ok=False, error=str(exc) or "Failed")
        detail = f"{action} {data.get('action') or ''}".strip()
        health.log_event(
            tv["id"], "action", detail + ("" if reply["ok"] else f" failed: {reply['error']}")
        )
        await hub.send(tv["id"], reply)
        return reply

    # --- the actions --------------------------------------------------------------

    async def run(self, tv: dict[str, Any], action: str, data: dict[str, Any]) -> None:
        if action not in ACTIONS:
            raise ActionError(f"{action!r} is not a TV action")
        cfg = effective_config(tv)
        room = str(tv.get("room") or "")
        hook = self._hook(HOOK_FOR[action])
        if action == "button":
            button = str(data.get("action") or "")
            if button not in allowed_buttons(cfg):
                raise ActionError(f"{button!r} is not one of this TV's buttons")
            if hook:
                return await self._script(tv, hook, {"room": room, "action": button})
            return await self.button(tv, cfg, button)
        if action in ("music_group", "music_here"):
            fields = ("leader", "speaker") if action == "music_group" else ("source", "target")
            mine = speakers(cfg)
            named = [str(data.get(f) or "") for f in fields]
            if any(n and n not in mine for n in named):
                raise ActionError("not one of this TV's speakers")
            if action == "music_group":
                verb = str(data.get("action") or "")
                if verb not in ("join", "unjoin"):
                    raise ActionError("join or unjoin")
                if hook:
                    return await self._script(
                        tv, hook, {"action": verb, "leader": named[0], "speaker": named[1]}
                    )
                return await self.music_group(tv, verb, named[0], named[1])
            if hook:
                return await self._script(tv, hook, {"source": named[0], "target": named[1]})
            return await self.music_here(tv, named[0], named[1])
        if action == "sleep":
            try:
                minutes = max(0, min(int(data.get("minutes") or 0), MAX_SLEEP_MINUTES))
            except (TypeError, ValueError) as exc:
                raise ActionError("minutes must be a number") from exc
            await self.set_sleep(tv, minutes, hook=hook)
            if hook:
                await self._script(tv, hook, {"room": room, "minutes": str(minutes)})
            return None
        # Plex search and Mark watched / Hide: the house's own script, else this server
        # with Plex set up (seasons/rows_source.py).
        rows = getattr(self._ctx, "plex_rows", None)
        if action in ("plex_search", "plex_action") and not hook and rows is not None \
                and rows.builtin_actions():
            try:
                if action == "plex_search":
                    return await rows.search(
                        str(data.get("query") or ""), str(data.get("id") or "")
                    )
                return await rows.action(
                    str(data.get("rating_key") or "")[:32], str(data.get("action") or "")
                )
            except ValueError as exc:
                raise ActionError(str(exc)) from exc
            except PlexError as exc:
                raise ActionError(f"Plex: {exc}") from exc
        # listen, plex_search, plex_action: the house's own, or nothing.
        if not hook:
            raise ActionError(
                "This needs a Home Assistant script "
                "(Settings → Connections → Your own Home Assistant scripts)"
            )
        if action == "listen":
            return await self._script(tv, hook, {"room": room})
        if action == "plex_search":
            return await self._script(
                tv,
                hook,
                {
                    "query": str(data.get("query") or "")[:200],
                    "id": str(data.get("id") or "")[:64],
                },
            )
        return await self._script(
            tv,
            hook,
            {
                "rating_key": str(data.get("rating_key") or "")[:32],
                "action": str(data.get("action") or "")[:32],
            },
        )

    async def button(self, tv: dict[str, Any], cfg: dict[str, Any], button: str) -> None:
        """A one-press button, done here from the TV's own entities."""
        e = cfg.get("entities") or {}
        room = str(tv.get("room") or "")
        bedtime = e.get("bedtime") or {}
        for prefix in PREFIXED:
            if button.startswith(prefix):
                object_id = button[len(prefix) :]
                entity = prefix[:-1] + "." + object_id
                if not valid_entity_id(entity):
                    raise ActionError(f"{entity!r} is not an entity id")
                return await self._call(tv, prefix[:-1], "turn_on", entity)
        if button == "tv_off":
            return await self.tv_off(tv)
        if button == "lights_toggle":
            lights = [x for x in cfg.get("room_lights") or [] if x]
            if not lights:
                raise ActionError("This TV has no room lights set")
            states = getattr(self._ctx, "states", None)
            on = any(
                ((states.get(x) if states else None) or {}).get("state") == "on" for x in lights
            )
            return await self._call(tv, "light", "turn_off" if on else "turn_on", lights)
        if button == "timer_10":
            timer = room_timer(list(e.get("timers") or []), room, str(e.get("quick_timer") or ""))
            return await self._call(
                tv, "timer", "start",
                self._need(timer, "the 10-minute timer (Entities → Quick timer)"),
                {"duration": "00:10:00"}
            )
        if button == "music_resume":
            return await self._call(
                tv,
                "media_player",
                "media_play",
                self._need(cfg.get("music_player"), "this room's speaker"),
            )
        if button == "music_pause_all":
            players = sorted(speakers(cfg))
            return await self._call(
                tv, "media_player", "media_pause", self._need(players, "speakers")
            )
        if button == "dogs_fed":
            await self._call(
                tv,
                "input_datetime",
                "set_datetime",
                self._need(e.get("pets_fed"), "the pets-fed time"),
                {"timestamp": int(time.time())},
            )
            if e.get("pets_fed_by"):
                await self._call(
                    tv,
                    "input_text",
                    "set_value",
                    e["pets_fed_by"],
                    {"value": f"TV ({room.replace('_', ' ')})"},
                )
            return None
        if button == "lock_up":
            return await self._call(
                tv, "lock", "lock", self._need(e.get("front_lock"), "the front door lock")
            )
        if button == "garage_close":
            return await self._call(
                tv, "cover", "close_cover", self._need(e.get("garage_door"), "the garage door")
            )
        if button == "laundry_ack":
            flags = [x for x in e.get("laundry") or [] if str(x).startswith("input_boolean.")]
            return await self._call(
                tv, "input_boolean", "turn_off", self._need(flags, "laundry flags")
            )
        if button == "bedtime":
            timer = self._need(bedtime.get("timer"), "the Goodnight countdown")
            if bedtime.get("room"):
                await self._call(tv, "input_text", "set_value", bedtime["room"], {"value": room})
            await self._call(tv, "timer", "start", timer)
            if cfg.get("goodnight_now"):
                # Goodnight here is at once: the countdown finishes now, and the
                # house's automation on `timer.finished` does the rest.
                await self._call(tv, "timer", "finish", timer)
            return None
        if button == "bedtime_cancel":
            return await self._call(
                tv, "timer", "cancel", self._need(bedtime.get("timer"), "the Goodnight countdown")
            )
        if button == "bedroom_lights_off_30":
            return await self._call(
                tv,
                "timer",
                "start",
                self._need(bedtime.get("lights_off_timer"), "the lights-off countdown"),
            )
        if button == "lights_off_cancel":
            return await self._call(
                tv,
                "timer",
                "cancel",
                self._need(bedtime.get("lights_off_timer"), "the lights-off countdown"),
            )
        raise ActionError(
            f"{button!r} needs a Home Assistant script "
            "(Settings → Connections → Your own Home Assistant scripts)"
        )

    async def music_group(self, tv: dict[str, Any], verb: str, leader: str, speaker: str) -> None:
        if verb == "join":
            await self._call(
                tv,
                "media_player",
                "join",
                self._need(leader, "the playing speaker"),
                {"group_members": [self._need(speaker, "a speaker")]},
            )
        else:
            await self._call(tv, "media_player", "unjoin", self._need(speaker, "a speaker"))

    async def music_here(self, tv: dict[str, Any], source: str, target: str) -> None:
        """Move what is playing to this room, and stop it in the old group (a transfer
        from one member of a group leaves the rest of the group playing)."""
        source, target = (
            self._need(source, "the playing speaker"),
            self._need(target, "this room's speaker"),
        )
        states = getattr(self._ctx, "states", None)
        held = (states.get(source) if states else None) or {}
        group = (held.get("attributes") or {}).get("group_members") or [source]
        old = [p for p in group if isinstance(p, str) and p != target]
        await self._call(
            tv,
            "music_assistant",
            "transfer_queue",
            None,
            {"entity_id": target, "source_player": source, "auto_play": True},
        )
        if old:
            await asyncio.sleep(2)
            for player in old:
                with contextlib.suppress(ActionError):
                    await self._call(tv, "media_player", "media_stop", player)
                with contextlib.suppress(ActionError):
                    await self._call(tv, "media_player", "unjoin", player)

    async def tv_off(self, tv: dict[str, Any]) -> None:
        if tv_platform.is_apple(tv):
            raise ActionError("An Apple TV can't be turned off from Homeframe.")
        ip = tv.get("last_ip")
        if not ip:
            raise ActionError("The TV's address is not known yet")
        try:
            target = await adb.connect(ip, tv.get("adb_port") or 5555)
            await adb.shell(target, "input keyevent KEYCODE_SLEEP", timeout=10)
        except adb.AdbError as exc:
            raise ActionError(f"Could not reach the TV over ADB: {exc}") from exc

    # --- the sleep timer ----------------------------------------------------------

    def sleep_ends(self, tv_id: str) -> float:
        ends = self._sleep.get(tv_id, 0.0)
        return ends if ends > time.time() else 0.0

    async def set_sleep(self, tv: dict[str, Any], minutes: int, *, hook: str = "") -> None:
        tv_id = tv["id"]
        old = self._sleep_tasks.pop(tv_id, None)
        if old is not None:
            old.cancel()
        if minutes <= 0:
            self._sleep.pop(tv_id, None)
        else:
            self._sleep[tv_id] = time.time() + minutes * 60
            self._start_sleep(tv_id, owned_by_house=bool(hook))
        self._save_sleep()
        await hub.send(tv_id, {"type": "sleep_timer", "ends_at": self.sleep_ends(tv_id)})

    def _start_sleep(self, tv_id: str, *, owned_by_house: bool) -> None:
        task = asyncio.get_running_loop().create_task(self._sleep_then_off(tv_id, owned_by_house))
        self._sleep_tasks[tv_id] = task

    async def _sleep_then_off(self, tv_id: str, owned_by_house: bool) -> None:
        await asyncio.sleep(max(0.0, self._sleep.get(tv_id, 0.0) - time.time()))
        self._sleep.pop(tv_id, None)
        self._sleep_tasks.pop(tv_id, None)
        self._save_sleep()
        await hub.send(tv_id, {"type": "sleep_timer", "ends_at": 0})
        if owned_by_house:
            return
        rows = db.q("select * from tvs where id = ?", tv_id)
        if not rows:
            return
        try:
            hook = self._hook("tv_action")
            if hook:
                await self._script(rows[0], hook, {"room": rows[0]["room"], "action": "tv_off"})
            else:
                await self.tv_off(rows[0])
            health.log_event(tv_id, "sleep_timer", "off")
        except Exception as exc:  # noqa: BLE001 - logged for the TV's health page
            health.log_event(tv_id, "sleep_timer", f"off failed: {exc}")

    def _sleep_file(self) -> str:
        return db.path("sleep-timers.json")

    def _save_sleep(self) -> None:
        try:
            with open(self._sleep_file() + ".tmp", "w") as fh:
                json.dump({k: v for k, v in self._sleep.items() if v > time.time()}, fh)
            os.replace(self._sleep_file() + ".tmp", self._sleep_file())
        except OSError as exc:
            log.warning("tv_sleep_timers_not_saved", error=str(exc))

    def resume(self) -> None:
        """At start: the timers that were running when the server stopped."""
        try:
            with open(self._sleep_file()) as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            return
        owned = bool(self._hook("tv_sleep"))
        for tv_id, ends in (saved or {}).items():
            if isinstance(ends, (int, float)) and ends > time.time():
                self._sleep[str(tv_id)] = float(ends)
                self._start_sleep(str(tv_id), owned_by_house=owned)

    async def stop(self) -> None:
        for task in [*self._sleep_tasks.values(), *self._tasks]:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._sleep_tasks.clear()

    # --- Home Assistant -------------------------------------------------------------

    def _hook(self, name: str) -> str:
        hooks = getattr(self._ctx, "ha_hooks", None)
        return hooks.script(name) if hooks is not None else ""

    @staticmethod
    def _need(value: Any, what: str) -> Any:
        if not value:
            raise ActionError(f"This TV has no {what} set")
        return value

    async def _script(self, tv: dict[str, Any], script: str, data: dict[str, Any]) -> None:
        await self._call(tv, "script", script.removeprefix("script."), None, data)

    async def _call(
        self,
        tv: dict[str, Any],
        domain: str,
        service: str,
        entity: str | list[str] | None,
        data: dict[str, Any] | None = None,
    ) -> None:
        services = getattr(self._ctx, "services", None)
        if services is None:
            raise ActionError("Home Assistant is not connected")
        try:
            result = await services.call(
                domain,
                service,
                service_data=dict(data or {}),
                target={"entity_id": entity} if entity else None,
                caller=f"tv:{tv['id']}",
            )
        except Exception as exc:  # noqa: BLE001 - refused before HA (limiter, validation)
            raise ActionError(str(exc) or "Refused") from exc
        if not result.ok:
            raise ActionError(result.error or "Home Assistant said no")
