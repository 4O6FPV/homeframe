"""The pure half of calendar editing (core/calendar_edit.py): feature bits,
which calendars a board names, the time rules and the REST read's shape."""

from __future__ import annotations

import pytest

from homeframe.core import calendar_edit
from homeframe.models.dashboard import Dashboard
from tests.doubles.boards import window_board


def state(bits):
    return {"state": "off", "attributes": {"supported_features": bits}}


@pytest.mark.parametrize(
    ("bits", "verbs"),
    [
        (0, set()),
        (1, {"create"}),
        (2, {"delete"}),
        (4, {"update"}),
        (7, {"create", "update", "delete"}),
        ("7", {"create", "update", "delete"}),
        (None, set()),
        ("lots", set()),
    ],
)
def test_supported_reads_calendar_entity_feature(bits, verbs) -> None:
    assert calendar_edit.supported(state(bits)) == verbs


def test_no_state_supports_nothing() -> None:
    assert calendar_edit.supported(None) == set()


def test_board_calendars_reads_the_windows_bare_list_and_the_resting_screen() -> None:
    board = Dashboard.model_validate(window_board(
        "kitchen",
        config={"calendars": ["calendar.family", "not an id", 4]},
        ambient={"people": [], "calendars": ["calendar.school"], "alerts": True, "alert_rules": []},
    ))
    assert calendar_edit.board_calendars(board) == {"calendar.family", "calendar.school"}


def test_board_calendars_reads_the_standard_shape_too() -> None:
    board = Dashboard.model_validate(window_board(
        "kitchen", config={"calendars": {"entities": ["calendar.family"]}},
    ))
    assert calendar_edit.board_calendars(board) == {"calendar.family"}
    assert calendar_edit.board_calendars(None) == set()


def test_walls_may_not_edit_until_the_board_says_so() -> None:
    assert Dashboard.model_validate(window_board("kitchen")).calendar_edits is False


def test_a_board_hides_no_calendar_until_it_says_so() -> None:
    # #57: the calendars its screens start with hidden (a tap on the legend shows them).
    assert Dashboard.model_validate(window_board("kitchen")).calendar_hidden == []
    board = Dashboard.model_validate({
        **window_board("kitchen"),
        "calendar_hidden": [" calendar.work ", "calendar.work", "calendar.bins"],
    })
    assert board.calendar_hidden == ["calendar.work", "calendar.bins"]
    assert board.to_record()["calendar_hidden"] == ["calendar.work", "calendar.bins"]


@pytest.mark.parametrize("bad", ["person.alex", "calendar.Work", "calendar.", "work"])
def test_only_calendars_can_be_hidden(bad: str) -> None:
    with pytest.raises(ValueError, match="Not a calendar entity"):
        Dashboard.model_validate({**window_board("kitchen"), "calendar_hidden": [bad]})


def test_a_one_day_all_day_event_ends_the_next_day() -> None:
    assert calendar_edit.timespan(True, "2026-07-31", "2026-08-01") == ("2026-07-31", "2026-08-01")
    with pytest.raises(calendar_edit.EventInvalid):
        calendar_edit.timespan(True, "2026-07-31", "2026-07-31")


def test_a_year_is_the_longest_event() -> None:
    with pytest.raises(calendar_edit.EventInvalid, match="year"):
        calendar_edit.timespan(True, "2026-01-01", "2027-06-01")


def test_a_utc_z_time_is_read() -> None:
    first, last = calendar_edit.timespan(False, "2026-07-31T09:00:00Z", "2026-07-31T10:00:00Z")
    assert first == "2026-07-31T09:00:00+00:00" and last == "2026-07-31T10:00:00+00:00"


def test_the_delete_payload_names_one_occurrence() -> None:
    assert calendar_edit.delete_payload(entity_id="calendar.a", uid="u", recurrence_id=None) == {
        "entity_id": "calendar.a", "uid": "u",
    }
    assert calendar_edit.delete_payload(
        entity_id="calendar.a", uid="u", recurrence_id="20260731"
    )["recurrence_id"] == "20260731"


def test_from_rest_flattens_the_times_and_keeps_the_ids() -> None:
    event = calendar_edit.from_rest({
        "summary": "Bin day",
        "start": {"date": "2026-07-27"},
        "end": {"date": "2026-07-28"},
        "uid": "abc",
        "recurrence_id": None,
        "rrule": "",
        "description": None,
        "location": "Kerb",
    })
    assert event == {
        "summary": "Bin day", "start": "2026-07-27", "end": "2026-07-28",
        "uid": "abc", "location": "Kerb",
    }
    timed = calendar_edit.from_rest({
        "summary": "Call", "start": {"dateTime": "2026-07-27T09:00:00-07:00"},
        "end": {"dateTime": "2026-07-27T09:30:00-07:00"}, "uid": "x",
        "recurrence_id": "20260727T160000Z", "rrule": "FREQ=DAILY",
    })
    assert timed["start"] == "2026-07-27T09:00:00-07:00"
    assert timed["rrule"] == "FREQ=DAILY"
