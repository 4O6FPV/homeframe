"""When an alarm rings: occurrences in the house's zone, the skips, daylight saving.

The house in these tests is on US Pacific time, whose 2026 changes are
8 March (02:00 jumps to 03:00) and 1 November (02:00 falls back to 01:00).
"""

from __future__ import annotations

from datetime import datetime
from itertools import islice
from zoneinfo import ZoneInfo

import pytest

from homeframe.alarms import schedule
from homeframe.alarms.model import Alarm

ZONE = ZoneInfo("America/Los_Angeles")


def ms(*parts: int) -> int:
    return schedule.to_ms(datetime(*parts, tzinfo=ZONE))


def local(value: int) -> str:
    return schedule.from_ms(value, ZONE).strftime("%a %Y-%m-%d %H:%M %z")


def alarm(**fields) -> Alarm:
    return Alarm.model_validate({"id": "a1", "time": "06:30", "panels": ["bedroom"], **fields})


# --- occurrences ----------------------------------------------------------------


def test_a_one_off_rings_at_the_next_matching_wall_clock_time() -> None:
    # Monday 2 November 2026, 05:00: today at 06:30.
    assert local(schedule.first_after(alarm(), ms(2026, 11, 2, 5, 0), ZONE)) == (
        "Mon 2026-11-02 06:30 -0800")
    # Already past today: tomorrow.
    assert local(schedule.first_after(alarm(), ms(2026, 11, 2, 7, 0), ZONE)) == (
        "Tue 2026-11-03 06:30 -0800")


def test_strictly_after_so_a_handled_occurrence_is_not_produced_again() -> None:
    at = ms(2026, 11, 2, 6, 30)
    assert schedule.first_after(alarm(), at, ZONE) == ms(2026, 11, 3, 6, 30)
    assert schedule.first_after(alarm(), at - 1, ZONE) == at


def test_repeating_days_skip_the_other_weekdays() -> None:
    weekdays = alarm(days=[0, 1, 2, 3, 4])
    # Friday 6 November 07:00 -> Monday 9 November.
    after = ms(2026, 11, 6, 7, 0)
    got = [local(v) for v in islice(schedule.occurrences(weekdays, after, ZONE), 3)]
    assert got == ["Mon 2026-11-09 06:30 -0800", "Tue 2026-11-10 06:30 -0800",
                   "Wed 2026-11-11 06:30 -0800"]
    sundays = alarm(days=[6], time="09:00")
    assert local(schedule.first_after(sundays, after, ZONE)) == "Sun 2026-11-08 09:00 -0800"


def test_near_midnight_the_house_date_wins_over_utc() -> None:
    # 23:30 local on Monday is already Tuesday in UTC; a 23:45 alarm is still today.
    late = alarm(time="23:45")
    assert local(schedule.first_after(late, ms(2026, 11, 2, 23, 30), ZONE)) == (
        "Mon 2026-11-02 23:45 -0800")


def test_spring_forward_a_time_that_does_not_exist_rings_when_the_clock_passes_it() -> None:
    early = alarm(time="02:30")
    at = schedule.first_after(early, ms(2026, 3, 8, 0, 0), ZONE)
    # 02:30 never happens on 8 March; the first moment after it is 03:30 PDT.
    assert local(at) == "Sun 2026-03-08 03:30 -0700"
    assert local(schedule.first_after(early, at, ZONE)) == "Mon 2026-03-09 02:30 -0700"


def test_spring_forward_keeps_the_wall_clock_time_across_the_change() -> None:
    daily = alarm(days=[0, 1, 2, 3, 4, 5, 6], time="07:00")
    got = [local(v) for v in islice(schedule.occurrences(daily, ms(2026, 3, 7, 8, 0), ZONE), 2)]
    assert got == ["Sun 2026-03-08 07:00 -0700", "Mon 2026-03-09 07:00 -0700"]
    # Twenty-three hours apart, not twenty-four: the wall clock is what matters.
    a, b = islice(schedule.occurrences(daily, ms(2026, 3, 7, 6, 0), ZONE), 2)
    assert b - a == 23 * schedule.HOUR_MS


