"""The MQTT bridge — one broker connection for every panel.

The bridge is where Home Assistant's world (MQTT topics) meets the panels'
world (the directive bus). Both directions are tested against a fake transport,
because the interesting failures are about *translation*, not about paho.
"""

from __future__ import annotations

import json

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.models.panel import Panel
from homeframe.mqtt.bridge import MqttBridge
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore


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

    def retained(self, topic):
        for candidate, _payload, retain in reversed(self.published):
            if candidate == topic:
                return retain
        return None


class RecordingBus(DirectiveBus):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def for_panel(self, panel_id):
        return [d for target, d in self.sent if target == panel_id]


@pytest.fixture
def panels(tmp_path) -> PanelStore:
    store = PanelStore(JsonStore(tmp_path / "store"))
    store.save(Panel(id="kitchen", name="Kitchen Panel", room_id="kitchen"))
    store.save(Panel(id="bedroom", name="Bedroom Panel", room_id="bedroom"))
    return store


@pytest.fixture
def bridge(panels):
    transport = FakeTransport()
    bus = RecordingBus()
    return MqttBridge(panels, bus, transport=transport), transport, bus


# --- announcing (FR-P-1) ----------------------------------------------------


def test_one_connection_announces_every_panel(bridge) -> None:
    """The headline: adding a panel never touches the broker again."""
    br, transport, _bus = bridge
    br.on_connect()

    configs = [t for t, _p, _r in transport.published if t.startswith("homeassistant/")]
    assert any("/kitchen/screen/config" in t for t in configs)
    assert any("/bedroom/screen/config" in t for t in configs)
    # Seven entities each.
    assert len(configs) == 14


def test_the_four_required_entities_appear(bridge) -> None:
    br, transport, _bus = bridge
    br.on_connect()
    unique = {
        json.loads(p)["unique_id"]
        for t, p, _r in transport.published
        if t.startswith("homeassistant/") and p
    }
    for suffix in ("screen", "brightness", "screensaver", "touch"):
        assert f"hadash_kitchen_{suffix}" in unique


def test_discovery_is_retained(bridge) -> None:
    """Without retain, every entity vanishes from HA on an HA restart."""
    br, transport, _bus = bridge
    br.on_connect()
    topic = next(t for t, _p, _r in transport.published if t.endswith("/screen/config"))
    assert transport.retained(topic) is True


def test_it_subscribes_to_each_panels_commands(bridge) -> None:
    br, transport, _bus = bridge
    br.on_connect()
    assert "hadash/kitchen/screen/set" in transport.subscribed
    assert "hadash/bedroom/screen/set" in transport.subscribed


def test_deleting_a_panel_removes_its_entities(bridge) -> None:
    """An empty retained payload is how discovery says "this device is gone".
    Without it a deleted panel leaves orphan entities in HA forever."""
    br, transport, _bus = bridge
    br.on_connect()
    br.forget("bedroom")
    tombstones = [
        (t, p) for t, p, r in transport.published
        if t.startswith("homeassistant/") and "/bedroom/" in t and p == "" and r
    ]
    # Every entity announce can publish — screen, brightness, screensaver,
    # touch, status, screen mode, reload, and a tablet's battery, plugged in
    # and battery temperature, who is looking (the viewer) and its motion
    # sensor, charging and illuminance, and a Pi's Restart screen button:
    # clearing one never announced costs nothing.
    assert len(tombstones) == 17
    assert ("homeassistant/sensor/bedroom/viewer/config", "") in tombstones


# --- HA -> panel ------------------------------------------------------------


def test_screen_off_becomes_both_halves_of_a_blackout(bridge) -> None:
    """One directive stops the page rendering, the other cuts the display.
    Sending only one gives half a blackout — a lit backlight over a black page
    is the wallpanel behavior FR-P-2 replaces."""
    br, _transport, bus = bridge
    br.on_message("hadash/kitchen/screen/set", "OFF")

    kinds = [d["type"] for d in bus.for_panel("kitchen")]
    assert "screensaver" in kinds
    assert "screen_power" in kinds
    power = next(d for d in bus.for_panel("kitchen") if d["type"] == "screen_power")
    assert power["on"] is False


