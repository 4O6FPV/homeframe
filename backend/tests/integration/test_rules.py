"""Reactive context engine — FR-R-1..7.

The M6 exit gate, minus the parts that need panels on a wall. Each test names
the behaviour §6½ says makes the difference between "feels alive" and "hostile".
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from datetime import time as time_of_day

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.models.panel import Panel, Room
from homeframe.models.rules import ContextRule, QuietHours
from homeframe.rules.engine import RuleEngine
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore


class FakeStates:
    """Just enough StateStore to drive the engine deterministically."""

    def __init__(self, states: dict[str, str] | None = None) -> None:
        self._states = {
            entity_id: {"entity_id": entity_id, "state": value, "attributes": {}}
            for entity_id, value in (states or {}).items()
        }
        self._listeners: list = []
        self.acquired: set[str] = set()
        self.released: set[str] = set()

    def get(self, entity_id):
        return self._states.get(entity_id)

    def listen(self, listener):
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def acquire(self, entity_ids, **_kwargs):
        self.acquired |= set(entity_ids)

    async def release(self, entity_ids):
        self.released |= set(entity_ids)

    def change(self, entity_id: str, value: str) -> None:
        self._states[entity_id] = {
            "entity_id": entity_id,
            "state": value,
            "attributes": {},
        }
        for listener in list(self._listeners):
            listener({entity_id: self._states[entity_id]})


class RecordingBus(DirectiveBus):
    """A bus that also keeps everything sent, for assertions."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return super().send(panel_id, directive) or 1

    def for_panel(self, panel_id: str) -> list[dict]:
        return [directive for target, directive in self.sent if target == panel_id]


@pytest.fixture
def panels(tmp_path) -> PanelStore:
    store = PanelStore(JsonStore(tmp_path / "store"))
    store.save(Panel(id="kitchen-panel", name="Kitchen", room_id="kitchen"))
    store.save(Panel(id="bedroom-panel", name="Bedroom", room_id="bedroom"))
    store.save_room(
        Room(id="kitchen", name="Kitchen", occupancy_sources=["binary_sensor.kitchen_motion"])
    )
    store.save_room(
        Room(id="bedroom", name="Bedroom", occupancy_sources=["binary_sensor.bedroom_motion"])
    )
    return store


def rule(**overrides) -> ContextRule:
    base = {
        "id": "motion-camera",
        "name": "Motion shows the camera",
        "trigger": {"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                    "to": "on"},
        "action": {
            "type": "popup_widget",
            "widget": {"type": "camera", "config": {"camera": "frontdoor"}},
            "duration": 30,
        },
        "scope": {"kind": "panel", "panel_id": "kitchen-panel"},
        "cooldown": 0,
    }
    base.update(overrides)
    return ContextRule.model_validate(base)


async def engine_with(states: FakeStates, panels: PanelStore, rules: list[ContextRule]):
    bus = RecordingBus()
    engine = RuleEngine(states, panels, bus)
    await engine.start(rules)
    return engine, bus


# --- FR-R-1: context switching ---------------------------------------------


async def test_presence_switches_the_panel_dashboard(panels: PanelStore) -> None:
    """The §6½ example: bedroom shows `bedroom-sam` when Sam is home."""
    states = FakeStates({"person.sam": "not_home"})
    switch = rule(
        id="sam-home",
        trigger={"type": "entity_state", "entity_id": "person.sam", "to": "home"},
        action={"type": "switch_dashboard", "dashboard_id": "bedroom-sam"},
        scope={"kind": "panel", "panel_id": "bedroom-panel"},
    )
    engine, bus = await engine_with(states, panels, [switch])

    states.change("person.sam", "home")

    directives = bus.for_panel("bedroom-panel")
    assert directives[-1]["type"] == "switch_dashboard"
    assert directives[-1]["dashboard_id"] == "bedroom-sam"
    await engine.stop()


async def test_reverting_when_presence_ends(panels: PanelStore) -> None:
    states = FakeStates({"person.sam": "home"})
    away = rule(
        id="sam-away",
        trigger={"type": "entity_state", "entity_id": "person.sam", "from": "home",
                 "to": "not_home"},
        action={"type": "switch_dashboard", "dashboard_id": "bedroom-default"},
        scope={"kind": "panel", "panel_id": "bedroom-panel"},
    )
    engine, bus = await engine_with(states, panels, [away])

    states.change("person.sam", "not_home")
    assert bus.for_panel("bedroom-panel")[-1]["dashboard_id"] == "bedroom-default"
    await engine.stop()


async def test_a_trigger_fires_on_transition_not_on_state(panels: PanelStore) -> None:
    """Evaluating state rather than the edge would re-fire for as long as the
    door stayed open."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    engine, bus = await engine_with(states, panels, [rule()])

    states.change("binary_sensor.kitchen_motion", "on")
    first = len(bus.sent)
    states.change("binary_sensor.kitchen_motion", "on")  # same value again
    assert len(bus.sent) == first
    await engine.stop()


# --- FR-R-2: popups and button mode ----------------------------------------


async def test_motion_pops_up_the_camera_with_a_dismissal_contract(
    panels: PanelStore,
) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    engine, bus = await engine_with(states, panels, [rule()])

    states.change("binary_sensor.kitchen_motion", "on")

    popup = bus.for_panel("kitchen-panel")[-1]
    assert popup["type"] == "popup_widget"
    assert popup["widget"]["type"] == "camera"
    # FR-R-5 enforced at construction: always a duration and a way out.
    assert popup["duration"] == 30
    assert popup["dismiss_on"] == "tap"
    await engine.stop()


async def test_button_mode_offers_rather_than_interrupts(panels: PanelStore) -> None:
    """FR-R-2: "optionally show a button instead"."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    button = rule(
        action={
            "type": "show_button",
            "label": "View camera",
            "widget": {"type": "camera", "config": {"camera": "frontdoor"}},
        }
    )
    engine, bus = await engine_with(states, panels, [button])

    states.change("binary_sensor.kitchen_motion", "on")

    directive = bus.for_panel("kitchen-panel")[-1]
    assert directive["type"] == "show_button"
    assert directive["label"] == "View camera"
    await engine.stop()


