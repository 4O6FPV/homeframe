"""A person's commutes in their morning brief (models/person.py `Commute`,
brief/assemble.py `commutes`): every place they go with its drive time, the
one today's calendar names first. Made-up people, places and entities.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from homeframe.brief import assemble, words
from homeframe.brief.service import BriefService
from homeframe.models.person import Commute, Person, PersonBrief
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore

TZ = timezone(timedelta(hours=-8))
NOW = datetime(2026, 12, 1, 7, 0, tzinfo=TZ)
ALEX = "person.alex"


def _at(hour: int, minute: int = 0) -> str:
    return datetime(2026, 12, 1, hour, minute, tzinfo=TZ).isoformat()


OFFICE = ("Office", ["Main St"], {"state": "14", "attributes": {"unit_of_measurement": "min"}})
STUDIO = ("Studio", [], {"state": "0.32", "attributes": {"unit_of_measurement": "h"}})


def _today(*events: dict) -> list[dict]:
    return assemble.todays_events(list(events), NOW)


def test_with_no_word_in_the_calendar_every_place_is_shown_and_none_marked() -> None:
    today = _today({"summary": "Standup", "start": _at(9), "end": _at(10)})
    assert assemble.commutes(today, [OFFICE, STUDIO]) == [
        {"name": "Office", "minutes": 14},
        {"name": "Studio", "minutes": 19},
    ]


def test_the_place_the_calendar_names_comes_first_marked_today() -> None:
    # The studio's name in the event's title; the office by one of its words in the place.
    today = _today({"summary": "Studio day", "start": _at(9), "end": _at(17)})
    assert assemble.commutes(today, [OFFICE, STUDIO]) == [
        {"name": "Studio", "minutes": 19, "today": True},
        {"name": "Office", "minutes": 14},
    ]
    today = _today({"summary": "Review", "start": _at(9), "end": _at(10), "location": "12 main st"})
    assert assemble.commutes(today, [OFFICE, STUDIO])[0] == {"name": "Office", "minutes": 14,
                                                             "today": True}


def test_both_named_is_no_answer_and_a_silent_sensor_is_left_out() -> None:
    today = _today(
        {"summary": "Studio", "start": _at(9), "end": _at(10)},
        {"summary": "Office", "start": _at(13), "end": _at(14)},
    )
    assert [c.get("today") for c in assemble.commutes(today, [OFFICE, STUDIO])] == [None, None]
    gone = ("Gone", [], {"state": "unavailable"})
    assert [c["name"] for c in assemble.commutes([], [gone, OFFICE])] == ["Office"]


def test_leave_by_uses_the_drive_time_of_the_place_the_event_names() -> None:
    today = _today({"summary": "Shoot", "start": _at(9), "end": _at(12), "location": "The Studio"})
    general = {"state": "40"}
    assert assemble.leave_by(today, general, NOW, places=[OFFICE, STUDIO])["minutes"] == 19
    # No general sensor, the commute alone is enough.
    assert assemble.leave_by(today, None, NOW, places=[STUDIO])["minutes"] == 19
    assert assemble.leave_by(today, general, NOW)["minutes"] == 40


def test_the_person_brief_carries_its_commutes_and_says_them() -> None:
    brief = assemble.person_brief(
        now=NOW, entity_id=ALEX, person_id="person_alex", name="Alex",
        events=[{"summary": "Studio", "start": _at(9), "end": _at(10)}],
        places=[OFFICE, STUDIO],
    )
    assert brief["commutes"][0] == {"name": "Studio", "minutes": 19, "today": True}
    assert words.facts(brief, ["leave_by"]) == ["Studio is 19 minutes away today."]
    brief = assemble.person_brief(now=NOW, entity_id=ALEX, person_id="person_alex", name="Alex",
                                  places=[OFFICE, STUDIO])
    said = "Drive times: Office 14 minutes, Studio 19 minutes."
    assert words.facts(brief, ["leave_by"]) == [said]


def test_a_commute_needs_a_name_and_an_entity() -> None:
    assert Commute(name=" Office ", sensor="sensor.a", keywords=[" x ", "X", ""]).keywords == ["x"]
    with pytest.raises(ValidationError):
        Commute(name=" ", sensor="sensor.a")
    with pytest.raises(ValidationError):
        Commute(name="Office", sensor="not an id")
    # An old record without commutes still reads.
    assert PersonBrief.model_validate({"travel_time": None}).commutes == []


class _States:
    def __init__(self, states: dict) -> None:
        self._states = states
        self.subscribed_entities = frozenset()
        self.acquired: list[list[str]] = []

    def get(self, entity_id: str):
        return self._states.get(entity_id)

    async def acquire(self, entity_ids, *, wait_timeout: float = 2.0) -> None:
        self.acquired.append(list(entity_ids))


async def test_the_service_reads_and_holds_their_commute_sensors_once(tmp_path) -> None:
    people = PeopleStore(JsonStore(tmp_path / "store"), tmp_path / "people")
    people.save(Person(
        id="person_alex", entity_id=ALEX, display_name="Alex", calendars=["calendar.alex"],
        brief=PersonBrief(commutes=[
            Commute(name="Office", sensor="sensor.office_drive"),
            Commute(name="Studio", sensor="sensor.studio_drive", keywords=["shoot"]),
        ]),
    ))
    states = _States({
        "sensor.office_drive": {"state": "14"},
        "sensor.studio_drive": {"state": "19"},
    })
    ctx = SimpleNamespace(people=people, states=states, registry=None,
                          appearance=SimpleNamespace(get=lambda: SimpleNamespace(calendar_hide=[])))

    async def calendar(calendars, start, end):
        return [{"summary": "Photo shoot", "start": _at(10), "end": _at(12),
                 "location": "Pier 3", "calendar": "calendar.alex"}]

    async def no_trip():
        return None

    service = BriefService(ctx, now=lambda: NOW, calendar=calendar, notes=lambda: [], trip=no_trip)
    brief = await service.for_person(ALEX)
    assert brief["commutes"] == [{"name": "Studio", "minutes": 19, "today": True},
                                 {"name": "Office", "minutes": 14}]
    assert brief["leave_by"][0]["minutes"] == 19
    await service.for_person(ALEX)
    assert states.acquired == [["sensor.office_drive", "sensor.studio_drive"]]