def test_screen_on_wakes_and_leaves_the_screensaver(bridge) -> None:
    br, _transport, bus = bridge
    br.on_message("hadash/kitchen/screen/set", "ON")
    saver = next(d for d in bus.for_panel("kitchen") if d["type"] == "screensaver")
    assert saver["state"] == "off"


def test_brightness_reaches_the_right_panel(bridge) -> None:
    br, _transport, bus = bridge
    br.on_message("hadash/bedroom/brightness/set", "40")
    assert bus.for_panel("bedroom")[-1] == {"type": "brightness", "percent": 40}
    assert bus.for_panel("kitchen") == []


def test_a_screen_on_a_usb_port_gets_a_restart_button_that_cycles_it(bridge, panels) -> None:
    br, transport, bus = bridge
    panels.save(Panel(id="desk", name="Desk", room_id="office", screen_usb_port="1-1.2"))
    br.on_connect()
    configs = {t: p for t, p, _r in transport.published if t.startswith("homeassistant/button/")}
    assert "homeassistant/button/desk/restart_screen/config" in configs
    assert "homeassistant/button/kitchen/restart_screen/config" not in configs  # no port, no button
    br.on_message("hadash/desk/restart_screen/set", "PRESS")
    assert bus.for_panel("desk")[-1] == {"type": "screen_cycle", "port": "1-1.2"}
    # A press for a screen with no port does nothing.
    br.on_message("hadash/kitchen/restart_screen/set", "PRESS")
    assert not any(d["type"] == "screen_cycle" for d in bus.for_panel("kitchen"))


def test_reload_and_screensaver_commands(bridge) -> None:
    br, _transport, bus = bridge
    br.on_message("hadash/kitchen/reload/set", "PRESS")
    assert bus.for_panel("kitchen")[-1]["type"] == "reload"
    br.on_message("hadash/kitchen/screensaver/set", "ON")
    assert bus.for_panel("kitchen")[-1]["state"] == "on"


def test_the_switch_shows_the_panels_own_resting_face(bridge, panels) -> None:
    """The HA switch and going idle must land on the same screen.

    Found by driving this switch at the desk: it published ON, the page went
    flat black, and that panel is configured `idle_mode: ambient`. So the
    screensaver switch and simply letting the panel go idle produced two
    different screens — one with the clock, the weather, who is home and what
    is next, and one with nothing at all.

    `rules/screen.py` has always sent `policy.idle_mode` down the timeout path;
    this is the same question asked through a different door.
    """
    br, _transport, bus = bridge
    panel = panels.get("kitchen")
    panel.screen.idle_mode = "ambient"
    panel.screen.idle_appearance = "dark"
    panels.save(panel)

    br.on_message("hadash/kitchen/screensaver/set", "ON")
    sent = bus.for_panel("kitchen")[-1]
    assert sent["mode"] == "ambient", "the switch fell back to the black default"
    assert sent["appearance"] == "dark"


def test_a_photo_frame_panel_gets_its_photos_from_the_switch_too(bridge, panels) -> None:
    # Not hardcoded to "ambient": the kitchen and the tablet rest on photos.
    br, _transport, bus = bridge
    panel = panels.get("kitchen")
    panel.screen.idle_mode = "photos"
    panels.save(panel)

    br.on_message("hadash/kitchen/screensaver/set", "ON")
    assert bus.for_panel("kitchen")[-1]["mode"] == "photos"