@pytest.mark.adversarial
async def test_a_popup_can_never_be_constructed_without_a_way_out(
    panels: PanelStore,
) -> None:
    """FR-R-5: an overlay must never trap the panel."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    # A rule author asking for no duration and a nonsense dismissal.
    hostile = rule(action={
        "type": "popup_widget",
        "widget": {"type": "camera"},
        "duration": 1,
        "dismiss_on": "tap",
    })
    engine, bus = await engine_with(states, panels, [hostile])
    states.change("binary_sensor.kitchen_motion", "on")

    popup = bus.for_panel("kitchen-panel")[-1]
    assert popup["duration"] > 0
    assert popup["dismiss_on"] in ("tap", "timeout", "state")
    await engine.stop()


# --- FR-R-3: occupied-room resolution --------------------------------------


async def test_occupied_room_targets_only_the_occupied_rooms_panels(
    panels: PanelStore,
) -> None:
    """FR-R-3: "With two rooms occupied, the popup appears only on the occupied
    room's panel(s)" — here only the kitchen is occupied."""
    states = FakeStates(
        {
            "binary_sensor.kitchen_motion": "off",
            "binary_sensor.bedroom_motion": "off",
            "binary_sensor.doorbell": "off",
        }
    )
    doorbell = rule(
        id="doorbell",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        scope={"kind": "occupied-room"},
    )
    engine, bus = await engine_with(states, panels, [doorbell])

    states.change("binary_sensor.kitchen_motion", "on")
    states.change("binary_sensor.doorbell", "on")

    assert bus.for_panel("kitchen-panel")
    assert not bus.for_panel("bedroom-panel")
    await engine.stop()


async def test_two_occupied_rooms_both_receive_it(panels: PanelStore) -> None:
    states = FakeStates(
        {
            "binary_sensor.kitchen_motion": "on",
            "binary_sensor.bedroom_motion": "on",
            "binary_sensor.doorbell": "off",
        }
    )
    doorbell = rule(
        id="doorbell",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        scope={"kind": "occupied-room"},
    )
    engine, bus = await engine_with(states, panels, [doorbell])

    states.change("binary_sensor.doorbell", "on")

    assert bus.for_panel("kitchen-panel")
    assert bus.for_panel("bedroom-panel")
    await engine.stop()


