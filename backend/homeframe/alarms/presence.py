"""What the alarms need from Home Assistant's live state: who is home, and the lights.

The state store (ha/states.py) only holds entities somebody has asked for,
so a house whose screens show no person tile would read every person as
unknown, and the away rule would never fire. This keeps interest in every
person entity while there are alarms, and in every wake light, so their
states are there when a tick asks.

The people list is a directory of JSON records; read once a second it would
be the most expensive thing an alarm does, so it is trusted for a minute.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: How long the people list is trusted between ticks.
PEOPLE_TTL_MS = 60_000


class HousePresence:
    def __init__(self, ctx, now_ms: Callable[[], int]) -> None:
        self._ctx = ctx
        self._now_ms = now_ms
        self._people: tuple[int, dict[str, str]] = (-PEOPLE_TTL_MS, {})
        self._watched: set[str] = set()

    def state_of(self, entity_id: str) -> dict[str, Any] | None:
        states = getattr(self._ctx, "states", None)
        return states.get(entity_id) if states is not None else None

    def people(self) -> dict[str, str]:
        """person id -> person entity, re-read at most once a minute."""
        now = self._now_ms()
        at, people = self._people
        if now - at < PEOPLE_TTL_MS:
            return people
        store = getattr(self._ctx, "people", None)
        try:
            people = {p.id: p.entity_id for p in store.list() if p.entity_id} if store else {}
        except Exception as exc:  # noqa: BLE001 - presence is advisory
            log.warning("alarm_people_unreadable", error=str(exc))
        self._people = (now, people)
        return people

    def presence(self) -> dict[str, str | None]:
        """person id -> their entity's state, None while Home Assistant has not said."""
        out: dict[str, str | None] = {}
        for person_id, entity_id in self.people().items():
            state = self.state_of(entity_id)
            out[person_id] = state.get("state") if state else None
        return out

    async def watch(self, lights: set[str], *, any_alarms: bool) -> None:
        """Hold the people (while there are alarms) and `lights` in the state store."""
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        wanted = set(self.people().values()) if any_alarms else set()
        wanted |= lights
        if wanted - self._watched:
            await states.acquire(wanted - self._watched, wait_timeout=0.5)
        if self._watched - wanted:
            await states.release(self._watched - wanted)
        self._watched = wanted