def test_the_screen_switch_goes_through_the_scheduler_when_one_is_attached(
    bridge, panels
) -> None:
    """An HA automation's screen-off used to go around the scheduler.

    `_applied` still read `awake`, so the next tick saw nothing to do and a
    *touch* short-circuited on "no change" — a dark panel the server believed
    awake, whose one gesture emitted nothing. Routed through the scheduler,
    the command is recorded, holds against the tick, and a tap still wins.
    """
    from homeframe.rules.screen import ScreenScheduler

    br, _transport, bus = bridge
    screens = ScreenScheduler(panels, None, bus)
    br.attach_screens(screens)

    br.on_message("hadash/kitchen/screen/set", "OFF")
    kinds = [d["type"] for d in bus.for_panel("kitchen")]
    assert "screensaver" in kinds
    assert "screen_power" in kinds
    assert screens.applied("kitchen") == "off"
    # And it *holds*: the tick's recomputation honors the override rather
    # than reverting the automation's screen-off five seconds later.
    assert screens.desired_state(panels.get("kitchen")) == "off"

    # The gesture the bypass broke — as the agent reports it (`touched=true`),
    # which is the only path a tap has ever actually taken.
    screens.note_activity("kitchen", source="agent_touched")
    screens.tick()
    powers = [d for d in bus.for_panel("kitchen") if d["type"] == "screen_power"]
    assert powers[-1]["on"] is True


def test_the_screensaver_switch_records_its_face_in_the_scheduler(
    bridge, panels
) -> None:
    # Same door, same cache: the switch's resting face must be the applied
    # target, or the scheduler re-asserts over it on the next transition.
    from homeframe.rules.screen import ScreenScheduler

    br, _transport, bus = bridge
    panel = panels.get("kitchen")
    panel.screen.idle_mode = "ambient"
    panels.save(panel)
    screens = ScreenScheduler(panels, None, bus)
    br.attach_screens(screens)

    br.on_message("hadash/kitchen/screensaver/set", "ON")
    savers = [d for d in bus.for_panel("kitchen") if d["type"] == "screensaver"]
    assert savers[-1]["mode"] == "ambient"
    assert screens.applied("kitchen") == "ambient"

    br.on_message("hadash/kitchen/screensaver/set", "OFF")
    savers = [d for d in bus.for_panel("kitchen") if d["type"] == "screensaver"]
    assert savers[-1]["state"] == "off"
    assert screens.applied("kitchen") == "awake"


# --- panel -> HA ------------------------------------------------------------


def test_availability_comes_from_the_panel_not_a_last_will(bridge) -> None:
    """An MQTT last-will only knows whether the *server's* socket is up, which
    says nothing about whether the Pi in the kitchen is alive."""
    br, transport, _bus = bridge
    br.publish_availability("kitchen", True)
    assert transport.last("hadash/kitchen/availability") == "online"
    br.publish_availability("kitchen", False)
    assert transport.last("hadash/kitchen/availability") == "offline"
    assert transport.retained("hadash/kitchen/availability") is True


def test_a_touch_is_an_event_not_a_retained_state(bridge) -> None:
    """A retained "ON" would make every HA restart look like someone had just
    walked up to the panel."""
    br, transport, _bus = bridge
    br.publish_touch("kitchen")
    assert transport.last("hadash/kitchen/touch/state") == "ON"
    assert transport.retained("hadash/kitchen/touch/state") is False


# --- adversarial ------------------------------------------------------------


@pytest.mark.adversarial
def test_a_message_for_an_unknown_panel_is_ignored(bridge) -> None:
    br, _transport, bus = bridge
    br.on_message("hadash/ghost/screen/set", "OFF")
    assert bus.sent == []


@pytest.mark.adversarial
def test_a_navigate_to_a_non_http_url_is_refused_at_the_server(bridge) -> None:
    """A broker foothold must not become code running in the panel's browser.
    Refused here rather than at the panel: the panel should not have to be the
    last line of defense for something the server can reject outright."""
    br, _transport, bus = bridge
    br.on_message("hadash/kitchen/navigate/set", "javascript:alert(1)")
    br.on_message("hadash/kitchen/navigate/set", "file:///etc/shadow")
    assert bus.sent == []
    br.on_message("hadash/kitchen/navigate/set", "https://panel.lan/x")
    assert bus.for_panel("kitchen")[-1]["type"] == "navigate"


@pytest.mark.adversarial
def test_a_nonsense_brightness_is_ignored_not_fatal(bridge) -> None:
    br, _transport, bus = bridge
    br.on_message("hadash/kitchen/brightness/set", "banana")
    assert bus.sent == []


