"""The morning brief's shadow runner (brief/shadow.py): it decides and logs what
it would have done, and never speaks, shows or commands anything. Made-up
house throughout.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from homeframe.brief.briefs import BriefStore, Guard, Source, Trigger, default_brief
from homeframe.brief.shadow import ShadowRunner
from homeframe.storage.json_store import JsonStore

TZ = timezone(timedelta(hours=-5))
MONDAY = datetime(2026, 11, 2, 6, 42, tzinfo=TZ)


class States:
    def __init__(self, table):
        self.table = {k: {"state": v} for k, v in table.items()}
        self.listeners = []
        self.acquired: set[str] = set()

    def get(self, entity_id):
        return self.table.get(entity_id)

    def listen(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def acquire(self, ids, **_kw):
        self.acquired |= set(ids)

    async def release(self, ids):
        self.acquired -= set(ids)

    def set(self, entity_id, value):
        self.table[entity_id] = {"state": value}
        return {entity_id: self.table[entity_id]}


class NoCommands:
    """Home Assistant, for a runner that must never send it anything."""

    def __init__(self):
        self.sent = []

    async def send_command(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        raise AssertionError("the shadow runner sent Home Assistant a command")

    def on_connect(self, _callback):
        return None


def _ctx(tmp_path, states):
    rooms = {"kitchen": "Kitchen", "office": "Office", "bedroom": "Bedroom"}
    return SimpleNamespace(
        store=JsonStore(tmp_path),
        states=states,
        ha=NoCommands(),
        where=SimpleNamespace(
            room_of=lambda entity: "kitchen" if entity == "person.alex" else None
        ),
        panels=SimpleNamespace(
            get_room=lambda rid: SimpleNamespace(id=rid, name=rooms[rid]) if rid in rooms else None
        ),
        people=SimpleNamespace(list=lambda: [], get=lambda _id: None),
        registry=None,
    )


def _alex():
    brief = default_brief("alex-mornings", "Alex's mornings", people=["person.alex"])
    brief.when.triggers = [
        Trigger(kind="left_bedroom", entity="sensor.alex_room", from_states=["Bedroom"], hold_s=60),
        Trigger(kind="awake", entity="sensor.alex_sleep", to_states=["awake"]),
    ]
    brief.when.never_when = [Guard(kind="vacation", entity="input_boolean.vacation")]
    brief.speaks.on = True
    brief.where.speakers = True
    brief.where.speaker_rooms = ["kitchen", "office"]
    brief.where.default_room = "office"
    brief.source = None
    return brief


@pytest.fixture
def house(tmp_path):
    states = States(
        {
            "sensor.alex_room": "Bedroom",
            "sensor.alex_sleep": "asleep",
            "input_boolean.vacation": "off",
            "person.alex": "home",
        }
    )
    ctx = _ctx(tmp_path, states)
    BriefStore(ctx.store).save(_alex())
    return ctx, states


async def test_it_watches_only_what_its_briefs_read(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    assert states.acquired == {"sensor.alex_room", "sensor.alex_sleep", "input_boolean.vacation"}


async def test_a_trigger_logs_a_would_brief_with_the_room_and_speaker(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    [entry] = runner.log("alex-mornings")
    assert entry["would"] is True
    assert entry["sentence"] == "Would brief Alex in the Kitchen at 6:42."
    assert entry["speak_room"] == "kitchen" and entry["trigger"] == "awake"
    assert ctx.ha.sent == []


async def test_once_a_day(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    runner.handle(states.set("sensor.alex_sleep", "asleep"), MONDAY)
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY + timedelta(minutes=5))
    assert len(runner.log("alex-mornings")) == 1


async def test_a_held_trigger_waits_and_is_dropped_if_it_changes_back(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_room", "Kitchen"), MONDAY)
    runner.tick(MONDAY + timedelta(seconds=30))
    assert runner.log("alex-mornings") == []
    runner.handle(states.set("sensor.alex_room", "Bedroom"), MONDAY + timedelta(seconds=40))
    runner.tick(MONDAY + timedelta(seconds=70))
    assert runner.log("alex-mornings") == []
    runner.handle(states.set("sensor.alex_room", "Kitchen"), MONDAY + timedelta(minutes=2))
    runner.tick(MONDAY + timedelta(minutes=3, seconds=1))
    [entry] = runner.log("alex-mornings")
    assert entry["would"] and entry["trigger"] == "left_bedroom"


async def test_a_skip_in_the_window_is_logged_with_its_reason(house) -> None:
    ctx, states = house
    states.set("input_boolean.vacation", "on")
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    [entry] = runner.log("alex-mornings")
    assert entry["would"] is False and entry["reason"] == "the house is on vacation"
    assert entry["sentence"] == "Would not brief Alex at 6:42: the house is on vacation."


async def test_outside_the_window_nothing_is_logged(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY.replace(hour=14))
    assert runner.log("alex-mornings") == []


async def test_a_time_trigger_fires_once_at_its_time(tmp_path) -> None:
    states = States({})
    ctx = _ctx(tmp_path, states)
    tv = default_brief("bedroom-tv", "Bedroom TV mornings")
    tv.when.days = "every_day"
    tv.when.triggers = [Trigger(kind="time", at="06:00")]
    tv.where.screen_rooms = ["bedroom"]
    tv.where.tv_minutes = 120
    BriefStore(ctx.store).save(tv)
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    six = MONDAY.replace(hour=6, minute=0, second=10)
    runner.tick(six.replace(hour=5, minute=59))
    runner.tick(six)
    runner.tick(six + timedelta(seconds=20))
    [entry] = runner.log("bedroom-tv")
    assert (
        entry["sentence"]
        == "Would brief whoever is up in the Bedroom at 6:00, with the TV on for 120 minutes."
    )


async def test_home_assistants_own_brief_is_logged_beside_it(house) -> None:
    ctx, states = house
    brief = _alex()
    brief.source = Source(
        automation="automation.morning", done_entity="input_datetime.alex_briefed"
    )
    BriefStore(ctx.store).save(brief)
    states.set("input_datetime.alex_briefed", "2026-11-01 06:40:00")
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(
        states.set("input_datetime.alex_briefed", "2026-11-02 06:43:00"), MONDAY.replace(minute=43)
    )
    [entry] = runner.log("alex-mornings")
    assert entry["kind"] == "home_assistant"
    assert entry["sentence"] == "Home Assistant briefed Alex at 6:43."


async def test_the_log_survives_a_restart_and_keeps_once_a_day(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    await runner.flush()
    again = ShadowRunner(ctx, now=lambda: MONDAY)
    await again.refresh()
    again.handle(states.set("sensor.alex_sleep", "asleep"), MONDAY)
    again.handle(states.set("sensor.alex_sleep", "awake"), MONDAY + timedelta(minutes=1))
    assert len(again.log("alex-mornings")) == 1


async def test_a_brief_that_is_off_watches_nothing(house) -> None:
    ctx, states = house
    brief = _alex()
    brief.on = False
    BriefStore(ctx.store).save(brief)
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    assert states.acquired == set()


async def test_a_first_snapshot_or_a_restart_is_not_a_morning(house) -> None:
    ctx, states = house
    states.table.pop("sensor.alex_sleep")
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    # Home Assistant answers: unknown to a value is not somebody waking.
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    runner.handle(states.set("sensor.alex_sleep", "unavailable"), MONDAY)
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    assert runner.log("alex-mornings") == []


async def test_home_assistant_coming_back_is_not_its_brief(house) -> None:
    ctx, states = house
    brief = _alex()
    brief.source = Source(
        automation="automation.morning", done_entity="input_datetime.alex_briefed"
    )
    BriefStore(ctx.store).save(brief)
    states.set("input_datetime.alex_briefed", "2026-11-01 06:40:00")
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("input_datetime.alex_briefed", "unavailable"), MONDAY)
    runner.handle(states.set("input_datetime.alex_briefed", "2026-11-01 06:40:00"), MONDAY)
    assert runner.log("alex-mornings") == []


async def test_home_assistants_brief_counts_as_done_today(house) -> None:
    ctx, states = house
    brief = _alex()
    brief.source = Source(
        automation="automation.morning", done_entity="input_datetime.alex_briefed"
    )
    BriefStore(ctx.store).save(brief)
    states.set("input_datetime.alex_briefed", "2026-11-01 06:40:00")
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("input_datetime.alex_briefed", "2026-11-02 06:30:00"), MONDAY)
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    assert [e["kind"] for e in runner.log("alex-mornings")] == ["home_assistant"]
    assert runner.log("alex-mornings")[0]["person"] == "person.alex"


async def test_editing_the_triggers_drops_a_pending_hold(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_room", "Kitchen"), MONDAY)
    brief = _alex()
    brief.when.triggers = brief.when.triggers[1:]
    BriefStore(ctx.store).save(brief)
    await runner.refresh()
    runner.tick(MONDAY + timedelta(minutes=2))
    assert runner.log("alex-mornings") == []


async def test_a_held_trigger_is_logged_when_the_hold_ran_out(house) -> None:
    ctx, states = house
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_room", "Kitchen"), MONDAY)
    runner.tick(MONDAY + timedelta(seconds=74))
    assert runner.log("alex-mornings")[0]["sentence"] == "Would brief Alex in the Kitchen at 6:43."


async def test_the_speaking_room_follows_home_assistants_sensors_and_aliases(tmp_path) -> None:
    from homeframe.brief.briefs import RoomSensor

    states = States(
        {
            "sensor.alex_room": "Bedroom",
            "sensor.alex_sleep": "asleep",
            "sensor.alex_watch_area": "Dining",
            "binary_sensor.alex_watch_parked": "off",
            "input_boolean.vacation": "off",
        }
    )
    ctx = _ctx(tmp_path, states)
    brief = _alex()
    brief.where.speak_for = {"living_room": "kitchen", "dining": "kitchen"}
    brief.where.room_from = [
        RoomSensor(entity="sensor.alex_room"),
        RoomSensor(entity="sensor.alex_watch_area", unless="binary_sensor.alex_watch_parked"),
    ]
    BriefStore(ctx.store).save(brief)
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    assert {"sensor.alex_watch_area", "binary_sensor.alex_watch_parked"} <= states.acquired
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    [entry] = runner.log("alex-mornings")
    assert entry["speak_room"] == "kitchen"


async def test_a_parked_watch_is_not_where_they_are(tmp_path) -> None:
    from homeframe.brief.briefs import RoomSensor

    states = States(
        {
            "sensor.alex_room": "Bedroom",
            "sensor.alex_sleep": "asleep",
            "sensor.alex_watch_area": "Dining",
            "binary_sensor.alex_watch_parked": "on",
            "input_boolean.vacation": "off",
        }
    )
    ctx = _ctx(tmp_path, states)
    brief = _alex()
    brief.where.speak_for = {"dining": "kitchen"}
    brief.where.room_from = [
        RoomSensor(entity="sensor.alex_room"),
        RoomSensor(entity="sensor.alex_watch_area", unless="binary_sensor.alex_watch_parked"),
    ]
    BriefStore(ctx.store).save(brief)
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    [entry] = runner.log("alex-mornings")
    assert entry["speak_room"] == "office"


async def test_a_place_that_is_no_room_is_nowhere(tmp_path) -> None:
    from homeframe.brief.briefs import RoomSensor

    states = States({"sensor.alex_room": "not_home", "sensor.alex_sleep": "asleep"})
    ctx = _ctx(tmp_path, states)
    ctx.panels.list_rooms = lambda: [SimpleNamespace(id="kitchen", name="Kitchen")]
    brief = _alex()
    brief.where.speaker_rooms = []
    brief.where.room_from = [RoomSensor(entity="sensor.alex_room")]
    BriefStore(ctx.store).save(brief)
    runner = ShadowRunner(ctx, now=lambda: MONDAY)
    await runner.refresh()
    runner.handle(states.set("sensor.alex_sleep", "awake"), MONDAY)
    [entry] = runner.log("alex-mornings")
    assert entry["speak_room"] == "office"
