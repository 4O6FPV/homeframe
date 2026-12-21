"""Morning (#142, #155, docs/MOMENTS.md "Morning").

With no alarm and no automation:

- **Your bedroom's screen wakes with your day.** In the morning, a bedroom's
  screens wake when somebody there gets up (the room's sleep guess leaves
  asleep or in bed, or, in a room without one, its first motion), and at the
  room's usual waking time unless the room is still asleep. First motion is
  motion that starts: a sensor seen quiet this morning and then on (`_still`),
  so a presence sensor that has had the sleeper all night is nobody getting
  up. Screen or no screen: a bedroom with none still learns its time and
  sends the day on. A room's sensors are its area's and its own
  (house.room_motion). The usual time is
  learned: the median of the last two weeks' getting-up times there, once
  there are three. Awake, the screen shows the brief of whoever is there
  (brief/), as every screen does in the morning. Back to bed after it (the
  sleep guess asleep or in bed again: a trip to the bathroom) takes the wake
  back (`_back_to_bed`): not learned, and the room wakes again later.
  A bedroom with only motion has no sleep guess to go back to; there a
  short absence that ends with its motion back (`trip_step`: the bedroom
  quiet, motion starting in another room, then the bedroom's motion again
  within `morning_trip_minutes`) is the same trip, taken back the same way,
  as long as it came before the room's usual time. Gone longer, or back
  after the usual time, is the day.
- **Or the next screen you pass** (`morning_wake_next`): somebody who leaves a
  bedroom whose own screen stayed dark (somebody else still sleeps there, or
  it has no screen) wakes the first room with a screen they walk into. Who
  left is Where is everyone's answer; for a bedroom with no screen whose
  people it does not follow, it is the next room with a screen whose motion
  starts within ten minutes of somebody getting up there. Never a bedroom.
  A low-confidence placement may say which bedroom they slept in, never
  that they walked into a room; placed back in a bedroom that is down again,
  their next way out wakes the next screen again (`next_screen`).
- **The kitchen shows everyone's** (brief/service.py, `morning_kitchen`): in the
  morning the kitchen's screens show the brief of everyone at home.
- **The lights follow you to the kitchen** (opt-in, `morning_lights`): while it
  is dark out, each room Where is everyone puts you in on your way, the
  kitchen included, gets its lights on when they are all off. Never a bedroom,
  never a room asleep, and never a room whose lights the house's own
  automations look after: a light there that changed just before (a motion
  automation got there first), or that goes off in the minutes after
  Homeframe turned it on (somebody, or something, disagreed), and that room
  is left to the house from then on, until the admin gives it back.
- **And go back off** (`morning_lights_off`): a room Homeframe lit is put out
  once it has been empty a while, when the morning is over ("end") or as soon
  as it is left ("left"). Only the lights Homeframe turned on, and of those
  only the ones no person has changed since: still on (never switched off and
  on), and not changed under a Home Assistant user other than the one behind
  the turn-on (`Lit.seen`, each light's own times and context as Home
  Assistant gave them once the turn-on had settled, so two clocks are never
  compared; `_on_states` notes a person's change as it happens, so an
  automation adjusting the light afterwards cannot hide it). An automation
  moving brightness or color while the light stays on (adaptive lighting) is
  not a person; a wall dimmer is (`house.dimmer_step`: the brightness
  alone, a big step, or small ones in quick succession that add up to one,
  no user and no automation behind it). With no context
  from Home Assistant, any change counts.
  Empty is known, not assumed: nobody Where is everyone has there and the
  room's motion sensors all quiet; a room with no such sensor is left on
  unless `morning_lights_off_no_sensor`. What is still lit two hours after
  the morning is let go of.

`wake_now`, `follow`, `next_screen` and `lights_out` are pure.
"""

from __future__ import annotations

