"""Repeating events (#129): the rules a screen may send (core/calendar_repeat.py)
and the shapes Home Assistant is sent for a series (core/calendar_edit.py)."""

from __future__ import annotations

import pytest

from homeframe.core import calendar_edit
from homeframe.core.calendar_repeat import RuleInvalid, clean_rule


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        ("FREQ=DAILY", "FREQ=DAILY"),
        ("RRULE:freq=weekly;byday=MO,WE", "FREQ=WEEKLY;BYDAY=MO,WE"),
        ("INTERVAL=2;FREQ=WEEKLY;BYDAY=TU", "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU"),
        ("FREQ=MONTHLY;BYDAY=2TU", "FREQ=MONTHLY;BYDAY=2TU"),
        ("FREQ=MONTHLY;BYDAY=-1FR", "FREQ=MONTHLY;BYDAY=-1FR"),
        ("FREQ=MONTHLY;BYMONTHDAY=14;COUNT=6", "FREQ=MONTHLY;BYMONTHDAY=14;COUNT=6"),
        ("FREQ=YEARLY;UNTIL=20300101T075959Z", "FREQ=YEARLY;UNTIL=20300101T075959Z"),
    ],
)
def test_the_rules_a_sheet_makes_are_kept_freq_first(sent: str, kept: str) -> None:
    assert clean_rule(sent, all_day=False) == kept


@pytest.mark.parametrize(
    ("sent", "said"),
    [
        ("", "how often"),
        ("FREQ=MINUTELY", "daily, weekly"),
        ("FREQ=HOURLY;INTERVAL=1", "daily, weekly"),
        ("FREQ=DAILY;INTERVAL=0", "How often"),
        ("FREQ=DAILY;COUNT=5000", "number of times"),
        ("FREQ=DAILY;COUNT=3;UNTIL=20270101T000000Z", "not both"),
        ("FREQ=WEEKLY;BYDAY=XX", "Not a weekday"),
        ("FREQ=WEEKLY;BYDAY=2TU", "second Tuesday"),
        ("FREQ=WEEKLY;BYHOUR=3", "Not part of a repeat"),
        ("FREQ=DAILY;FREQ=WEEKLY", "twice"),
        ("FREQ=MONTHLY;BYMONTHDAY=0", "day of the month"),
        ("FREQ=YEARLY;BYMONTH=13", "A month"),
        ("FREQ=DAILY;UNTIL=20270101", "UTC time"),
    ],
)
def test_a_rule_no_sheet_makes_is_refused_in_words(sent: str, said: str) -> None:
    with pytest.raises(RuleInvalid) as caught:
        clean_rule(sent, all_day=False)
    assert said in str(caught.value)


def test_an_all_day_series_ends_on_a_date_not_a_time() -> None:
    assert clean_rule("FREQ=DAILY;UNTIL=20270101", all_day=True) == "FREQ=DAILY;UNTIL=20270101"
    with pytest.raises(RuleInvalid, match="ends on a date"):
        clean_rule("FREQ=DAILY;UNTIL=20270101T000000Z", all_day=True)


def test_a_new_series_is_the_create_command_with_its_rule() -> None:
    command = calendar_edit.create_command(
        entity_id="calendar.family", summary=" Soccer ", all_day=False,
        start="2026-11-02T17:00:00-08:00", end="2026-11-02T18:00:00-08:00",
        rrule="freq=weekly;byday=MO", location="Field 4",
    )
    assert command == {
        "entity_id": "calendar.family",
        "event": {
            "summary": "Soccer", "dtstart": "2026-11-02T17:00:00-08:00",
            "dtend": "2026-11-02T18:00:00-08:00", "rrule": "FREQ=WEEKLY;BYDAY=MO",
            "location": "Field 4",
        },
    }


def _update(**change):
    fields = {
        "entity_id": "calendar.family", "uid": "u", "recurrence_id": "20261102T010000Z",
        "summary": "Soccer", "all_day": False, "start": "2026-11-02T17:00:00-08:00",
        "end": "2026-11-02T18:00:00-08:00",
    }
    return calendar_edit.update_payload(**{**fields, **change})


def test_this_and_following_sends_the_range_and_the_new_rule() -> None:
    payload = _update(recurrence_range="THISANDFUTURE", rrule="FREQ=WEEKLY;BYDAY=TU")
    assert payload["recurrence_range"] == "THISANDFUTURE"
    assert payload["recurrence_id"] == "20261102T010000Z"
    assert payload["event"]["rrule"] == "FREQ=WEEKLY;BYDAY=TU"


def test_this_event_only_sends_no_range_and_keeps_the_series_rule() -> None:
    payload = _update()
    assert "recurrence_range" not in payload and "rrule" not in payload["event"]


def test_one_occurrence_cannot_take_a_rule_of_its_own() -> None:
    with pytest.raises(calendar_edit.EventInvalid, match="following"):
        _update(rrule="FREQ=DAILY")


def test_a_single_event_may_start_repeating() -> None:
    payload = _update(recurrence_id=None, rrule="FREQ=DAILY;COUNT=5")
    assert payload["event"]["rrule"] == "FREQ=DAILY;COUNT=5"
    assert "recurrence_id" not in payload


@pytest.mark.parametrize("bad", ["THISANDPRIOR", "ALL"])
def test_only_this_and_future_is_a_range(bad: str) -> None:
    with pytest.raises(calendar_edit.EventInvalid):
        _update(recurrence_range=bad)


def test_a_range_needs_an_occurrence() -> None:
    with pytest.raises(calendar_edit.EventInvalid, match="repeats"):
        _update(recurrence_id=None, recurrence_range="THISANDFUTURE")


def test_a_delete_is_one_the_following_or_all() -> None:
    one = calendar_edit.delete_payload(entity_id="calendar.a", uid="u", recurrence_id="r1")
    rest = calendar_edit.delete_payload(
        entity_id="calendar.a", uid="u", recurrence_id="r1", recurrence_range="THISANDFUTURE"
    )
    every = calendar_edit.delete_payload(entity_id="calendar.a", uid="u", recurrence_id=None)
    assert one == {"entity_id": "calendar.a", "uid": "u", "recurrence_id": "r1"}
    assert rest == {**one, "recurrence_range": "THISANDFUTURE"}
    assert every == {"entity_id": "calendar.a", "uid": "u"}
