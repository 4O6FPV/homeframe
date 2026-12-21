"""The ok-to-wake clock (#136): which picture a child's screen shows, and when.

Three stages, each a picture and a color of its own, so a child who cannot
read (or cannot tell the colors apart) still knows:

- `night`: a moon. From the night face's start until the wake time.
- `almost`: a sun coming up. The last `almost_minutes` before the wake time.
- `ok`: a full sun. From the wake time, for `ok_minutes`.

Outside those the clock has no say, and the screen does what it does by day.

Everything here is a function of the wall clock and the screen's settings
(`models/panel.py` `OkToWake`), worked out afresh each time, like the screen
scheduler that asks (rules/screen.py). The times are local wall times, as the
household typed them: "07:00" is seven by the clock in the hall, on the
morning the clocks change as on any other. The page works the same answer out
for itself from the same numbers (frontend `core/okwake.js`), so a server that
cannot be reached at the wake time does not hold the sun back.

Which wake time applies is the morning's: Saturday's and Sunday's mornings are
the weekend's, whatever evening the night began on.

Whose clock (#136): a screen's own, when it has one turned on; else a child's
(`Person.wake`) whose room is the screen's room (`policy_for`). The child's
clock brings the times and the screen keeps its brightness; it turns no light
(a light is picked on a screen's own clock, and stays off the child's). The
e-ink displays and the basic view read the same answer (`line`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeframe.models.panel import OkToWake, ScreenPolicy
from homeframe.models.person import Person, PersonWake

NIGHT = "night"
ALMOST = "almost"
OK = "ok"
STAGES = (NIGHT, ALMOST, OK)

#: Who the light's service calls are from, per screen (ha/service.py): an
#: automation the household set up in the admin, limited like any caller.
CALLER_PREFIX = "okwake:"

#: The light's color at each stage. Night is a deep amber, the kindest color
#: to sleep under; the others match the pictures on the screen. A light that
#: has no color takes the brightness alone (Home Assistant drops the rest).
LIGHT_COLORS: dict[str, tuple[int, int, int]] = {
    NIGHT: (255, 96, 20),
    ALMOST: (255, 170, 40),
    OK: (60, 200, 120),
}


@dataclass(frozen=True)
class Window:
    """One night of the clock, in local wall time (naive datetimes)."""

    start: datetime
    almost: datetime
    wake: datetime
    end: datetime

    def stage(self, wall: datetime) -> str | None:
        if not self.start <= wall < self.end:
            return None
        if wall >= self.wake:
            return OK
        if wall >= self.almost:
            return ALMOST
        return NIGHT


def _hhmm(value: str) -> tuple[int, int]:
    hours, minutes = value.split(":")
    return int(hours), int(minutes)


def start_time(policy: ScreenPolicy) -> str | None:
    """When the night face starts: its own time, else the screen's night."""
    return policy.ok_to_wake.start or policy.night_start


def wake_time(config: OkToWake, day: datetime) -> str:
    """The wake time for the morning of `day` (Monday is 0)."""
    return config.weekend_time if day.weekday() >= 5 else config.weekday_time


def window_for(config: OkToWake, start: str, day: datetime) -> Window:
    """The night that ends on the morning of `day`."""
    hours, minutes = _hhmm(wake_time(config, day))
    wake = day.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    hours, minutes = _hhmm(start)
    begins = wake.replace(hour=hours, minute=minutes)
    if begins >= wake:
        # The evening before, the usual case: 19:00 for a 07:00 wake.
        begins -= timedelta(days=1)
    almost = max(begins, wake - timedelta(minutes=config.almost_minutes))
    return Window(start=begins, almost=almost, wake=wake,
                  end=wake + timedelta(minutes=config.ok_minutes))


def _wall(now: datetime) -> datetime:
    """The local wall clock of `now` (a naive datetime is one already)."""
    return now.replace(tzinfo=None)


def windows(policy: ScreenPolicy, now: datetime) -> list[Window]:
    """This morning's night and tomorrow morning's, in that order."""
    start = start_time(policy)
    if not policy.ok_to_wake.enabled or not start:
        return []
    wall = _wall(now)
    return [window_for(policy.ok_to_wake, start, wall + timedelta(days=offset))
            for offset in (0, 1)]