@pytest.mark.adversarial
def test_a_panel_id_cannot_escape_its_topic_space(tmp_path) -> None:
    """`+` and `#` are MQTT wildcards; an id containing one would let a panel
    subscribe to every other panel's commands."""
    store = PanelStore(JsonStore(tmp_path / "s"))
    br = MqttBridge(store, RecordingBus(), transport=FakeTransport())
    topics = br.topics_for("kitchen/#/+")
    assert "#" not in topics.base and "+" not in topics.base


@pytest.mark.adversarial
def test_publishing_without_a_transport_is_harmless(panels) -> None:
    """The broker is optional. A deployment with no MQTT at all must not crash
    every time a panel reports in."""
    br = MqttBridge(panels, RecordingBus(), transport=None)
    br.announce(panels.get("kitchen"))
    br.publish_touch("kitchen")
    br.publish_availability("kitchen", True)
    br.forget("kitchen")


def test_reconnecting_re_announces(bridge) -> None:
    """Retained discovery makes this usually redundant — but if the broker's
    retained store is cleared, entities come back without a server restart."""
    br, transport, _bus = bridge
    br.on_connect()
    first = len(transport.published)
    br.on_disconnect()
    br.on_connect()
    assert len(transport.published) > first


# --- lifecycle: the API must keep HA in step --------------------------------


def test_creating_a_panel_announces_it_immediately(admin_client) -> None:
    """"I added the panel and nothing appeared in Home Assistant" is
    indistinguishable from a broken integration. The bridge announces on
    connect, which covers a restart — a panel added while the server is already
    running needs its own trigger."""
    from tests.conftest import AdminClient  # noqa: F401

    client: AdminClient = admin_client
    app_ctx = client.raw.app.state.ctx
    transport = FakeTransport()
    app_ctx.mqtt.attach(transport)

    client.post("/api/panels", json={"id": "hall", "name": "Hall"})

    configs = [t for t, _p, _r in transport.published if t.startswith("homeassistant/")]
    assert any("/hall/screen/config" in t for t in configs)


def test_deleting_a_panel_through_the_api_tombstones_it(admin_client) -> None:
    client = admin_client
    app_ctx = client.raw.app.state.ctx
    client.post("/api/panels", json={"id": "spare", "name": "Spare"})

    transport = FakeTransport()
    app_ctx.mqtt.attach(transport)
    client.delete("/api/panels/spare")

    tombstones = [
        t for t, p, r in transport.published
        if t.startswith("homeassistant/") and "/spare/" in t and p == "" and r
    ]
    # Every entity announce can publish — screen, brightness, screensaver,
    # touch, status, screen mode, reload, and a tablet's battery, plugged in
    # and battery temperature, who is looking (the viewer), its motion
    # sensor, charging and illuminance: clearing one never announced costs
    # nothing.
    assert len(tombstones) == 17
    assert "homeassistant/sensor/spare/viewer/config" in tombstones


def test_renaming_a_panel_re_announces_it(admin_client) -> None:
    """A rename should show up in HA as a rename, not leave the device card
    saying the old thing until someone notices."""
    client = admin_client
    app_ctx = client.raw.app.state.ctx
    client.post("/api/panels", json={"id": "study", "name": "Study"})

    transport = FakeTransport()
    app_ctx.mqtt.attach(transport)
    client.patch("/api/panels/study", json={"name": "Study Panel"})

    payloads = [
        json.loads(p) for t, p, _r in transport.published
        if t.startswith("homeassistant/") and "/study/" in t and p
    ]
    assert payloads and all(pl["device"]["name"] == "Study Panel" for pl in payloads)


def test_the_screen_mode_home_assistant_reads_is_the_schedulers(bridge, panels) -> None:
    """Night has one owner: the scheduler decides, the bridge reports it, and
    Home Assistant reads `sensor.<panel>_screen_mode` instead of deciding
    again from the clock."""
    from homeframe.rules.screen import ScreenScheduler

    br, transport, bus = bridge
    screens = ScreenScheduler(panels, None, bus)
    br.attach_screens(screens)
    assert screens.on_target == br.publish_screen_mode
    bus.subscribe("kitchen", lambda directive: None, kind="agent")
    screens._apply(panels.get("kitchen"), "ambient", reason="idle")
    assert transport.last("hadash/kitchen/screen_mode/state") == "ambient"
    assert transport.retained("hadash/kitchen/screen_mode/state")
    assert json.loads(transport.last("hadash/kitchen/screen_mode/attributes")) == {
        "night": False,
        "reason": "idle",
    }