import asyncio
import contextlib
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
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
#: After lighting a room, how long a light going back off is a disagreement.
WATCH_SECONDS = 180.0
#: How long a turn-on has to land (a fade, a slow bulb) before what Home
#: Assistant says of each light is taken as how Homeframe left it.
SETTLE_SECONDS = 10.0
#: How long after the morning a room still lit (never empty) is let go of, in minutes.
OFF_GIVE_UP_MINUTES = 120
#: How often putting a room out is tried when Home Assistant refuses.
OFF_TRIES = 3
#: How long after somebody got up in a bedroom with no screen the next room's
#: motion is taken to be theirs.
NEXT_WITHIN_SECONDS = 600.0
#: Back to bed this soon after getting up was a trip, not the day.
BACK_TO_BED_MINUTES = 60
#: A motion-only bedroom quiet for less than this is somebody lying still, not out.
TRIP_MIN_ABSENCE_SECONDS = 60.0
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
    #: Its motion started: its sensors were quiet this morning and one is on.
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
class Trip:
    """A bedroom with only motion, watched since its motion woke it this
    morning: was that a trip (the bathroom, a glass of water) or the day?"""

    #: When its motion woke it (Homeframe's clock).
    up: float
    #: Since when every motion sensor in the bedroom has been quiet (None: one is on).
    out_since: float | None = None
    #: Other rooms whose motion has been seen quiet since the wake.
    quiet: set[str] = field(default_factory=set)
    #: Motion started in another room since the wake: somebody went somewhere.
    away: bool = False


def trip_step(trip: Trip, *, now: float, here: bool, around: dict[str, bool],
              window_seconds: float) -> str:
    """One look at a motion-only bedroom after its wake: "trip" (back in the
    bedroom after a short absence elsewhere: going back to bed), "day" (out
    longer than the window), or "watch". `here`: a motion sensor in the
    bedroom (the bed's own included) is on; `around`: each other room's
    motion, on or not. An absence is the bedroom quiet at least
    `TRIP_MIN_ABSENCE_SECONDS` with motion having started in another room
    since the wake (a motion sensor's off delay overlaps the next room's on,
    so it may start just before the bedroom goes quiet)."""
    for room, on in around.items():
        if not on:
            trip.quiet.add(room)
        elif room in trip.quiet:
            trip.away = True
    if here:
        out, trip.out_since = trip.out_since, None
        if (out is not None and trip.away
                and TRIP_MIN_ABSENCE_SECONDS <= now - out <= window_seconds):
            return "trip"
        return "watch"
    if trip.out_since is None:
        trip.out_since = now
    if now - trip.out_since > window_seconds:
        return "day"
    return "watch"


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


@dataclass
class Riser:
    """One person's way out of bed this morning."""

    #: The bedroom Where is everyone last had them in.
    bedroom: str | None = None
    done: bool = False


def next_screen(riser: Riser, room: str | None, *, bedrooms: set[str], with_screens: set[str],
                woken: set[str], back_to_bed: set[str] = frozenset(),
                sure: bool = True) -> str | None:
    """The room whose screens wake as a person moves into `room`, or None: the
    first room with a screen after a bedroom whose own screens stayed dark.

    `back_to_bed`: the bedrooms whose sleep guess is asleep or in bed again,
    or that have none: somebody whose day already woke a screen and is placed
    back in one is going back to bed (an early trip to the bathroom), and
    their next way out wakes the next screen again. `sure` False: Where is
    everyone only guesses, which may say which bedroom they slept in but is
    never somebody walking into a room."""
    if not room:
        return None
    if not sure:
        if room in bedrooms and not riser.done:
            riser.bedroom = room
        return None
    if riser.done:
        if room in bedrooms and room in back_to_bed:
            riser.done = False
            riser.bedroom = room
        return None
    if room == "away":
        riser.done = True
        return None
    if room in bedrooms:
        riser.bedroom = room
        return None
    if riser.bedroom is None:
        return None
    if riser.bedroom in woken and riser.bedroom in with_screens:
        riser.done = True  # their day woke on the bedroom's own screen
        return None
    if room not in with_screens:
        return None  # the next one
    riser.done = True
    return room


@dataclass
class Lit:
    """A room Homeframe lit this morning and has yet to put out."""

    #: When (Homeframe's clock), and on which day.
    at: float
    day: str
    #: Each light it turned on, with when that light last changed before.
    before: dict[str, float | None] = field(default_factory=dict)
    #: Once the turn-on settled: each light that came on, with Home Assistant's
    #: own times for it then ([changed, updated, user]); `user` is who made
    #: the change then (house.context_user). None: not settled yet.
    seen: dict[str, list[float | None]] | None = None
    #: Lights a person was seen changing since (the live stream; see `_on_states`).
    touched: list[str] = field(default_factory=list)
    #: How often putting it out failed.
    tries: int = 0

    @classmethod
    def read(cls, value: dict[str, Any]) -> Lit | None:
        try:
            seen = value.get("seen")
            return cls(at=float(value["at"]), day=str(value["day"]),
                       before={str(k): v for k, v in dict(value.get("before") or {}).items()},
                       seen=None if seen is None else {str(k): list(v) for k, v in seen.items()},
                       touched=[str(e) for e in value.get("touched") or []],
                       tries=int(value.get("tries") or 0))
        except (KeyError, TypeError, ValueError):
            return None


