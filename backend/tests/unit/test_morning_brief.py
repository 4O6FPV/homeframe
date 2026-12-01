"""The morning brief, one per person (brief/): what is in it when pieces are
missing, and who sees whose. Made-up people, rooms and entities throughout.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from homeframe.brief import assemble
from homeframe.brief.service import BriefService
from homeframe.models.person import Person, PersonBrief, person_id_for
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore
from homeframe.where.model import House, PersonSpec, RoomSpec, WhereModel

TZ = timezone(timedelta(hours=-5))
NOW = datetime(2026, 11, 2, 7, 0, tzinfo=TZ)
ALEX = "person.alex"
SAM = "person.sam"


def _at(hour: int, minute: int = 0, day: int = 2) -> str:
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ).isoformat()


EVENTS = [
    {"summary": "Gym", "start": _at(6), "end": _at(6, 45), "calendar": "calendar.alex"},
    {
        "summary": "Dentist",
        "start": _at(9),
        "end": _at(10),
        "location": "1 Main St",
        "calendar": "calendar.alex",
    },
    {
        "summary": "Lunch",
        "start": _at(12),
        "end": _at(13),
        "location": "Cafe",
        "calendar": "calendar.alex",
    },
    {
        "summary": "Holiday",
        "start": {"date": "2026-11-02"},
        "end": {"date": "2026-11-03"},
        "calendar": "calendar.alex",
    },
    {
        "summary": "Tomorrow",
        "start": _at(9, day=3),
        "end": _at(10, day=3),
        "calendar": "calendar.alex",
    },
    {"summary": "Shift pattern", "start": _at(8), "end": _at(16), "calendar": "calendar.alex"},
]
WEATHER = {"state": "rainy", "attributes": {"temperature": 51.6}}
DAILY = [{"datetime": "2026-11-02T12:00:00-05:00", "temperature": 57.6, "templow": 44.2,
          "precipitation_probability": 70, "condition": "rainy"}]


# --- the pieces ------------------------------------------------------------------


def test_a_full_brief_has_every_piece() -> None:
    brief = assemble.person_brief(
        now=NOW, entity_id=ALEX, person_id="person_alex", name="Alex Example",
        weather=assemble.weather_of(WEATHER, DAILY, NOW),
        events=EVENTS, hide=["shift"],
        travel={"state": "25", "attributes": {"unit_of_measurement": "min"}},
        sleep={"state": "7.33", "attributes": {"unit_of_measurement": "h"}},
        notes=[{"text": "Alex: call the plumber"}, {"text": "Sam, feed the cat"}, {"text": "Milk"}],
    )
    assert brief["person"] == {"entity_id": ALEX, "id": "person_alex", "name": "Alex Example"}
    assert brief["weather"] == {"condition": "rainy", "temperature": 52, "high": 58, "low": 44,
                                "rain_chance": 70}
    # Today's, still to come, all day first; the hidden word and tomorrow left out.
    assert [e["title"] for e in brief["events"]] == ["Holiday", "Dentist", "Lunch"]
    assert brief["events"][1]["location"] == "1 Main St"
    # Leave for the first event with a place: 9:00 less 25 minutes.
    (leave,) = brief["leave_by"]
    assert (leave["event"], leave["minutes"]) == ("Dentist", 25)
    assert datetime.fromisoformat(leave["at"]) == datetime(2026, 11, 2, 8, 35, tzinfo=TZ)
    assert brief["sleep"] == {"minutes": 440}
    assert brief["notes"] == ["call the plumber"]


def test_missing_pieces_are_left_out_not_errors() -> None:
    brief = assemble.person_brief(
        now=NOW, entity_id=ALEX, person_id="person_alex", name="Alex",
        weather=assemble.weather_of({"state": "unavailable"}, [], NOW),
        events=[], travel={"state": "unknown"}, sleep=None, notes=[],
    )
    assert brief == {"person": {"entity_id": ALEX, "id": "person_alex", "name": "Alex"},
                     "date": "2026-11-02"}


def test_no_leave_by_without_an_event_with_a_place_or_once_it_is_past() -> None:
    travel = {"state": "20"}
    placeless = assemble.todays_events([EVENTS[0], EVENTS[3]], NOW)
    assert assemble.leave_by(placeless, travel, NOW) is None
    today = assemble.todays_events(EVENTS, NOW)
    assert assemble.leave_by(today, travel, NOW) is not None
    # 8:40 leave for 9:00; at 8:56 that is sixteen minutes gone.
    assert assemble.leave_by(today, travel, NOW.replace(hour=8, minute=56)) is None
    assert assemble.leave_by(today, {"state": "0.5", "attributes": {"unit_of_measurement": "h"}},
                             NOW)["minutes"] == 30


@pytest.mark.parametrize(("state", "unit", "minutes"), [
    ("7.5", "h", 450), ("455", "min", 455), ("27000", "s", 450), ("8", None, 480),
    ("430", None, 430), ("7:20", None, 440), ("unknown", None, None), ("asleep", None, None),
    ("-1", "h", None),
])
def test_sleep_reads_its_unit(state: str, unit: str | None, minutes: int | None) -> None:
    attributes = {"unit_of_measurement": unit} if unit else {}
    assert assemble.sleep_minutes({"state": state, "attributes": attributes}) == minutes


def test_weather_from_the_forecast_alone_or_not_at_all() -> None:
    assert assemble.weather_of(None, DAILY, NOW) == {"high": 58, "low": 44, "rain_chance": 70,
                                                     "condition": "rainy"}
    assert assemble.weather_of(None, [], NOW) is None


# --- who sees whose -------------------------------------------------------------------


def test_a_screen_shows_everyone_in_its_room_or_its_viewer() -> None:
    rooms = {ALEX: "bedroom", SAM: "kitchen"}
    assert assemble.subjects_for_screen("bedroom", viewer=None, rooms=rooms) == [ALEX]
    assert assemble.subjects_for_screen("office", viewer=None, rooms=rooms) == []
    assert assemble.subjects_for_screen("office", viewer=SAM, rooms=rooms) == [SAM]
    # Two in the room: both of theirs, unless a face narrows it to one.
    both = {ALEX: "bedroom", SAM: "bedroom"}
    assert assemble.subjects_for_screen("bedroom", viewer=None, rooms=both) == [ALEX, SAM]
    assert assemble.subjects_for_screen("bedroom", viewer=SAM, rooms=both) == [SAM]
    assert assemble.subjects_for_screen(None, viewer=None, rooms=rooms) == []


def _event(title: str, hour: int, calendar: str, **extra) -> dict:
    return {"summary": title, "start": _at(hour), "end": _at(hour + 1), "calendar": calendar,
            **extra}


def test_a_room_brief_says_the_weather_and_the_house_once_and_an_event_on_both_once() -> None:
    alex = assemble.person_brief(
        now=NOW, entity_id=ALEX, person_id="person_alex", name="Alex Example",
        events=[_event("Dentist", 9, "calendar.alex", location="1 Main St"),
                _event("Dinner out", 19, "calendar.alex", uid="shared-1"),
                _event("Bins", 8, "calendar.alex")],
        travel={"state": "25"}, sleep={"state": "7"}, notes=[{"text": "Alex: call the plumber"}],
    )
    sam = assemble.person_brief(
        now=NOW, entity_id=SAM, person_id="person_sam", name="Sam",
        # The same dinner with another title (same uid); the same film by title and time.
        events=[_event("Dinner with friends", 19, "calendar.sam", uid="shared-1"),
                _event("Film", 20, "calendar.sam"), _event("Swim", 17, "calendar.sam")],
    )
    film = next(e for e in sam["events"] if e["title"] == "Film")
    alex["events"].append({**film, "calendar": "calendar.alex"})  # on Alex's too
    brief = assemble.room_brief(
        now=NOW, people=[alex, sam], weather={"condition": "sunny"},
        events=[_event("Bins", 8, "calendar.house")],
    )
    assert brief["person"] is None
    assert brief["weather"] == {"condition": "sunny"}
    assert "weather" not in brief["people"][0] and "date" not in brief["people"][0]
    # The house's once; the dinner (one uid) and the film (title and time) once, beside it.
    assert [e["title"] for e in brief["events"]] == ["Bins", "Dinner out", "Film"]
    one, two = brief["people"]
    assert one["person"]["name"] == "Alex Example" and two["person"]["name"] == "Sam"
    assert [e["title"] for e in one["events"]] == ["Dentist"]
    assert [e["title"] for e in two["events"]] == ["Swim"]
    assert one["leave_by"][0]["name"] == "Alex" and one["sleep"] == {"minutes": 420}
    assert one["notes"] == ["call the plumber"]
    assert set(two) == {"person", "events"}
    # Everyone's leave-by, named, at the top too, for a screen that reads no `people`.
    assert [leave["name"] for leave in brief["leave_by"]] == ["Alex"]


def test_a_room_brief_with_nothing_but_the_weather_is_just_names_and_the_weather() -> None:
    people = [assemble.person_brief(now=NOW, entity_id=e, person_id=e, name=n)
              for e, n in ((ALEX, "Alex"), (SAM, "Sam"))]
    brief = assemble.room_brief(now=NOW, people=people, weather={"high": 60})
    assert brief == {"person": None, "date": "2026-11-02", "weather": {"high": 60}, "people": [
        {"person": {"entity_id": ALEX, "id": ALEX, "name": "Alex"}},
        {"person": {"entity_id": SAM, "id": SAM, "name": "Sam"}},
    ]}


def test_a_brief_shows_only_where_they_are_unless_they_share_it() -> None:
    assert assemble.may_show(ALEX, everywhere=False, screen_room="bedroom", person_room="bedroom")
    assert not assemble.may_show(
        ALEX, everywhere=False, screen_room="kitchen", person_room="bedroom"
    )
    assert not assemble.may_show(ALEX, everywhere=False, screen_room="kitchen", person_room=None)
    assert assemble.may_show(ALEX, everywhere=True, screen_room="kitchen", person_room=None)
    assert assemble.may_show(ALEX, everywhere=False, screen_room="kitchen", viewer=ALEX)
    assert not assemble.may_show(ALEX, everywhere=False, screen_room="kitchen", viewer=SAM)
    assert assemble.may_show(ALEX, everywhere=False, own=True)


# --- the service --------------------------------------------------------------------


class _States:
    def __init__(self, states: dict) -> None:
        self._states = states
        self.subscribed_entities = frozenset(states)

    def get(self, entity_id: str):
        return self._states.get(entity_id)


@pytest.fixture
def world(tmp_path):
    people = PeopleStore(JsonStore(tmp_path / "store"), tmp_path / "people")
    people.save(Person(
        id="person_alex", entity_id=ALEX, display_name="Alex", calendars=["calendar.alex"],
        brief=PersonBrief(travel_time="sensor.alex_travel", sleep_duration="sensor.alex_sleep"),
    ))
    people.save(Person(
        id="person_sam", entity_id=SAM, display_name="Sam", calendars=["calendar.sam"],
        brief=PersonBrief(travel_time="sensor.sam_travel", everywhere=True),
    ))
    rooms = {ALEX: "bedroom", SAM: "away"}
    viewers: dict[str, str] = {}
    states = _States({
        "weather.home": WEATHER,
        "sensor.alex_travel": {"state": "25"},
        "sensor.alex_sleep": {"state": "7.5", "attributes": {"unit_of_measurement": "h"}},
        "sensor.sam_travel": {"state": "15"},
    })
    ctx = SimpleNamespace(
        people=people,
        states=states,
        where=SimpleNamespace(room_of=lambda entity: rooms.get(entity)),
        presence=SimpleNamespace(
            panel_viewer=lambda panel_id: viewers.get(panel_id),
            choose_for_panel=lambda panel: SimpleNamespace(board_id=None),
        ),
        dashboards=SimpleNamespace(get_published=lambda board_id: None),
        appearance=SimpleNamespace(get=lambda: SimpleNamespace(calendar_hide=[])),
        registry=None,
    )
    asked: list[list[str]] = []

    async def calendar(calendars, start, end):
        asked.append(list(calendars))
        out = []
        if "calendar.alex" in calendars:
            out.append(
                {
                    "summary": "Dentist",
                    "start": _at(9),
                    "end": _at(10),
                    "location": "1 Main St",
                    "calendar": "calendar.alex",
                }
            )
        if "calendar.sam" in calendars:
            out.append({"summary": "Work", "start": _at(8), "end": _at(17), "location": "Office",
                        "calendar": "calendar.sam"})
        if "calendar.house" in calendars:
            out.append(
                {
                    "summary": "Bins",
                    "start": {"date": "2026-11-02"},
                    "end": {"date": "2026-11-03"},
                    "calendar": "calendar.house",
                }
            )
        return out

    async def forecast(entity):
        return DAILY

    service = BriefService(ctx, now=lambda: NOW, calendar=calendar, forecast=forecast,
                           notes=lambda: [{"text": "Alex: water the plants"}])
    return SimpleNamespace(service=service, rooms=rooms, viewers=viewers, asked=asked)


def _panel(room: str | None, panel_id: str = "wall") -> SimpleNamespace:
    return SimpleNamespace(id=panel_id, room_id=room, dashboard_id=None)


async def test_the_wall_in_their_room_shows_their_brief(world) -> None:
    brief = await world.service.for_panel(_panel("bedroom"))
    assert brief["person"]["entity_id"] == ALEX
    assert [e["title"] for e in brief["events"]] == ["Dentist"]
    assert brief["leave_by"][0]["minutes"] == 25
    assert brief["sleep"] == {"minutes": 450}
    assert brief["notes"] == ["water the plants"]
    assert brief["weather"]["high"] == 58


async def test_a_wall_elsewhere_gets_the_house_brief_without_them(world) -> None:
    brief = await world.service.for_panel(_panel("kitchen"))
    assert brief["person"] is None
    # Alex keeps theirs to their room; Sam shares theirs everywhere.
    assert ["calendar.sam"] in world.asked
    assert all("calendar.alex" not in asked for asked in world.asked)
    assert [e["title"] for e in brief["events"]] == ["Work"]
    assert [(leave["name"], leave["minutes"]) for leave in brief["leave_by"]] == [("Sam", 15)]
    assert "sleep" not in brief and "notes" not in brief


async def test_the_recognised_viewer_is_shown_wherever_the_screen_is(world) -> None:
    world.viewers["hall"] = ALEX
    brief = await world.service.for_panel(_panel("hall", panel_id="hall"))
    assert brief["person"]["entity_id"] == ALEX


async def test_a_phone_shows_its_own_person_and_nobody_elses(world) -> None:
    mine = await world.service.for_user(SimpleNamespace(person_entity_id=ALEX))
    assert mine["person"]["entity_id"] == ALEX
    nobody = await world.service.for_user(SimpleNamespace(person_entity_id=None))
    assert nobody["person"] is None


async def test_a_tv_in_their_room_and_one_elsewhere(world) -> None:
    theirs = await world.service.for_room(
        "bedroom", calendars=["calendar.house"], weather="weather.home"
    )
    assert theirs["person"]["entity_id"] == ALEX
    house = await world.service.for_room(
        "den", calendars=["calendar.house"], weather="weather.home"
    )
    assert house["person"] is None
    assert [e["title"] for e in house["events"]] == ["Bins", "Work"]


async def test_a_calendar_that_fails_leaves_the_rest_of_the_brief(world) -> None:
    async def broken(calendars, start, end):
        raise RuntimeError("calendar down")

    world.service._calendar = broken
    brief = await world.service.for_panel(_panel("bedroom"))
    assert "events" not in brief and "leave_by" not in brief
    assert brief["sleep"] == {"minutes": 450}


async def test_both_in_bed_get_their_briefs_together_on_the_bedroom_screens(world) -> None:
    # No camera in the bedroom: where is everyone puts them there by the bed sensors alone.
    model = WhereModel(House(
        rooms=(RoomSpec("bedroom", "Bedroom"), RoomSpec("kitchen", "Kitchen")),
        people=(PersonSpec("person_alex", "Alex", sleep="sensor.alex_bed", bedroom="bedroom"),
                PersonSpec("person_sam", "Sam", sleep="sensor.sam_bed", bedroom="bedroom")),
    ))
    model.observe("sensor.alex_bed", "asleep", 0.0)
    model.observe("sensor.sam_bed", "in_bed", 0.0)
    model.evaluate(1.0)
    world.service._ctx.where = SimpleNamespace(
        room_of=lambda entity: model.placement(person_id_for(entity)).room)

    brief = await world.service.for_panel(_panel("bedroom"))
    assert brief["person"] is None
    assert [p["person"]["name"] for p in brief["people"]] == ["Alex", "Sam"]
    alex, sam = brief["people"]
    assert [e["title"] for e in alex["events"]] == ["Dentist"]
    assert alex["sleep"] == {"minutes": 450} and alex["notes"] == ["water the plants"]
    assert [e["title"] for e in sam["events"]] == ["Work"]
    assert (sam["leave_by"][0]["name"], sam["leave_by"][0]["minutes"]) == ("Sam", 15)
    assert "sleep" not in sam and "notes" not in sam
    assert brief["weather"]["high"] == 58

    # The TV there too, its own calendar once at the top.
    tv = await world.service.for_room("bedroom", calendars=["calendar.house"])
    assert len(tv["people"]) == 2
    assert [e["title"] for e in tv["events"]] == ["Bins"]

    # A face narrows it to the one recognized; a room with nobody is the house's.
    world.viewers["wall"] = SAM
    narrowed = await world.service.for_panel(_panel("bedroom"))
    assert narrowed["person"]["entity_id"] == SAM and "people" not in narrowed
    house = await world.service.for_panel(_panel("kitchen", panel_id="kitchen"))
    assert house["person"] is None and "people" not in house


async def test_every_brief_says_the_houses_trip(world) -> None:
    async def trip():
        return {"text": "Vietnam in 4 days", "name": "Vietnam"}

    world.service._trip = trip
    assert (await world.service.for_panel(_panel("bedroom")))["trip"] == "Vietnam in 4 days"
    assert (await world.service.for_panel(_panel("den")))["trip"] == "Vietnam in 4 days"


async def test_no_trip_or_a_failed_read_leaves_the_line_out(world) -> None:
    assert "trip" not in await world.service.for_panel(_panel("den"))

    async def broken():
        raise RuntimeError("calendar down")

    world.service._trip = broken
    brief = await world.service.for_panel(_panel("den"))
    assert "trip" not in brief and brief["weather"]["high"] == 58