# --- a tablet's battery -------------------------------------------------------


def test_a_tablet_gets_battery_entities_and_a_pi_does_not(bridge, panels) -> None:
    from homeframe.models.panel import AndroidHealth

    panels.save(Panel(id="hall", name="Hall Tablet",
                      android=AndroidHealth(battery=83, plugged=True, battery_temp_c=23.2)))
    br, transport, _bus = bridge
    br.on_connect()

    configs = {t for t, p, _r in transport.published if t.startswith("homeassistant/") and p}
    assert "homeassistant/sensor/hall/battery/config" in configs
    assert "homeassistant/binary_sensor/hall/plugged_in/config" in configs
    assert "homeassistant/sensor/hall/battery_temperature/config" in configs
    assert not any("/kitchen/battery" in t for t in configs)

    assert transport.last("hadash/hall/battery/state") == "83"
    assert transport.last("hadash/hall/plugged_in/state") == "ON"
    assert transport.last("hadash/hall/battery_temperature/state") == "23.2"
    assert transport.retained("hadash/hall/battery/state") is True
    # Announced once per connection, not again from its own state publish.
    assert (
        sum(1 for t, *_ in transport.published if t == "homeassistant/sensor/hall/battery/config")
        == 1
    )


def test_a_panel_that_becomes_a_tablet_is_announced_with_its_battery(bridge, panels) -> None:
    from homeframe.models.panel import AndroidHealth

    br, transport, _bus = bridge
    br.on_connect()
    assert not any("/kitchen/battery/config" in t for t, *_ in transport.published)

    tablet = panels.get("kitchen").model_copy(
        update={"android": AndroidHealth(battery=50, plugged=False)}
    )
    br.publish_state(tablet)
    assert any(t == "homeassistant/sensor/kitchen/battery/config" for t, *_ in transport.published)
    assert transport.last("hadash/kitchen/plugged_in/state") == "OFF"


# --- a tablet's charging and light level (#85) ------------------------------------------


def test_a_tablet_that_says_so_gets_charging_and_illuminance(bridge, panels) -> None:
    from homeframe.models.panel import AndroidHealth

    panels.save(Panel(id="hall", name="Hall Tablet",
                      android=AndroidHealth(battery=83, plugged=True, charging=False,
                                            light_lux=42.4)))
    # A tablet with no light sensor, from an app that does not say "charging".
    panels.save(Panel(id="den", name="Den Tablet", android=AndroidHealth(battery=50)))
    br, transport, _bus = bridge
    br.on_connect()

    charging = json.loads(transport.last("homeassistant/binary_sensor/hall/charging/config"))
    assert charging["device_class"] == "battery_charging"
    assert charging["object_id"] == "hall_charging"
    assert charging["device"]["identifiers"] == ["hadash_hall"]
    light = json.loads(transport.last("homeassistant/sensor/hall/illuminance/config"))
    assert (light["device_class"], light["unit_of_measurement"]) == ("illuminance", "lx")
    assert light["state_class"] == "measurement"
    assert light["availability_topic"] == "hadash/hall/availability"
    assert transport.last("hadash/hall/charging/state") == "OFF"
    assert transport.last("hadash/hall/illuminance/state") == "42"
    assert transport.retained("hadash/hall/illuminance/state") is True
    for other in ("den", "kitchen"):
        assert transport.last(f"homeassistant/binary_sensor/{other}/charging/config") is None
        assert transport.last(f"homeassistant/sensor/{other}/illuminance/config") is None

    # The den's first light level, on a later report, brings its entity.
    den = panels.get("den").model_copy(
        update={"android": AndroidHealth(battery=50, light_lux=3.26)}
    )
    br.publish_state(den)
    assert transport.last("homeassistant/sensor/den/illuminance/config")
    assert transport.last("hadash/den/illuminance/state") == "3.3"


