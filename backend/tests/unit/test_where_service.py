"""Where is everyone, live (where/service.py): built from the admin's settings,
fed from the state stream and Frigate, told to Home Assistant, the rules and
the admin. Made-up house and people throughout.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.models.panel import Room
from homeframe.models.person import Person
from homeframe.models.rules import Condition
from homeframe.models.where import PersonWhere, WhereSettings
from homeframe.mqtt.bridge import MqttBridge
from homeframe.mqtt.discovery import PersonRoomTopics, person_room_message
from homeframe.rules.engine import RuleEngine
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.people import PeopleStore
from homeframe.storage.where import WhereStore
from homeframe.where.service import WhereIsEveryone

WATCH = "sensor.alex_watch_area"
HOME = "binary_sensor.alex_home"
LOUNGE_RADAR = "binary_sensor.lounge_radar"
KITCHEN_RADAR = "binary_sensor.kitchen_radar"


class FakeStates:
    def __init__(self) -> None:
        self.states: dict[str, dict[str, Any]] = {}
        self.listeners: list = []
        self.held: set[str] = set()

    def get(self, entity_id: str) -> dict[str, Any] | None:
        return self.states.get(entity_id)

    def listen(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def acquire(self, entity_ids, *, wait_timeout: float = 2.0) -> None:
        self.held |= set(entity_ids)

    async def release(self, entity_ids) -> None:
        self.held -= set(entity_ids)

    def set(self, entity_id: str, state: str, **attributes: Any) -> None:
        self.states[entity_id] = {"entity_id": entity_id, "state": state,
                                  "attributes": attributes, "last_changed": None}
        for listener in list(self.listeners):
            listener({entity_id: self.states[entity_id]})


class FakeMqtt:
    connected = True

    def __init__(self) -> None:
        self.rooms: list[tuple[str, str, str, dict]] = []
        self.retired: list[str] = []

    def publish_person_room(self, person: str, name: str, state: str, attributes: dict) -> None:
        self.rooms.append((person, name, state, attributes))

    def retire_person_room(self, person: str) -> None:
        self.retired.append(person)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def ctx(tmp_path: Path) -> SimpleNamespace:
    store = JsonStore(tmp_path / "store")
    panels = PanelStore(store)
    panels.save_room(Room(id="lounge", name="Lounge", floor="2", occupancy_sources=[LOUNGE_RADAR],
                          cameras=["lounge_cam"]))
    panels.save_room(Room(id="kitchen", name="Kitchen", floor=2,
                          occupancy_sources=[KITCHEN_RADAR]))
    people = PeopleStore(store, tmp_path / "people")
    people.save(Person(id="person_alex", entity_id="person.alex",
                       where=PersonWhere(watch=WATCH, presence=HOME)))
    people.save(Person(id="person_sam", entity_id="person.sam"))  # not set up
    registry = SimpleNamespace(snapshot=SimpleNamespace(entities={
        "person.alex": SimpleNamespace(domain="person", disabled=False, name="Alex"),
        "person.sam": SimpleNamespace(domain="person", disabled=False, name="Sam"),
    }))
    states = FakeStates()
    for entity_id, state in ((HOME, "on"), (LOUNGE_RADAR, "on"), (KITCHEN_RADAR, "off")):
        states.states[entity_id] = {"state": state, "attributes": {}, "last_changed": 0.0}
    states.states[WATCH] = {"state": "Lounge", "attributes": {"area_id": "lounge"},
                            "last_changed": 0.0}
    return SimpleNamespace(
        panels=panels, people=people, registry=registry, states=states, mqtt=FakeMqtt(),
        where_settings=WhereStore(store.collection(CONFIG_COLLECTION,
                                                   current_version=HA_SCHEMA_VERSION)),
    )


@pytest.fixture
async def where(ctx: SimpleNamespace) -> WhereIsEveryone:
    service = WhereIsEveryone(ctx, clock=Clock())
    await service.start()
    yield service
    await service.stop()


def last_said(ctx: SimpleNamespace) -> tuple[str, str, str, dict]:
    return ctx.mqtt.rooms[-1]


async def test_only_people_with_devices_are_placed(where, ctx) -> None:
    snapshot = where.snapshot()
    assert [p["entity_id"] for p in snapshot["people"]] == ["person.alex"]
    assert snapshot["people"][0]["room"] == "lounge"
    assert snapshot["people"][0]["sensor"] == "sensor.homeframe_alex_room"
    assert {WATCH, HOME, LOUNGE_RADAR, KITCHEN_RADAR} <= ctx.states.held


def test_a_presence_sensor_is_told_from_motion_by_its_device_class(ctx) -> None:
    """The shorter dwell (where/model.py, step 5) is a presence sensor's: the
    registry's device class, else the state's; motion, or no class, is not."""
    entities = ctx.registry.snapshot.entities
    entities[LOUNGE_RADAR] = SimpleNamespace(domain="binary_sensor", disabled=False,
                                             name="Radar", device_class="occupancy")
    entities[KITCHEN_RADAR] = SimpleNamespace(domain="binary_sensor", disabled=False,
                                              name="Motion", device_class="motion")
    service = WhereIsEveryone(ctx, clock=Clock())
    house, _ = service.build(WhereSettings())
    assert {r.id: r.presence for r in house.rooms} == {"lounge": (LOUNGE_RADAR,), "kitchen": ()}
    # Not in the registry: the state says.
    del entities[KITCHEN_RADAR]
    ctx.states.states[KITCHEN_RADAR]["attributes"] = {"device_class": "presence"}
    house, _ = service.build(WhereSettings())
    assert house.room("kitchen").presence == (KITCHEN_RADAR,)
    assert house.tuning.presence_dwell_seconds == 8.0


async def test_home_assistant_is_told_the_room_by_name(where, ctx) -> None:
    person, name, state, attributes = last_said(ctx)
    assert (person, name, state) == ("alex", "Alex", "Lounge")
    assert attributes["room_id"] == "lounge"
    assert attributes["confidence"] == "high"
    assert attributes["person"] == "person.alex"
    assert attributes["reason"]


async def test_a_state_change_moves_them_after_the_dwell(where, ctx) -> None:
    clock = where._clock  # noqa: SLF001
    clock.now = 1_100.0
    ctx.states.set(WATCH, "Kitchen")
    ctx.states.set(KITCHEN_RADAR, "on")
    assert where.room_of("person.alex") == "lounge"
    clock.now = 1_131.0
    where.tick()
    assert where.room_of("person.alex") == "kitchen"
    assert last_said(ctx)[2] == "Kitchen"
    lanes = where.lanes(1)["lanes"]
    assert [value for _at, value in lanes["person_alex:room"]][-2:] == ["lounge", "kitchen"]
    assert lanes["person_alex:watch"][-1][1] == "kitchen"
    assert lanes["room:kitchen"][-1][1] == "on"


async def test_the_move_is_decided_when_the_dwell_ends_not_at_the_next_tick(where, ctx) -> None:
    clock = where._clock  # noqa: SLF001
    heard: list[list[str]] = []
    unlisten = where.listen(heard.append)
    assert where.next_look(clock.now) is None  # nobody is waiting on a room
    clock.now = 1_100.0
    ctx.states.set(WATCH, "Kitchen")
    assert where.next_look(clock.now) is None  # its sensors see no one: their event decides
    clock.now = 1_102.0
    ctx.states.set(KITCHEN_RADAR, "on")
    assert where.next_look(clock.now) == 28.0  # the watch's 30 s, to the second
    clock.now = 1_130.0
    where._due()  # noqa: SLF001 - what the timer set for that moment runs
    assert where.room_of("person.alex") == "kitchen"
    assert heard[-1] == ["person_alex"]
    assert where.next_look(clock.now) is None
    # Following counts its own dwell from when the watch got there, not from now.
    assert where.placement_of("person_alex").since == 1_130.0
    assert where.there_since("person_alex") == 1_100.0
    unlisten()
    told = len(heard)
    clock.now = 1_200.0
    ctx.states.set(HOME, "off")
    assert where.room_of("person.alex") == "away" and len(heard) == told


async def test_a_listener_that_fails_does_not_stop_the_deciding(where, ctx) -> None:
    def broken(_ids: list[str]) -> None:
        raise RuntimeError("no")

    where.listen(broken)
    where._clock.now = 1_100.0  # noqa: SLF001
    ctx.states.set(HOME, "off")
    assert where.room_of("person.alex") == "away"


async def test_an_area_that_is_no_room_shows_as_such_on_the_timeline(where, ctx) -> None:
    ctx.states.set(WATCH, "Attic")
    assert where.lanes(1)["lanes"]["person_alex:watch"][-1][1] == "?Attic"


async def test_a_recognised_face_places_them(where, ctx) -> None:
    ctx.states.set(WATCH, "Kitchen")
    ctx.states.set(KITCHEN_RADAR, "on")
    where.on_message("frigate/tracked_object_update", json.dumps(
        {"type": "face", "name": "Alex", "score": 0.97, "camera": "lounge_cam"}))
    assert where.room_of("person.alex") == "lounge"
    assert "Face" in where.placement("person.alex").reason


async def test_a_doubtful_face_update_is_not_a_sighting(where, ctx) -> None:
    where.on_message("frigate/tracked_object_update", json.dumps(
        {"type": "face", "name": "alex", "score": 0.6, "camera": "lounge_cam"}))
    assert where.snapshot()["people"][0]["face"] is None


async def test_a_reason_alone_is_said_at_most_every_half_minute(where, ctx) -> None:
    said = len(ctx.mqtt.rooms)
    ctx.states.set(WATCH, "Kitchen")  # the reason moves, the room does not
    assert len(ctx.mqtt.rooms) == said + 1  # confidence moved too: said now
    ctx.states.set(KITCHEN_RADAR, "on")  # a reason-only change
    assert len(ctx.mqtt.rooms) == said + 1
    where._clock.now += 31  # noqa: SLF001
    ctx.states.set(WATCH, "Lounge")
    where.tick()
    assert last_said(ctx)[3]["reason"] == where.placement("person.alex").reason


async def test_settings_off_stops_telling_home_assistant(where, ctx) -> None:
    ctx.where_settings.save(WhereSettings(publish=False))
    await where.refresh()
    await where.refresh()
    assert ctx.mqtt.retired == ["alex"]  # once, not on every rebuild
    said = len(ctx.mqtt.rooms)
    ctx.where_settings.save(WhereSettings(publish=True))
    await where.refresh()
    assert len(ctx.mqtt.rooms) == said + 1  # back, though nothing moved


async def test_a_person_set_up_no_more_is_retired(where, ctx) -> None:
    ctx.people.save(Person(id="person_alex", entity_id="person.alex"))
    await where.refresh()
    assert where.snapshot()["people"] == []
    assert "alex" in ctx.mqtt.retired


async def test_the_rules_engine_asks_where_a_person_is(where, ctx) -> None:
    engine = RuleEngine(ctx.states, ctx.panels, SimpleNamespace())
    engine.attach_where(where)
    here = Condition(type="person_in_room", entity_id="person.alex", room_id="lounge")
    there = Condition(type="person_in_room", entity_id="person.alex", room_id="kitchen")
    assert engine._condition_met(here) is True  # noqa: SLF001
    assert engine._condition_met(there) is False  # noqa: SLF001


def test_the_sensor_does_not_collide_with_a_house_template() -> None:
    topics = PersonRoomTopics("alex", "hadash")
    topic, config = person_room_message(topics, name="Alex", version="0")
    assert topic == "homeassistant/sensor/hadash_where_alex/room/config"
    assert config["default_entity_id"] == "sensor.homeframe_alex_room"
    assert config["device"]["name"] == "Homeframe" and config["name"] == "Alex room"
    assert config["state_topic"] == "hadash/where/alex/room/state"


def test_the_bridge_reannounces_rooms_on_reconnect() -> None:
    sent: list[tuple[str, str]] = []
    transport = SimpleNamespace(publish=lambda t, p, retain=False: sent.append((t, p)),
                                subscribe=lambda t: None)
    bridge = MqttBridge(SimpleNamespace(list=lambda: []), SimpleNamespace(), transport=transport)
    bridge.publish_person_room("alex", "Alex", "Lounge", {"room_id": "lounge"})
    assert sent == []  # not connected yet: remembered
    bridge.on_connect()
    assert ("hadash/where/alex/room/state", "Lounge") in sent
    sent.clear()
    bridge.retire_person_room("alex")
    assert sent == [("homeassistant/sensor/hadash_where_alex/room/config", "")]


async def test_a_save_from_a_worker_thread_rebuilds(where, ctx) -> None:
    # The admin's save endpoints are plain `def`s: FastAPI runs them in its
    # thread pool, where there is no running loop. reload() from there used
    # to do nothing, so a saved person changed nothing until a restart.
    import asyncio

    ctx.people.save(Person(id="person_sam", entity_id="person.sam",
                           where=PersonWhere(watch=WATCH, presence=HOME)))
    await asyncio.to_thread(where.reload)
    for _ in range(50):
        if len(where.snapshot()["people"]) == 2:
            break
        await asyncio.sleep(0.01)
    assert sorted(p["entity_id"] for p in where.snapshot()["people"]) == [
        "person.alex",
        "person.sam",
    ]


async def test_a_restart_before_states_arrive_does_not_blink_unknown(ctx) -> None:
    held = dict(ctx.states.states)
    ctx.states.states.clear()  # Home Assistant's states not in yet
    service = WhereIsEveryone(ctx, clock=Clock())
    await service.start()
    try:
        assert ctx.mqtt.rooms == []
        ctx.states.set(HOME, "off")
        assert [state for *_x, state, _a in ctx.mqtt.rooms] == ["Away"]
    finally:
        ctx.states.states.update(held)
        await service.stop()
