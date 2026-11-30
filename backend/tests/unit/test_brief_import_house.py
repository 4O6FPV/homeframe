"""The morning-brief import (brief/import_ha.py) read against a whole house's
automations, as Home Assistant hands them over: a spoken brief per person, a
bedroom TV's morning screen and the rule that turns it off again. The fixture
is a real configuration with every name made up, so the import is checked on
what a house actually writes rather than on a tidy example.
"""

from __future__ import annotations

import json
from pathlib import Path

from homeframe.brief import decide, import_ha

FIXTURE = Path(__file__).parent.parent / "fixtures" / "ha_morning_brief_automations.json"
HOUSE = json.loads(FIXTURE.read_text())
PEOPLE = {"alex": "person.alex", "sam": "person.sam"}
ROOMS = {r: r for r in ("kitchen", "office", "bedroom", "living_room", "dining")}


def _all():
    out = []
    for automation, config in HOUSE.items():
        out.extend(import_ha.parse(config, automation, PEOPLE, ROOMS))
    return out


def _person(slug):
    return next(b for b in _all() if b.people == [f"person.{slug}"])


def test_the_house_gives_a_brief_each_and_one_for_the_tv() -> None:
    briefs = _all()
    assert sorted(b.id for b in briefs) == ["alex-mornings", "bedroom-tv-mornings", "sam-mornings"]


def test_rooms_without_a_speaker_speak_in_the_room_home_assistant_uses() -> None:
    for slug in ("alex", "sam"):
        where = _person(slug).where
        assert where.speaker_rooms == ["kitchen", "office"]
        assert where.speak_for == {"living_room": "kitchen", "dining": "kitchen"}


def test_where_they_are_is_read_from_the_same_sensors_in_the_same_order() -> None:
    alex = _person("alex").where
    assert [(s.entity, s.unless) for s in alex.room_from] == [
        ("sensor.alex_room", None),
        ("sensor.alex_s_apple_watch_ble_area", "binary_sensor.alex_watch_parked"),
    ]
    assert _person("sam").where.room_from[0].entity == "sensor.sam_room"


def test_the_default_speaker_is_each_persons() -> None:
    assert _person("alex").where.default_room == "office"
    assert _person("sam").where.default_room == "kitchen"


def test_the_speaking_room_matches_home_assistants_rule() -> None:
    alex = _person("alex")
    assert decide.speaking_room(alex, "living_room") == "kitchen"
    assert decide.speaking_room(alex, "dining") == "kitchen"
    assert decide.speaking_room(alex, "office") == "office"
    # Room sensor in the bedroom, the watch in the dining room: the watch wins.
    assert decide.speaking_room(alex, "bedroom", also=["dining"]) == "kitchen"
    assert decide.speaking_room(alex, "bedroom", also=[None]) == "office"
    assert decide.speaking_room(_person("sam"), "bedroom") == "kitchen"


def test_an_alias_to_a_room_homeframe_does_not_know_is_left_behind() -> None:
    rooms = {r: r for r in ("office", "bedroom", "living_room", "dining")}
    config = HOUSE["automation.morning_personal_briefing_on_getting_up"]
    [alex, _sam] = import_ha.parse(config, "automation.x", PEOPLE, rooms)
    assert alex.where.speak_for == {}


def test_the_rest_of_the_house_comes_across_too() -> None:
    alex, sam = _person("alex"), _person("sam")
    assert (alex.when.start, alex.when.end) == ("05:00", "11:00") and alex.when.once_a_day
    assert alex.when.days == "workdays" and alex.when.workday_entity is None
    assert sam.when.workday_entity == "sensor.sam_works_today"
    assert {t.kind for t in alex.when.triggers} == {"left_bedroom", "off_charger", "awake"}
    assert alex.source.done_entity == "input_datetime.morning_brief_alex_last"
    tv = next(b for b in _all() if b.id == "bedroom-tv-mornings")
    assert tv.where.screen_rooms == ["bedroom"] and tv.where.tv_minutes == 200
    assert tv.source.done_entity == "input_boolean.homeframe_morning_brief_on"


def test_a_room_rule_with_double_quotes_comes_across() -> None:
    config = json.loads(
        json.dumps(HOUSE["automation.morning_personal_briefing_on_getting_up"]).replace(
            "{'living_room': 'kitchen', 'dining': 'kitchen'}",
            '{\\"living_room\\": \\"kitchen\\", \\"dining\\": \\"kitchen\\"}',
        )
    )
    [alex, _sam] = import_ha.parse(config, "automation.x", PEOPLE, ROOMS)
    assert alex.where.speak_for == {"living_room": "kitchen", "dining": "kitchen"}


def test_a_blank_room_sensor_or_a_bad_room_id_is_refused() -> None:
    import pytest
    from pydantic import ValidationError

    from homeframe.brief.briefs import RoomSensor, Where

    with pytest.raises(ValidationError):
        RoomSensor(entity="  ")
    with pytest.raises(ValidationError):
        Where(speak_for={"living room!": "kitchen"})