def lights_out(*, mode: str, minute: int, today: bool, empty_seconds: float | None,
               after_minutes: int) -> str:
    """What to do with a room Homeframe lit: "off", "wait" or "forget".
    `empty_seconds`: how long the room is known to have been empty; None while
    somebody is there, or when nothing can say."""
    if mode == "never" or not today:
        return "forget"
    if minute < MORNING_FROM or minute >= MORNING_UNTIL + OFF_GIVE_UP_MINUTES:
        return "forget"
    if minute < MORNING_UNTIL and mode != "left":
        return "wait"
    if empty_seconds is None or empty_seconds < after_minutes * 60:
        return "wait"
    return "off"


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
        # bedrooms whose sleep guess woke them this morning -> the minute (back
        # to bed takes it back)
        self._ups: dict[str, int] = {}
        self._down: set[str] = set()
        # bedrooms with no sleep guess whose motion was seen quiet this morning
        self._still: set[str] = set()
        # bedrooms with no sleep guess whose motion woke them this morning ->
        # what is watched of them since (a trip, or the day)
        self._trips: dict[str, Trip] = {}
        self._walks: dict[str, Walk] = {}
        self._risers: dict[str, Riser] = {}
        # bedroom with no screen -> (when somebody got up there, the rooms
        # whose motion has been quiet since: the next to start is theirs)
        self._pending: dict[str, tuple[float, set[str]]] = {}
        # room -> what Homeframe lit there (kept across a restart)
        self._lit: dict[str, Lit] | None = None
        self._empty_since: dict[str, float] = {}
        # light -> its brightness and color as last seen (a dimmer's step is
        # told from the one before it)
        self._shades: dict[str, dict[str, Any]] = {}
        # light -> its run of small dimmer steps (many small ones are one turn)
        self._dimming: dict[str, house.Dimming] = {}
        self._unlisten: Callable[[], None] | None = None
        # room -> where its lights stand, for the admin (`tending`)
        self._tending: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task] = set()
        # How long the house has to light a room first (tests: 0).
        self.house_first = HOUSE_FIRST_SECONDS
        self.woke: list[tuple[str, str]] = []  # tests: (room, why)
        self.lit: list[str] = []
        self.put_out: list[tuple[str, list[str]]] = []  # tests: (room, the lights turned off)

    # --- lifecycle -----------------------------------------------------------------

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._ticking())
        states = getattr(self._ctx, "states", None)
        if self._unlisten is None and hasattr(states, "listen"):
            self._unlisten = states.listen(self._on_states)

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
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

    def _placements(self) -> dict[str, tuple[str | None, str]]:
        """person -> (the room Where is everyone has them in, how sure it is)."""
        where = getattr(self._ctx, "where", None)
        if where is None:
            return {}
        from homeframe.messages import world

        out: dict[str, tuple[str | None, str]] = {}
        for entity_id, _name in world.household(self._ctx):
            try:
                placement = where.placement(entity_id)
            except Exception as exc:  # noqa: BLE001 - not placed: nowhere to follow
                log.debug("morning_placement_unknown", person=entity_id, error=str(exc)[:200])
                continue
            out[entity_id] = (placement.room, str(getattr(placement, "confidence", "") or ""))
        return out

    def _lit_rooms(self) -> dict[str, Lit]:
        if self._lit is None:
            self._lit = {}
            for room, value in moment_settings.morning_lit(self._ctx).items():
                lit = Lit.read(value)
                if lit is not None:
                    self._lit[room] = lit
        return self._lit

    def _save_lit(self) -> None:
        moment_settings.note_morning_lit(
            self._ctx, {room: asdict(lit) for room, lit in self._lit_rooms().items()})

    # --- a tick ------------------------------------------------------------------------

    async def tick(self) -> None:
        now = self._now()
        if self._day != now.date():
            self._day = now.date()
            self._woken.clear()
            self._ups.clear()
            self._still.clear()
            self._trips.clear()
            self._walks.clear()
            self._risers.clear()
            self._pending.clear()
        settings = moment_settings.load(self._ctx)
        lit = self._lit_rooms()
        morning = is_morning(now) and (settings.morning_wake or settings.morning_lights)
        bedrooms = self.bedrooms() if morning else {}
        with_screens = {p.room_id for p in self._ctx.panels.list()
                        if p.room_id and getattr(p, "use", "room") != "personal"}
        # Held only what is read: the motion of a bedroom with no sleep guess,
        # and of the rooms with a screen while a bedroom has none; the sun and
        # the rooms' lights for the lights; the lights and the motion of each
        # room Homeframe lit, until it is put out or let go of.
        motion: dict[str, list[str]] = {}
        passing: dict[str, list[str]] = {}
        lights: dict[str, list[str]] = {}
        kitchen = None
        wanted: set[str] = set()
        if morning and settings.morning_wake:
            motion = {room: house.room_motion(self._ctx, room) for room in bedrooms
                      if bedrooms[room] is None}
            if settings.morning_wake_next and set(bedrooms) - with_screens:
                passing = {room: house.room_motion(self._ctx, room)
                           for room in with_screens - set(bedrooms)}
        if morning and settings.morning_lights:
            kitchen = house.kitchen(self._ctx, settings.kitchen_room)
            lights = {r.id: house.room_lights(self._ctx, r.id)
                      for r in self._ctx.panels.list_rooms()}
            wanted.add(house.SUN)
        lit_motion = {room: house.room_motion(self._ctx, room) for room in lit}
        # With a motion-only bedroom, the other rooms' motion: was its wake a trip?
        around: dict[str, list[str]] = {}
        if motion:
            around = {r.id: house.room_motion(self._ctx, r.id)
                      for r in self._ctx.panels.list_rooms() if r.id not in bedrooms}
        for found in (motion, passing, lights, lit_motion, around):
            wanted |= {e for v in found.values() for e in v}
        wanted |= {e for entry in lit.values() for e in entry.before}
        await self._hold(wanted)
        placements = self._placements() if morning or lit else {}
        if not morning:
            # Who went to bed is watched through the night, for "got up".
            self._note_down()
        if morning and settings.morning_wake:
            self._wake(now, bedrooms, motion, placements,
                       next_too=settings.morning_wake_next)
            self._watch_trips(now, motion, around, settings.morning_trip_minutes * 60)
            if settings.morning_wake_next:
                self._wake_next(bedrooms, with_screens, placements, passing)
        if morning and settings.morning_lights:
            self._follow(bedrooms, kitchen, lights, placements)
        if lit:
            await self._tend(now, settings, placements, lit_motion)

    def _note_down(self) -> None:
        try:
            for room, state in self.bedrooms().items():
                if state in _DOWN:
                    self._down.add(room)
        except Exception as exc:  # noqa: BLE001 - nothing to note tonight
            log.debug("morning_note_down_failed", error=str(exc)[:200])

    def _wake_screens(self, room: str, why: str) -> None:
        screens = getattr(self._ctx, "screens", None)
        panels = self._panels_in(room)
        for panel_id in panels:
            if screens is not None:
                screens.force(panel_id, "awake", source="moments")
        self.woke.append((room, why))
        log.info("morning_wake", room=room, why=why, screens=len(panels))

    def _wake(self, now: datetime, bedrooms: dict[str, str | None],
              motion: dict[str, list[str]], placements: dict[str, tuple[str | None, str]],
              *, next_too: bool) -> None:
        minute = minute_of(now)
        times = moment_settings.wake_times(self._ctx)
        followed = {room for room, _sure in placements.values()}
        for room, state in sorted(bedrooms.items()):
            if minute - self._ups.get(room, minute) > BACK_TO_BED_MINUTES:
                del self._ups[room]  # up for an hour: that was the day (a nap is not a trip)
            if state in _DOWN:
                self._down.add(room)
                if room in self._ups:
                    self._back_to_bed(room)
            if room in self._woken:
                continue
            moving = house.any_on(self._ctx, motion.get(room, []))
            if not moving:
                self._still.add(room)
            bedroom = Bedroom(room, state, moving and room in self._still, room in self._down)
            why = wake_now(bedroom, minute=minute, usual_minute=usual(times.get(room, [])))
            if why is None:
                continue
            self._woken.add(room)
            self._down.discard(room)
            if why == "up":
                moment_settings.note_wake_time(self._ctx, room, minute)
                self._ups[room] = minute  # taken back if they go back to bed
                if state is None:
                    self._trips[room] = Trip(up=self._clock())  # or if this was a trip
            if self._panels_in(room):
                self._wake_screens(room, why)
                continue
            log.info("morning_up", room=room, why=why)
            if (next_too and why == "up" and room not in followed
                    and not any(r.bedroom == room for r in self._risers.values())):
                # No screen here, and nobody Where is everyone follows: the
                # next room with a screen whose motion starts is theirs.
                self._pending[room] = (self._clock(), set())

    def _watch_trips(self, now: datetime, motion: dict[str, list[str]],
                     around: dict[str, list[str]], window_seconds: float) -> None:
        """A motion-only bedroom back in motion after a short absence, before
        its usual time: that was a trip, and its wake is taken back. The motion
        it came back with is not motion that starts: the room has to go quiet
        and stir again to wake again."""
        minute = minute_of(now)
        clock = self._clock()
        times = moment_settings.wake_times(self._ctx)
        moving = {room: house.any_on(self._ctx, sensors) for room, sensors in around.items()}
        for room, trip in list(self._trips.items()):
            if room not in self._ups or clock - trip.up > BACK_TO_BED_MINUTES * 60:
                del self._trips[room]
                continue
            seen = trip_step(trip, now=clock, here=house.any_on(self._ctx, motion.get(room, [])),
                             around=moving, window_seconds=window_seconds)
            usual_minute = usual(times.get(room, []))
            if seen == "day" or (usual_minute is not None and minute >= usual_minute):
                del self._trips[room]
            elif seen == "trip":
                del self._trips[room]
                self._still.discard(room)
                self._back_to_bed(room)

    def _back_to_bed(self, room: str) -> None:
        """The room's sleep guess is asleep or in bed again after it woke the
        room this morning: that was a trip (the bathroom, a glass of water),
        not the day. The wake is taken back: its time is not learned, and the
        room wakes again when they get up for good. Its screen is not put out:
        it goes back to sleep by itself, as after any wake."""
        minute = self._ups.pop(room)
        self._woken.discard(room)
        self._pending.pop(room, None)
        moment_settings.drop_wake_time(self._ctx, room, minute)
        log.info("morning_back_to_bed", room=room)

    def _wake_next(self, bedrooms: dict[str, str | None], with_screens: set[str],
                   placements: dict[str, tuple[str | None, str]],
                   passing: dict[str, list[str]]) -> None:
        """The first screen somebody passes after leaving a bedroom whose own
        stayed dark."""
        woken_here: set[str] = set()
        back_to_bed = {room for room, state in bedrooms.items() if state is None or state in _DOWN}
        for entity_id, (room, sure) in sorted(placements.items()):
            riser = self._risers.setdefault(entity_id, Riser())
            # A guess may say which bedroom they slept in, never that they walked in.
            target = next_screen(riser, room, bedrooms=set(bedrooms), with_screens=with_screens,
                                 woken=self._woken, back_to_bed=back_to_bed,
                                 sure=sure != "low")
            if target is None:
                continue
            self._pending.pop(riser.bedroom or "", None)
            if target not in woken_here:
                woken_here.add(target)
                self._wake_screens(target, "next")
        now = self._clock()
        for bedroom, (since, quiet) in list(self._pending.items()):
            if now - since > NEXT_WITHIN_SECONDS:
                del self._pending[bedroom]
                continue
            for room, sensors in sorted(passing.items()):
                if not house.any_on(self._ctx, sensors):
                    if sensors:
                        quiet.add(room)
                elif room in quiet:
                    del self._pending[bedroom]
                    if room not in woken_here:
                        woken_here.add(room)
                        self._wake_screens(room, "next")
                    break

    # --- the lights ------------------------------------------------------------------

    def _follow(self, bedrooms: dict[str, str | None], kitchen: str | None,
                lights: dict[str, list[str]],
                placements: dict[str, tuple[str | None, str]]) -> None:
        if house.is_dark(self._ctx) is not True:
            return
        left = set(moment_settings.lights_left_to_house(self._ctx))
        asleep = {room for room, state in bedrooms.items() if state == "asleep"}
        for entity_id, (room, _sure) in placements.items():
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
        before = {e: house.changed_at(house.state_of(self._ctx, e)) for e in lights}
        if any(t is not None and t >= asked - HOUSE_JUST_DID_SECONDS for t in before.values()):
            # Something else is lighting this room as people come in.
            self._leave(room, "the house lit it first")
            return
        if house.any_on(self._ctx, lights):
            return  # already lit: nothing to do, nothing learned
        if await house.lights_on(self._ctx, lights, caller=CALLER):
            self._lit_rooms()[room] = Lit(at=self._clock(), day=self._now().date().isoformat(),
                                          before=before)
            self._empty_since.pop(room, None)
            self._save_lit()
            self.lit.append(room)
            log.info("morning_lights_on", room=room, lights=len(lights))

    def _settle(self, lit: Lit) -> bool:
        """Take how each light is now as how Homeframe left it. False: one
        came on and is off again already, which is somebody disagreeing."""
        seen: dict[str, list[float | None]] = {}
        for light, before in lit.before.items():
            state = house.state_of(self._ctx, light)
            if house.is_on(self._ctx, light):
                seen[light] = [house.changed_at(state), house.updated_at(state),
                               house.context_user(state)]
                self._shades[light] = house.shade(state)
            elif (str((state or {}).get("state") or "").lower() == "off"
                  and house.changed_at(state) not in (None, before)):
                return False
        lit.seen = seen
        return True

    def _empty_for(self, room: str, sensors: list[str], *, no_sensor: bool,
                   occupied: set[str]) -> float | None:
        """How long `room` is known to have been empty, or None: somebody is
        there, a sensor does not say, or (unless `no_sensor`) it has none."""
        quiet = all(str((house.state_of(self._ctx, e) or {}).get("state") or "").lower() == "off"
                    for e in sensors)
        if room in occupied or not quiet or not (sensors or no_sensor):
            self._empty_since.pop(room, None)
            return None
        return self._clock() - self._empty_since.setdefault(room, self._clock())

    async def _tend(self, now: datetime, settings: Any,
                    placements: dict[str, tuple[str | None, str]],
                    motion: dict[str, list[str]]) -> None:
        """Each room Homeframe lit: was it disagreed with, and is it time to
        put it out."""
        clock = self._clock()
        lit_rooms = self._lit_rooms()
        left = set(moment_settings.lights_left_to_house(self._ctx))
        occupied = {room for room, _sure in placements.values() if room}
        changed = False
        for room, lit in list(lit_rooms.items()):
            watched = clock - lit.at <= WATCH_SECONDS
            if room in left:
                del lit_rooms[room]
                changed = True
                continue
            if lit.seen is None:
                if clock - lit.at < SETTLE_SECONDS:
                    continue
                agreed = self._settle(lit)
                changed = True
                if not agreed:
                    del lit_rooms[room]
                    self._leave(room, "its lights went off after Homeframe lit it")
                    continue
                if not lit.seen:
                    del lit_rooms[room]  # nothing came on: nothing of Homeframe's to put out
                    continue
            for light in lit.seen or {}:
                # After a restart: how each is now is the step a dimmer is told from.
                if light not in self._shades:
                    self._shades[light] = house.shade(house.state_of(self._ctx, light))
            if watched and any(
                str((house.state_of(self._ctx, e) or {}).get("state") or "").lower() == "off"
                for e in lit.seen or {}
            ):
                del lit_rooms[room]
                changed = True
                self._leave(room, "its lights went off after Homeframe lit it")
                continue
            empty = self._empty_for(room, motion.get(room, []), occupied=occupied,
                                    no_sensor=settings.morning_lights_off_no_sensor)
            what = lights_out(
                mode=settings.morning_lights_off, minute=minute_of(now),
                today=lit.day == now.date().isoformat(),
                empty_seconds=empty, after_minutes=settings.morning_lights_off_minutes)
            self._tending[room] = self._view(room, lit, now, settings, empty, bool(
                motion.get(room)), room in occupied)
            if what == "wait" or (what == "forget" and watched):
                continue
            if what == "off" and not await self._put_out(room, lit):
                changed = True
                continue  # Home Assistant refused: again on the next tick
            if lit_rooms.get(room) is lit:  # not lit again meanwhile
                del lit_rooms[room]
            self._empty_since.pop(room, None)
            changed = True
            if what == "forget":
                log.info("morning_lights_let_go", room=room)
        if changed:
            self._save_lit()

    def _view(self, room: str, lit: Lit, now: datetime, settings: Any, empty: float | None,
              has_sensor: bool, occupied: bool) -> dict[str, Any]:
        """Where a room Homeframe lit stands, for the admin: `at` is when it
        will be put out (seconds since the epoch) or None, and `why` says what
        it waits for ("settling", "never", "changed", "occupied", "no_sensor"
        or "empty": counting down)."""
        view: dict[str, Any] = {"room": room, "lit_at": lit.at, "at": None,
                                "lights": len(lit.seen or lit.before)}
        mode = settings.morning_lights_off
        if lit.seen is None:
            view["why"] = "settling"
        elif mode == "never":
            view["why"] = "never"
        elif not self._untouched(lit):
            view["why"] = "changed"
        elif empty is None:
            view["why"] = ("occupied" if occupied or has_sensor
                           else "no_sensor" if not settings.morning_lights_off_no_sensor
                           else "occupied")
        else:
            view["why"] = "empty"
            eta = self._clock() + max(0.0, settings.morning_lights_off_minutes * 60 - empty)
            if mode != "left":
                end = now.replace(hour=MORNING_UNTIL // 60, minute=MORNING_UNTIL % 60,
                                  second=0, microsecond=0)
                eta = max(eta, self._clock() + (end - now).total_seconds())
            view["at"] = eta
        return view

    def tending(self) -> list[dict[str, Any]]:
        """The rooms Homeframe lit and has yet to put out or let go of."""
        lit = self._lit_rooms()
        return [v for room, v in sorted(self._tending.items()) if room in lit]

    def _untouched(self, lit: Lit) -> list[str]:
        """The lights still exactly as Homeframe left them: on, and nothing
        about them changed since the turn-on settled."""
        out = []
        for light, seen in sorted((lit.seen or {}).items()):
            state = house.state_of(self._ctx, light)
            if (house.is_on(self._ctx, light) and light not in lit.touched
                    and house.changed_at(state) == seen[0] and not self._changed(state, seen)):
                out.append(light)
        return out

    @staticmethod
    def _changed(state: dict[str, Any] | None, seen: list[Any]) -> bool:
        """Did anything but an automatic adjustment change a light that is
        still on, since it settled? With Home Assistant's context on both
        sides: only a person's change counts (a user id other than the one
        behind the turn-on); brightness and color temperature drifting under
        adaptive lighting do not. Without it, any change at all does."""
        own = seen[2] if len(seen) > 2 else None
        user = house.context_user(state)
        if own is None or user is None:
            return house.updated_at(state) != seen[1]
        return bool(user) and user != own

    def _on_states(self, changes: dict[str, Any]) -> None:
        """A light Homeframe lit changed: if a person did it, remember, so an
        automation adjusting it afterwards cannot hide that. A person is a
        user behind the change, or a hand on a wall dimmer (`house.dimmer_step`:
        the brightness alone, a big step or a quick run of small ones, nothing
        behind it)."""
        for lit in self._lit_rooms().values():
            for light, seen in (lit.seen or {}).items():
                state = changes.get(light)
                if not state:
                    continue
                before = self._shades.get(light)
                self._shades[light] = house.shade(state)
                run, by_hand = house.dimmer_step(self._dimming.get(light), before, state,
                                                 self._clock())
                if run is None:
                    self._dimming.pop(light, None)
                else:
                    self._dimming[light] = run
                if light in lit.touched:
                    continue
                user = house.context_user(state)
                person = (user and str(state.get("state") or "").lower() == "on"
                          and user != (seen[2] if len(seen) > 2 else None))
                if person or by_hand:
                    lit.touched.append(light)
                    self._save_lit()

    async def _put_out(self, room: str, lit: Lit) -> bool:
        """Turn off what is still as Homeframe left it. False: try again."""
        # Read and asked in one breath: no await between the two.
        lights = self._untouched(lit)
        if not lights:
            log.info("morning_lights_kept", room=room, why="changed since Homeframe lit them")
            return True
        if not await house.lights_off(self._ctx, lights, caller=CALLER):
            lit.tries += 1
            return lit.tries >= OFF_TRIES
        self.put_out.append((room, lights))
        log.info("morning_lights_off", room=room, lights=len(lights),
                 kept=len(lit.seen or {}) - len(lights))
        return True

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