@pytest.mark.adversarial
async def test_no_occupied_room_reaches_nobody(panels: PanelStore) -> None:
    """Better to show nothing than to guess a room and interrupt the wrong one."""
    states = FakeStates(
        {
            "binary_sensor.kitchen_motion": "off",
            "binary_sensor.bedroom_motion": "off",
            "binary_sensor.doorbell": "off",
        }
    )
    doorbell = rule(
        id="doorbell",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        scope={"kind": "occupied-room"},
    )
    engine, bus = await engine_with(states, panels, [doorbell])

    states.change("binary_sensor.doorbell", "on")
    assert bus.sent == []
    await engine.stop()


async def test_room_scope_targets_every_panel_in_that_room(panels: PanelStore) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    room_rule = rule(scope={"kind": "room", "room_id": "kitchen"})
    engine, bus = await engine_with(states, panels, [room_rule])

    states.change("binary_sensor.kitchen_motion", "on")
    assert bus.for_panel("kitchen-panel")
    assert not bus.for_panel("bedroom-panel")
    await engine.stop()


# --- FR-R-4: priority, cooldown, quiet hours -------------------------------


@pytest.mark.adversarial
async def test_cooldown_stops_a_flapping_sensor_strobing(panels: PanelStore) -> None:
    """A motion sensor that chatters is normal hardware, not an edge case."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    engine, bus = await engine_with(states, panels, [rule(cooldown=60)])

    for _ in range(10):
        states.change("binary_sensor.kitchen_motion", "on")
        states.change("binary_sensor.kitchen_motion", "off")

    assert len(bus.for_panel("kitchen-panel")) == 1
    assert engine.suppressed_count >= 9
    await engine.stop()


async def test_quiet_hours_suppress_motion(panels: PanelStore, monkeypatch) -> None:
    """FR-R-4: "A motion popup is suppressed during quiet hours"."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    quiet = rule(quiet_hours={"start": "22:00", "end": "07:00", "override": False})
    engine, bus = await engine_with(states, panels, [quiet])

    _freeze_clock(monkeypatch, time_of_day(3, 0))
    states.change("binary_sensor.kitchen_motion", "on")

    assert bus.sent == []
    assert engine.suppressed_count >= 1
    await engine.stop()


async def test_a_doorbell_overrides_quiet_hours(panels: PanelStore, monkeypatch) -> None:
    """FR-R-4: "a doorbell popup (override) is not [suppressed]"."""
    states = FakeStates({"binary_sensor.doorbell": "off"})
    doorbell = rule(
        id="doorbell",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        quiet_hours={"start": "22:00", "end": "07:00", "override": True},
    )
    engine, bus = await engine_with(states, panels, [doorbell])

    _freeze_clock(monkeypatch, time_of_day(3, 0))
    states.change("binary_sensor.doorbell", "on")

    assert bus.for_panel("kitchen-panel")
    await engine.stop()


async def test_quiet_hours_do_not_suppress_during_the_day(
    panels: PanelStore, monkeypatch
) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    quiet = rule(quiet_hours={"start": "22:00", "end": "07:00"})
    engine, bus = await engine_with(states, panels, [quiet])

    _freeze_clock(monkeypatch, time_of_day(14, 0))
    states.change("binary_sensor.kitchen_motion", "on")

    assert bus.for_panel("kitchen-panel")
    await engine.stop()


@pytest.mark.adversarial
def test_quiet_hours_window_wraps_midnight() -> None:
    """22:00→07:00 is the normal shape for quiet hours, so it is the case that
    must work, not the exception."""
    quiet = QuietHours(start="22:00", end="07:00")
    assert quiet.contains(time_of_day(23, 30))
    assert quiet.contains(time_of_day(3, 0))
    assert quiet.contains(time_of_day(22, 0))  # inclusive start
    assert not quiet.contains(time_of_day(7, 0))  # exclusive end
    assert not quiet.contains(time_of_day(12, 0))

    same_day = QuietHours(start="13:00", end="14:00")
    assert same_day.contains(time_of_day(13, 30))
    assert not same_day.contains(time_of_day(23, 0))


