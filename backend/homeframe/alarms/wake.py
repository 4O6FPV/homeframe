"""The wake ramp: lights that come up slowly before an alarm.

Homeframe steps the lights itself rather than asking a bulb for a long
`transition`, because transitions are the one light feature every brand does
differently (some ignore it, some cap it at a minute, some jump at the end).
A `light.turn_on` with a `brightness_pct` every thirty seconds works on any
bulb Home Assistant can dim.

The ramp starts at 1 % when the lead time begins and rises linearly to the
alarm's `brightness` at the alarm time. It is a function of the clock, not a
counter, so a server restarted mid-ramp picks it up at the right level.

A person beats the ramp. If a light is turned off, or set to something more
than 5 % away from what the ramp last asked for, somebody is awake and
choosing their own light, and that light is left alone for the rest of the
ramp. A light already on brighter than the ramp's first step when the ramp
begins is likewise left alone: somebody is already up, and dropping their
reading lamp to 1 % would be the opposite of waking them gently.

All lights still under the ramp share one call per step, so a bedroom with
four bulbs costs two service calls a minute, well inside the per-caller rate
limit (ha/service.py).

The alarm's own screens can rise the same way (`ScreenRises`, #85): a bedside
tablet with no smart bulb near it is the wake light. The screen is lit at 1 %
when the lead time begins and brought to full by the alarm time, in the same
thirty-second steps; the page draws a warm glow over the board for as long
(frontend runtime/alarm-sunrise.js), since a dark face at full backlight lights
nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

STEP_MS = 30_000
#: How far a light may drift from what we set before we call it a person's.
OVERRIDE_PCT = 5

#: (light entity ids, brightness_pct) -> None. The service turns it into a
#: `light.turn_on` call on the event loop.
TurnOn = Callable[[list[str], int], None]
#: entity id -> its state dict, or None when Home Assistant has not said.
StateOf = Callable[[str], dict[str, Any] | None]


def level(start_ms: int, at_ms: int, now_ms: int, brightness: int) -> int:
    """The ramp's brightness_pct at `now_ms`: 1 at the start, `brightness` at the alarm."""
    if now_ms >= at_ms or at_ms <= start_ms:
        return brightness
    fraction = max(0.0, (now_ms - start_ms) / (at_ms - start_ms))
    return max(1, min(brightness, 1 + round((brightness - 1) * fraction)))


def percent_of(state: dict[str, Any]) -> int | None:
    """A light state's brightness as a percentage, or None when it does not say."""
    raw = (state.get("attributes") or {}).get("brightness")
    try:
        return round(float(raw) * 100 / 255)
    except (TypeError, ValueError):
        return None


@dataclass
class Ramp:
    alarm_id: str
    at_ms: int
    start_ms: int
    brightness: int
    lights: list[str]
    #: light -> the brightness_pct we last asked for.
    last: dict[str, int] = field(default_factory=dict)
    released: set[str] = field(default_factory=set)
    next_step_ms: int = 0

    @property
    def live(self) -> list[str]:
        return [light for light in self.lights if light not in self.released]


class WakeRamps:
    """The ramps running now, at most one per alarm."""

    def __init__(self, turn_on: TurnOn, state_of: StateOf) -> None:
        self._turn_on = turn_on
        self._state_of = state_of
        self._ramps: dict[str, Ramp] = {}

    def active(self) -> list[Ramp]:
        return list(self._ramps.values())

    def lights(self) -> set[str]:
        """Every light under a ramp, for the service to keep in the state store."""
        return {light for ramp in self._ramps.values() for light in ramp.live}

    def running(self, alarm_id: str, at_ms: int) -> bool:
        ramp = self._ramps.get(alarm_id)
        return ramp is not None and ramp.at_ms == at_ms

    def begin(
        self, alarm_id: str, *, at_ms: int, start_ms: int, brightness: int,
        lights: list[str], now_ms: int,
    ) -> Ramp:
        ramp = Ramp(alarm_id=alarm_id, at_ms=at_ms, start_ms=start_ms,
                    brightness=brightness, lights=list(lights), next_step_ms=now_ms)
        first = level(start_ms, at_ms, now_ms, brightness)
        for light in ramp.lights:
            state = self._state_of(light)
            pct = percent_of(state) if state and state.get("state") == "on" else None
            if pct is not None and pct > first + OVERRIDE_PCT:
                ramp.released.add(light)
                log.info("wake_light_already_on", alarm_id=alarm_id, light=light, percent=pct)
        self._ramps[alarm_id] = ramp
        log.info("wake_ramp_started", alarm_id=alarm_id, lights=ramp.live,
                 brightness=brightness, minutes=round((at_ms - start_ms) / 60_000))
        return ramp

    def keep_only(self, wanted: set[tuple[str, int]]) -> None:
        """End every ramp whose (alarm, occurrence) is no longer going to ring."""
        for alarm_id, ramp in list(self._ramps.items()):
            if (alarm_id, ramp.at_ms) not in wanted:
                del self._ramps[alarm_id]
                log.info("wake_ramp_cancelled", alarm_id=alarm_id)

    def step(self, now_ms: int) -> None:
        """Move every due ramp on a step; finish those whose alarm time has come."""
        for alarm_id, ramp in list(self._ramps.items()):
            if now_ms < ramp.next_step_ms and now_ms < ramp.at_ms:
                continue
            self._release_overridden(ramp)
            pct = level(ramp.start_ms, ramp.at_ms, now_ms, ramp.brightness)
            live = ramp.live
            if live:
                self._turn_on(live, pct)
                for light in live:
                    ramp.last[light] = pct
            ramp.next_step_ms = now_ms + STEP_MS
            if now_ms >= ramp.at_ms:
                del self._ramps[alarm_id]
                log.info("wake_ramp_finished", alarm_id=alarm_id, percent=pct,
                         released=sorted(ramp.released))

    def _release_overridden(self, ramp: Ramp) -> None:
        for light in ramp.live:
            asked = ramp.last.get(light)
            state = self._state_of(light)
            if asked is None or state is None:
                continue
            if state.get("state") == "off":
                why = "turned_off"
            else:
                pct = percent_of(state)
                if pct is None or abs(pct - asked) <= OVERRIDE_PCT:
                    continue
                why = "changed"
            ramp.released.add(light)
            log.info("wake_light_released", alarm_id=ramp.alarm_id, light=light, reason=why)


