"""When an alarm rings: pure occurrence math, in the house's own time zone.

Nothing here reads a clock or Home Assistant; every function takes "now" and
the people's presence as arguments, so the rules (repeats, one-offs, the
skips, daylight saving) are tested without a server.

Times are epoch milliseconds on the way in and out, because that is what the
screens and the tablet compare against their own clocks. In between, an alarm
is a wall-clock time on a calendar date in the house's zone, built with
`zoneinfo` so daylight saving is the zone's business, not ours:

- **Spring forward.** "02:30" does not exist on that date. A `datetime` built
  with `fold=0` takes the offset from before the jump, which lands on 03:30 of
  the new offset: the alarm rings an hour "late" by the old clock but at the
  first moment the wall clock passes its time, which is what a person whose
  clock just jumped expects.
- **Fall back.** "01:30" happens twice. `fold=0` is the first one, and because
  occurrences are walked date by date, the second is never produced: an alarm
  rings once per day it is set for.

The house's zone is the process's local zone. core/timezone.py sets `TZ` from
Home Assistant when nobody chose one, so reading `TZ` (or the container's
/etc/localtime) here follows the same answer every night window uses, but as
a real zone with rules rather than today's fixed offset.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeframe.alarms.model import Alarm

MINUTE_MS = 60_000
HOUR_MS = 60 * MINUTE_MS
#: Walk at most this many dates looking for the next occurrence; with at least
#: one weekday set, eight always find one, so this only bounds a bug.
MAX_DAYS = 14
#: States of a person entity that say nothing about where they are. An alarm
#: that fails to ring is worse than one that rings for an empty room, so not
#: knowing counts as home.
UNKNOWN_STATES = {None, "", "unknown", "unavailable"}


def house_zone() -> tzinfo:
    """The house's zone, with its daylight-saving rules."""
    return _zone(os.environ.get("TZ", "").lstrip(":"))


@functools.lru_cache(maxsize=8)
def _zone(name: str) -> tzinfo:
    for candidate in (name, _localtime_name()):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return UTC


def _localtime_name() -> str:
    """`Europe/Paris` from the /etc/localtime symlink, or "" without one."""
    try:
        target = str(Path("/etc/localtime").resolve())
    except OSError:
        return ""
    _, sep, name = target.partition("zoneinfo/")
    return name if sep else ""


def to_ms(moment: datetime) -> int:
    return int(round(moment.timestamp() * 1000))


def from_ms(ms: int, zone: tzinfo) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=zone)


def iso(ms: int | None, zone: tzinfo) -> str | None:
    return from_ms(ms, zone).isoformat(timespec="seconds") if ms is not None else None


def wall_clock(hhmm: str) -> tuple[int, int]:
    hour, minute = hhmm.split(":")
    return int(hour), int(minute)


def at_on(day: date, hhmm: str, zone: tzinfo) -> int:
    """Epoch ms of `hhmm` on `day` in `zone` (fold=0: see the module docstring)."""
    hour, minute = wall_clock(hhmm)
    return to_ms(datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone))


def occurrences(alarm: Alarm, after_ms: int, zone: tzinfo) -> Iterator[int]:
    """Every time `alarm` is set to ring strictly after `after_ms`, in order.

    A one-off's "every time" is every day: the service switches it off after
    the first ring, so only the first is ever used. One with a `date` has just
    that date's. The walk starts the day
    before `after_ms`'s local date, because a zone's date and the instant's
    can differ by a day near midnight.
    """
    if alarm.date is not None:
        # A dated one-off has exactly one occurrence.
        ms = at_on(date.fromisoformat(alarm.date), alarm.time, zone)
        if ms > after_ms:
            yield ms
        return
    start = from_ms(after_ms, zone).date() - timedelta(days=1)
    days = set(alarm.days)
    for offset in range(MAX_DAYS + 2):
        day = start + timedelta(days=offset)
        if days and day.weekday() not in days:
            continue
        ms = at_on(day, alarm.time, zone)
        if ms > after_ms:
            yield ms


def first_after(alarm: Alarm, after_ms: int, zone: tzinfo) -> int | None:
    return next(occurrences(alarm, after_ms, zone), None)


def _away(state: str | None) -> bool | None:
    """True away, False home, None unknown."""
    if state in UNKNOWN_STATES:
        return None
    return state != "home"


def is_away(alarm: Alarm, presence: Mapping[str, str | None]) -> bool:
    """Whether `skip_when_away` would skip `alarm` right now.

    `presence` is person id -> that person entity's state, for every person
    that has an entity. A named person is away when their state is known and
    not "home". With nobody named, the house is away only when everybody's
    state is known and nobody is home; an empty house list is not "away".
    """
    if alarm.person is not None:
        return bool(_away(presence.get(alarm.person)))
    known = [_away(state) for state in presence.values()]
    return bool(known) and all(a is True for a in known)


def would_skip(alarm: Alarm, presence: Mapping[str, str | None]) -> str | None:
    """Why the next occurrence would be skipped ("skip_next", "away"), or None."""
    if alarm.skip_next:
        return "skip_next"
    if alarm.skip_when_away and is_away(alarm, presence):
        return "away"
    return None


def next_ring(
    alarm: Alarm, after_ms: int, zone: tzinfo, presence: Mapping[str, str | None]
) -> int | None:
    """The next occurrence that will actually ring, as far as anyone can say now.

    `skip_next` passes over the first one. Away is judged on presence now: a
    person who is away has no next alarm until they are home, because every
    occurrence would be skipped if they stayed away, and the screens re-ask
    whenever presence changes.
    """
    if not alarm.enabled:
        return None
    if alarm.skip_when_away and is_away(alarm, presence):
        return None
    times = occurrences(alarm, after_ms, zone)
    if alarm.skip_next:
        if alarm.one_off:
            return None  # its only occurrence is the one being skipped
        next(times, None)
    return next(times, None)


def rings_within(
    alarm: Alarm,
    after_ms: int,
    until_ms: int,
    zone: tzinfo,
    presence: Mapping[str, str | None],
) -> list[int]:
    """Every occurrence up to `until_ms` that will ring, by the same rules as `next_ring`."""
    first = next_ring(alarm, after_ms, zone, presence)
    if first is None or first > until_ms:
        return []
    if alarm.one_off:
        return [first]
    out = [first]
    for ms in occurrences(alarm, first, zone):
        if ms > until_ms:
            break
        out.append(ms)
    return out
