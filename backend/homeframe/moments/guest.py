"""A guest arrives (#142, docs/MOMENTS.md "A guest arrives").

A guest's stay is a Guest profile on the guest room's screen or TV
(Rooms & people → Permissions), with its last day: it ends on its own
(permissions/). Around it, with no automation:

- **The Wi-Fi card.** A Guest screen's menu has the house's guest Wi-Fi as a
  card, its name and password in words and as a code a phone's camera joins
  with (`WIFI:` text, drawn on the screen). The name and password live in
  the encrypted secret store and reach only Guest screens and the admin.
- **The lights, in the evening** (opt-in, `guest_lights`): when a Guest
  profile starts, and when somebody comes into the guest room, the room's
  lights come on if it is dark out and they are all off, once an evening.

`plan` is pure: the guest rooms now, what happened, the hour, out comes which
rooms' lights to turn on.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.moments import house
from homeframe.moments import settings as moment_settings

log = get_logger(__name__)

CALLER = "moments:guest"
TICK_SECONDS = 15.0
#: The evening: from the afternoon until bedtime, and only while it is dark.
EVENING_FROM = 15
EVENING_UNTIL = 23


@dataclass(frozen=True)
class GuestRoom:
    room: str
    #: The screens (`panel:<id>`, `tv:<id>`) with a live Guest profile there.
    keys: tuple[str, ...]
    #: Somebody is in the room (its motion sensors).
    occupied: bool = False
    #: Every light there is off.
    dark_room: bool = True


def guest_rooms(ctx: Any, today: date) -> dict[str, tuple[str, ...]]:
    """room -> the screens with a Guest profile that has not ended."""
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return {}
    out: dict[str, list[str]] = {}
    for key, assignment in permissions.get().screens.items():
        if assignment.profile != "guest":
            continue
        if assignment.expires is not None and assignment.expires < today:
            continue
        room = permissions.screen_room(key)
        if room:
            out.setdefault(room, []).append(key)
    return {room: tuple(sorted(keys)) for room, keys in out.items()}


def evening(now: datetime, dark: bool | None) -> bool:
    return dark is True and EVENING_FROM <= now.hour < EVENING_UNTIL


def plan(
    rooms: list[GuestRoom], *, known: set[str], lit_today: set[str], now: datetime,
    dark: bool | None,
) -> list[str]:
    """The guest rooms whose lights come on now: a Guest profile that just
    started (a screen not in `known`) or somebody coming in, in the evening,
    with every light still off, once an evening."""
    if not evening(now, dark):
        return []
    out = []
    for room in rooms:
        if room.room in lit_today or not room.dark_room:
            continue
        started = any(key not in known for key in room.keys)
        if started or room.occupied:
            out.append(room.room)
    return out


class GuestMoment:
    def __init__(self, ctx: Any, *, now: Callable[[], datetime] | None = None) -> None:
        self._ctx = ctx
        self._now = now or (lambda: datetime.now().astimezone())
        self._known: set[str] | None = None
        # room -> the day its lights came on (once an evening).
        self._lit: dict[str, date] = {}
        self._held: set[str] = set()
        self._task: asyncio.Task | None = None
        self.lit: list[str] = []  # tests read what came on

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._ticking())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        states = getattr(self._ctx, "states", None)
        if states is not None and self._held:
            with contextlib.suppress(Exception):
                await states.release(self._held)
        self._held = set()

    async def _ticking(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - one bad tick is not the next
                log.exception("guest_moment_tick_failed")
            await asyncio.sleep(TICK_SECONDS)

    async def _hold(self, wanted: set[str]) -> None:
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        try:
            if wanted - self._held:
                await states.acquire(wanted - self._held)
            if self._held - wanted:
                await states.release(self._held - wanted)
            self._held = wanted
        except Exception as exc:  # noqa: BLE001 - no Home Assistant yet
            log.debug("guest_moment_acquire_failed", error=str(exc))

    async def tick(self) -> list[str]:
        now = self._now()
        found = guest_rooms(self._ctx, now.date())
        keys = {key for ks in found.values() for key in ks}
        if self._known is None:
            # What was already a guest's when the server started is not a new stay.
            self._known = set(keys)
        settings = moment_settings.load(self._ctx)
        if not settings.guest_lights or not found:
            self._known = keys
            await self._hold(set())
            return []
        lights = {room: house.room_lights(self._ctx, room) for room in found}
        motion = {room: house.room_motion(self._ctx, room) for room in found}
        await self._hold({house.SUN} | {e for v in lights.values() for e in v}
                         | {e for v in motion.values() for e in v})
        rooms = [GuestRoom(room, ks, house.any_on(self._ctx, motion[room]),
                           not house.any_on(self._ctx, lights[room]))
                 for room, ks in sorted(found.items())]
        today = now.date()
        chosen = plan(rooms, known=self._known, lit_today={r for r, d in self._lit.items()
                                                            if d == today},
                      now=now, dark=house.is_dark(self._ctx))
        self._known = keys
        for room in chosen:
            if not lights[room]:
                continue
            self._lit[room] = today
            if await house.lights_on(self._ctx, lights[room], caller=CALLER):
                self.lit.append(room)
                log.info("guest_lights_on", room=room, lights=len(lights[room]))
        return chosen


def wifi_for_screen(ctx: Any, panel_id: str) -> dict[str, str] | None:
    """The Wi-Fi card for this screen: only a Guest screen's, only when set and on."""
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return None
    policies = permissions.screen_policies(f"panel:{panel_id}")
    if not any(p.profile == "guest" and not p.ended for p in policies):
        return None
    if not moment_settings.load(ctx).guest_wifi:
        return None
    details = moment_settings.wifi(ctx)
    if details is None:
        return None
    return {**details, "qr": moment_settings.wifi_qr_text(details)}


def guest_of(ctx: Any) -> GuestMoment:
    moment = getattr(ctx, "_guest_moment", None)
    if moment is None:
        moment = GuestMoment(ctx)
        ctx._guest_moment = moment  # noqa: SLF001
    return moment
