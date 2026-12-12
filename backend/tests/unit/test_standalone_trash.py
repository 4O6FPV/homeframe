"""Trash day (#157, standalone/trash.py): the weekday, recycling every week or
every other week, and when the screens say it."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from homeframe.standalone import trash
from homeframe.standalone.model import StandaloneConfig, TrashDay

# December 2026: the 14th is a Monday, the 15th a Tuesday.
TUESDAY = 1


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute)


def test_off_until_a_weekday_is_picked() -> None:
    assert StandaloneConfig().trash.weekday is None
    assert trash.next_pickup(TrashDay(), date(2026, 12, 14)) is None
    assert trash.showing(TrashDay(), at(15, 9)) is None


def test_a_record_written_before_trash_day_reads_as_off() -> None:
    old = StandaloneConfig().model_dump(mode="json")
    del old["trash"]
    assert StandaloneConfig.model_validate(old).trash == TrashDay()


def test_it_shows_from_the_evening_before_and_all_of_the_day() -> None:
    day = TrashDay(weekday=TUESDAY)
    assert trash.showing(day, at(14, 16, 59)) is None  # Monday afternoon
    assert trash.showing(day, at(14, 17)) == {
        "when": "tomorrow", "date": "2026-12-15", "recycling": False, "moved": False}
    assert trash.showing(day, at(15, 0, 5))["when"] == "today"
    assert trash.showing(day, at(15, 23, 59))["when"] == "today"
    assert trash.showing(day, at(16, 9)) is None  # Wednesday
    assert trash.showing(day, at(13, 20)) is None  # Sunday evening: two days off


def test_the_evening_can_start_at_another_time() -> None:
    day = TrashDay(weekday=TUESDAY, evening_from="20:30")
    assert trash.showing(day, at(14, 20, 29)) is None
    assert trash.showing(day, at(14, 20, 30))["when"] == "tomorrow"


def test_a_sunday_pickup_is_said_on_saturday_evening() -> None:
    day = TrashDay(weekday=6)
    assert trash.showing(day, at(19, 18))["date"] == "2026-12-20"
    assert trash.next_pickup(day, date(2026, 12, 20)) == date(2026, 12, 20)
    assert trash.next_pickup(day, date(2026, 12, 21)) == date(2026, 12, 27)


def test_recycling_every_week_and_never() -> None:
    assert trash.showing(TrashDay(weekday=TUESDAY, recycling="every"), at(15, 9))["recycling"]
    assert not trash.showing(TrashDay(weekday=TUESDAY), at(15, 9))["recycling"]


def test_recycling_every_other_week_counts_from_the_week_named() -> None:
    # Any day of a recycling week names it: Thursday the 17th is in the 15th's week.
    day = TrashDay(weekday=TUESDAY, recycling="alternate", recycling_starts="2026-12-17")
    assert trash.recycling_on(day, date(2026, 12, 15))
    assert not trash.recycling_on(day, date(2026, 12, 22))
    assert trash.recycling_on(day, date(2026, 12, 29))
    # Backward too, and across the new year.
    assert not trash.recycling_on(day, date(2026, 12, 8))
    assert trash.recycling_on(day, date(2026, 12, 1))
    assert not trash.recycling_on(day, date(2027, 1, 5))
    assert trash.recycling_on(day, date(2027, 1, 12))
    # The evening before says what goes out the next day, not what went out this week.
    assert trash.showing(day, at(21, 18)) == {
        "when": "tomorrow", "date": "2026-12-22", "recycling": False, "moved": False}
    assert trash.showing(day, at(28, 18))["recycling"]


def test_every_other_week_needs_its_week_and_a_real_date() -> None:
    with pytest.raises(ValueError):
        TrashDay(weekday=TUESDAY, recycling="alternate")
    with pytest.raises(ValueError):
        TrashDay(weekday=TUESDAY, recycling="alternate", recycling_starts="2026-02-30")
    with pytest.raises(ValueError):
        TrashDay(weekday=7)
    with pytest.raises(ValueError):
        TrashDay(weekday=TUESDAY, evening_from="25:00")


def test_a_holiday_on_or_before_the_pickup_moves_it_a_day() -> None:
    # Christmas 2026 is a Friday: a Friday pickup moves to Saturday the 26th.
    day = TrashDay(weekday=4, holidays=["2026-12-25"])
    assert trash.next_pickup(day, date(2026, 12, 21)) == date(2026, 12, 26)
    assert trash.showing(day, at(25, 18)) == {
        "when": "tomorrow", "date": "2026-12-26", "recycling": False, "moved": True}
    assert trash.showing(day, at(24, 18)) is None  # Thursday evening: not tomorrow any more
    # A Tuesday pickup in the same week moves only for a holiday on or before Tuesday.
    tuesday = TrashDay(weekday=TUESDAY, holidays=["2026-12-25"])
    assert trash.next_pickup(tuesday, date(2026, 12, 21)) == date(2026, 12, 22)
    monday = TrashDay(weekday=TUESDAY, holidays=["2026-12-21"])
    assert trash.next_pickup(monday, date(2026, 12, 21)) == date(2026, 12, 23)
    # The next week is as usual.
    assert trash.next_pickup(day, date(2026, 12, 27)) == date(2027, 1, 1)


def test_a_moved_pickup_keeps_its_week_s_recycling() -> None:
    # Recycling the week of the 21st; a holiday Sunday pickup moves to Monday the 28th.
    day = TrashDay(weekday=6, recycling="alternate", recycling_starts="2026-12-21",
                   holidays=["2026-12-25"])
    assert trash.next_pickup(day, date(2026, 12, 28)) == date(2026, 12, 28)
    shown = trash.showing(day, at(28, 9))
    assert shown == {"when": "today", "date": "2026-12-28", "recycling": True, "moved": True}


def test_holidays_are_real_dates_kept_in_order() -> None:
    assert TrashDay(holidays=["2026-12-25", "2026-11-26", "2026-12-25"]).holidays == [
        "2026-11-26", "2026-12-25"]
    with pytest.raises(ValueError):
        TrashDay(holidays=["2026-13-01"])
