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
"""

from __future__ import annotations

from collections.abc import Callable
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
