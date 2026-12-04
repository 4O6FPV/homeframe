"""Morning (#142, docs/MOMENTS.md "Morning").

With no alarm and no automation:

- **Your bedroom's screen wakes with your day.** In the morning, a bedroom's
  screens wake when somebody there gets up (the room's sleep guess leaves
  asleep or in bed, or, in a room without one, its first motion), and at the
  room's usual waking time unless the room is still asleep. The usual time is
  learned: the median of the last two weeks' getting-up times there, once
  there are three. Awake, the screen shows the brief of whoever is there
  (brief/), as every screen does in the morning.
- **The kitchen shows everyone's** (brief/service.py, `morning_kitchen`): in the
  morning the kitchen's screens show the brief of everyone at home.
- **The lights follow you to the kitchen** (opt-in, `morning_lights`): while it
  is dark out, each room Where is everyone puts you in on your way, the
  kitchen included, gets its lights on when they are all off. Never a bedroom,
  never a room asleep, and never a room whose lights the house's own
  automations look after: a light there that changed just before (a motion
  automation got there first), or that changes after Homeframe turned it on
  (somebody, or something, disagreed), and that room is left to the house
  from then on, until the admin gives it back.

`wake_now` and `follow` are pure.
"""

from __future__ import annotations

import asyncio
import contextlib
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.moments import house
from homeframe.moments import settings as moment_settings

log = get_logger(__name__)

CALLER = "moments:morning"
TICK_SECONDS = 5.0
#: The morning, in minutes after midnight.
MORNING_FROM = 5 * 60
MORNING_UNTIL = 10 * 60 + 30
#: How many getting-up times before there is a usual one.
USUAL_AFTER = 3
#: How long the house's own automation has to light a room first.
HOUSE_FIRST_SECONDS = 3.0
#: A light that changed this long before Homeframe would act was the house's.
HOUSE_JUST_DID_SECONDS = 15.0
#: After lighting a room, how long a change by anything else is a disagreement.
WATCH_SECONDS = 180.0
_UP = frozenset({"awake", "empty"})
_DOWN = frozenset({"asleep", "in_bed"})


def minute_of(now: datetime) -> int:
    return now.hour * 60 + now.minute


def is_morning(now: datetime) -> bool:
    return MORNING_FROM <= minute_of(now) < MORNING_UNTIL


def usual(times: list[int]) -> int | None:
    """The usual getting-up minute, once there are enough to say."""
    if len(times) < USUAL_AFTER:
        return None
    return int(statistics.median(times))


@dataclass
class Bedroom:
    room: str
    #: The sleep guess now: empty, awake, in_bed, asleep; None without one.
    sleep: str | None = None
    #: Its motion sensors say somebody moves.
    moving: bool = False
    #: The sleep guess said asleep or in bed this morning (or last night).
    was_down: bool = False


def wake_now(room: Bedroom, *, minute: int, usual_minute: int | None) -> str | None:
    """Why the room's screens wake now ("up", "usual"), or None."""
    if room.sleep is not None:
        if room.was_down and room.sleep in _UP:
            return "up"
    elif room.moving:
        return "up"
    if usual_minute is not None and minute >= usual_minute and room.sleep != "asleep":
        return "usual"
    return None


@dataclass
class Walk:
    """One person's way to the kitchen this morning."""

    room: str | None = None
    arrived: bool = False
    lit: set[str] = field(default_factory=set)


def follow(walk: Walk, new_room: str | None, *, kitchen: str | None, bedrooms: set[str],
           asleep: set[str], left: set[str]) -> str | None:
    """The room to light as a person moves into `new_room`, or None."""
    if walk.arrived or not new_room or new_room == walk.room or new_room == "away":
        return None
    if new_room in bedrooms or new_room in asleep or new_room in left or new_room in walk.lit:
        return None
    if kitchen is None:
        return None
    return new_room


