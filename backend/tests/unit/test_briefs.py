"""Morning briefs as Homeframe objects (brief/briefs.py, decide.py, words.py), in
shadow mode: the model, the decision ("would brief Alex in the Kitchen at 06:42"),
and the words it would say. Made-up people, rooms and entities throughout.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from homeframe.brief import decide, words
from homeframe.brief.briefs import Brief, BriefStore, Guard, Trigger, default_brief
from homeframe.storage.json_store import JsonStore

TZ = timezone(timedelta(hours=-5))
MONDAY = datetime(2026, 11, 2, 6, 42, tzinfo=TZ)
SATURDAY = datetime(2026, 11, 7, 6, 42, tzinfo=TZ)
ALEX = "person.alex"


def _brief(**over) -> Brief:
    base = default_brief("alex-mornings", "Alex's mornings", people=[ALEX])
    return base.model_copy(update=over)


# --- the model ---------------------------------------------------------------


def test_a_new_brief_is_in_shadow_mode_with_every_section_in_order() -> None:
    brief = default_brief("b1", "Weekday mornings")
    assert brief.mode == "shadow"
    assert [s.id for s in brief.sections] == list(decide.SECTION_IDS)
    assert brief.when.start == "05:00" and brief.when.end == "11:00"
    assert brief.when.days == "workdays" and brief.when.once_a_day


def test_live_mode_is_not_a_value_a_brief_can_hold_yet() -> None:
    with pytest.raises(ValidationError):
        Brief.model_validate({**default_brief("b1", "x").model_dump(), "mode": "live"})


def test_sections_are_a_whitelist_each_at_most_once() -> None:
    raw = default_brief("b1", "x").model_dump()
    with pytest.raises(ValidationError):
        Brief.model_validate({**raw, "sections": [{"id": "horoscope", "on": True}]})
    with pytest.raises(ValidationError):
        Brief.model_validate({**raw, "sections": [{"id": "weather", "on": True}] * 2})


def test_a_window_that_ends_before_it_starts_is_refused() -> None:
    raw = default_brief("b1", "x").model_dump()
    raw["when"] = {**raw["when"], "start": "10:00", "end": "06:00"}
    with pytest.raises(ValidationError):
        Brief.model_validate(raw)


def test_entities_are_checked() -> None:
    with pytest.raises(ValidationError):
        Trigger(kind="awake", entity="not an entity")
    with pytest.raises(ValidationError):
        Trigger(kind="time", at="25:00")


def test_the_store_round_trips_and_lists_by_name(tmp_path) -> None:
    store = BriefStore(JsonStore(tmp_path))
    store.save(default_brief("b2", "Sam's mornings"))
    store.save(default_brief("b1", "Alex's mornings"))
    assert [b.name for b in store.list()] == ["Alex's mornings", "Sam's mornings"]
    assert store.get("b1").name == "Alex's mornings"
    store.delete("b1")
    assert store.get("b1") is None


# --- deciding ------------------------------------------------------------------


def _states(**states):
    table = {k.replace("__", "."): {"state": v} for k, v in states.items()}
    return table.get


def test_a_workday_morning_in_the_window_would_brief() -> None:
    ok, why = decide.decide(_brief(), ALEX, MONDAY, _states(person__alex="home"), done_today=False)
    assert ok and why == ""


@pytest.mark.parametrize(
    ("brief", "now", "states", "done", "reason"),
    [
        (_brief(on=False), MONDAY, {}, False, "the brief is off"),
        (_brief(), MONDAY.replace(hour=4), {}, False, "it is before 05:00"),
        (_brief(), MONDAY.replace(hour=11, minute=0), {}, False, "it is after 11:00"),
        (_brief(), SATURDAY, {}, False, "it is not a workday"),
        (_brief(), MONDAY, {}, True, "already briefed today"),
    ],
)
def test_reasons_not_to_brief_are_plain_words(brief, now, states, done, reason) -> None:
    ok, why = decide.decide(brief, ALEX, now, _states(**states), done_today=done)
    assert not ok and why == reason


def test_every_day_includes_the_weekend() -> None:
    brief = _brief()
    brief.when.days = "every_day"
    assert decide.decide(brief, ALEX, SATURDAY, _states(), done_today=False)[0]


def test_a_works_today_signal_decides_the_workday() -> None:
    brief = _brief()
    brief.when.workday_entity = "sensor.alex_works_today"
    assert decide.decide(
        brief, ALEX, SATURDAY, _states(sensor__alex_works_today="true"), done_today=False
    )[0]
    ok, why = decide.decide(
        brief, ALEX, MONDAY, _states(sensor__alex_works_today="false"), done_today=False
    )
    assert not ok and why == "it is not a workday"


@pytest.mark.parametrize(
    ("guard", "states", "reason"),
    [
        (
            Guard(kind="vacation", entity="input_boolean.vacation"),
            {"input_boolean__vacation": "on"},
            "the house is on vacation",
        ),
        (
            Guard(kind="guests", entity="input_boolean.guests"),
            {"input_boolean__guests": "on"},
            "guests are staying",
        ),
        (
            Guard(kind="asleep", entity="sensor.alex_sleep"),
            {"sensor__alex_sleep": "asleep"},
            "Alex is still asleep",
        ),
        (Guard(kind="away"), {"person__alex": "not_home"}, "Alex is away"),
    ],
)
def test_never_when(guard, states, reason) -> None:
    brief = _brief()
    brief.when.never_when = [guard]
    ok, why = decide.decide(brief, ALEX, MONDAY, _states(**states), done_today=False, name="Alex")
    assert not ok and why == reason


def test_an_unavailable_guard_does_not_block() -> None:
    brief = _brief()
    brief.when.never_when = [Guard(kind="vacation", entity="input_boolean.vacation")]
    assert decide.decide(brief, ALEX, MONDAY, _states(), done_today=False)[0]


def test_a_follow_switch_that_is_not_answering_stops_it_as_home_assistant_would() -> None:
    brief = _brief()
    brief.when.follow_entity = "input_boolean.alex_brief"
    ok, why = decide.decide(brief, ALEX, MONDAY, _states(), done_today=False)
    assert not ok and why == "its switch in Home Assistant is not answering"


def test_a_follow_switch_that_is_off_stops_it() -> None:
    brief = _brief()
    brief.when.follow_entity = "input_boolean.alex_brief"
    ok, why = decide.decide(
        brief, ALEX, MONDAY, _states(input_boolean__alex_brief="off"), done_today=False
    )
    assert not ok and why == "its switch in Home Assistant is off"


def test_a_trigger_matches_its_from_and_to_states() -> None:
    left = Trigger(kind="left_bedroom", entity="sensor.alex_room", from_states=["Bedroom"])
    assert decide.trigger_matches(left, "Bedroom", "Kitchen")
    assert not decide.trigger_matches(left, "Kitchen", "Office")
    assert not decide.trigger_matches(left, "Bedroom", "Bedroom")
    awake = Trigger(
        kind="awake",
        entity="sensor.alex_sleep",
        from_states=["asleep", "in_bed"],
        to_states=["awake"],
    )
    assert decide.trigger_matches(awake, "asleep", "awake")
    assert not decide.trigger_matches(awake, "away", "awake")
    anything = Trigger(kind="first_motion", entity="binary_sensor.hall", to_states=["on"])
    assert not decide.trigger_matches(anything, "unavailable", "on")
    assert not decide.trigger_matches(anything, "", "on")


def test_the_speaking_room_is_theirs_when_it_has_a_speaker_else_the_default() -> None:
    brief = _brief()
    brief.where.speakers = True
    brief.where.speaker_rooms = ["kitchen", "office"]
    brief.where.default_room = "office"
    assert decide.speaking_room(brief, "kitchen") == "kitchen"
    assert decide.speaking_room(brief, "bedroom") == "office"
    brief.where.speakers = False
    assert decide.speaking_room(brief, "kitchen") is None


def test_the_sentence() -> None:
    assert decide.sentence("Alex", "Kitchen", MONDAY) == "Would brief Alex in the Kitchen at 6:42."
    assert decide.sentence("Alex", None, MONDAY) == "Would brief Alex at 6:42."


# --- the words -------------------------------------------------------------------

FACTS = {
    "person": {"entity_id": ALEX, "id": "alex", "name": "Alex Doe"},
    "weather": {
        "condition": "rainy",
        "temperature": 51.6,
        "high": 58,
        "low": 44,
        "rain_chance": 60,
    },
    "events": [
        {"title": "Gym", "start": "2026-11-02T06:00:00-05:00", "all_day": False},
        {
            "title": "Dentist",
            "start": "2026-11-02T09:30:00-05:00",
            "all_day": False,
            "location": "1 Main St",
        },
    ],
    "leave_by": [{"at": "2026-11-02T09:05:00-05:00", "event": "Dentist", "minutes": 25}],
    "sleep": {"minutes": 430},
    "notes": ["Call the plumber"],
}
ALL = list(decide.SECTION_IDS)


def test_full_words_say_every_fact_in_order() -> None:
    said = words.full(FACTS, ALL)
    assert said.startswith("Good morning, Alex.")
    assert "52° and rainy, high 58°, low 44°, 60% chance of rain." in said
    assert "Gym at 6, then Dentist at 9:30." in said
    assert "Leave by 9:05 for Dentist." in said
    assert "You slept 7 hours 10 minutes." in said
    assert "Reminder: Call the plumber." in said
    assert said.index("rainy") < said.index("Gym") < said.index("Leave by") < said.index("slept")


def test_a_section_switched_off_is_not_said() -> None:
    said = words.full(FACTS, [s for s in ALL if s != "sleep"])
    assert "slept" not in said


def test_rain_is_said_only_from_40_percent() -> None:
    dry = {**FACTS, "weather": {**FACTS["weather"], "condition": "cloudy", "rain_chance": 20}}
    assert "rain" not in words.full(dry, ["weather"])


def test_short_words_keep_to_three_facts() -> None:
    said = words.short(FACTS, ALL)
    assert said.startswith("Good morning, Alex.")
    assert said.count(".") <= 4
    assert "Gym at 6" in said


def test_an_empty_brief_still_greets() -> None:
    assert words.full({"person": None}, ALL) == "Good morning."