def test_fall_back_an_ambiguous_time_rings_once_on_the_first_pass() -> None:
    night = alarm(days=[0, 1, 2, 3, 4, 5, 6], time="01:30")
    got = [local(v) for v in islice(schedule.occurrences(night, ms(2026, 10, 31, 12, 0), ZONE), 2)]
    assert got == ["Sun 2026-11-01 01:30 -0700", "Mon 2026-11-02 01:30 -0800"]
    daily = alarm(days=[0, 1, 2, 3, 4, 5, 6], time="07:00")
    a, b = islice(schedule.occurrences(daily, ms(2026, 10, 31, 6, 0), ZONE), 2)
    assert b - a == 25 * schedule.HOUR_MS


# --- the skips ------------------------------------------------------------------


def test_skip_next_passes_one_occurrence() -> None:
    after = ms(2026, 11, 2, 5, 0)
    daily = alarm(days=[0, 1, 2, 3, 4, 5, 6], skip_next=True)
    assert schedule.next_ring(daily, after, ZONE, {}) == ms(2026, 11, 3, 6, 30)
    assert schedule.would_skip(daily, {}) == "skip_next"
    # A one-off skipping its only occurrence has none.
    assert schedule.next_ring(alarm(skip_next=True), after, ZONE, {}) is None


def test_a_named_person_away_has_no_next_alarm() -> None:
    mine = alarm(person="person_alex", days=[0, 1, 2, 3, 4])
    after = ms(2026, 11, 2, 5, 0)
    assert schedule.next_ring(mine, after, ZONE, {"person_alex": "home"}) is not None
    assert schedule.next_ring(mine, after, ZONE, {"person_alex": "not_home"}) is None
    assert schedule.would_skip(mine, {"person_alex": "work"}) == "away"
    # Someone else being away is not this alarm's business.
    assert schedule.would_skip(mine, {"person_alex": "home", "person_sam": "away"}) is None
    # Switched off, away does not matter.
    assert schedule.next_ring(mine.model_copy(update={"skip_when_away": False}), after,
                              ZONE, {"person_alex": "not_home"}) is not None


@pytest.mark.parametrize("state", [None, "unknown", "unavailable"])
def test_not_knowing_where_someone_is_counts_as_home(state) -> None:
    mine = alarm(person="person_alex")
    assert schedule.would_skip(mine, {"person_alex": state}) is None
    assert schedule.would_skip(mine, {}) is None


def test_nobody_named_skips_only_when_the_whole_house_is_away() -> None:
    house = alarm()
    assert schedule.would_skip(house, {"person_alex": "not_home", "person_sam": "home"}) is None
    assert schedule.would_skip(house, {"person_alex": "not_home",
                                       "person_sam": "not_home"}) == "away"
    # One unknown is not "everybody is away", and nobody at all is not away.
    assert schedule.would_skip(house, {"person_alex": "not_home", "person_sam": None}) is None
    assert schedule.would_skip(house, {}) is None


def test_disabled_never_rings() -> None:
    assert schedule.next_ring(alarm(enabled=False), ms(2026, 11, 2, 5, 0), ZONE, {}) is None


def test_rings_within_lists_each_occurrence_in_the_window() -> None:
    daily = alarm(days=[0, 1, 2, 3, 4, 5, 6])
    now = ms(2026, 11, 2, 5, 0)
    got = schedule.rings_within(daily, now, now + 48 * schedule.HOUR_MS, ZONE, {})
    assert [local(v) for v in got] == ["Mon 2026-11-02 06:30 -0800",
                                       "Tue 2026-11-03 06:30 -0800"]
    skipping = daily.model_copy(update={"skip_next": True})
    assert schedule.rings_within(skipping, now, now + 48 * schedule.HOUR_MS, ZONE, {}) == [
        ms(2026, 11, 3, 6, 30)]
    assert schedule.rings_within(alarm(), now, now + 48 * schedule.HOUR_MS, ZONE, {}) == [
        ms(2026, 11, 2, 6, 30)]
    assert schedule.rings_within(alarm(), now, now + 60_000, ZONE, {}) == []


def test_the_house_zone_follows_tz(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    assert str(schedule.house_zone()) == "Europe/Berlin"
    monkeypatch.setenv("TZ", "Not/AZone")
    assert schedule.house_zone() is not None  # falls back, never raises
    assert schedule.iso(None, ZONE) is None
    assert schedule.iso(ms(2026, 11, 2, 6, 30), ZONE) == "2026-11-02T06:30:00-08:00"
