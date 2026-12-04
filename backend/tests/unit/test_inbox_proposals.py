"""The household inbox's proposals (#52, inbox/proposals.py, inbox/prompt.py).

Pinned down here: what the reader says is checked and made exact in code, not
trusted. A time on a flyer becomes a moment with the right offset (daylight
saving included, and a zone the document names), "every Tuesday" a repeat
rule, a name a household member with a confidence, and that member's own
calendar; nonsense is dropped, a guess is marked as one.
"""

from __future__ import annotations

from datetime import date

from homeframe.inbox import prompt, proposals
from homeframe.inbox.household import Household, Member, match_people

ALEX = Member("person_alex", "Alex Doe", False, ("calendar.alex",))
SAM = Member("person_sam", "Sam", False, ())
MIA = Member("local_mia", "Mia", True, ("calendar.mia",))


def _house(**changes) -> Household:
    base = dict(
        members=(ALEX, SAM, MIA),
        calendars=(("calendar.family", "Family"), ("calendar.alex", "Alex"),
                   ("calendar.mia", "Mia")),
        lists=(("todo.shopping", "Shopping"), ("todo.school", "School things")),
        shopping_list="todo.shopping",
        meals=True,
        zone="America/Los_Angeles",
        today=date(2026, 3, 2),
        default_calendar="calendar.family",
    )
    base.update(changes)
    return Household(**base)


def _one(answer: dict, house: Household | None = None) -> dict:
    _, found = proposals.build(answer, house or _house())
    assert len(found) == 1, found
    return found[0]


def test_a_flyer_becomes_events_tasks_and_meals_with_their_sources() -> None:
    title, found = proposals.build({
        "title": "the school flyer",
        "events": [{"title": "Spring concert", "date": "2026-03-12", "start_time": "18:30",
                    "end_time": "19:45", "location": "School gym", "who": ["Mia"],
                    "confidence": 0.95, "source": "Spring Concert, Thursday March 12, 6:30 PM"}],
        "tasks": [{"title": "Sign the permission slip", "due": "2026-03-06", "list": "school",
                   "confidence": 0.9}],
        "meals": [{"title": "Potluck lasagna", "date": "2026-03-12", "slot": "dinner"}],
    }, _house())
    assert title == "the school flyer"
    event, task, meal = found
    assert (event["kind"], event["title"], event["all_day"]) == ("event", "Spring concert", False)
    assert event["start"] == "2026-03-12T18:30:00-07:00", "PDT starts March 8 in 2026"
    assert event["end"] == "2026-03-12T19:45:00-07:00"
    assert event["calendar"] == "calendar.mia", "one person with a calendar: theirs"
    assert event["who"] == [{"id": "local_mia", "name": "Mia"}]
    assert event["source"].startswith("Spring Concert") and event["status"] == "proposed"
    assert event["confidence"] == 0.95 and event["id"]
    assert (task["kind"], task["list"], task["due"]) == ("todo", "todo.school", "2026-03-06")
    assert (meal["kind"], meal["slot"], meal["date"]) == ("meal", "dinner", "2026-03-12")
    assert proposals.headline(len(found), title, "a photo") == "3 things from the school flyer"


def test_winter_times_have_the_winter_offset() -> None:
    event = _one({"events": [{"title": "Parent night", "date": "2026-03-05",
                              "start_time": "7:00 pm"}]})
    assert event["start"] == "2026-03-05T19:00:00-08:00"
    assert event["end"] == "2026-03-05T20:00:00-08:00"
    assert "No end time was given: one hour." in event["warnings"]


def test_a_zone_the_document_names_is_changed_to_the_houses() -> None:
    event = _one({"events": [{"title": "Webinar", "date": "2026-03-10", "start_time": "15:00",
                              "end_time": "16:00", "timezone": "EST"}]})
    assert event["start"] == "2026-03-10T12:00:00-07:00", "3 PM Eastern is noon Pacific"
    assert any("America/New_York" in w for w in event["warnings"])


