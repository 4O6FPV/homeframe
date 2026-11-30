"""Importing a house's morning brief from its Home Assistant automations
(brief/import_ha.py), read only: one Brief per person from a spoken-brief
automation, one for a TV's morning screen. Made-up house throughout.
"""

from __future__ import annotations

from homeframe.brief import import_ha

PEOPLE = {"alex": "person.alex", "sam": "person.sam"}
ROOMS = {"kitchen": "kitchen", "office": "office", "bedroom": "bedroom"}

VOICE = {
    "id": "1000",
    "alias": "Morning - Briefing on getting up",
    "triggers": [
        {
            "trigger": "state",
            "entity_id": "sensor.alex_room",
            "from": "Bedroom",
            "for": "00:01:00",
            "variables": {"who": "alex"},
        },
        {
            "trigger": "state",
            "entity_id": "sensor.sam_room",
            "from": "Bedroom",
            "for": "00:01:00",
            "variables": {"who": "sam"},
        },
        {
            "trigger": "state",
            "entity_id": "binary_sensor.alex_watch_parked",
            "to": "on",
            "for": {"minutes": 2},
            "variables": {"who": "alex"},
        },
        {
            "trigger": "state",
            "entity_id": "sensor.sam_sleep",
            "from": ["in_bed", "asleep"],
            "to": "awake",
            "variables": {"who": "sam"},
        },
    ],
    "conditions": [
        {"condition": "time", "after": "05:00:00", "before": "11:00:00"},
        {
            "condition": "template",
            "value_template": "{{ is_state('input_boolean.morning_brief_' ~ who, 'on')\n"
            " and is_state('binary_sensor.' ~ who ~ '_present', 'on')\n"
            " and is_state('sensor.' ~ who ~ '_sleep', 'awake')\n"
            " and not is_state('input_boolean.vacation_mode', 'on')\n"
            " and not is_state('input_boolean.guest_mode', 'on') }}",
        },
        {
            "condition": "template",
            "value_template": "{{ (who == 'sam'"
            " and states('sensor.sam_works_today') in ['true', 'on'])\n"
            " or (who == 'alex' and now().weekday() < 5) }}",
        },
        {
            "condition": "template",
            "value_template": "{% set last = state_attr("
            "'input_datetime.morning_brief_' ~ who ~ '_last', 'timestamp') | float(0) %}"
            " {{ as_timestamp(today_at('00:00')) > last }}",
        },
    ],
    "actions": [
        {
            "action": "input_datetime.set_datetime",
            "target": {"entity_id": "input_datetime.morning_brief_{{ who }}_last"},
        },
        {
            "variables": {
                "speak_room": "{% set r = states('sensor.' ~ who ~ '_room') | lower %}"
                " {{ r if r in ['kitchen', 'office']"
                " else ('office' if who == 'alex' else 'kitchen') }}"
            }
        },
        {
            "action": "conversation.process",
            "data": {
                "agent_id": "conversation.assistant",
                "text": "What does {{ who }} need to know?",
            },
        },
        {
            "action": "script.announce_here",
            "data": {"message": "{{ message }}", "room": "{{ speak_room }}"},
        },
    ],
}

TV = {
    "id": "tv1",
    "alias": "Morning brief on the bedroom TV",
    "triggers": [
        {"trigger": "time", "at": "06:00:00", "id": "workday"},
        {"trigger": "state", "entity_id": "binary_sensor.shower_running", "to": "on", "id": "up"},
    ],
    "conditions": [
        {
            "or": [
                {
                    "and": [
                        {"condition": "trigger", "id": "workday"},
                        {"condition": "state", "entity_id": "binary_sensor.workday", "state": "on"},
                    ]
                },
                {
                    "and": [
                        {"condition": "trigger", "id": "up"},
                        {
                            "condition": "state",
                            "entity_id": "binary_sensor.workday",
                            "state": "off",
                        },
                        {"condition": "time", "after": "06:00:00", "before": "11:00:00"},
                        {
                            "condition": "state",
                            "entity_id": "input_boolean.tv_brief_on",
                            "state": "off",
                        },
                    ]
                },
            ]
        },
        {"condition": "state", "entity_id": "binary_sensor.anyone_home", "state": "on"},
        {"condition": "state", "entity_id": "input_boolean.guest_mode", "state": "off"},
    ],
    "actions": [
        {"action": "script.tv_on"},
        {
            "action": "script.homeframe_command",
            "data": {"room": "bedroom", "action": "show_morning", "data": {"minutes": 200}},
        },
        {"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.tv_brief_on"}},
    ],
}


def _by_person(briefs):
    return {b.people[0] if b.people else None: b for b in briefs}


