"""Who's looking — Frigate's face recognition at a screen (rules/looking.py).

Frigate names a face; the server maps the camera to screens and the name to a
household person, then wakes and greets, records the viewer for presence
rules, and tells Home Assistant. Neutral names and cameras throughout.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.core.panel_events import PanelEvents
from homeframe.frigate.faces import (
    FaceSighting,
    parse,
    parse_event,
    parse_tracked_object_update,
)
from homeframe.models.dashboard import Dashboard, PresenceRule, PresenceWhen
from homeframe.models.panel import LookingPolicy, Panel
from homeframe.models.person import Person, PersonPhoto, frigate_face_of
from homeframe.mqtt.bridge import MqttBridge, topic_matches
from homeframe.mqtt.discovery import Topics, discovery_messages
from homeframe.rules.looking import (
    GREET_SECONDS,
    VIEWER_SECONDS,
    WhoIsLooking,
    addressed_to,
    next_event_line,
    weather_line,
)
from homeframe.rules.presence import PresenceResolver
from homeframe.storage.dashboards import DashboardStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.people import PeopleStore
from tests.doubles.boards import window_board

ALEX = "person.alex"
SAM = "person.sam"
CAMERA = "hall_tablet"
TZ = timezone(timedelta(hours=-7))
NOW = datetime(2026, 10, 31, 9, 0, tzinfo=TZ)

# The shapes Frigate 0.18 publishes (frigate/faces.py says where they are from).
FACE_UPDATE = {
    "type": "face",
    "id": "1607123955.475377-mxklsc",
    "name": "alex",
    "score": 0.95,
    "camera": CAMERA,
    "timestamp": 1607123958.748393,
}


def event_payload(sub_label, *, kind="update", label="person", camera=CAMERA) -> str:
    after = {"id": "1607123955.475377-mxklsc", "camera": camera, "label": label,
             "sub_label": sub_label, "top_score": 0.9}
    return json.dumps({"type": kind, "before": {**after, "sub_label": None}, "after": after})


# --- parsing ----------------------------------------------------------------


def test_a_face_update_is_a_sighting() -> None:
    sighting = parse_tracked_object_update(json.dumps(FACE_UPDATE))
    assert sighting == FaceSighting(
        CAMERA, "alex", 0.95, FACE_UPDATE["id"], "tracked_object_update")


@pytest.mark.parametrize(
    "change",
    [
        {"type": "description", "description": "A person at the door"},
        {"type": "lpr", "plate": "ABC123"},
        {"name": None},  # Frigate's "no match"
        {"name": "unknown"},
        {"score": "high"},
        {"score": 1.5},
        {"camera": ""},
    ],
)
def test_a_face_update_without_a_named_scored_face_is_nobody(change) -> None:
    assert parse_tracked_object_update(json.dumps({**FACE_UPDATE, **change})) is None


def test_garbage_is_nobody() -> None:
    assert parse_tracked_object_update("not json") is None
    assert parse_tracked_object_update("[1, 2]") is None
    assert parse_event("{") is None


def test_an_event_with_a_name_and_score_sub_label_is_a_sighting() -> None:
    sighting = parse_event(event_payload(["sam", 0.81]))
    assert sighting is not None
    assert (sighting.camera, sighting.name, sighting.score, sighting.source) == (
        CAMERA, "sam", 0.81, "events",
    )


@pytest.mark.parametrize(
    ("sub_label", "kind", "label"),
    [
        (None, "update", "person"),  # not recognized yet
        ("sam", "update", "person"),  # a plain string has no score (older, or a classifier)
        (["sam", 0.81], "end", "person"),  # leaving, not arriving
        (["sam", 0.81], "new", "car"),
    ],
)
def test_events_that_are_not_a_recognised_person_are_nobody(sub_label, kind, label) -> None:
    assert parse_event(event_payload(sub_label, kind=kind, label=label)) is None


def test_parse_picks_by_topic_under_the_prefix() -> None:
    assert parse("frigate/tracked_object_update", json.dumps(FACE_UPDATE)) is not None
    assert parse("frigate/events", event_payload(["sam", 0.9])) is not None
    assert parse("nvr/tracked_object_update", json.dumps(FACE_UPDATE), "nvr") is not None
    assert parse("frigate/tracked_object_update", json.dumps(FACE_UPDATE), "nvr") is None
    assert parse("frigate/hall_tablet/person", "1") is None


def test_topic_filters() -> None:
    assert topic_matches("frigate/events", "frigate/events")
    assert topic_matches("frigate/+/person", "frigate/hall/person")
    assert topic_matches("frigate/#", "frigate/a/b")
    assert not topic_matches("frigate/events", "frigate/events/x")
    assert not topic_matches("frigate/+", "frigate/a/b")


# --- the face name ----------------------------------------------------------


def test_the_face_name_defaults_to_the_entity_name() -> None:
    assert frigate_face_of(ALEX, None) == "alex"
    assert frigate_face_of(ALEX, Person(id="person_alex", entity_id=ALEX)) == "alex"
    named = Person(id="person_alex", entity_id=ALEX, frigate_face="Lexi")
    assert frigate_face_of(ALEX, named) == "lexi"


# --- the service ------------------------------------------------------------


class FakeTransport:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, bool]] = []
        self.subscribed: list[str] = []

    def publish(self, topic, payload, *, retain=False):
        self.published.append((topic, payload, retain))

    def subscribe(self, topic):
        self.subscribed.append(topic)

    def last(self, topic):
        for candidate, payload, _ in reversed(self.published):
            if candidate == topic:
                return payload
        return None


class RecordingBus(DirectiveBus):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def of(self, panel_id, kind):
        return [d for target, d in self.sent if target == panel_id and d.get("type") == kind]


class FakeScreens:
    def __init__(self) -> None:
        self.night = False
        self.forced: list[tuple[str, str, str]] = []

    def is_night(self, _panel):
        return self.night

    def force(self, panel_id, target, *, source="external"):
        self.forced.append((panel_id, target, source))


class FakeStates:
    def __init__(self, states=None) -> None:
        self._states = states or {}

    def get(self, entity_id):
        return self._states.get(entity_id)

    def listen(self, _listener):
        return lambda: None


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def registry(**persons: str):
    return SimpleNamespace(
        snapshot=SimpleNamespace(
            entities={
                entity: SimpleNamespace(domain="person", disabled=False, name=name)
                for entity, name in persons.items()
            }
        )
    )


@pytest.fixture
def world(tmp_path):
    store = JsonStore(tmp_path / "store")
    panels = PanelStore(store)
    panels.save(Panel(id="hall", name="Hall", room_id="hall", dashboard_id="hall",
                      looking=LookingPolicy(enabled=True, face_camera=CAMERA)))
    panels.save(Panel(id="study", name="Study", room_id="study"))
    dashboards = DashboardStore(store)
    for record in (
        window_board("hall", config={"calendars": ["calendar.family"],
                                     "weather": {"entity": "weather.home"}}),
        window_board("alex-board"),
    ):
        dashboards.save_draft(Dashboard.model_validate(record))
        dashboards.publish(record["id"])
    bus = RecordingBus()
    transport = FakeTransport()
    states = FakeStates({"weather.home": {"state": "partlycloudy",
                                          "attributes": {"temperature": 63.6}}})
    reg = registry(**{ALEX: "Alex Doe", SAM: "Sam Doe"})
    clock = Clock()
    presence = PresenceResolver(states, dashboards, panels, bus, registry=reg)
    presence._monotonic = clock  # noqa: SLF001 - one clock for both
    people = PeopleStore(store, tmp_path / "people")
    asked: list[list[str]] = []
    events_today = [
        {"summary": "Night shift", "start": "2026-10-31T10:00:00-07:00"},
        {"summary": "Dentist", "start": "2026-10-31T16:30:00-07:00"},
    ]

    async def calendar(calendars, _start, _end):
        asked.append(list(calendars))
        return events_today

    notes = [{"text": "Alex: take the bins out"}, {"text": "Pick up milk"}]
    ctx = SimpleNamespace(
        panels=panels,
        people=people,
        registry=reg,
        dashboards=dashboards,
        presence=presence,
        screens=FakeScreens(),
        directives=bus,
        mqtt=MqttBridge(panels, bus, transport=transport),
        events=PanelEvents(None),
        states=states,
        appearance=SimpleNamespace(get=lambda: SimpleNamespace(calendar_hide=["shift"])),
    )
    looking = WhoIsLooking(ctx, clock=clock, now=lambda: NOW, calendar=calendar,
                           notes=lambda _room: list(notes))
    return SimpleNamespace(ctx=ctx, looking=looking, bus=bus, transport=transport,
                           clock=clock, asked=asked, notes=notes, events=events_today)


def seen(name="alex", score=0.95, camera=CAMERA) -> FaceSighting:
    return FaceSighting(camera, name, score)


async def test_a_recognised_person_wakes_and_greets_the_screen(world) -> None:
    assert await world.looking.handle(seen()) == ["hall"]
    assert world.ctx.screens.forced == [("hall", "awake", "face:person.alex")]
    [greet] = world.bus.of("hall", "greet")
    assert greet["name"] == "Alex"
    assert greet["person_id"] == "person_alex"
    assert greet["seconds"] == GREET_SECONDS
    # Their next event (the shift is a hidden word), then the note for them.
    assert greet["lines"] == ["Dentist at 4:30 pm", "take the bins out"]
    assert "photo_url" not in greet


async def test_a_photo_rides_along(world) -> None:
    world.ctx.people.save(Person(
        id="person_alex", entity_id=ALEX, display_name="Lex",
        photo=PersonPhoto(content_type="image/jpeg", size_bytes=10, revision=3),
    ))
    await world.looking.handle(seen())
    [greet] = world.bus.of("hall", "greet")
    assert greet["photo_url"] == "/api/people/person_alex/photo?v=3"
    assert greet["name"] == "Lex"


async def test_their_own_calendar_wins_over_the_house(world) -> None:
    world.ctx.people.save(Person(id="person_alex", entity_id=ALEX, calendar="calendar.alex"))
    await world.looking.handle(seen())
    assert world.asked == [["calendar.alex"]]


async def test_the_weather_when_there_is_nothing_for_them(world) -> None:
    world.events.clear()
    world.notes.clear()
    await world.looking.handle(seen())
    [greet] = world.bus.of("hall", "greet")
    assert greet["lines"] == ["Partly cloudy, 64°"]


async def test_a_custom_face_name_maps_to_the_person(world) -> None:
    world.ctx.people.save(Person(id="person_sam", entity_id=SAM, frigate_face="Sammy"))
    assert await world.looking.handle(seen("SAMMY")) == ["hall"]
    assert world.bus.of("hall", "greet")[0]["entity_id"] == SAM
    # Their entity name no longer matches once a face name is set.
    world.clock.t += 3600
    assert await world.looking.handle(seen("sam")) == []


@pytest.mark.parametrize(
    "sighting",
    [
        seen("visitor"),  # a face in the library that is not the household's
        seen(score=0.84),  # under the screen's 0.85
        seen(camera="garage"),  # no screen's face camera
    ],
)
async def test_nobody_is_greeted_for(world, sighting) -> None:
    assert await world.looking.handle(sighting) == []
    assert world.bus.sent == []
    assert world.ctx.screens.forced == []


# --- a wall screen's own camera (panels/looking_camera.py) ---------------------


def own(world, **policy) -> Panel:
    world.ctx.panels.update("study", {"looking": {"enabled": True, "own_camera": True, **policy}})
    return world.ctx.panels.get("study")


async def test_a_face_at_the_screens_own_camera_is_greeted_the_same_way(world) -> None:
    panel = own(world)
    assert await world.looking.handle_own(panel, "alex", 0.95) is True
    assert world.ctx.screens.forced == [("study", "awake", "face:person.alex")]
    [greet] = world.bus.of("study", "greet")
    assert (greet["name"], greet["seconds"]) == ("Alex", GREET_SECONDS)
    assert world.ctx.presence.panel_viewer("study") == ALEX
    [event] = [e for e in world.ctx.events.recent("study") if e["kind"] == "viewer"]
    assert (event["person"], event["camera"], event["greeted"]) == (ALEX, "own", True)
    # Still there two minutes later: the viewer runs on, nobody is greeted twice.
    world.clock.t += 120
    assert await world.looking.handle_own(panel, "alex", 0.95) is True
    assert len(world.bus.of("study", "greet")) == 1
    # No Frigate camera was named, and the hall's screen heard nothing.
    assert world.bus.of("hall", "greet") == []


@pytest.mark.parametrize(("name", "score"), [("visitor", 0.99), ("alex", 0.84)])
async def test_a_stranger_or_a_low_score_at_the_own_camera_is_nobody(world, name, score) -> None:
    assert await world.looking.handle_own(own(world), name, score) is False
    assert world.bus.sent == [] and world.ctx.screens.forced == []


async def test_the_own_camera_says_how_a_look_went(world) -> None:
    panel = own(world)
    assert await world.looking.look_own(panel, "alex", 0.95) == "greeted"
    world.clock.t += 120
    assert await world.looking.look_own(panel, "alex", 0.95) == "seen"
    assert await world.looking.look_own(panel, "alex", 0.84) == "low_score"
    assert await world.looking.look_own(panel, "visitor", 0.99) == "not_household"
    assert len(world.bus.of("study", "greet")) == 1
    assert await world.looking.look_own(own(world, enabled=False), "alex", 0.95) == "off"


async def test_the_own_camera_is_ignored_while_its_setting_is_off(world) -> None:
    study = world.ctx.panels.get("study")
    assert await world.looking.handle_own(study, "alex", 0.95) is False
    off = own(world, enabled=False)
    assert await world.looking.handle_own(off, "alex", 0.95) is False
    assert world.bus.sent == []
    # On, it needs no Frigate camera to be active.
    assert LookingPolicy(enabled=True, own_camera=True).active
    assert not LookingPolicy(enabled=False, own_camera=True).active
    assert not LookingPolicy(enabled=True).active


async def test_at_night_the_own_camera_only_records_the_viewer(world) -> None:
    world.ctx.screens.night = True
    assert await world.looking.handle_own(own(world), "alex", 0.95) is True
    assert world.bus.of("study", "greet") == [] and world.ctx.screens.forced == []
    assert world.ctx.presence.panel_viewer("study") == ALEX


async def test_a_screen_that_is_switched_off_is_not_looked_at(world) -> None:
    world.ctx.panels.update("hall", {"looking": {"enabled": False, "face_camera": CAMERA}})
    assert await world.looking.handle(seen()) == []


async def test_a_higher_min_score_per_screen(world) -> None:
    world.ctx.panels.update("hall", {"looking": {"enabled": True, "face_camera": CAMERA,
                                                 "min_score": 0.97}})
    assert await world.looking.handle(seen(score=0.95)) == []
    assert await world.looking.handle(seen(score=0.98)) == ["hall"]


async def test_cooldown_per_person_per_screen(world) -> None:
    assert await world.looking.handle(seen()) == ["hall"]
    world.clock.t += 9 * 60
    assert await world.looking.handle(seen()) == []
    # Somebody else is not held back by Alex's cooldown.
    assert await world.looking.handle(seen("sam")) == ["hall"]
    world.clock.t += 2 * 60
    assert await world.looking.handle(seen()) == ["hall"]
    assert len(world.bus.of("hall", "greet")) == 3


async def test_at_night_only_the_viewer_is_recorded(world) -> None:
    world.ctx.screens.night = True
    assert await world.looking.handle(seen()) == []
    assert world.ctx.screens.forced == []
    assert world.bus.of("hall", "greet") == []
    assert world.ctx.presence.panel_viewer("hall") == ALEX
    topics = Topics("hall")
    assert world.transport.last(topics.viewer_state) == "Alex Doe"
    [event] = world.ctx.events.recent("hall")
    assert event["kind"] == "viewer" and event["person"] == ALEX and event["greeted"] is False


async def test_the_viewer_reaches_home_assistant_and_the_history(world) -> None:
    await world.looking.handle(seen(score=0.9123))
    topics = Topics("hall")
    assert world.transport.last(topics.viewer_state) == "Alex Doe"
    attributes = json.loads(world.transport.last(topics.viewer_attributes))
    at = NOW.isoformat(timespec="seconds")
    assert attributes == {"person_id": ALEX, "score": 0.912, "at": at}
    [event] = world.ctx.events.recent("hall")
    assert event["kind"] == "viewer" and event["person"] == ALEX and event["greeted"] is True

    # Ten minutes on, the viewer has gone: "none", and the history says so.
    world.clock.t += VIEWER_SECONDS + 1
    assert world.looking.sweep() == ["hall"]
    assert world.transport.last(topics.viewer_state) == "none"
    assert json.loads(world.transport.last(topics.viewer_attributes))["person_id"] is None
    assert world.ctx.events.recent("hall")[0]["person"] == "none"


async def test_a_board_rule_naming_the_viewer_moves_the_screen(world) -> None:
    hall = world.ctx.dashboards.get_published("hall")
    hall.presence_rules = [PresenceRule(when=PresenceWhen(viewer=ALEX), dashboard_id="alex-board")]
    world.ctx.dashboards.save_draft(hall)
    world.ctx.dashboards.publish("hall")
    world.ctx.presence.note_shown("hall", "hall")

    await world.looking.handle(seen())
    assert world.bus.of("hall", "reassign") == [{"type": "reassign", "dashboard_id": "alex-board"}]
    # The card waits for the person's board to connect, or the reload eats it.
    assert world.bus.of("hall", "greet") == []
    assert world.looking.deliver_pending("hall") is True
    assert len(world.bus.of("hall", "greet")) == 1
    assert world.looking.deliver_pending("hall") is False

    # And back when they have gone.
    world.clock.t += VIEWER_SECONDS + 1
    world.looking.sweep()
    assert world.bus.of("hall", "reassign")[-1] == {"type": "reassign", "dashboard_id": "hall"}


async def test_a_pending_greeting_goes_stale(world) -> None:
    hall = world.ctx.dashboards.get_published("hall")
    hall.presence_rules = [PresenceRule(when=PresenceWhen(viewer=ALEX), dashboard_id="alex-board")]
    world.ctx.dashboards.save_draft(hall)
    world.ctx.dashboards.publish("hall")
    world.ctx.presence.note_shown("hall", "hall")
    await world.looking.handle(seen())
    world.clock.t += 600
    assert world.looking.deliver_pending("hall") is False


def test_the_bridge_hands_frigate_topics_to_the_listener(world) -> None:
    heard = []
    world.ctx.mqtt.listen("faces", ["frigate/tracked_object_update", "frigate/events"],
                          lambda topic, payload: heard.append(topic))
    world.ctx.mqtt.on_connect()
    assert "frigate/tracked_object_update" in world.transport.subscribed
    world.ctx.mqtt.on_message("frigate/events", "{}")
    assert heard == ["frigate/events"]
    # Replacing a key's topics (a new Frigate prefix) moves the listener.
    world.ctx.mqtt.listen("faces", ["nvr/events"], lambda topic, payload: heard.append(topic))
    world.ctx.mqtt.on_message("frigate/events", "{}")
    assert heard == ["frigate/events"]


def test_the_viewer_entity_is_announced_only_where_faces_are_looked_for(world) -> None:
    world.ctx.mqtt.on_connect()
    configs = [t for t, p, _r in world.transport.published if t.endswith("/viewer/config") and p]
    assert configs == ["homeassistant/sensor/hall/viewer/config"]
    payload = json.loads(world.transport.last("homeassistant/sensor/hall/viewer/config"))
    assert payload["object_id"] == "hall_viewer"
    assert payload["unique_id"] == "hadash_hall_viewer"
    assert payload["json_attributes_topic"] == "hadash/hall/viewer/attributes"
    # Announced as "none" until somebody is seen.
    assert world.transport.last("hadash/hall/viewer/state") == "none"


def test_forget_tombstones_the_viewer_entity() -> None:
    topics = Topics("hall")
    messages = discovery_messages(topics, name="", version="", battery=True, viewer=True)
    every = [t for t, _p in messages]
    assert "homeassistant/sensor/hall/viewer/config" in every


# --- the lines (pure) -----------------------------------------------------------


def test_next_event_line() -> None:
    events = [
        {"summary": "Breakfast", "start": "2026-10-31T08:00:00-07:00"},  # already over
        {"summary": "Swim", "start": "2026-11-01T09:00:00-07:00"},
        {"summary": "Bike to school", "start": "2026-10-31"},
    ]
    assert next_event_line(events, NOW) == "Today: Bike to school"
    assert next_event_line(events[:2], NOW) == "Tomorrow: Swim at 9 am"
    later = [{"summary": "Later", "start": "2026-11-03T09:00:00-07:00"}]
    assert next_event_line(later, NOW) is None


def test_addressed_to() -> None:
    assert addressed_to("Alex: dentist at 4", "Alex") == "dentist at 4"
    assert addressed_to("alex, call Grandma", "Alex") == "call Grandma"
    assert addressed_to("@alex bins", "Alex") == "bins"
    assert addressed_to("Alexander: no", "Alex") is None
    assert addressed_to("Pick up milk", "Alex") is None


def test_weather_line() -> None:
    assert weather_line({"state": "rainy", "attributes": {"temperature": 51}}) == "Rainy, 51°"
    assert weather_line({"state": "clear-night", "attributes": {}}) == "Clear"
    assert weather_line({"state": "unavailable"}) is None
    assert weather_line(None) is None
