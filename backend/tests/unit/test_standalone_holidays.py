"""Trash-day holidays looked up (#136, standalone/holidays.py): the days haulers
commonly take off, by country, moved off a weekend the country's way."""

from __future__ import annotations

from datetime import date

from homeframe.standalone import holidays, trash
from homeframe.standalone.model import TrashDay


def test_easter() -> None:
    assert holidays.easter(2026) == date(2026, 4, 5)
    assert holidays.easter(2027) == date(2027, 3, 28)
    assert holidays.easter(2038) == date(2038, 4, 25)


def test_us_days_off_in_2026() -> None:
    assert dict(holidays.for_year("US", 2026)) == {
        "new_year": date(2026, 1, 1),
        "memorial_day": date(2026, 5, 25),
        # July 4 2026 is a Saturday: the Friday before.
        "independence_day": date(2026, 7, 3),
        "labor_day": date(2026, 9, 7),
        "thanksgiving": date(2026, 11, 26),
        "christmas": date(2026, 12, 25),
    }


def test_us_sunday_moves_to_monday_and_saturday_new_year_to_december() -> None:
    assert dict(holidays.for_year("US", 2022))["christmas"] == date(2022, 12, 26)
    assert dict(holidays.for_year("US", 2022))["new_year"] == date(2021, 12, 31)


def test_uk_christmas_and_boxing_day_on_a_weekend_become_monday_and_tuesday() -> None:
    found = dict(holidays.for_year("GB", 2027))
    assert {found["christmas"], found["boxing_day"]} == {date(2027, 12, 27), date(2027, 12, 28)}
    assert found["good_friday"] == date(2027, 3, 26)
    assert found["summer_bank"] == date(2027, 8, 30)


def test_canada() -> None:
    found = dict(holidays.for_year("CA", 2026))
    assert found["victoria_day"] == date(2026, 5, 18)
    assert found["thanksgiving_ca"] == date(2026, 10, 12)
    # Boxing Day 2026 is a Saturday: the next free weekday.
    assert found["boxing_day"] == date(2026, 12, 28)


def test_unknown_country_and_off_find_nothing() -> None:
    assert holidays.for_year("ZZ", 2026) == []
    assert holidays.looked_up(None, [2026]) == []


def test_off_by_default_only_typed_days_move_the_pickup() -> None:
    # Thursday pickup, Thanksgiving week 2026.
    assert TrashDay().holiday_country is None
    day = TrashDay(weekday=3)
    assert trash.next_pickup(day, date(2026, 11, 23)) == date(2026, 11, 26)


def test_a_looked_up_day_moves_the_pickup() -> None:
    day = TrashDay(weekday=3, holiday_country="US")
    assert trash.next_pickup(day, date(2026, 11, 23)) == date(2026, 11, 27)
    # A Friday after the pickup day moves nothing.
    assert trash.next_pickup(TrashDay(weekday=0, holiday_country="US"),
                             date(2026, 12, 28)) == date(2026, 12, 28)


def test_a_skipped_day_moves_nothing_and_typed_days_still_count() -> None:
    skipped = TrashDay(weekday=3, holiday_country="US", skip_holidays=["thanksgiving"])
    assert trash.next_pickup(skipped, date(2026, 11, 23)) == date(2026, 11, 26)
    typed = TrashDay(weekday=3, holiday_country="US", skip_holidays=["thanksgiving"],
                     holidays=["2026-11-26"])
    assert trash.next_pickup(typed, date(2026, 11, 23)) == date(2026, 11, 27)


def test_new_year_observed_in_december_moves_that_week() -> None:
    # 2022-01-01 is a Saturday, off on Friday 2021-12-31: a Friday pickup moves.
    day = TrashDay(weekday=4, holiday_country="US")
    assert trash.next_pickup(day, date(2021, 12, 27)) == date(2022, 1, 1)


def test_upcoming_lists_about_a_year() -> None:
    found = holidays.upcoming("US", date(2026, 12, 14))
    assert found[0] == ("christmas", date(2026, 12, 25))
    assert found[-1][1] <= date(2027, 12, 14)
    assert len(found) == 6