def test_a_spoken_brief_becomes_one_brief_per_person() -> None:
    briefs = _by_person(import_ha.parse(VOICE, "automation.morning_briefing", PEOPLE, ROOMS))
    assert set(briefs) == {"person.alex", "person.sam"}
    alex = briefs["person.alex"]
    assert alex.name == "Alex's mornings" and alex.id == "alex-mornings"
    assert alex.mode == "shadow"
    assert (alex.when.start, alex.when.end) == ("05:00", "11:00")
    assert alex.when.once_a_day


def test_each_persons_triggers_are_theirs() -> None:
    briefs = _by_person(import_ha.parse(VOICE, "automation.morning_briefing", PEOPLE, ROOMS))
    alex = [(t.kind, t.entity, t.hold_s) for t in briefs["person.alex"].when.triggers]
    assert alex == [
        ("left_bedroom", "sensor.alex_room", 60),
        ("off_charger", "binary_sensor.alex_watch_parked", 120),
    ]
    sam = briefs["person.sam"].when.triggers
    assert [t.kind for t in sam] == ["left_bedroom", "awake"]
    assert sam[1].from_states == ["in_bed", "asleep"] and sam[1].to_states == ["awake"]


def test_the_workday_rule_is_each_persons() -> None:
    briefs = _by_person(import_ha.parse(VOICE, "automation.morning_briefing", PEOPLE, ROOMS))
    assert briefs["person.alex"].when.days == "workdays"
    assert briefs["person.alex"].when.workday_entity is None
    assert briefs["person.sam"].when.workday_entity == "sensor.sam_works_today"


def test_the_guards_switch_and_last_briefed_helper_come_across() -> None:
    alex = _by_person(import_ha.parse(VOICE, "automation.morning_briefing", PEOPLE, ROOMS))[
        "person.alex"
    ]
    guards = {(g.kind, g.entity) for g in alex.when.never_when}
    assert guards == {
        ("vacation", "input_boolean.vacation_mode"),
        ("guests", "input_boolean.guest_mode"),
        ("away", "binary_sensor.alex_present"),
        ("asleep", "sensor.alex_sleep"),
    }
    assert alex.when.follow_entity == "input_boolean.morning_brief_alex"
    assert alex.source.done_entity == "input_datetime.morning_brief_alex_last"
    assert alex.source.automation == "automation.morning_briefing"


def test_it_speaks_in_their_room_with_a_speaker_else_their_default() -> None:
    briefs = _by_person(import_ha.parse(VOICE, "automation.morning_briefing", PEOPLE, ROOMS))
    alex, sam = briefs["person.alex"], briefs["person.sam"]
    assert alex.speaks.on and alex.speaks.voice == "short"
    assert alex.where.speakers and alex.where.speaker_rooms == ["kitchen", "office"]
    assert (alex.where.default_room, sam.where.default_room) == ("office", "kitchen")


def test_a_tv_morning_screen_becomes_a_brief_for_whoever_is_up() -> None:
    [tv] = import_ha.parse(TV, "automation.bedroom_tv_morning", PEOPLE, ROOMS)
    assert tv.people == [] and tv.name == "Bedroom TV mornings"
    assert not tv.speaks.on
    assert tv.where.screen_rooms == ["bedroom"] and tv.where.tv_minutes == 200
    kinds = [(t.kind, t.at, t.entity, t.on_days) for t in tv.when.triggers]
    assert kinds == [
        ("time", "06:00", None, "workdays"),
        ("first_motion", None, "binary_sensor.shower_running", "days_off"),
    ]
    assert tv.when.days == "every_day" and tv.when.workday_entity == "binary_sensor.workday"
    assert (tv.when.start, tv.when.end) == ("06:00", "11:00")
    assert {(g.kind, g.entity) for g in tv.when.never_when} == {
        ("away", "binary_sensor.anyone_home"),
        ("guests", "input_boolean.guest_mode"),
    }
    # Its own "already showing" flag is not a switch it follows; it is how
    # Home Assistant says it ran.
    assert tv.when.follow_entity is None
    assert tv.source.done_entity == "input_boolean.tv_brief_on"


def test_an_automation_that_is_not_a_brief_gives_nothing() -> None:
    assert (
        import_ha.parse(
            {"alias": "Lights", "triggers": [], "actions": [{"action": "light.turn_on"}]},
            "automation.lights",
            PEOPLE,
            ROOMS,
        )
        == []
    )


def test_candidates_are_morning_brief_automations_by_name() -> None:
    names = {
        "automation.a": "Morning - Personal Briefing on Getting Up",
        "automation.b": "Morning brief on the bedroom TV",
        "automation.c": "Lights - Morning warm-up",
        "automation.d": "Voice - Good Morning",
    }
    assert import_ha.candidates(names) == ["automation.a", "automation.b"]
