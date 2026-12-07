"""The calendar feed's file (core/calendar_feed.py): events in, iCalendar out,
read back with the parser the calendar links use."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

from icalendar import Calendar

from homeframe.core.calendar_feed import build, house_calendars, meal_events, uid_of

NOW = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
PRACTICE = {"summary": "Soccer practice", "start": "2026-11-03T16:00:00-08:00",
            "end": "2026-11-03T17:30:00-08:00", "location": "Field 2"}
TRIP = {"summary": "Lisbon", "start": "2026-11-05", "end": "2026-11-09"}


def _events(body: bytes) -> list:
    return list(Calendar.from_ical(body).walk("VEVENT"))


def test_a_timed_event_is_written_in_utc() -> None:
    body = build("Homeframe", [PRACTICE], now=NOW)
    (event,) = _events(body)
    assert event.decoded("dtstart") == datetime(2026, 11, 4, 0, 0, tzinfo=UTC)
    assert event.decoded("dtend") == datetime(2026, 11, 4, 1, 30, tzinfo=UTC)
    assert b"DTSTART:20261104T000000Z" in body
    assert (str(event["summary"]), str(event["location"])) == ("Soccer practice", "Field 2")


def test_an_all_day_event_is_dates_with_the_end_left_open() -> None:
    body = build("Homeframe", [TRIP, {"summary": "Picture day", "start": "2026-11-06"}], now=NOW)
    trip, pictures = _events(body)
    assert trip.decoded("dtstart") == date(2026, 11, 5)
    assert trip.decoded("dtend") == date(2026, 11, 9)
    assert b"DTSTART;VALUE=DATE:20261105" in body
    assert pictures.decoded("dtend") == date(2026, 11, 7)


def test_the_file_is_a_calendar_a_phone_takes() -> None:
    body = build("Alex", [PRACTICE], now=NOW)
    calendar = Calendar.from_ical(body)
    assert str(calendar["version"]) == "2.0"
    assert str(calendar["prodid"]).startswith("-//Homeframe//")
    assert str(calendar["x-wr-calname"]) == "Alex"
    assert body.startswith(b"BEGIN:VCALENDAR\r\n") and body.endswith(b"END:VCALENDAR\r\n")
    assert _events(body)[0].decoded("dtstamp") == NOW


def test_long_lines_fold_and_commas_escape() -> None:
    words = "Bring boots, a towel; and water. " * 8
    event = {**PRACTICE, "summary": "Lunch, then the park", "description": words + "\nSecond line"}
    body = build("Homeframe", [event], now=NOW)
    assert all(len(line) <= 75 for line in body.split(b"\r\n"))
    assert b"SUMMARY:Lunch\\, then the park" in body
    (read,) = _events(body)
    assert str(read["summary"]) == "Lunch, then the park"
    assert str(read["description"]) == (words + "\nSecond line").strip()


def test_each_occurrence_of_a_repeat_is_its_own_event_with_a_stable_uid() -> None:
    weekly = [{**PRACTICE, "start": f"2026-11-{day:02d}T16:00:00-08:00",
               "end": f"2026-11-{day:02d}T17:30:00-08:00"} for day in (3, 10, 17)]
    first = _events(build("Homeframe", weekly, now=NOW))
    again = _events(build("Homeframe", list(reversed(weekly)), now=NOW.replace(hour=11)))
    uids = [str(event["uid"]) for event in first]
    assert len(set(uids)) == 3
    assert uids == [str(event["uid"]) for event in again]
    assert uids[0] == uid_of("Soccer practice", weekly[0]["start"], weekly[0]["end"])


def test_one_event_on_two_calendars_comes_out_once() -> None:
    both = [{**PRACTICE, "calendar": "calendar.alex"}, {**PRACTICE, "calendar": "calendar.family"}]
    assert len(_events(build("Homeframe", both, now=NOW))) == 1


def test_an_event_with_no_readable_start_is_left_out() -> None:
    body = build("Homeframe", [{"summary": "Broken", "start": "soon"}, TRIP], now=NOW)
    assert [str(event["summary"]) for event in _events(body)] == ["Lisbon"]


def test_dinner_is_an_all_day_event() -> None:
    entries = [
        {"date": "2026-11-03", "slot": "dinner", "title": "Tacos", "note": ""},
        {"date": "2026-11-03", "slot": "lunch", "title": "Soup", "note": ""},
    ]
    assert meal_events(entries) == [
        {"summary": "Dinner: Tacos", "start": "2026-11-03", "end": "2026-11-04", "description": ""}
    ]


def test_the_house_calendars_are_the_boards_and_people_who_share_everywhere() -> None:
    def board(board_id: str, calendars: list[str]):
        return SimpleNamespace(
            id=board_id, pages=[], ambient=SimpleNamespace(calendars=calendars, weather=None)
        )

    boards = {"kitchen": board("kitchen", ["calendar.family"]),
              "hall": board("hall", ["calendar.family", "calendar.school"])}

    def person(calendars: list[str], everywhere: bool):
        return SimpleNamespace(
            own_calendars=calendars, brief=SimpleNamespace(everywhere=everywhere)
        )

    ctx = SimpleNamespace(
        dashboards=SimpleNamespace(
            list_published=lambda: list(boards.values()), get_published=boards.get
        ),
        people=SimpleNamespace(list=lambda: [
            person(["calendar.alex"], True), person(["calendar.sam_work"], False),
        ]),
    )
    assert house_calendars(ctx) == ["calendar.family", "calendar.school", "calendar.alex"]