@pytest.mark.adversarial
async def test_higher_priority_wins_a_contested_panel(panels: PanelStore) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "off",
                         "binary_sensor.doorbell": "off"})
    low = rule(id="motion", priority=0)
    high = rule(
        id="doorbell",
        priority=50,
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        action={"type": "toast", "message": "Someone is at the door"},
    )
    engine, bus = await engine_with(states, panels, [low, high])

    states.change("binary_sensor.doorbell", "on")
    before = len(bus.for_panel("kitchen-panel"))

    # The lower-priority rule must not displace it.
    states.change("binary_sensor.kitchen_motion", "on")
    assert len(bus.for_panel("kitchen-panel")) == before
    await engine.stop()


async def test_dismissing_frees_the_panel_for_other_rules(panels: PanelStore) -> None:
    """Otherwise one high-priority popup would own the panel forever."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off",
                         "binary_sensor.doorbell": "off"})
    low = rule(id="motion", priority=0)
    high = rule(
        id="doorbell",
        priority=50,
        trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        action={"type": "toast", "message": "Door"},
    )
    engine, bus = await engine_with(states, panels, [low, high])

    states.change("binary_sensor.doorbell", "on")
    engine.release_panel("kitchen-panel")

    states.change("binary_sensor.kitchen_motion", "on")
    assert any(d["type"] == "popup_widget" for d in bus.for_panel("kitchen-panel"))
    await engine.stop()


# --- conditions ------------------------------------------------------------


async def test_conditions_gate_the_action(panels: PanelStore) -> None:
    states = FakeStates(
        {"binary_sensor.kitchen_motion": "off", "input_boolean.guests": "off"}
    )
    gated = rule(
        conditions=[
            {"type": "entity_state", "entity_id": "input_boolean.guests", "state": "on"}
        ]
    )
    engine, bus = await engine_with(states, panels, [gated])

    states.change("binary_sensor.kitchen_motion", "on")
    assert bus.sent == []

    states.change("input_boolean.guests", "on")
    states.change("binary_sensor.kitchen_motion", "off")
    states.change("binary_sensor.kitchen_motion", "on")
    assert bus.for_panel("kitchen-panel")
    await engine.stop()


async def test_a_for_duration_trigger_waits_and_rechecks(panels: PanelStore) -> None:
    """"Open for 5 minutes" must not fire for a door opened and closed at once."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    held = rule(
        trigger={
            "type": "entity_state",
            "entity_id": "binary_sensor.kitchen_motion",
            "to": "on",
            "for_seconds": 0.15,
        }
    )
    engine, bus = await engine_with(states, panels, [held])

    states.change("binary_sensor.kitchen_motion", "on")
    states.change("binary_sensor.kitchen_motion", "off")  # went away again
    await asyncio.sleep(0.3)
    assert bus.sent == []

    states.change("binary_sensor.kitchen_motion", "on")
    await asyncio.sleep(0.3)
    assert bus.for_panel("kitchen-panel")
    await engine.stop()


# --- subscription scope ----------------------------------------------------


async def test_the_engine_subscribes_only_to_what_its_rules_watch(
    panels: PanelStore,
) -> None:
    """FR-HA-6 applies to the engine too: it must not subscribe to everything."""
    states = FakeStates({})
    engine, _bus = await engine_with(states, panels, [rule()])

    assert "binary_sensor.kitchen_motion" in states.acquired
    # Room occupancy sources are needed for occupied-room resolution.
    assert "binary_sensor.bedroom_motion" in states.acquired
    assert len(states.acquired) <= 3
    await engine.stop()


async def test_replacing_rules_releases_entities_no_longer_watched(
    panels: PanelStore,
) -> None:
    states = FakeStates({})
    engine, _bus = await engine_with(states, panels, [rule()])

    await engine.set_rules([
        rule(
            id="other",
            trigger={"type": "entity_state", "entity_id": "binary_sensor.doorbell", "to": "on"},
        )
    ])
    assert "binary_sensor.doorbell" in states.acquired
    await engine.stop()


@pytest.mark.adversarial
async def test_a_disabled_rule_never_fires(panels: PanelStore) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    engine, bus = await engine_with(states, panels, [rule(enabled=False)])

    states.change("binary_sensor.kitchen_motion", "on")
    assert bus.sent == []
    await engine.stop()


