"""The sensors a house's morning brief reads for one person come across with
the import (brief/import_ha.py `person_sensors`, `fill_person_sensors`): a
drive time to `Person.brief.travel_time`, how long they slept to
`Person.brief.sleep_duration`, only into a field the admin left empty.

The fixtures are a real house's shape with every name made up: the spoken
brief (one per person, from the room they walk into) asks the assistant for
"when she should leave for work" and names no sensor, while the "good
morning" voice brief reads two Waze drive times named for one person
("Sam - Office Tower Travel Time"). Before, the import read only the first
and never looked at the person's sensors at all.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeframe.brief import import_ha
from homeframe.models.person import Person
from homeframe.storage.json_store import JsonStore
from homeframe.storage.people import PeopleStore

FIXTURES = Path(__file__).parent.parent / "fixtures"
HOUSE = json.loads((FIXTURES / "ha_morning_brief_automations.json").read_text())
VOICE = json.loads((FIXTURES / "ha_good_morning_voice_automation.json").read_text())
PEOPLE = {"alex": "person.alex", "sam": "person.sam"}
NAMES = {"alex": "Alex", "sam": "Sam"}
ROOMS = {r: r for r in ("kitchen", "office", "bedroom", "living_room", "dining")}


def _waze(name: str) -> dict:
    return {
        "state": "17.35",
        "attributes": {
            "unit_of_measurement": "min",
            "device_class": "duration",
            "origin": "0.0, 0.0",
            "destination": "0.1, 0.1",
            "attribution": "Powered by Waze",
            "friendly_name": name,
        },
    }


def _sensor(
    state: str, name: str, unit: str | None = None, device_class: str | None = None
) -> dict:
    attrs: dict = {"friendly_name": name}
    if unit:
        attrs["unit_of_measurement"] = unit
    if device_class:
        attrs["device_class"] = device_class
    return {"state": state, "attributes": attrs}


STATES = {
    "person.alex": _sensor("home", "Alex"),
    "person.sam": _sensor("home", "Sam"),
    "sensor.office_tower_travel_time": _waze("Sam - Office Tower Travel Time"),
    "sensor.clinic_travel_time": _waze("Sam - Clinic Travel Time"),
    "sensor.sam_leave_by": _sensor("unknown", "Sam Leave By"),
    "sensor.sam_minutes_until_leave": _sensor("-1", "Sam Minutes Until Leave", "min"),
    "sensor.car_battery_level": _sensor("80", "Car Battery", "%", "battery"),
    "sensor.alex_sleep": _sensor("awake", "Alex Sleep"),
    "sensor.sam_sleep": _sensor("asleep", "Sam Sleep"),
    "sensor.alexs_phone_sleep_duration": _sensor(
        "416", "Alex’s Phone Sleep Duration", "min", "duration"
    ),
    "sensor.alexs_phone_rem_sleep": _sensor("120", "Alex’s Phone REM Sleep", "min", "duration"),
    "sensor.alex_slept_last_night": _sensor("416", "Alex Slept Last Night", "min", "duration"),
}


def _found(configs: dict, states: dict = STATES) -> dict:
    return import_ha.person_sensors(configs, PEOPLE, NAMES, states.get)


def test_the_spoken_brief_alone_names_no_sensor_so_the_old_import_found_none() -> None:
    # What the import read before: the briefs, and nothing for the person.
    briefs = []
    for automation, config in HOUSE.items():
        briefs.extend(import_ha.parse(config, automation, PEOPLE, ROOMS))
    assert {b.id for b in briefs} == {"alex-mornings", "sam-mornings", "bedroom-tv-mornings"}
    assert _found(HOUSE) == {}


def test_the_good_morning_brief_gives_sam_the_first_drive_time_it_reads() -> None:
    found = _found({**HOUSE, **VOICE})
    assert found == {"person.sam": {"travel_time": "sensor.office_tower_travel_time"}}


def test_the_good_morning_automation_is_read_for_sensors_but_is_not_a_brief_of_its_own() -> None:
    names = {
        "automation.voice_good_morning": "Voice - Good Morning",
        "automation.morning_personal_briefing_on_getting_up": "Morning - Personal Briefing",
        "automation.climate_morning_warm_up": "Climate - Morning Warm-up",
    }
    assert import_ha.candidates(names) == ["automation.morning_personal_briefing_on_getting_up"]
    assert import_ha.sensor_sources(names) == [
        "automation.morning_personal_briefing_on_getting_up",
        "automation.voice_good_morning",
    ]
    [(automation, config)] = VOICE.items()
    assert import_ha.parse(config, automation, PEOPLE, ROOMS) == []


def test_a_template_written_for_everyone_is_read_for_each_person() -> None:
    config = json.loads(json.dumps(HOUSE["automation.morning_personal_briefing_on_getting_up"]))
    config["actions"].append(
        {
            "variables": {
                "drive": "{{ states('sensor.' ~ who ~ '_work_travel_time') }}",
                "slept": "{{ states('sensor.' ~ who ~ '_slept_last_night') }}",
            }
        }
    )
    states = {
        **STATES,
        "sensor.alex_work_travel_time": _waze("Work"),
    }
    found = _found({"automation.x": config}, states)
    # Sam has no sensor.sam_work_travel_time, nor slept_last_night: nothing made up.
    assert found == {
        "person.alex": {
            "travel_time": "sensor.alex_work_travel_time",
            "sleep_duration": "sensor.alex_slept_last_night",
        }
    }


@pytest.mark.parametrize(
    ("entity", "role"),
    [
        ("sensor.office_tower_travel_time", "travel_time"),
        ("sensor.alexs_phone_sleep_duration", "sleep_duration"),
        ("sensor.alex_slept_last_night", "sleep_duration"),
        ("sensor.sam_leave_by", None),  # a time of day, not a drive
        ("sensor.sam_minutes_until_leave", None),
        ("sensor.alexs_phone_rem_sleep", None),  # one stage of the night
        ("sensor.alex_sleep", None),  # asleep or awake: the asleep guard's
        ("sensor.car_battery_level", None),
        ("sensor.not_in_home_assistant_travel_time", None),
    ],
)
def test_only_a_drive_time_or_a_sleep_length_is_a_persons_sensor(entity, role) -> None:
    assert import_ha.sensor_role(entity, STATES.get(entity)) == role


def test_a_distance_is_not_a_drive_time() -> None:
    state = _waze("Sam - Office Tower Travel Time")
    state["attributes"]["unit_of_measurement"] = "km"
    assert import_ha.sensor_role("sensor.office_tower_travel_time", state) is None


def test_a_sensor_that_names_both_people_or_nobody_is_left_for_the_admin() -> None:
    states = {
        **STATES,
        "sensor.office_tower_travel_time": _waze("Alex and Sam - Office Tower Travel Time"),
        "sensor.clinic_travel_time": _waze("Clinic Travel Time"),
    }
    assert _found(VOICE, states) == {}


def _ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(people=PeopleStore(JsonStore(tmp_path / "store"), tmp_path / "media"))


def test_filling_sets_an_empty_field_and_keeps_the_admins_pick(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    alex = Person(id="person_alex", entity_id="person.alex")
    alex.brief.sleep_duration = "sensor.alex_slept_last_night"
    ctx.people.save(alex)
    found = {
        "person.alex": {
            "travel_time": "sensor.alex_work_travel_time",
            "sleep_duration": "sensor.alexs_phone_sleep_duration",
        },
        # Sam has no record yet: one is made, as the People page would.
        "person.sam": {"travel_time": "sensor.office_tower_travel_time"},
    }
    report = import_ha.fill_person_sensors(ctx, found)
    assert [(r["person"], r["set"], r["kept"]) for r in report] == [
        (
            "person.alex",
            {"travel_time": "sensor.alex_work_travel_time"},
            {"sleep_duration": "sensor.alex_slept_last_night"},
        ),
        ("person.sam", {"travel_time": "sensor.office_tower_travel_time"}, {}),
    ]
    assert ctx.people.get("person_alex").brief.sleep_duration == "sensor.alex_slept_last_night"
    assert ctx.people.get("person_alex").brief.travel_time == "sensor.alex_work_travel_time"
    assert ctx.people.get("person_sam").brief.travel_time == "sensor.office_tower_travel_time"
    # A second import changes nothing and moves no revision on.
    revision = ctx.people.get("person_sam").revision
    again = import_ha.fill_person_sensors(ctx, found)
    assert all(not r["set"] for r in again)
    assert ctx.people.get("person_sam").revision == revision


async def test_the_import_reads_every_brief_automation_from_home_assistant(tmp_path: Path) -> None:
    configs = {**HOUSE, **VOICE}
    aliases = {
        "automation.morning_personal_briefing_on_getting_up": "Morning - Personal Briefing",
        "automation.homeframe_morning_brief_on_the_bedroom_tv": "Morning brief on the TV",
        "automation.homeframe_bedroom_tv_off_after_the_morning_brief": "TV off after the brief",
        "automation.voice_good_morning": "Voice - Good Morning",
    }
    entities = {
        entity: SimpleNamespace(domain="automation", name=name, disabled=False)
        for entity, name in aliases.items()
    }
    for slug, person in PEOPLE.items():
        entities[person] = SimpleNamespace(domain="person", name=NAMES[slug], disabled=False)

    async def send_command(_command, *, entity_id):
        return {"config": configs[entity_id]}

    ctx = _ctx(tmp_path)
    ctx.registry = SimpleNamespace(snapshot=SimpleNamespace(entities=entities))
    ctx.ha = SimpleNamespace(send_command=send_command)
    ctx.states = SimpleNamespace(get=STATES.get)
    ctx.panels = SimpleNamespace(list_rooms=lambda: [SimpleNamespace(id=r, name=r) for r in ROOMS])
    briefs, sensors = await import_ha.read_home_assistant(ctx)
    assert {b.id for b in briefs} == {"alex-mornings", "sam-mornings", "bedroom-tv-mornings"}
    assert sensors == {"person.sam": {"travel_time": "sensor.office_tower_travel_time"}}