def test_the_light_level_is_published_when_it_moves_not_every_heartbeat(bridge, panels) -> None:
    from homeframe.models.panel import AndroidHealth

    def report(lux: float | None) -> Panel:
        return Panel(
            id="hall", name="Hall Tablet", android=AndroidHealth(battery=83, light_lux=lux)
        )

    panels.save(report(100.0))
    br, transport, _bus = bridge
    br.on_connect()

    def said() -> list[str]:
        return [p for t, p, _r in transport.published if t == "hadash/hall/illuminance/state"]

    assert said() == ["100"]
    # A light sensor never reads the same twice: a few lux either way is not news.
    for lux in (104.0, 97.5, 110.0, 91.0):
        br.publish_state(report(lux))
    assert said() == ["100"]
    br.publish_state(report(130.0))
    assert said() == ["100", "130"]
    # Behind something else the tablet reports no level: nothing is published,
    # and the entity and its discovery stay.
    configs = sum(1 for t, *_ in transport.published
                  if t == "homeassistant/sensor/hall/illuminance/config")
    br.publish_state(report(None))
    assert said() == ["100", "130"]
    br.announce(report(None))
    assert (
        sum(1 for t, p, _r in transport.published
            if t == "homeassistant/sensor/hall/illuminance/config" and p) == configs + 1
    )
    # In a dark room two lux is the least that counts.
    br.publish_state(report(1.0))
    br.publish_state(report(2.5))
    br.publish_state(report(3.2))
    assert said() == ["100", "130", "1.0", "3.2"]


# --- a tablet's motion sensor ----------------------------------------------------------


def test_a_tablet_whose_camera_looks_gets_a_motion_sensor(bridge, panels) -> None:
    from homeframe.models.panel import AndroidHealth, CameraStream, TabletDisplay

    panels.save(Panel(id="hall", name="Hall Tablet", android=AndroidHealth(platform="android")))
    panels.save(Panel(id="den", name="Den Tablet", android=AndroidHealth(platform="android"),
                      tablet_display=TabletDisplay(face_wake=False)))
    br, transport, _bus = bridge
    br.on_connect()

    config = json.loads(transport.last("homeassistant/binary_sensor/hall/motion/config"))
    assert config["object_id"] == "hall_motion"  # binary_sensor.hall_motion
    assert config["device_class"] == "motion"
    assert config["state_topic"] == "hadash/hall/motion/state"
    assert config["availability_topic"] == "hadash/hall/availability"
    assert config["device"]["identifiers"] == ["hadash_hall"]
    assert transport.retained("homeassistant/binary_sensor/hall/motion/config") is True
    # A Pi has no camera of the app's; a tablet with face wake off and the
    # camera off never looks, so neither reads `unknown` forever.
    assert transport.last("homeassistant/binary_sensor/kitchen/motion/config") is None
    assert transport.last("homeassistant/binary_sensor/den/motion/config") == ""

    br.publish_motion(panels.get("hall"), True)
    assert transport.last("hadash/hall/motion/state") == "ON"
    br.publish_motion(panels.get("den"), True)
    assert transport.last("hadash/den/motion/state") is None

    # The den's security camera, or its motion sensor setting, gives it one.
    den = panels.get("den").model_copy(update={"camera_stream": CameraStream(motion_sensor=True)})
    br.publish_state(den)
    assert (
        json.loads(transport.last("homeassistant/binary_sensor/den/motion/config"))["name"]
        == "Motion"
    )
    # The last motion is re-sent with a reconnect's announce, not lost.
    transport.published.clear()
    br.on_connect()
    assert transport.last("hadash/hall/motion/state") == "ON"


