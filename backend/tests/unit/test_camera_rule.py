"""The camera rule — someone at a camera, shown where people are (rules/camera.py).

Each gate on its own, then the whole path from a Frigate message to the alert.
Neutral cameras, rooms and people throughout: `gate_cam` and `path_cam` act as
one and show `path_cam`; `yard_cam` stands alone.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from homeframe.alerts.house import HouseContracts
from homeframe.models.panel import Panel, Room
from homeframe.models.person import Person
from homeframe.models.rules import CameraWatch, ContextRule, QuietHours
from homeframe.rules.camera import (
    CameraRules,
    Sighting,
    clock_text,
    frigate_gate,
    parse_event,
    tv_screen_on,
)
from homeframe.rules.engine import RuleEngine
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.people import PeopleStore

TZ = timezone(timedelta(hours=-7))
NOON = datetime(2026, 10, 31, 12, 5, tzinfo=TZ)


def camera_rule(**watch) -> ContextRule:
    settings = {
        "cameras": ["gate_cam", "path_cam", "yard_cam"],
        "show_instead": {"gate_cam": "path_cam"},
        "verify": "frigate",
        **watch,
    }
    return ContextRule(
        id="visitors",
        name="Visitors",
        trigger={"type": "frigate"},
        action={"type": "camera_alert"},
        scope={"kind": "occupied-room"},
        cooldown=60,
        camera=CameraWatch(**settings),
    )


def sighting(**fields) -> Sighting:
    base = {"kind": "update", "event_id": "e1", "camera": "gate_cam", "label": "person",
            "score": 0.9, "zones": ("path",)}
    return Sighting(**{**base, **fields})


def payload(**after) -> str:
    base = {"id": "e1", "camera": "gate_cam", "label": "person", "top_score": 0.9,
            "false_positive": False, "stationary": False, "current_zones": ["path"],
            "sub_label": None}
    kind = after.pop("kind", "update")
    return json.dumps({"type": kind, "before": {}, "after": {**base, **after}})


# --- the world ----------------------------------------------------------------


class FakeStates:
    def __init__(self, states: dict[str, str] | None = None) -> None:
        self.values = dict(states or {})

    def get(self, entity_id):
        if entity_id not in self.values:
            return None
        return {"entity_id": entity_id, "state": self.values[entity_id], "attributes": {}}

    def listen(self, _listener):
        return lambda: None

    async def acquire(self, *_a, **_k):
        return None

    async def release(self, *_a, **_k):
        return None


class Bus:
    def __init__(self) -> None:
        self.connected_panels: set[str] = set()
        self.sent: list[tuple[str, dict]] = []
        self.popups: list[tuple[str, dict, float]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def send_all(self, directive):
        return 0

    def popup(self, panel_id, widget, *, duration=30.0, dismiss_on="tap", label=None, **_k):
        self.popups.append((panel_id, widget, duration))
        return 1


class FakeHA:
    def __init__(self, answer: str | None = "YES", *, fail: bool = False) -> None:
        self.answer, self.fail = answer, fail
        self.asked: list[dict] = []

    async def send_command(self, command_type, **payload):
        self.asked.append({"type": command_type, **payload})
        if self.fail:
            raise ConnectionError("Home Assistant is restarting")
        return {"response": {"response_text": self.answer}}


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def call(self, domain, service, *, service_data=None, target=None, caller=""):
        self.calls.append((domain, service, service_data or {}))
        return SimpleNamespace(ok=True, error=None)


class Clock:
    def __init__(self) -> None:
        self.t = 5000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def world(tmp_path):
    panels = PanelStore(JsonStore(tmp_path / "store"))
    panels.save_room(Room(id="lounge", name="Lounge",
                          occupancy_sources=["binary_sensor.lounge_presence"]))
    panels.save_room(Room(id="study", name="Study",
                          occupancy_sources=["binary_sensor.study_presence"]))
    panels.save_room(Room(id="den", name="Den", occupancy_sources=[]))
    panels.save(Panel(id="study-wall", name="Study wall", room_id="study"))
    panels.save(Panel(id="lounge-wall", name="Lounge wall", room_id="lounge"))
    states = FakeStates({"binary_sensor.lounge_presence": "on",
                         "binary_sensor.study_presence": "off"})
    bus = Bus()
    engine = RuleEngine(states, panels, bus)
    tvs = [{"id": "lounge-tv", "room": "lounge", "on": True},
           {"id": "study-tv", "room": "study", "on": True},
           {"id": "den-tv", "room": "den", "on": True}]
    tv_sent: list[tuple[dict, list | None]] = []
    ctx = SimpleNamespace(
        panels=panels, states=states, directives=bus, engine=engine,
        alert_watcher=SimpleNamespace(push=lambda: None),
        looking=SimpleNamespace(person_for=lambda name: (
            ("person.alex", None, "Alex") if name.casefold() == "alex" else None)),
        frigate_config=SimpleNamespace(camera_names=lambda: {"path_cam": "Front door"}),
        ha=FakeHA(), services=FakeServices(),
    )
    house = HouseContracts(ctx)

    async def tv_send(message, rooms):
        tv_sent.append((message, rooms))

    house.tv_send = tv_send
    ctx.house = house
    clock = Clock()
    rules = CameraRules(ctx, clock=clock, now=lambda: NOON, tvs=lambda: tvs)
    return SimpleNamespace(ctx=ctx, rules=rules, clock=clock, tvs=tvs, tv_sent=tv_sent,
                           states=states, bus=bus, house=house, engine=engine)


def history(world, rule_id="visitors"):
    return world.engine.history.recent(rule_id)


# --- the model ------------------------------------------------------------------


def test_the_three_parts_travel_together() -> None:
    with pytest.raises(ValidationError):
        ContextRule(id="x", name="x", trigger={"type": "frigate"}, action={"type": "camera_alert"})
    with pytest.raises(ValidationError):
        ContextRule(id="x", name="x", trigger={"type": "entity_state"},
                    action={"type": "camera_alert"}, camera=CameraWatch())
    with pytest.raises(ValidationError):
        ContextRule(id="x", name="x", trigger={"type": "frigate"},
                    action={"type": "wake_screen"}, camera=CameraWatch())


@pytest.mark.parametrize("bad", [
    {"cameras": ["has space"]},
    {"pause_while": "Not An Id"},
    {"announce_script": "light.porch"},
    {"notify_service": "persistent_notification.create"},
    {"min_score": 1.5},
])
def test_settings_that_cannot_work_are_refused(bad) -> None:
    with pytest.raises(ValidationError):
        CameraWatch(**bad)


def test_paired_cameras_are_a_group_showing_one() -> None:
    watch = camera_rule().camera
    assert watch.shown("gate_cam") == "path_cam"
    assert watch.shown("yard_cam") == "yard_cam"
    assert watch.group("gate_cam") == ["gate_cam", "path_cam"]
    assert watch.group("path_cam") == ["gate_cam", "path_cam"]
    assert watch.group("yard_cam") == ["yard_cam"]


def test_the_pause_entity_is_watched() -> None:
    rule = camera_rule(pause_while="input_boolean.guests")
    assert "input_boolean.guests" in rule.watched_entities


# --- gate 1: Frigate ------------------------------------------------------------


def test_frigates_message_is_read() -> None:
    seen = parse_event(payload(sub_label=["alex", 0.93], current_zones=["path", "steps"]))
    assert seen == Sighting(kind="update", event_id="e1", camera="gate_cam", label="person",
                            score=0.9, zones=("path", "steps"), face="alex")
    assert parse_event(payload(sub_label="alex")).face == "alex"
    assert parse_event("not json") is None
    assert parse_event(json.dumps({"type": "new", "after": {"camera": "x"}})) is None


@pytest.mark.parametrize(("change", "reason"), [
    ({"kind": "end"}, "the object is gone"),
    ({"camera": "street_cam"}, "not one of its cameras"),
    ({"label": "dog"}, "a dog, not what it watches for"),
    ({"false_positive": True}, "Frigate has not confirmed it"),
    ({"stationary": True}, "it is not moving"),
    ({"zones": ()}, "outside every zone"),
    ({"score": 0.79}, "Frigate is only 0.79 sure"),
])
def test_each_frigate_gate_holds_its_own(change, reason) -> None:
    assert frigate_gate(camera_rule(), sighting(**change)) == reason


def test_a_confirmed_moving_person_in_a_zone_passes() -> None:
    assert frigate_gate(camera_rule(), sighting()) is None
    assert frigate_gate(camera_rule(require_zone=False), sighting(zones=())) is None
    assert frigate_gate(camera_rule(), sighting(label="package", stationary=False)) is None


# --- gate 2: pause, quiet hours, once per object, cooldown ---------------------------


def test_the_pause_entity_holds_it_back_once_per_object(world) -> None:
    rule = camera_rule(pause_while="input_boolean.guests")
    world.states.values["input_boolean.guests"] = "on"
    assert world.rules.claim(rule, sighting()) is False
    assert world.rules.claim(rule, sighting()) is False
    assert [h["reason"] for h in history(world)] == [
        "paused while input_boolean.guests is on"]
    world.states.values["input_boolean.guests"] = "off"
    assert world.rules.claim(rule, sighting()) is True, "a pause does not use the object up"


def test_quiet_hours_hold_it_back_unless_overridden(world) -> None:
    rule = camera_rule()
    rule.quiet_hours = QuietHours(start="12:00", end="13:00")
    assert world.rules.claim(rule, sighting()) is False
    assert history(world)[0]["reason"] == "quiet hours"
    rule.quiet_hours = QuietHours(start="12:00", end="13:00", override=True)
    assert world.rules.claim(rule, sighting()) is True


def test_one_run_per_frigate_object(world) -> None:
    rule = camera_rule()
    assert world.rules.claim(rule, sighting()) is True
    world.rules._running.clear()  # noqa: SLF001 - the run finished
    world.clock.t += 600
    assert world.rules.claim(rule, sighting()) is False, "the same object, updated"
    assert world.rules.claim(rule, sighting(event_id="e2")) is True


def test_the_cooldown_holds_a_second_object_back_then_lets_it_through(world) -> None:
    rule = camera_rule()
    assert world.rules.claim(rule, sighting()) is True
    world.rules._running.clear()  # noqa: SLF001
    world.clock.t += 30
    assert world.rules.claim(rule, sighting(event_id="e2")) is False
    assert world.rules.claim(rule, sighting(event_id="e2")) is False
    assert [h["reason"] for h in history(world)] == ["it ran moments ago (cooldown)"]
    world.clock.t += 31
    assert world.rules.claim(rule, sighting(event_id="e2")) is True, "the same object, later"


def test_one_run_at_a_time(world) -> None:
    rule = camera_rule()
    rule.cooldown = 0
    assert world.rules.claim(rule, sighting()) is True
    assert world.rules.claim(rule, sighting(event_id="e2")) is False


# --- gate 3: rooms someone is in, with a screen on ------------------------------------


def test_targets_are_occupied_rooms_with_a_screen_on(world) -> None:
    targets = world.rules.targets()
    assert [(t.room_id, t.tvs, t.walls) for t in targets] == [("lounge", ["lounge-tv"], [])]


def test_an_occupied_room_whose_tv_is_off_is_not_a_target(world) -> None:
    world.tvs[0]["on"] = False
    assert world.rules.targets() == []


def test_a_connected_wall_is_a_screen_that_is_on(world) -> None:
    world.tvs[0]["on"] = False
    world.bus.connected_panels = {"lounge-wall", "study-wall"}
    targets = world.rules.targets()
    assert [(t.room_id, t.walls) for t in targets] == [("lounge", ["lounge-wall"])], (
        "the study's wall is connected, but nobody is in the study")


def test_a_room_with_no_occupancy_sensor_is_never_a_target(world) -> None:
    # The den's TV is on, but the den cannot say anyone is there.
    assert "den" not in [t.room_id for t in world.rules.targets()]


def test_nobody_home_means_no_screen_to_show_it_on(world, tmp_path) -> None:
    # The lounge's radar is on (the dog), the TV too, but both people are out.
    people = PeopleStore(JsonStore(tmp_path / "people-store"), tmp_path / "people")
    people.save(Person(id="person_alex", entity_id="person.alex"))
    people.save(Person(id="person_sam", entity_id="person.sam"))
    world.ctx.people = people
    world.states.values.update({"person.alex": "not_home", "person.sam": "Work"})
    assert world.rules.targets() == []
    assert world.rules.nobody_reason() == "nobody is home"
    world.states.values["person.sam"] = "unknown"  # not known: the rooms decide
    assert [t.room_id for t in world.rules.targets()] == ["lounge"]
    world.states.values["person.sam"] = "home"
    assert [t.room_id for t in world.rules.targets()] == ["lounge"]


def test_a_tv_is_on_by_its_sets_word_else_its_apps() -> None:
    assert tv_screen_on("a", {}, watched={"a": True}, online=False) is True
    assert tv_screen_on("a", {"awake": True}, watched={"a": False}, online=True) is False
    assert tv_screen_on("a", {"awake": True}, watched={}, online=True) is True
    assert tv_screen_on("a", {"awake": True}, watched={"a": None}, online=False) is False
    assert tv_screen_on("a", {"awake": False}, watched={}, online=True) is False


async def test_nobody_to_show_it_to_stops_before_any_check(world) -> None:
    world.states.values["binary_sensor.lounge_presence"] = "off"
    rule = camera_rule(verify="ai", ai_provider="vision-provider")
    assert await world.rules.run(rule, sighting()) == "no-target"
    assert world.ctx.ha.asked == [], "no AI call for nobody"
    assert history(world)[0]["reason"] == "nobody is in a room with a screen on"


# --- gate 4: verification -----------------------------------------------------------


async def test_verification_off_trusts_frigate(world) -> None:
    assert await world.rules.verify(camera_rule(verify="off"), sighting(score=0.8)) == (
        True, "Frigate")


async def test_frigate_verification_wants_the_stricter_score(world) -> None:
    rule = camera_rule()
    assert (await world.rules.verify(rule, sighting(score=0.86)))[0] is True
    confirmed, how = await world.rules.verify(rule, sighting(score=0.82))
    assert confirmed is False
    assert how == "Frigate's score 0.82 is under 0.85"


async def test_or_the_paired_camera_seeing_a_person_too(world) -> None:
    rule = camera_rule()
    world.rules.set_rules([rule])
    world.rules.on_message("frigate/events", payload(id="p9", camera="path_cam"))
    assert await world.rules.verify(rule, sighting(score=0.82)) == (True, "the paired camera")
    # Not a lone camera's own other object, and not one Frigate has finished with.
    assert (await world.rules.verify(rule, sighting(camera="yard_cam", score=0.82)))[0] is False
    world.rules.on_message("frigate/events", payload(id="p9", camera="path_cam", kind="end"))
    assert (await world.rules.verify(rule, sighting(score=0.82)))[0] is False


async def test_a_paired_sighting_goes_stale(world) -> None:
    rule = camera_rule()
    world.rules.set_rules([rule])
    world.rules.on_message("frigate/events", payload(id="p9", camera="path_cam"))
    world.clock.t += 31
    assert (await world.rules.verify(rule, sighting(score=0.82)))[0] is False


async def test_the_ai_check_asks_about_every_paired_frame(world) -> None:
    rule = camera_rule(verify="ai", ai_provider="vision-provider")
    assert await world.rules.verify(rule, sighting(score=0.81)) == (True, "the AI check")
    asked = world.ctx.ha.asked[0]
    assert (asked["domain"], asked["service"], asked["return_response"]) == (
        "llmvision", "image_analyzer", True)
    data = asked["service_data"]
    assert data["provider"] == "vision-provider"
    assert data["image_entity"] == ["camera.gate_cam", "camera.path_cam"]
    assert "Answer ONLY YES or NO" in data["message"]


async def test_an_ai_no_is_a_no_whatever_the_score(world) -> None:
    world.ctx.ha.answer = "No."
    rule = camera_rule(verify="ai", ai_provider="vision-provider")
    assert await world.rules.verify(rule, sighting(score=0.99)) == (
        False, "the AI check (it said no)")


async def test_an_ai_that_does_not_answer_falls_back_to_frigate(world) -> None:
    world.ctx.ha.fail = True
    rule = camera_rule(verify="ai", ai_provider="vision-provider")
    assert await world.rules.verify(rule, sighting(score=0.9)) == (
        True, "Frigate's score (AI unavailable)")
    assert (await world.rules.verify(rule, sighting(score=0.82)))[0] is False
    world.ctx.ha.fail, world.ctx.ha.answer = False, ""
    assert await world.rules.verify(rule, sighting(score=0.9)) == (
        True, "Frigate's score (AI gave no answer)")


async def test_no_provider_set_falls_back_without_asking(world) -> None:
    rule = camera_rule(verify="ai")
    assert await world.rules.verify(rule, sighting(score=0.9)) == (
        True, "Frigate's score (no AI provider set)")
    assert world.ctx.ha.asked == []


# --- gate 5: somebody who lives here --------------------------------------------------


async def test_a_recognised_household_face_is_no_popup_and_no_announcement(world) -> None:
    rule = camera_rule(announce_script="script.speak_here")
    outcome = await world.rules.run(rule, sighting(face="Alex"))
    assert outcome == "known"
    assert world.house.alerts == {}
    assert world.ctx.services.calls == []
    assert history(world)[0]["reason"] == "Alex lives here (face recognized)"


async def test_a_face_on_the_paired_camera_moments_ago_counts(world) -> None:
    rule = camera_rule()
    world.rules.set_rules([rule])
    face = {"type": "face", "id": "f1", "name": "alex", "score": 0.95, "camera": "path_cam"}
    world.rules.on_message("frigate/tracked_object_update", json.dumps(face))
    world.clock.t += 89
    assert await world.rules.run(rule, sighting()) == "known"


async def test_an_old_or_unsure_or_stranger_face_does_not(world) -> None:
    rule = camera_rule()
    world.rules.set_rules([rule])
    face = {"type": "face", "id": "f1", "name": "alex", "score": 0.95, "camera": "path_cam"}
    world.rules.on_message("frigate/tracked_object_update", json.dumps(face))
    world.clock.t += 91
    assert world.rules.known_face(rule, sighting()) is None, "too long ago"
    unsure = {**face, "score": 0.7}
    world.rules.on_message("frigate/tracked_object_update", json.dumps(unsure))
    assert world.rules.known_face(rule, sighting()) is None, "under Frigate's own threshold"
    assert world.rules.known_face(rule, sighting(face="a visitor")) is None
    assert world.rules.known_face(rule, sighting(camera="yard_cam")) is None


async def test_a_package_is_shown_even_with_a_face_nearby(world) -> None:
    rule = camera_rule()
    assert await world.rules.run(rule, sighting(label="package", face="Alex")) == "shown"


async def test_skipping_known_faces_can_be_turned_off(world) -> None:
    rule = camera_rule(skip_known_faces=False)
    assert await world.rules.run(rule, sighting(face="Alex")) == "shown"


# --- gate 6: shown ---------------------------------------------------------------------


async def test_shown_as_a_camera_alert_in_the_rooms_people_are_in(world) -> None:
    from homeframe.system import household_report as hr

    heard: list[str] = []
    hr.bind(SimpleNamespace(happened=lambda moment, once="": heard.append(moment)))
    rule = camera_rule()
    try:
        assert await world.rules.run(rule, sighting()) == "shown"
    finally:
        hr.bind(None)
    # The household report counts one camera popup (#239).
    assert heard == ["camera_popups"]
    alert = world.house.alerts["camera-path_cam"]
    assert (alert.title, alert.message, alert.kind, alert.camera, alert.rooms) == (
        "Someone at the front door", "12:05 PM", "camera", "path_cam", "lounge")
    assert alert.expires == pytest.approx(alert.since + 120)
    assert alert.local is True
    await asyncio.sleep(0)
    message, rooms = world.tv_sent[0]
    assert message["action"] == "show_alert"
    assert message["data"]["key"] == "camera-path_cam"
    assert message["data"]["camera"] == "path_cam"
    assert rooms == ["lounge"]
    entry = history(world)[0]
    assert entry["outcome"] == "fired"
    assert entry["reason"] == "shown in Lounge, confirmed by Frigate's score"
    assert entry["shown"] == "path_cam"


async def test_a_package_and_a_lone_camera_say_so(world) -> None:
    rule = camera_rule()
    await world.rules.run(rule, sighting(label="package", camera="yard_cam"))
    assert world.house.alerts["camera-yard_cam"].title == "A package at the yard cam"


async def test_the_extras_run_only_when_picked(world) -> None:
    rule = camera_rule(announce_script="script.speak_here", notify_service="notify.family")
    await world.rules.run(rule, sighting())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    calls = {(d, s): data for d, s, data in world.ctx.services.calls}
    assert calls[("script", "speak_here")] == {"message": "Someone's at the front door."}
    push = calls[("notify", "family")]
    assert push["title"] == "Someone at the front door"
    assert push["data"]["image"] == "/api/camera_proxy/camera.path_cam"
    assert "announced and pushed to the phone" in history(world)[0]["reason"]


async def test_no_announcement_for_a_package(world) -> None:
    rule = camera_rule(announce_script="script.speak_here")
    await world.rules.run(rule, sighting(label="package"))
    await asyncio.sleep(0)
    assert world.ctx.services.calls == []


async def test_an_extra_runs_even_with_no_screen_on(world) -> None:
    world.tvs[0]["on"] = False
    rule = camera_rule(notify_service="notify.family")
    assert await world.rules.run(rule, sighting()) == "shown"
    assert world.house.alerts == {}
    assert history(world)[0]["reason"].startswith("shown in no screen")


async def test_the_walls_can_open_the_camera_too(world) -> None:
    world.bus.connected_panels = {"lounge-wall"}
    await world.rules.run(camera_rule(popup_on_walls=True), sighting())
    assert world.bus.popups[0][0] == "lounge-wall"
    assert world.bus.popups[0][1]["config"]["camera"] == "path_cam"


async def test_only_the_listed_rooms_walls_open_the_camera(world) -> None:
    world.bus.connected_panels = {"lounge-wall", "study-wall"}
    world.states.values["binary_sensor.study_presence"] = "on"
    await world.rules.run(camera_rule(popup_walls=["study"]), sighting())
    assert [p[0] for p in world.bus.popups] == ["study-wall"]
    # Both rooms still get the alert.
    assert world.house.alerts["camera-path_cam"].rooms == "lounge,study"


async def test_a_listed_room_nobody_is_in_gets_no_picture(world) -> None:
    world.bus.connected_panels = {"lounge-wall", "study-wall"}
    await world.rules.run(camera_rule(popup_walls=["study"]), sighting())
    assert world.bus.popups == []


def test_popup_walls_are_cleaned() -> None:
    watch = camera_rule(popup_walls=[" kitchen ", "kitchen", "den"]).camera
    assert watch.popup_walls == ["kitchen", "den"]
    with pytest.raises(ValueError):
        camera_rule(popup_walls=[""])


async def test_from_frigates_message_to_the_alert(world) -> None:
    rule = camera_rule()
    world.rules.set_rules([rule])
    world.rules.on_message("frigate/events", payload(top_score=0.92))
    for _ in range(5):
        await asyncio.sleep(0)
    assert "camera-path_cam" in world.house.alerts
    assert world.engine.fired_count == 1
    # Frigate's next update for the same person changes nothing.
    world.rules.on_message("frigate/events", payload(top_score=0.95))
    for _ in range(5):
        await asyncio.sleep(0)
    assert len(history(world)) == 1


async def test_a_disabled_rule_hears_nothing(world) -> None:
    rule = camera_rule()
    rule.enabled = False
    world.rules.set_rules([rule])
    world.rules.on_message("frigate/events", payload())
    await asyncio.sleep(0)
    assert world.house.alerts == {}


class FakeBridge:
    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.topics: list[str] = []

    def listen(self, key, topics, callback) -> None:
        self.topics += topics


def wire(world, *, connected: bool = True) -> FakeBridge:
    bridge = FakeBridge(connected)
    world.ctx.mqtt = bridge
    world.rules.attach(bridge, "frigate")
    return bridge


def test_the_admins_test_keeps_only_the_targeting(world) -> None:
    wire(world)
    rule = camera_rule(notify_service="notify.family")
    assert world.rules.test(rule) == {"ok": True, "panels_reached": 1}
    assert "camera-path_cam" in world.house.alerts
    assert world.ctx.services.calls == [], "a test does not buzz a phone"


def test_without_mqtt_the_test_says_what_is_missing_instead_of_passing(world) -> None:
    # No broker connection: Frigate's events can never reach the rule, so a
    # Test that passed told the author a rule worked that never would.
    result = world.rules.test(camera_rule())
    assert result["ok"] is False and result["missing"] == "mqtt"
    assert result["message"].startswith("Needs MQTT (Frigate events)")
    assert world.rules.status()["state"] == "needs"
    assert "camera-path_cam" in world.house.alerts, "the targeting is still shown"


def test_a_broker_that_is_down_is_named_too(world) -> None:
    wire(world, connected=False)
    result = world.rules.test(camera_rule())
    assert result["ok"] is False and "not connected" in result["message"]
    assert world.rules.status()["state"] == "degraded"


def test_without_frigate_the_rule_needs_frigate(world) -> None:
    wire(world)
    world.ctx.frigate_config.is_configured = False
    assert world.rules.test(camera_rule())["missing"] == "frigate"


def test_a_camera_frigate_does_not_have_is_named(world) -> None:
    wire(world)
    world.ctx.frigate = SimpleNamespace(cached_cameras=lambda: [SimpleNamespace(name="yard")])
    result = world.rules.test(camera_rule())
    assert result["ok"] is False and "path_cam" in result["message"]


def test_the_time_reads_as_a_clock() -> None:
    assert clock_text(datetime(2026, 1, 1, 0, 7)) == "12:07 AM"
    assert clock_text(datetime(2026, 1, 1, 16, 30)) == "4:30 PM"


# --- the shared broker connection -------------------------------------------------------


def test_both_frigate_listeners_hear_every_event_on_one_subscription(tmp_path) -> None:
    from homeframe.core.directives import DirectiveBus
    from homeframe.mqtt.bridge import MqttBridge

    class Transport:
        def __init__(self) -> None:
            self.subscribed: list[str] = []

        def subscribe(self, topic):
            self.subscribed.append(topic)

        def publish(self, *_a, **_k):
            return None

    bridge = MqttBridge(PanelStore(JsonStore(tmp_path / "s")), DirectiveBus())
    transport = Transport()
    bridge.attach(transport)
    heard: list[str] = []
    bridge.listen("faces", ["frigate/events"], lambda t, p: heard.append("faces"))
    bridge.listen("camera", ["frigate/events"], lambda t, p: heard.append("camera"))
    bridge.on_connect()
    bridge.on_message("frigate/events", "{}")
    assert heard == ["faces", "camera"]
    assert transport.subscribed.count("frigate/events") == 1