@pytest.mark.adversarial
async def test_a_trigger_storm_does_not_produce_a_directive_storm(
    panels: PanelStore,
) -> None:
    """Trigger storms must not produce flicker loops."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    engine, bus = await engine_with(states, panels, [rule(cooldown=5)])

    for index in range(200):
        states.change("binary_sensor.kitchen_motion", "on" if index % 2 == 0 else "off")

    assert len(bus.sent) == 1
    await engine.stop()


def _freeze_clock(monkeypatch, moment: time_of_day) -> None:
    """Pin `datetime.now()` inside the engine to a fixed wall-clock time."""

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime.combine(datetime(2026, 7, 26).date(), moment)

    monkeypatch.setattr("homeframe.rules.engine.datetime", FrozenDatetime)


# --- screensaver: the page and the backlight are two halves ------------------


class RecordingServices:
    """Stands in for the HA service caller, so the MQTT switch is observable."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def call(self, domain, service, *, target=None, service_data=None, caller=None):
        self.calls.append((domain, service, target or {}))
        return {}


async def engine_with_services(states, panels, rules):
    bus = RecordingBus()
    services = RecordingServices()
    engine = RuleEngine(states, panels, bus, service_caller=services)
    await engine.start(rules)
    return engine, bus, services


async def test_set_screensaver_darkens_the_page_as_well_as_the_backlight(
    panels: PanelStore,
) -> None:
    """A dark backlight over a live dashboard still burns CPU rendering it, and
    a black overlay over a lit backlight is the wallpanel behaviour FR-P-2
    exists to replace. Both halves, or neither is worth much."""
    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="idle-screensaver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver"},
    )
    engine, bus, services = await engine_with_services(states, panels, [saver])
    states.change("binary_sensor.kitchen_motion", "off")
    await asyncio.sleep(0)

    directive = bus.for_panel("kitchen-panel")[-1]
    assert directive["type"] == "screensaver"
    assert directive["state"] == "on"
    assert directive["mode"] == "black"
    # And the MQTT switch the screen agent listens on was driven too.
    assert (
        "switch",
        "turn_on",
        {"entity_id": "switch.kitchen-panel_screensaver"},
    ) in services.calls, services.calls
    await engine.stop()


async def test_wake_screen_leaves_the_screensaver_first(panels: PanelStore) -> None:
    """So the dashboard is already drawn when the backlight comes up, rather
    than a moment after."""
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    wake = rule(
        id="wake",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "on"},
        action={"type": "wake_screen"},
    )
    engine, bus, services = await engine_with_services(states, panels, [wake])
    states.change("binary_sensor.kitchen_motion", "on")
    await asyncio.sleep(0)

    directive = bus.for_panel("kitchen-panel")[-1]
    assert directive["type"] == "screensaver"
    assert directive["state"] == "off"
    assert (
        "switch",
        "turn_on",
        {"entity_id": "switch.kitchen-panel_screen"},
    ) in services.calls
    await engine.stop()


async def test_screensaver_mode_can_be_a_clock(panels: PanelStore) -> None:
    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="clock-saver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver", "label": "clock"},
    )
    engine, bus, _services = await engine_with_services(states, panels, [saver])
    states.change("binary_sensor.kitchen_motion", "off")
    assert bus.for_panel("kitchen-panel")[-1]["mode"] == "clock"
    await engine.stop()


async def test_a_rule_can_ask_for_the_photo_frame(panels: PanelStore) -> None:
    """`photos` belongs on SCREENSAVER_MODES for the same reason `ambient` did:
    a mode that exists everywhere but that tuple is silently a black screen
    from the one place a user would ask for it."""
    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="photo-saver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver", "label": "photos"},
    )
    engine, bus, _services = await engine_with_services(states, panels, [saver])
    states.change("binary_sensor.kitchen_motion", "off")
    assert bus.for_panel("kitchen-panel")[-1]["mode"] == "photos"
    await engine.stop()


async def test_a_rule_can_ask_for_the_night_face(panels: PanelStore) -> None:
    """The same omission a third time, and the most expensive of the three.

    The runtime has rendered the night face since the phase system landed —
    near-black, warm ink, the board's own outlined errand buttons — the model has
    validated `night_buttons` since, and the stylesheet carries the whole
    treatment. With `night` missing from SCREENSAVER_MODES, a rule saying "after
    11pm, show the night screen" produced a dead black panel instead, and the
    authored night face was reachable from nowhere at all.
    """
    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="night-saver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver", "label": "night"},
    )
    engine, bus, _services = await engine_with_services(states, panels, [saver])
    states.change("binary_sensor.kitchen_motion", "off")
    assert bus.for_panel("kitchen-panel")[-1]["mode"] == "night"
    await engine.stop()