def test_motion_starting_is_an_event_too(bridge, panels) -> None:
    """#112: event.<tablet>_motion_detected fires once each time motion
    starts, not retained, beside the binary sensor's state."""
    from homeframe.models.panel import AndroidHealth

    panels.save(Panel(id="hall", name="Hall Tablet", android=AndroidHealth(platform="android")))
    br, transport, _bus = bridge
    br.on_connect()
    config = json.loads(transport.last("homeassistant/event/hall/motion/config"))
    assert config["object_id"] == "hall_motion_detected"
    assert config["event_types"] == ["motion"]
    assert config["state_topic"] == "hadash/hall/motion/event"
    assert config["availability_topic"] == "hadash/hall/availability"
    assert transport.last("homeassistant/event/kitchen/motion/config") is None

    def events() -> list[str]:
        return [p for t, p, _r in transport.published if t == "hadash/hall/motion/event"]

    assert events() == [], "nothing at the announce: a restart is nobody arriving"
    hall = panels.get("hall")
    br.publish_motion(hall, True)
    assert [json.loads(p) for p in events()] == [{"event_type": "motion"}]
    assert transport.retained("hadash/hall/motion/event") is False
    br.publish_motion(hall, True)
    assert len(events()) == 1, "still moving: no second event"
    br.publish_motion(hall, False)
    assert len(events()) == 1
    # Motion that began between two reports, the app's own word lost.
    br.publish_state(hall.model_copy(
        update={"android": AndroidHealth(platform="android", motion=True)}))
    assert len(events()) == 2
    br.publish_state(hall.model_copy(
        update={"android": AndroidHealth(platform="android", motion=True)}))
    assert len(events()) == 2


def test_when_motion_began_is_kept_for_the_integration(panels) -> None:
    """#247: the integration polls, so it is told when motion last began; a
    time that changed is one more motion. With or without a broker."""
    from homeframe.models.panel import AndroidHealth

    panels.save(Panel(id="hall", name="Hall Tablet", android=AndroidHealth(platform="android")))
    br = MqttBridge(panels, RecordingBus())
    hall = panels.get("hall")
    assert br.motion_started(hall) is None
    # Already moving when the server first hears of it: nobody arrived.
    br.publish_state(hall.model_copy(
        update={"android": AndroidHealth(platform="android", motion=True)}))
    assert br.motion_started(hall) is None
    br.publish_motion(hall, False)
    br.publish_motion(hall, True)
    first = br.motion_started(hall)
    assert first
    br.publish_motion(hall, True)
    assert br.motion_started(hall) == first, "still moving: the same motion"
    # A Pi never looks.
    br.publish_motion(panels.get("kitchen"), True)
    assert br.motion_started(panels.get("kitchen")) is None
    br.forget("hall")
    assert br.motion_started(hall) is None


def test_proximity_chatter_is_not_passed_on(bridge, panels, monkeypatch) -> None:
    """#247: the same value again is not published, and a sensor that flickers
    is a few messages, not one per flicker; the report puts the entity right."""
    from homeframe.models.panel import AndroidHealth
    from homeframe.mqtt import bridge as module

    clock = [1000.0]
    monkeypatch.setattr(module, "_monotonic", lambda: clock[0])
    panels.save(Panel(id="hall", name="Hall Tablet", android=AndroidHealth(platform="android")))
    br, transport, _bus = bridge
    br.on_connect()
    hall = panels.get("hall")

    def states() -> list[str]:
        return [p for t, p, _r in transport.published if t == "hadash/hall/proximity/state"]

    assert br.publish_proximity(hall, True) is True
    assert states() == ["ON"]
    # Said again: nothing new, nothing published.
    assert br.publish_proximity(hall, True) is False
    assert states() == ["ON"]
    # A hand that comes and goes is passed on at once, each change.
    assert br.publish_proximity(hall, False) is True
    assert br.publish_proximity(hall, True) is True
    assert states() == ["ON", "OFF", "ON"]
    # A sensor flickering at its threshold: the burst, then no more.
    passed = [br.publish_proximity(hall, index % 2 == 1) for index in range(40)]
    assert sum(passed) == module.PROXIMITY_BURST - 3
    assert len(states()) == module.PROXIMITY_BURST
    # What was kept is the last word all the same, and the report publishes it.
    assert br.proximity(hall) is True
    assert states()[-1] == "OFF"
    br.publish_state(hall.model_copy(
        update={"android": AndroidHealth(platform="android", proximity=True)}))
    assert states()[-1] == "ON"
    # One more change may pass every little while; a quiet spell fills it up.
    clock[0] += module.PROXIMITY_REFILL_S
    assert br.publish_proximity(hall, False) is True
    assert br.publish_proximity(hall, True) is False
    clock[0] += module.PROXIMITY_REFILL_S * module.PROXIMITY_BURST
    assert [br.publish_proximity(hall, value) for value in (False, True, False)] == [True] * 3
    # Another tablet has its own count.
    panels.save(Panel(id="den", name="Den Tablet", android=AndroidHealth(platform="android")))
    assert br.publish_proximity(panels.get("den"), True) is True


