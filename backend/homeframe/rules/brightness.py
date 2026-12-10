"""A screen's brightness from a Home Assistant entity (`ScreenPolicy.brightness_follows`).

The tablet app dims by its own light sensor, and a Pi wall screen has none. A
room usually has a better judge than either: a lux sensor on the ceiling, a
`number` or `input_number` an automation sets, or the room's own lamp. This
turns that entity's state into the level the screen scheduler sends
(rules/screen.py), between the screen's `brightness_min` and `brightness_max`:

- **a light level** (a sensor whose device class is `illuminance`, or whose
  unit is lux): a dark room is `brightness_min`, `FULL_LUX` and brighter is
  `brightness_max`, on a log curve between, as an eye reads light and as the
  tablet app's own auto brightness does;
- **a light** (`light.*`): its brightness as a percentage, kept inside the two
  limits; off is `brightness_min`, on without a brightness is `brightness_max`;
- **anything else with a number for a state** (a `number`, an `input_number`,
  a template sensor): read as a percentage, kept inside the two limits.

Night is not decided here: inside its night the screen wears its night
brightness whatever the entity says (rules/screen.py).
"""

from __future__ import annotations

import math
from typing import Any

# The light level at which a screen is as bright as it gets: a well-lit room.
FULL_LUX = 300.0
# A level is sent again only once it has moved this many points...
STEP = 3
# ...and not sooner than this after the last one, however the entity jitters.
MIN_SECONDS = 15.0
# An unchanged level is said again this often: a screen that woke on its own
# (a tap on a Pi restores its full day level) is put right without a change.
RESEND_SECONDS = 300.0

# A new level from the entity is walked to over this long, not jumped to: a
# cloud passing or a lamp switched on should not make the glass flash. Only
# between two followed levels; the first one after a wake or a night is at once.
RAMP_MS = 3000

_LUX_UNITS = frozenset({"lx", "lux"})
_NO_READING = frozenset({"", "unknown", "unavailable", "none"})


def from_lux(lux: float, low: int, high: int) -> int:
    """A light level as a screen brightness between `low` and `high`."""
    part = math.log10(1 + max(0.0, lux)) / math.log10(1 + FULL_LUX)
    return _within(low + (high - low) * min(1.0, part), low, high)


def level(entity_id: str, state: dict[str, Any] | None, low: int, high: int) -> int | None:
    """The brightness (1..100) `entity_id`'s state asks for, or `None` when it
    says nothing a screen can follow (missing, unavailable, not a number)."""
    if high < low:
        low, high = high, low
    if not isinstance(state, dict):
        return None
    value = str(state.get("state") or "").strip()
    if value.lower() in _NO_READING:
        return None
    attributes = state.get("attributes") or {}
    if entity_id.startswith("light."):
        if value == "off":
            return low
        if value != "on":
            return None
        raw = _number(attributes.get("brightness"))
        return high if raw is None else _within(raw / 255 * 100, low, high)
    number = _number(value)
    if number is None:
        return None
    unit = str(attributes.get("unit_of_measurement") or "").strip().lower()
    if attributes.get("device_class") == "illuminance" or unit in _LUX_UNITS:
        return from_lux(number, low, high)
    return _within(number, low, high)


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _within(value: float, low: int, high: int) -> int:
    return max(low, min(high, round(value)))
