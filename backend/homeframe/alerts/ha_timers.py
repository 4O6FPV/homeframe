"""A wall's Home Assistant timer rings on the walls when it finishes.

A board's Timer tile starts one of Home Assistant's `timer.*` helpers. When it
ran out the tile simply went back to "Start": nothing on the glass said the
pasta was done, while a recipe's cook timer (cook/service.py) rings on every
wall with a card that stays until somebody stops it (2026-11-27, kitchen).
This makes the two behave alike: Home Assistant's `timer.finished` for a timer
some board shows on a Timer tile raises the same kind of house alert
(`kind="timer"`), which the walls open as the interrupting card with its Stop;
starting or cancelling that timer again clears it everywhere. The house's own
automation on `timer.finished` (a chime on the room's speaker), if it has one,
still runs: this adds the screens, it replaces nothing.

Only timers on a Timer tile: helpers that drive automations (a Goodnight
countdown, a lights-off timer) finish all the time and must not ring a wall.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any

import structlog

log = structlog.get_logger(__name__)

ALERT_PREFIX = "ha-timer-"
# As long as a cook timer's alert: until somebody stops it, at most two hours.
KEEP_SECONDS = 2 * 3600
# How long the house's own automation has to raise its alert for a timer first.
HOUSE_SAYS_WITHIN = 2.0
EVENTS = ("timer.finished", "timer.started", "timer.cancelled", "timer.restarted")


def tile_timers(dashboards: Iterable[Any]) -> set[str]:
    """Every `timer.*` entity a published board shows on a Timer tile."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("kind") == "timer":
                for key in ("entity", "entities"):
                    value = node.get(key)
                    for entity in value if isinstance(value, list) else [value]:
                        if isinstance(entity, str) and entity.startswith("timer."):
                            found.add(entity)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for dashboard in dashboards:
        dump = dashboard.model_dump() if hasattr(dashboard, "model_dump") else dashboard
        walk(dump)
    return found


def alert_key(entity_id: str) -> str:
    return ALERT_PREFIX + entity_id.removeprefix("timer.")


class HaTimerRinger:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._tasks: set[asyncio.Task] = set()

    async def start(self) -> None:
        client = getattr(self._ctx, "ha", None)
        if client is None:
            return
        for event_type in EVENTS:
            try:
                await client.subscribe(self.on_event, event_type=event_type)
            except Exception as exc:  # noqa: BLE001 - the walls still work without it
                log.warning("ha_timer_watch_failed", event_type=event_type, error=str(exc))
                return

    def _watched(self) -> set[str]:
        try:
            return tile_timers(self._ctx.dashboards.list_published())
        except Exception:  # noqa: BLE001 - a store hiccup must not drop the event loop
            log.exception("ha_timer_boards_unreadable")
            return set()

    def _name(self, entity_id: str) -> str:
        state = None
        try:
            state = self._ctx.states.get(entity_id)
        except Exception:  # noqa: BLE001
            state = None
        name = ((state or {}).get("attributes") or {}).get("friendly_name")
        return str(name) if name else "Timer"

    def on_event(self, event: dict[str, Any]) -> None:
        entity_id = str((event.get("data") or {}).get("entity_id") or "")
        kind = str(event.get("event_type") or "")
        if not entity_id.startswith("timer.") or entity_id not in self._watched():
            return
        house = getattr(self._ctx, "house", None)
        if house is None:
            return
        key = alert_key(entity_id)
        if kind == "timer.finished":
            # The house may already say so itself: an automation raising its
            # own house alert for this timer (`timer-kitchen_timer`) made two
            # cards ring for one pasta (2026-11-27). Wait a moment for it, and
            # ring only when nothing else has.
            self._spawn(self._ring_unless_said(entity_id, key))
            return
        # Started again or cancelled: whatever rang is answered.
        if key in getattr(house, "alerts", {}):
            self._spawn(house.dismiss(key, caller="timer"))

    async def _ring_unless_said(self, entity_id: str, key: str) -> None:
        await asyncio.sleep(HOUSE_SAYS_WITHIN)
        house = getattr(self._ctx, "house", None)
        if house is None:
            return
        name = entity_id.removeprefix("timer.")
        said = [k for k in getattr(house, "alerts", {}) if k != key and name in k]
        if said:
            log.info("ha_timer_already_said", entity_id=entity_id, by=said[0])
            return
        title = self._name(entity_id)
        house.raise_alert(
            key=key,
            title=f"{title} is done",
            message=f"{title} is up",
            kind="timer",
            severity="warn",
            seconds=KEEP_SECONDS,
        )
        log.info("ha_timer_rang", entity_id=entity_id)

    def _spawn(self, coro: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