def test_a_tablet_that_reads_proximity_gets_a_proximity_sensor(bridge, panels) -> None:
    """#112: binary_sensor.<tablet>_proximity, once the app has said what its
    proximity sensor reads; at once on a change, and kept while it says nothing."""
    from homeframe.models.panel import AndroidHealth

    panels.save(Panel(id="hall", name="Hall Tablet", android=AndroidHealth(platform="android")))
    br, transport, _bus = bridge
    br.on_connect()
    topic = "homeassistant/binary_sensor/hall/proximity/config"
    assert transport.last(topic) is None, "no proximity sensor, no entity"
    hall = panels.get("hall")
    assert br.proximity(hall) is None

    br.publish_proximity(hall, True)
    config = json.loads(transport.last(topic))
    assert (config["object_id"], config["device_class"]) == ("hall_proximity", "occupancy")
    assert config["state_topic"] == "hadash/hall/proximity/state"
    assert transport.last("hadash/hall/proximity/state") == "ON"
    assert transport.retained("hadash/hall/proximity/state") is True
    assert br.proximity(hall) is True
    br.publish_proximity(hall, False)
    assert transport.last("hadash/hall/proximity/state") == "OFF"
    # The report's value is heard too; a report that says nothing keeps the last.
    br.publish_state(hall.model_copy(
        update={"android": AndroidHealth(platform="android", proximity=True)}))
    assert transport.last("hadash/hall/proximity/state") == "ON"
    br.publish_state(hall)
    assert transport.last("hadash/hall/proximity/state") == "ON"
    # A Pi never has one.
    br.publish_proximity(panels.get("kitchen"), True)
    assert transport.last("homeassistant/binary_sensor/kitchen/proximity/config") is None
    # Removed with the screen.
    br.forget("hall")
    assert transport.last(topic) == ""
    assert transport.last("homeassistant/event/hall/motion/config") == ""


def test_the_screen_switch_says_when_a_night_on_is_held(bridge, panels) -> None:
    """#104: an "on" from the switch at night holds, and the switch's
    attributes say until when; a restart (no hold) says not held."""
    from datetime import datetime

    from homeframe.models.panel import ScreenPolicy
    from homeframe.rules.screen import ScreenScheduler

    panels.save(Panel(id="frame", name="Frame", screen=ScreenPolicy(
        night_start="22:00", night_end="07:00", night_idle_seconds=0,
    )))
    br, transport, bus = bridge
    screens = ScreenScheduler(
        panels, None, bus, clock=lambda: datetime.fromisoformat("2026-07-26 23:30:00")
    )
    br.attach_screens(screens)
    br.on_connect()
    assert json.loads(transport.last("hadash/frame/screen/attributes")) == {
        "held": False, "held_until": None,
    }
    configs = {t: json.loads(p) for t, p, _r in transport.published
               if t.startswith("homeassistant/") and p}
    switch = configs["homeassistant/switch/frame/screen/config"]
    assert switch["json_attributes_topic"] == "hadash/frame/screen/attributes"

    br.on_message("hadash/frame/screen/set", "ON")
    assert json.loads(transport.last("hadash/frame/screen/attributes")) == {
        "held": True, "held_until": "2026-07-27T00:30:00",
    }
    assert transport.retained("hadash/frame/screen/attributes")
    assert screens.desired_state(panels.get("frame")) == "awake"