def test_no_time_is_an_all_day_event_and_its_end_is_the_next_day() -> None:
    event = _one({"events": [{"title": "Book fair", "date": "2026-03-09",
                              "end_date": "2026-03-11", "who": ["everyone"]}]})
    assert (event["all_day"], event["start"], event["end"]) == (True, "2026-03-09", "2026-03-12")
    assert event["calendar"] == "calendar.family", "everyone: the house's calendar"


def test_an_evening_that_ends_after_midnight_ends_the_next_day() -> None:
    event = _one({"events": [{"title": "Lock-in", "date": "2026-03-13", "start_time": "19:00",
                              "end_time": "01:00"}]})
    assert event["end"].startswith("2026-03-14T01:00")


def test_every_tuesday_is_a_weekly_repeat() -> None:
    event = _one({"events": [{"title": "Soccer practice", "date": "2026-03-03",
                              "start_time": "17:30", "repeat": "weekly", "repeat_days": ["TU"],
                              "repeat_until": "2026-05-26", "who": ["Sam"]}]})
    assert event["rrule"] == "FREQ=WEEKLY;BYDAY=TU;UNTIL=20260527T065959Z"
    assert event["repeat"] == "every Tuesday until May 26"
    assert event["calendar"] == "calendar.family", "Sam has no calendar of their own"


def test_names_map_to_members_and_a_guess_lowers_the_confidence() -> None:
    house = _house()
    assert match_people(["Alex"], house.members) == ([ALEX], 0.85)
    assert match_people(["alex doe"], house.members) == ([ALEX], 1.0)
    assert match_people(["Jordan"], house.members) == ([], 0.5)
    event = _one({"events": [{"title": "Playdate", "date": "2026-03-07", "who": ["Jordan"],
                              "confidence": 0.9}]})
    assert event["confidence"] == 0.5 and event["who_said"] == ["Jordan"]


def test_a_date_that_has_passed_is_marked_and_doubted() -> None:
    event = _one({"events": [{"title": "Old thing", "date": "2026-02-01", "confidence": 1}]})
    assert "This date has passed." in event["warnings"] and event["confidence"] == 0.5


def test_nonsense_is_dropped_and_food_goes_to_the_shopping_list() -> None:
    _, found = proposals.build({
        "events": [{"title": "", "date": "2026-03-03"}, {"title": "No date", "date": "soon"},
                   "not an object"],
        "tasks": [{"title": "Buy poster board", "list": "shopping", "confidence": "80"}],
        "meals": [{"title": "Tacos", "date": "2026-03-04", "slot": "midnight snack"}],
    }, _house())
    task, meal = found
    assert task["list"] == "todo.shopping" and task["confidence"] == 0.8
    assert meal["slot"] == "dinner", "a slot nobody has is dinner"


def test_the_answer_is_read_from_structured_output_or_from_text() -> None:
    assert prompt.parse({"events": []}) == {"events": []}
    fenced = 'Here you go:\n```json\n{"title": "x", "events": []}\n```\nAnything else?'
    assert prompt.parse(fenced)["title"] == "x"
    assert prompt.parse('Sure! {"tasks": [{"title": "a}"}]} done')["tasks"][0]["title"] == "a}"
    for bad in ("no json here", 42, '{"unclosed": '):
        try:
            prompt.parse(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was taken")


def test_the_structure_is_selectors_home_assistant_understands() -> None:
    shape = prompt.structure()
    assert set(shape) == {"title", "events", "tasks", "meals"}
    events = shape["events"]["selector"]["object"]
    assert events["multiple"] is True
    assert events["fields"]["date"]["required"] is True
    assert events["fields"]["repeat"]["selector"]["select"]["options"][0] == "none"
    for field in shape.values():
        assert set(field) <= {"description", "required", "selector"}
    schema = prompt.json_schema()
    assert schema["properties"]["events"]["items"]["required"] == ["title", "date"]


def test_the_instructions_carry_the_house_but_no_ids() -> None:
    words = prompt.instructions(_house(), note="for Mia", text="Concert on Thursday")
    assert "Alex Doe" in words and "Mia (a child)" in words
    assert "America/Los_Angeles" in words and "2026-03-02" in words
    assert "Concert on Thursday" in words and "for Mia" in words
    assert "calendar." not in words and "todo." not in words and "person_" not in words