#: (panel ids) -> the ones that took it (None: all): light the screens.
#: (panel ids, brightness) -> None: set their level. (panel ids) -> None: the
#: rise is off, give them back.
ScreenBegin = Callable[[list[str]], list[str] | None]
ScreenLevel = Callable[[list[str], int], None]
ScreenOver = Callable[[list[str]], None]
#: What the screens end at: the ring itself puts them at full (effects.wake_screens).
SCREEN_FULL = 100


@dataclass
class ScreenRise:
    alarm_id: str
    at_ms: int
    start_ms: int
    panels: list[str]
    next_step_ms: int = 0


class ScreenRises:
    """The screens rising now, at most one rise per alarm."""

    def __init__(self, begin: ScreenBegin, level_to: ScreenLevel, over: ScreenOver) -> None:
        self._begin = begin
        self._level_to = level_to
        self._over = over
        self._rises: dict[str, ScreenRise] = {}

    def active(self) -> list[ScreenRise]:
        return list(self._rises.values())

    def running(self, alarm_id: str, at_ms: int) -> bool:
        rise = self._rises.get(alarm_id)
        return rise is not None and rise.at_ms == at_ms

    def begin(self, alarm_id: str, *, at_ms: int, start_ms: int, panels: list[str]) -> None:
        took = self._begin(list(panels))
        # A screen already in somebody's hands is left out (effects.rise_screens).
        rising = list(panels) if took is None else [p for p in panels if p in took]
        self._rises[alarm_id] = ScreenRise(alarm_id=alarm_id, at_ms=at_ms, start_ms=start_ms,
                                           panels=rising)
        log.info("screen_rise_started", alarm_id=alarm_id, panels=rising)

    def keep_only(self, wanted: set[tuple[str, int]], now_ms: int) -> None:
        """End every rise whose (alarm, occurrence) is no longer going to ring.

        One that ends before its alarm time (skipped, switched off, somebody
        left) gives its screens back to their schedule; at the alarm time the
        ring has them.
        """
        for alarm_id, rise in list(self._rises.items()):
            if (alarm_id, rise.at_ms) in wanted and now_ms < rise.at_ms:
                continue
            del self._rises[alarm_id]
            if now_ms < rise.at_ms:
                self._over(list(rise.panels))
                log.info("screen_rise_cancelled", alarm_id=alarm_id)
            else:
                log.info("screen_rise_finished", alarm_id=alarm_id)

    def step(self, now_ms: int, leave: Collection[str] = ()) -> list[str]:
        """Move every due rise on a step. Returns every panel under a rise, for
        the service to count as in use (an idle rule must not darken it).

        `leave`: panels that get no level this step. Another alarm is ringing
        there, at full, and a screen that is shouting is not dimmed for a
        later alarm's rise.
        """
        held: list[str] = []
        for rise in self._rises.values():
            held.extend(rise.panels)
            if not rise.panels or now_ms < rise.next_step_ms:
                continue
            rise.next_step_ms = now_ms + STEP_MS
            panels = [p for p in rise.panels if p not in leave]
            if panels:
                self._level_to(panels, level(rise.start_ms, rise.at_ms, now_ms, SCREEN_FULL))
        return held
