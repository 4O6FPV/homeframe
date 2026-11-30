"""A TV's own volume keys as its room's music volume, in music mode.

Some rooms' remotes send VOL± and MUTE straight to the TV by IR (the office: a
Harmony to an LG that ignores HDMI-CEC volume from its source), so the TV box,
and Homeframe on it, never see them. Home Assistant does see what they did: the
TV's own media player (`RoomSetting.tv_volume_entity`, the webOS entity) reports
its volume and mute. While music mode is on and the room is in the session, a
change there is taken as a request for the room's music instead:

- the TV's volume moved by N steps (1 % each on webOS): the room's speaker
  moves N x `STEP` %, through the session's per-room volume, and the TV is put
  back where it was, so its level doesn't drift while the music plays;
- the TV's mute flipped: the room's music mute flips, and the TV's is put back.

Changes made here (putting the TV back) are not taken as presses. A held key
reports in a burst: the burst is gathered for `SETTLE` seconds and taken as one
move. Music mode off, the room out of the session, or the TV off: nothing is
done, and the keys are the TV's as always.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: The room's speaker moves this much (%) per TV volume step.
STEP = 2
#: A burst of TV volume reports (a held key) is gathered this long before it is taken.
SETTLE = 0.35
#: After putting the TV back, reports are ours for this long (or until it reads back).
OWN_FOR = 3.0


def _volume(state: dict[str, Any] | None) -> float | None:
    value = ((state or {}).get("attributes") or {}).get("volume_level")
    return float(value) if isinstance(value, int | float) else None


def _muted(state: dict[str, Any] | None) -> bool | None:
    value = ((state or {}).get("attributes") or {}).get("is_volume_muted")
    return value if isinstance(value, bool) else None


def steps_between(before: float, after: float) -> int:
    """TV volume steps from `before` to `after` (0-1 levels, 1 % a step)."""
    return round((after - before) * 100)


class TvVolumeMirror:
    def __init__(self, ctx: Any, mode: Any, *, clock: Callable[[], float] = time.monotonic,
                 settle: float = SETTLE) -> None:
        self._ctx = ctx
        self._mode = mode
        self._clock = clock
        self._settle = settle
        self._unlisten: Callable[[], None] | None = None
        self._entities: dict[str, str] = {}       # TV media player -> room id
        self._base: dict[str, tuple[float | None, bool | None]] = {}
        self._own_until: dict[str, float] = {}
        self._pending: dict[str, asyncio.Task] = {}

    # --- wiring ------------------------------------------------------------------

    async def start(self) -> None:
        """Watch the TV media players the rooms name (again after a settings change)."""
        await self.stop()
        states = getattr(self._ctx, "states", None)
        self._entities = {r.tv_volume_entity: r.id for r in self._mode.rooms()
                          if getattr(r, "tv_volume_entity", None)}
        if states is None or not self._entities:
            return
        await states.acquire(list(self._entities))
        for entity in self._entities:
            state = states.get(entity)
            self._base[entity] = (_volume(state), _muted(state))
        self._unlisten = states.listen(self._on_states)
        log.info("tv_volume_mirror_watching", entities=sorted(self._entities))

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        for task in self._pending.values():
            task.cancel()
        self._pending.clear()
        states = getattr(self._ctx, "states", None)
        if self._entities and states is not None:
            await states.release(list(self._entities))
        self._entities = {}

    def _on_states(self, changes: dict[str, Any]) -> None:
        for entity in set(changes).intersection(self._entities):
            if entity in self._pending and not self._pending[entity].done():
                continue  # a burst already being gathered takes this report too
            self._pending[entity] = asyncio.ensure_future(self._settle_then_take(entity))

    # --- the move -----------------------------------------------------------------

    def _in_session(self, room_id: str) -> dict[str, Any] | None:
        state = self._mode.state()
        if not state.get("active"):
            return None
        rooms = state.get("rooms", [])
        return next((r for r in rooms if r.get("id") == room_id and r.get("in")), None)

    async def _settle_then_take(self, entity: str) -> None:
        await asyncio.sleep(self._settle)
        await self.take(entity)

    async def _later(self, entity: str, seconds: float) -> None:
        await asyncio.sleep(max(0.0, seconds) + 0.05)
        await self.take(entity)

    async def take(self, entity: str) -> None:
        """What the TV's volume and mute did since the last look, as music."""
        states = self._ctx.states
        state = states.get(entity)
        now_volume, now_muted = _volume(state), _muted(state)
        base_volume, base_muted = self._base.get(entity, (None, None))
        own_until = self._own_until.get(entity, 0.0)
        if self._clock() < own_until:
            if now_volume == base_volume and now_muted == base_muted:
                self._own_until.pop(entity, None)   # our own put-back, read back
            else:
                # our put-back not read back yet, or a press on top of it: look again after
                wait = own_until - self._clock()
                self._pending[entity] = asyncio.ensure_future(self._later(entity, wait))
            return
        room_id = self._entities.get(entity)
        room = self._in_session(room_id) if room_id else None
        if room is None or (state or {}).get("state") in (None, "off", "unavailable"):
            # not music mode's: the TV's own level is the new normal
            self._base[entity] = (now_volume, now_muted)
            return
        moved = (steps_between(base_volume, now_volume)
                 if base_volume is not None and now_volume is not None else 0)
        flipped = base_muted is not None and now_muted is not None and now_muted != base_muted
        if not moved and not flipped:
            self._base[entity] = (now_volume, now_muted)
            return
        if moved:
            current = room.get("volume") if isinstance(room.get("volume"), int | float) else 0
            level = max(0, min(100, int(current) + moved * STEP))
            await self._mode.volume(level, room_id)
            await self._tv_back(entity, "volume_set", {"volume_level": base_volume})
            self._chip(room, f"{room.get('name') or room_id}  {level}%")
            log.info("tv_volume_mirror_volume", room=room_id, steps=moved, level=level)
        if flipped:
            muted = not bool(room.get("muted"))
            await self._mode.mute(muted, room_id)
            await self._tv_back(entity, "volume_mute", {"is_volume_muted": base_muted})
            self._chip(room, f"{room.get('name') or room_id} {'muted' if muted else 'unmuted'}")
            log.info("tv_volume_mirror_mute", room=room_id, muted=muted)
        self._own_until[entity] = self._clock() + OWN_FOR

    async def _tv_back(self, entity: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self._ctx.ha.send_command(
                "call_service", domain="media_player", service=service,
                service_data={"entity_id": entity, **data},
            )
        except Exception as exc:  # noqa: BLE001 - the music moved; the TV's level is best effort
            log.warning("tv_volume_mirror_put_back_failed", entity=entity, error=str(exc))

    def _chip(self, room: dict[str, Any], text: str) -> None:
        tv_id = room.get("tv")
        if not tv_id:
            return
        import uuid

        from homeframe.tv.pubsub import hub

        data = {"key": "volume", "kind": "music", "title": f"This room · {text}", "seconds": 2}
        message = {"type": "command", "id": uuid.uuid4().hex[:12],
                   "action": "show_alert", "data": data}
        asyncio.ensure_future(hub.send(tv_id, message))