class MorningMoment:
    def __init__(self, ctx: Any, *, now: Callable[[], datetime] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._ctx = ctx
        self._now = now or (lambda: datetime.now().astimezone())
        self._clock = clock
        self._task: asyncio.Task | None = None
        self._held: set[str] = set()
        self._day: date | None = None
        self._woken: set[str] = set()
        self._down: set[str] = set()
        self._walks: dict[str, Walk] = {}
        # room -> (when Homeframe lit it, its lights)
        self._lit_at: dict[str, tuple[float, list[str]]] = {}
        self._tasks: set[asyncio.Task] = set()
        # How long the house has to light a room first (tests: 0).
        self.house_first = HOUSE_FIRST_SECONDS
        self.woke: list[tuple[str, str]] = []  # tests: (room, why)
        self.lit: list[str] = []

    # --- lifecycle -----------------------------------------------------------------

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._ticking())

    async def stop(self) -> None:
        for task in [self._task, *self._tasks]:
            if task is not None:
                task.cancel()
        if self._task is not None:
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
                log.exception("morning_moment_tick_failed")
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
            log.debug("morning_moment_acquire_failed", error=str(exc))

    # --- the house ------------------------------------------------------------------

    def bedrooms(self) -> dict[str, str | None]:
        """room -> its sleep guess now (None: a bedroom by name, with no sleep guess)."""
        out: dict[str, str | None] = {}
        try:
            from homeframe.sleep.service import sleep_of

            sleep = sleep_of(self._ctx)
            for room, config in sleep.rooms().items():
                if config.enabled:
                    out[room] = ((sleep.room_view(room).get("sleep") or {}).get("state"))
        except Exception as exc:  # noqa: BLE001 - no sleep model: bedrooms by name
            log.debug("morning_sleep_unknown", error=str(exc)[:200])
        for room in self._ctx.panels.list_rooms():
            if room.id not in out and ("bed" in room.id.lower() or "bed" in room.name.lower()):
                out[room.id] = None
        return out

    def _panels_in(self, room: str) -> list[str]:
        return [p.id for p in self._ctx.panels.list() if p.room_id == room
                and getattr(p, "use", "room") != "personal"]

    # --- a tick ------------------------------------------------------------------------

    async def tick(self) -> None:
        now = self._now()
        if self._day != now.date():
            self._day = now.date()
            self._woken.clear()
            self._walks.clear()
        settings = moment_settings.load(self._ctx)
        if not is_morning(now) or not (settings.morning_wake or settings.morning_lights):
            # Who went to bed is watched through the night, for "got up".
            self._note_down()
            await self._hold(set())
            return
        bedrooms = self.bedrooms()
        # Held only what is read: a bedroom's motion where it has a screen to
        # wake and no sleep guess; the sun and the rooms' lights for the lights.
        with_screens = {p.room_id for p in self._ctx.panels.list()}
        motion = ({room: house.room_motion(self._ctx, room) for room in bedrooms
                   if bedrooms[room] is None and room in with_screens}
                  if settings.morning_wake else {})
        kitchen = house.kitchen(self._ctx, settings.kitchen_room)
        rooms = {r.id for r in self._ctx.panels.list_rooms()}
        lights = ({room: house.room_lights(self._ctx, room) for room in rooms}
                  if settings.morning_lights else {})
        await self._hold(({house.SUN} if settings.morning_lights else set())
                         | {e for v in motion.values() for e in v}
                         | {e for v in lights.values() for e in v})
        if settings.morning_wake:
            self._wake(now, bedrooms, motion)
        if settings.morning_lights:
            self._watch_lit()
            self._follow(bedrooms, kitchen, lights)

    def _note_down(self) -> None:
        try:
            for room, state in self.bedrooms().items():
                if state in _DOWN:
                    self._down.add(room)
        except Exception as exc:  # noqa: BLE001 - nothing to note tonight
            log.debug("morning_note_down_failed", error=str(exc)[:200])

    def _wake(self, now: datetime, bedrooms: dict[str, str | None],
              motion: dict[str, list[str]]) -> None:
        minute = minute_of(now)
        times = moment_settings.wake_times(self._ctx)
        for room, state in sorted(bedrooms.items()):
            if state in _DOWN:
                self._down.add(room)
            if room in self._woken:
                continue
            bedroom = Bedroom(room, state, house.any_on(self._ctx, motion.get(room, [])),
                              room in self._down)
            why = wake_now(bedroom, minute=minute, usual_minute=usual(times.get(room, [])))
            if why is None:
                continue
            self._woken.add(room)
            self._down.discard(room)
            if why == "up":
                moment_settings.note_wake_time(self._ctx, room, minute)
            screens = getattr(self._ctx, "screens", None)
            panels = self._panels_in(room)
            for panel_id in panels:
                if screens is not None:
                    screens.force(panel_id, "awake", source="moments")
            self.woke.append((room, why))
            log.info("morning_wake", room=room, why=why, screens=len(panels))

    # --- the lights ------------------------------------------------------------------

    def _follow(self, bedrooms: dict[str, str | None], kitchen: str | None,
                lights: dict[str, list[str]]) -> None:
        if house.is_dark(self._ctx) is not True:
            return
        from homeframe.messages import world

        where = getattr(self._ctx, "where", None)
        if where is None:
            return
        left = set(moment_settings.lights_left_to_house(self._ctx))
        asleep = {room for room, state in bedrooms.items() if state == "asleep"}
        for entity_id, _name in world.household(self._ctx):
            try:
                room = where.placement(entity_id).room
            except Exception as exc:  # noqa: BLE001 - not placed: no walk to follow
                log.debug("morning_placement_unknown", person=entity_id, error=str(exc)[:200])
                continue
            walk = self._walks.setdefault(entity_id, Walk(room=room))
            target = follow(walk, room, kitchen=kitchen, bedrooms=set(bedrooms),
                            asleep=asleep, left=left)
            walk.room = room or walk.room
            if room and room == kitchen:
                walk.arrived = True
            if target is None or not lights.get(target):
                continue
            walk.lit.add(target)
            self._spawn(self._light(target, lights[target]))

    async def _light(self, room: str, lights: list[str]) -> None:
        """Light `room`, unless the house just did or looks after it."""
        asked = self._clock()
        if self.house_first:
            await asyncio.sleep(self.house_first)
        recent = [house.changed_at(house.state_of(self._ctx, e)) for e in lights]
        if any(t is not None and t >= asked - HOUSE_JUST_DID_SECONDS for t in recent):
            # Something else is lighting this room as people come in.
            self._leave(room, "the house lit it first")
            return
        if house.any_on(self._ctx, lights):
            return  # already lit: nothing to do, nothing learned
        if await house.lights_on(self._ctx, lights, caller=CALLER):
            self._lit_at[room] = (self._clock(), lights)
            self.lit.append(room)
            log.info("morning_lights_on", room=room, lights=len(lights))

    def _watch_lit(self) -> None:
        """A room Homeframe lit whose lights something else changed since."""
        now = self._clock()
        for room, (at, lights) in list(self._lit_at.items()):
            if now - at > WATCH_SECONDS:
                del self._lit_at[room]
                continue
            changed = [house.changed_at(house.state_of(self._ctx, e)) for e in lights]
            # Our own call lands within a few seconds of it; later is somebody else's.
            if any(t is not None and t > at + 5 for t in changed):
                del self._lit_at[room]
                self._leave(room, "its lights were changed after Homeframe lit it")

    def _leave(self, room: str, why: str) -> None:
        moment_settings.note_lights_left_to_house(self._ctx, room, self._clock())
        log.info("morning_lights_left_to_house", room=room, why=why)

    def _spawn(self, coro: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def morning_of(ctx: Any) -> MorningMoment:
    moment = getattr(ctx, "_morning_moment", None)
    if moment is None:
        moment = MorningMoment(ctx)
        ctx._morning_moment = moment  # noqa: SLF001
    return moment