def stage(policy: ScreenPolicy, now: datetime, *, asleep: bool = False) -> str | None:
    """The stage at `now`, or None when the clock has no say.

    `asleep` is the screen's own night as the scheduler reads it, a sleep
    signal included (`ScreenScheduler.is_night`): a room that went to sleep
    before the night face's start gets the moon from then. It only ever
    starts the night early. After the OK picture has run its time the night
    does not come back because the screen's night window is still open.
    """
    found = windows(policy, now)
    if not found:
        return None
    wall = _wall(now)
    for window in found:
        at = window.stage(wall)
        if at is not None:
            return at
    if not asleep:
        return None
    upcoming = min((w.start for w in found if w.start > wall), default=None)
    ended = max((w.end for w in found if w.end <= wall), default=None)
    if upcoming is None:
        return None
    if ended is not None and wall - ended < upcoming - wall:
        return None
    return NIGHT


def face_level(policy: ScreenPolicy) -> int:
    """The backlight under the night and almost-time pictures: the clock's
    own, never above what the screen wears at night."""
    return min(policy.ok_to_wake.brightness, policy.night_brightness)


def schedule(policy: ScreenPolicy) -> dict[str, Any]:
    """What the page needs to work the stage out for itself."""
    config = policy.ok_to_wake
    return {
        "weekday": config.weekday_time,
        "weekend": config.weekend_time,
        "start": start_time(policy),
        "almost_minutes": config.almost_minutes,
        "ok_minutes": config.ok_minutes,
    }


def light_call(config: OkToWake, at: str | None) -> tuple[str, dict[str, Any]] | None:
    """The light's service and data on entering `at` (None: the clock is
    done for the morning, and the light goes off), or None with no light."""
    if not config.light:
        return None
    percent = {NIGHT: config.light_night, ALMOST: config.light_almost,
               OK: config.light_ok}.get(at or "", 0)
    if at is None or percent <= 0:
        return "turn_off", {}
    return "turn_on", {"brightness_pct": percent, "rgb_color": list(LIGHT_COLORS[at])}


# --- a child's clock (#136) ----------------------------------------------------------


def wake_for_room(room_id: str | None, people: Iterable[Person]) -> PersonWake | None:
    """The clock of the child who sleeps in `room_id`: the first one found,
    when two share a room. None with no room or nobody's clock there."""
    if not room_id:
        return None
    for person in people:
        if person.pet is None and person.wake is not None and person.wake.room_id == room_id:
            return person.wake
    return None


def with_wake(policy: ScreenPolicy, wake: PersonWake) -> ScreenPolicy:
    """`policy` wearing a child's clock: their times, the screen's brightness,
    and no light. Not validated again: the child's clock always has its start."""
    config = policy.ok_to_wake.model_copy(update={
        "enabled": True,
        "light": None,
        "weekday_time": wake.weekday_time,
        "weekend_time": wake.weekend_time,
        "start": wake.start,
        "almost_minutes": wake.almost_minutes,
        "ok_minutes": wake.ok_minutes,
    })
    return policy.model_copy(update={"ok_to_wake": config})


def policy_for(policy: ScreenPolicy, room_id: str | None,
               people: Iterable[Person] | None) -> ScreenPolicy:
    """The screen's policy with the clock it shows: its own when turned on,
    else the clock of the child whose room it is in, else none."""
    if policy.ok_to_wake.enabled or people is None:
        return policy
    wake = wake_for_room(room_id, people)
    return with_wake(policy, wake) if wake is not None else policy


def line(policy: ScreenPolicy, now: datetime, say) -> dict[str, Any] | None:
    """What a screen that draws no picture says (e-ink, the basic view):
    `{stage, text, wake}` while the clock has its say, else None. `say` is
    eink/words.py `word` bound to the screen's language, and the wake time
    comes as `{time}` ready-formatted by the caller's `clock`."""
    at = stage(policy, now)
    if at is None:
        return None
    wall = _wall(now)
    found = [w for w in windows(policy, now) if w.stage(wall) is not None]
    wake = found[0].wake if found else None
    return {"stage": at, "wake": wake.strftime("%H:%M") if wake else None, "text": say(at, wake)}


def changes(policy: ScreenPolicy, now: datetime) -> list[tuple[datetime, str | None]]:
    """The coming moments the clock's picture changes, as `(wall time, stage
    from then)` in order, None meaning the clock stops having its say. A
    display that sleeps between wakes (eink/refresh.py) wakes for these, so the
    sun is not late. Only real changes: an `almost` that starts with the night
    is not one. Local wall times, naive, like the rest of this module."""
    wall = _wall(now)
    moments = sorted({moment for window in windows(policy, now)
                      for moment in (window.start, window.almost, window.wake, window.end)
                      if moment > wall})
    found: list[tuple[datetime, str | None]] = []
    for moment in moments:
        before, after = stage(policy, moment - timedelta(seconds=1)), stage(policy, moment)
        if before != after:
            found.append((moment, after))
    return found
