"""The calendar feed's file (core/calendar_feed.py): events in, iCalendar out,
read back with the parser the calendar links use."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

from icalendar import Calendar

from homeframe.core.calendar_feed import (
    build,
    chore_events,
    house_calendars,
    meal_events,
    shift_events,
    uid_of,
)
from homeframe.models.shift_rotation import ShiftRotation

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


# --- shifts and chores (#171) ---------------------------------------------------

FOUR_ON = ShiftRotation(
    start="2026-11-01", steps=[{"label": "Nights", "days": 4}, {"label": "Off", "days": 4}]
)
ROWS = [
    {"day": "2026-11-03", "id": "bins", "name": "Bins out", "person": "person_sam",
     "people": ["person_sam"]},
    {"day": "2026-11-04", "id": "trash", "name": "Trash", "person": None,
     "people": ["person_sam", "local_robin"]},
    {"day": "2026-11-04", "id": "plants", "name": "Water the plants", "person": "person_alex",
     "people": ["person_alex"]},
]


def test_a_shift_is_one_all_day_event_for_each_step() -> None:
    events = shift_events("person_alex", FOUR_ON, date(2026, 11, 2), date(2026, 11, 6))
    assert [(e["summary"], e["start"], e["end"]) for e in events] == [
        ("Nights", "2026-11-01", "2026-11-05"), ("Off", "2026-11-05", "2026-11-09")]
    named = shift_events("person_alex", FOUR_ON, date(2026, 11, 2), date(2026, 11, 2), name="Alex")
    assert named[0]["summary"] == "Alex: Nights"
    read = _events(build("Homeframe", events, now=NOW))
    assert read[0]["dtstart"].dt == date(2026, 11, 1)
    assert read[0]["dtend"].dt == date(2026, 11, 5)


def test_a_shifts_uid_is_the_same_from_any_day_and_under_any_name() -> None:
    monday = shift_events("person_alex", FOUR_ON, date(2026, 11, 2), date(2026, 11, 20))
    thursday = shift_events(
        "person_alex", FOUR_ON, date(2026, 11, 5), date(2026, 11, 23), name="Alex")
    assert monday[1]["uid"] == thursday[0]["uid"]
    assert len({e["uid"] for e in monday}) == len(monday)
    other = shift_events("person_mia", FOUR_ON, date(2026, 11, 2), date(2026, 11, 20))
    assert not {e["uid"] for e in monday} & {e["uid"] for e in other}
    assert "person_alex" not in monday[0]["uid"]


def test_the_households_chores_say_whose_and_a_persons_are_only_theirs() -> None:
    names = {"person_sam": "Sam", "person_alex": "Alex"}
    house = chore_events(ROWS, names)
    assert [(e["summary"], e["start"], e["end"]) for e in house] == [
        ("Chore for Sam: Bins out", "2026-11-03", "2026-11-04"),
        ("Chore: Trash", "2026-11-04", "2026-11-05"),
        ("Chore for Alex: Water the plants", "2026-11-04", "2026-11-05"),
    ]
    # Sam's: Sam's own, and the one that may come round to Sam.
    assert [e["summary"] for e in chore_events(ROWS, names, only="person_sam")] == [
        "Chore: Bins out", "Chore: Trash"]
    assert [e["summary"] for e in chore_events(ROWS, names, only="person_mia")] == []


def test_a_chores_uid_survives_a_new_name_and_a_new_person() -> None:
    before = chore_events(ROWS[:1], {"person_sam": "Sam"})[0]
    renamed = chore_events(
        [{**ROWS[0], "name": "Trash cans out", "person": "person_alex"}], {})[0]
    assert before["uid"] == renamed["uid"]
    assert before["uid"] != chore_events([{**ROWS[0], "day": "2026-11-10"}], {})[0]["uid"]
    read = _events(build("Homeframe", [before, renamed], now=NOW))
    assert [str(e["uid"]) for e in read] == [before["uid"]]


# --- the house's language (#173) -------------------------------------------------


def test_the_feeds_own_words_are_said_in_the_houses_language() -> None:
    dinner = [{"date": "2026-11-03", "slot": "dinner", "title": "Tacos 2 ways", "note": ""}]
    # What the household wrote stays as it wrote it, digits and all.
    assert meal_events(dinner, locale="ar-EG")[0]["summary"] == "العشاء: Tacos 2 ways"
    assert meal_events(dinner, locale="en-GB")[0]["summary"] == "Dinner: Tacos 2 ways"
    names = {"person_sam": "Sam"}
    assert [e["summary"] for e in chore_events(ROWS[:2], names, locale="ar")] == [
        "مهمة Sam: Bins out", "مهمة: Trash"]
    # The ids do not follow the language: a phone keeps the same events.
    assert [e["uid"] for e in chore_events(ROWS, names, locale="ar")] == [
        e["uid"] for e in chore_events(ROWS, names)]


def test_every_word_the_feed_says_has_an_arabic() -> None:
    from homeframe.eink.words import WORDS

    said = [key for key in WORDS["en"] if key.startswith("feed_")]
    assert len(said) == 5
    assert all(WORDS["ar"].get(key) for key in said)


# --- calendars only on a calendar tile (#174) ------------------------------------


def test_a_calendar_tiles_calendars_count_unless_they_are_one_persons_own() -> None:
    def tile(entities: list) -> SimpleNamespace:
        return SimpleNamespace(type="calendar", config={"entities": entities})

    kitchen = SimpleNamespace(
        id="kitchen",
        pages=[SimpleNamespace(widgets=[
            tile(["calendar.school", "calendar.family", "light.kitchen", 7]),
            SimpleNamespace(type="clock", config={}),
        ])],
        ambient=SimpleNamespace(calendars=["calendar.family"], weather=None),
    )
    # A board in one person's room, with their own calendar on a tile.
    study = SimpleNamespace(
        id="study", pages=[SimpleNamespace(widgets=[tile(["calendar.sam_work", "calendar.alex"])])],
        ambient=None,
    )
    boards = {"kitchen": kitchen, "study": study}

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
    # The tile's school calendar is in; Sam's work calendar, on a tile only, is not.
    assert house_calendars(ctx) == ["calendar.family", "calendar.alex", "calendar.school"]