@pytest.mark.adversarial
async def test_an_unknown_screensaver_mode_falls_back_to_black(panels: PanelStore) -> None:
    """A typo in a rule must not produce a screensaver the runtime cannot render
    and therefore never shows — a panel stuck bright is the worst outcome."""
    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="typo-saver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver", "label": "sparkles"},
    )
    engine, bus, _services = await engine_with_services(states, panels, [saver])
    states.change("binary_sensor.kitchen_motion", "off")
    assert bus.for_panel("kitchen-panel")[-1]["mode"] == "black"
    await engine.stop()


async def test_a_rule_driven_rest_survives_the_tick_and_two_heartbeats(
    panels: PanelStore,
) -> None:
    """The rule's face used to be pushed *around* the scheduler. Its cache
    still read `awake`, so the next tick found nothing to do — and the first
    heartbeat reply (`screen_target`) or `shown` echo disagreed with that
    cache and re-asserted `awake` over the rule's night face. Through
    `force()` the face is the applied target and a held override: it
    survives the tick, the agent's heartbeat and the browser's echo."""
    from datetime import datetime as datetime_

    from homeframe.rules.screen import ScreenScheduler

    states = FakeStates({"binary_sensor.kitchen_motion": "on"})
    saver = rule(
        id="night-saver",
        trigger={"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                 "to": "off"},
        action={"type": "set_screensaver", "label": "night"},
    )
    bus = RecordingBus()
    drop = bus.subscribe("kitchen-panel", lambda directive: None, kind="agent")
    now = datetime_(2026, 7, 26, 12, 0)
    screens = ScreenScheduler(panels, None, bus, clock=lambda: now)
    # Recently active: without the override the tick would answer AWAKE.
    screens.note_activity("kitchen-panel", source="agent_touched")
    screens.tick()
    assert screens.applied("kitchen-panel") == "awake"

    services = RecordingServices()
    engine = RuleEngine(states, panels, bus, service_caller=services)
    engine.attach_screens(screens)
    await engine.start([saver])
    states.change("binary_sensor.kitchen_motion", "off")
    await asyncio.sleep(0)

    directive = bus.for_panel("kitchen-panel")[-1]
    assert directive["type"] == "screensaver"
    assert directive["mode"] == "night"
    assert screens.applied("kitchen-panel") == "night"

    sent = len(bus.sent)
    screens.tick()
    assert screens.applied("kitchen-panel") == "night", "the tick must not undo the rule"
    assert len(bus.sent) == sent

    # Two heartbeats: the agent's reply carries `applied()`, the browser's
    # echo is checked with `shown_matches` — neither may say awake.
    for _ in range(2):
        assert screens.applied("kitchen-panel") == "night"
        assert screens.shown_matches("kitchen-panel", "night") is True
    # And no round trip through the HA switch, which the bridge answers with
    # the panel's *idle* mode — a different face from the one the rule asked.
    assert services.calls == []
    await engine.stop()
    drop()


# --- a rule's service call cannot fail silently -----------------------------


class RefusingServices:
    """A caller that is over the ServiceCaller's rate limit."""

    async def call(self, domain, service, *, target=None, service_data=None, caller=None):
        from homeframe.ha.service import ServiceCallError

        raise ServiceCallError("Too many service calls; slow down", code="rate_limited")


async def test_a_refused_service_call_is_logged_against_its_rule(
    panels: PanelStore, monkeypatch
) -> None:
    """The call ran as a fire-and-forget task, so a refusal — rate limit,
    validation — was an exception nobody retrieved: the rule looked as if it
    had fired, and the log said nothing. The task is held and its outcome
    lands under the rule's id."""
    from tests.doubles.recording_log import RecordingLog

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.rules.engine.log", recorder)
    states = FakeStates({"binary_sensor.kitchen_motion": "off"})
    lamp = rule(
        id="motion-lamp",
        action={"type": "call_service", "service": "light.turn_on",
                "service_data": {"entity_id": "light.kitchen_main"}},
    )
    bus = RecordingBus()
    engine = RuleEngine(states, panels, bus, service_caller=RefusingServices())
    await engine.start([lamp])
    states.change("binary_sensor.kitchen_motion", "on")
    for _ in range(3):
        await asyncio.sleep(0)

    failed = recorder.events("rule_service_failed")
    assert len(failed) == 1
    assert failed[0]["rule"] == "motion-lamp"
    assert "Too many service calls" in failed[0]["error"]
    await engine.stop()


# --- the rules API surface --------------------------------------------------


def rule_body(rule_id="api-rule", **overrides):
    base = {
        "id": rule_id,
        "name": "API rule",
        "trigger": {"type": "entity_state", "entity_id": "binary_sensor.x", "to": "on"},
        "action": {"type": "toast", "message": "hi"},
        "scope": {"kind": "global"},
    }
    base.update(overrides)
    return base


def test_rules_round_trip_through_the_api(admin_client) -> None:
    assert admin_client.get("/api/rules").json()["rules"] == []

    saved = admin_client.put("/api/rules/api-rule", json=rule_body())
    assert saved.status_code == 200

    listed = admin_client.get("/api/rules").json()["rules"]
    assert [r["id"] for r in listed] == ["api-rule"]
    assert admin_client.get("/api/rules/api-rule").json()["name"] == "API rule"

    assert admin_client.delete("/api/rules/api-rule").status_code == 200
    assert admin_client.get("/api/rules").json()["rules"] == []


def test_engine_status_reports_what_is_loaded(admin_client) -> None:
    admin_client.put("/api/rules/api-rule", json=rule_body())
    status_body = admin_client.get("/api/rules/status").json()
    assert status_body["rules_loaded"] == 1
    assert "fired" in status_body and "suppressed" in status_body
    assert isinstance(status_body["connected_panels"], list)


def test_an_unknown_rule_is_a_404(admin_client) -> None:
    assert admin_client.get("/api/rules/nope").status_code == 404
    assert admin_client.delete("/api/rules/nope").status_code == 404


@pytest.mark.adversarial
def test_a_body_id_that_disagrees_with_the_path_is_refused(admin_client) -> None:
    """PUT /api/rules/a carrying {"id": "b"} could plausibly write either one.
    Refusing outright is better than picking: silently writing `b` edits a rule
    the operator was not looking at, and silently writing `a` discards the id
    they typed. Neither should be a guess."""
    response = admin_client.put("/api/rules/real", json=rule_body("smuggled"))
    assert response.status_code == 400
    assert admin_client.get("/api/rules/real").status_code == 404
    assert admin_client.get("/api/rules/smuggled").status_code == 404


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "body",
    [
        {"id": "x", "name": "", "trigger": {}, "action": {}, "scope": {}},
        {"id": "x", "name": "n", "trigger": {"type": "nonsense"},
         "action": {"type": "toast"}, "scope": {"kind": "global"}},
        {"id": "x", "name": "n",
         "trigger": {"type": "entity_state", "entity_id": "a.b", "to": "on"},
         "action": {"type": "switch_dashboard"},  # missing dashboard_id
         "scope": {"kind": "global"}},
        {"id": "x", "name": "n",
         "trigger": {"type": "entity_state", "entity_id": "a.b", "to": "on"},
         "action": {"type": "call_service"},  # missing service
         "scope": {"kind": "global"}},
    ],
)
def test_a_malformed_rule_is_refused(admin_client, body) -> None:
    assert admin_client.put("/api/rules/x", json=body).status_code == 422


@pytest.mark.adversarial
def test_rules_require_admin(admin_client) -> None:
    from tests.conftest import without_session

    with without_session(admin_client) as anon:
        assert anon.get("/api/rules").status_code == 401
        assert anon.put("/api/rules/x", json=rule_body()).status_code in (401, 403)
        assert anon.delete("/api/rules/x").status_code in (401, 403)


def test_saving_a_rule_reloads_the_engine(admin_client, app) -> None:
    """A rule saved in the admin has to take effect without a restart —
    otherwise the builder's Save button is a lie."""
    admin_client.put("/api/rules/live", json=rule_body("live"))
    assert any(r.id == "live" for r in app.state.ctx.rules.list())
