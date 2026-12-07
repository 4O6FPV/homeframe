"""A person's shift rotation (#129, models/shift_rotation.py): which step a day is in."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from homeframe.models.person import Person
from homeframe.models.shift_rotation import ShiftRotation

FOUR_ON = ShiftRotation(
    start="2026-11-01", steps=[{"label": "On", "days": 4}, {"label": "Off", "days": 4}]
)


def test_four_on_four_off_runs_by_calendar_day() -> None:
    days = [FOUR_ON.on(date(2026, 11, d)) for d in range(1, 11)]
    assert days == ["On"] * 4 + ["Off"] * 4 + ["On"] * 2


def test_the_cycle_runs_back_before_its_start_too() -> None:
    assert FOUR_ON.on(date(2026, 10, 31)) == "Off"
    assert FOUR_ON.on(date(2026, 10, 24)) == "On"


def test_a_clock_change_moves_no_shift() -> None:
    # Nov 1 2026 is the US fall-back day: still day 0 of the cycle, and a year on
    # (365 days, 45 cycles and 5 days) the count is still whole days.
    assert FOUR_ON.on(date(2027, 11, 1)) == FOUR_ON.steps[(365 % 8) // 4].label


def test_days_and_nights_and_an_unnamed_step() -> None:
    rota = ShiftRotation(start="2026-12-01", steps=[
        {"label": "  Day   shift ", "days": 2},
        {"label": "Nights", "days": 2},
        {"label": "", "days": 4},
    ])
    assert rota.steps[0].label == "Day shift"
    expected = ["Day shift"] * 2 + ["Nights"] * 2 + [""] * 4
    assert [rota.on(date(2026, 12, d)) for d in range(1, 9)] == expected


@pytest.mark.parametrize(
    "bad",
    [
        {"start": "2026-13-01", "steps": [{"days": 1}]},
        {"start": "2026-12-01", "steps": []},
        {"start": "2026-12-01", "steps": [{"days": 0}]},
        {"start": "2026-12-01", "steps": [{"days": 29}]},
        {"start": "2026-12-01", "steps": [{"days": 1, "label": "x" * 25}]},
        {"start": "2026-12-01", "steps": [{"days": 1}] * 9},
    ],
)
def test_what_is_not_a_rotation_is_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        ShiftRotation.model_validate(bad)


def test_a_person_keeps_one_or_none() -> None:
    assert Person(id="person_alex", entity_id="person.alex").rotation is None
    kept = Person(id="person_alex", entity_id="person.alex", rotation=FOUR_ON.model_dump())
    assert kept.rotation == FOUR_ON


def test_the_steps_that_touch_a_window_come_whole() -> None:
    # The step under way on the first day keeps its own first day, so the
    # same step reads the same from any window (the calendar feed's ids, #171).
    assert FOUR_ON.spans(date(2026, 11, 3), date(2026, 11, 9)) == [
        (date(2026, 11, 1), date(2026, 11, 5), "On"),
        (date(2026, 11, 5), date(2026, 11, 9), "Off"),
        (date(2026, 11, 9), date(2026, 11, 13), "On"),
    ]
    assert FOUR_ON.spans(date(2026, 11, 4), date(2026, 11, 4)) == [
        (date(2026, 11, 1), date(2026, 11, 5), "On")]
    assert FOUR_ON.spans(date(2026, 10, 30), date(2026, 10, 30)) == [
        (date(2026, 10, 28), date(2026, 11, 1), "Off")]


def test_a_step_with_no_name_has_no_span() -> None:
    nights = ShiftRotation(
        start="2026-11-01", steps=[{"label": "Nights", "days": 2}, {"label": "", "days": 3}]
    )
    assert nights.spans(date(2026, 11, 1), date(2026, 11, 8)) == [
        (date(2026, 11, 1), date(2026, 11, 3), "Nights"),
        (date(2026, 11, 6), date(2026, 11, 8), "Nights"),
    ]
