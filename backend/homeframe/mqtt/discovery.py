"""MQTT discovery payloads — FR-P-1, published by the *server*.

Moved here from the Pi agent. One broker connection for the whole system
announces the entities for every panel, which is the same argument FR-HA-2
makes about the Home Assistant WebSocket: N panels must not mean N upstream
connections, and a per-panel credential that every panel could use to read
every other panel's traffic was isolation in name only.

Everything here is data. The transport is in `client.py`, so the exact bytes HA
receives can be asserted without a broker — and the payload is the part that is
easy to get subtly wrong and hard to debug, because HA's failure mode for a bad
discovery message is an entity that simply never appears.
"""

from __future__ import annotations

from typing import Any

DISCOVERY_PREFIX = "homeassistant"
DEFAULT_PREFIX = "hadash"

MODEL = "Homeframe panel"
MANUFACTURER = "Homeframe"


def slugify(value: str) -> str:
    """HA object ids allow [a-z0-9_]; anything else becomes an underscore.

    Also the sanitizer that keeps a panel id out of MQTT's topic wildcards: an
    id containing `+` or `#` would otherwise let one panel subscribe to every
    other panel's commands.
    """
    cleaned = "".join(char if char.isalnum() else "_" for char in value.lower())
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_") or "panel"


class Topics:
    """Every topic for one panel, derived from its id in exactly one place."""

    def __init__(self, panel_id: str, prefix: str = DEFAULT_PREFIX) -> None:
        self.panel = slugify(panel_id)
        self.base = f"{slugify(prefix)}/{self.panel}"
        self.availability = f"{self.base}/availability"
        self.screen_state = f"{self.base}/screen/state"
        self.screen_command = f"{self.base}/screen/set"
        # A person's "on" held through the night window (#104): held, until.
        self.screen_attributes = f"{self.base}/screen/attributes"
        self.brightness_state = f"{self.base}/brightness/state"
        self.brightness_command = f"{self.base}/brightness/set"
        self.screensaver_state = f"{self.base}/screensaver/state"
        self.screensaver_command = f"{self.base}/screensaver/set"
        self.touch_state = f"{self.base}/touch/state"
        self.navigate_command = f"{self.base}/navigate/set"
        self.reload_command = f"{self.base}/reload/set"
        # A Pi whose screen is powered from its USB port: cycle that port.
        self.restart_screen_command = f"{self.base}/restart_screen/set"
        self.attributes = f"{self.base}/attributes"
        self.status_state = f"{self.base}/status/state"
        self.screen_mode_state = f"{self.base}/screen_mode/state"
        self.screen_mode_attributes = f"{self.base}/screen_mode/attributes"
        # A tablet's battery (the Homeframe app's report, or Fully's).
        self.battery_state = f"{self.base}/battery/state"
        self.plugged_state = f"{self.base}/plugged_in/state"
        self.battery_temp_state = f"{self.base}/battery_temperature/state"
        # Charging right now (the Homeframe app): plugged in and not charging
        # is a tablet holding at its charge limit, or a charger failing.
        self.charging_state = f"{self.base}/charging/state"
        # The room's light off the tablet's own light sensor, in lux.
        self.light_state = f"{self.base}/illuminance/state"
        # Something close to the tablet's proximity sensor (the Homeframe app).
        self.proximity_state = f"{self.base}/proximity/state"
        # Each time motion starts, as an event (not retained).
        self.motion_event = f"{self.base}/motion/event"
        # Who is looking at it (rules/looking.py): a person's name or "none".
        self.viewer_state = f"{self.base}/viewer/state"
        self.viewer_attributes = f"{self.base}/viewer/attributes"
        # Motion off a tablet's front camera (the Homeframe app).
        self.motion_state = f"{self.base}/motion/state"

    @property
    def commands(self) -> list[str]:
        return [
            self.screen_command,
            self.brightness_command,
            self.screensaver_command,
            self.navigate_command,
            self.reload_command,
            self.restart_screen_command,
        ]

    def discovery(self, component: str, suffix: str) -> str:
        return f"{DISCOVERY_PREFIX}/{component}/{self.panel}/{suffix}/config"


def device_block(panel_id: str, *, name: str, version: str, url: str | None = None) -> dict:
    block: dict[str, Any] = {
        "identifiers": [f"hadash_{slugify(panel_id)}"],
        "name": name,
        "manufacturer": MANUFACTURER,
        "model": MODEL,
        "sw_version": version,
    }
    if url:
        block["configuration_url"] = url
    return block


def battery_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """A tablet's battery entities: charge, on the charger, temperature.

    Only for a panel that has a battery, so a Pi never grows three entities
    that read `unknown` forever. Home Assistant automations that tend the
    charger or watch for a tablet going flat read these.
    """
    return [
        (
            topics.discovery("sensor", "battery"),
            {
                **common,
                "name": "Battery",
                "unique_id": f"hadash_{topics.panel}_battery",
                "object_id": f"{topics.panel}_battery",
                "state_topic": topics.battery_state,
                "device_class": "battery",
                "state_class": "measurement",
                "unit_of_measurement": "%",
            },
        ),
        (
            topics.discovery("binary_sensor", "plugged_in"),
            {
                **common,
                "name": "Plugged in",
                "unique_id": f"hadash_{topics.panel}_plugged_in",
                "object_id": f"{topics.panel}_plugged_in",
                "state_topic": topics.plugged_state,
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "plug",
            },
        ),
        (
            topics.discovery("sensor", "battery_temperature"),
            {
                **common,
                "name": "Battery temperature",
                "unique_id": f"hadash_{topics.panel}_battery_temperature",
                "object_id": f"{topics.panel}_battery_temperature",
                "state_topic": topics.battery_temp_state,
                "device_class": "temperature",
                "state_class": "measurement",
                "unit_of_measurement": "°C",
                "entity_category": "diagnostic",
            },
        ),
    ]


def charging_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """binary_sensor.<panel>_charging: the battery is taking charge right now.

    Only for a tablet whose app says so (the Homeframe app); "Plugged in" is
    the cable, this is the battery.
    """
    return [
        (
            topics.discovery("binary_sensor", "charging"),
            {
                **common,
                "name": "Charging",
                "unique_id": f"hadash_{topics.panel}_charging",
                "object_id": f"{topics.panel}_charging",
                "state_topic": topics.charging_state,
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "battery_charging",
            },
        ),
    ]


def light_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """sensor.<panel>_illuminance: the room's light as the tablet's own light
    sensor reads it (docs/TABLET-APP.md, "Sensors in Home Assistant").

    Only for a tablet that has reported a light level, so a tablet with no
    light sensor (and every Pi) does not grow an entity that never reads.
    """
    return [
        (
            topics.discovery("sensor", "illuminance"),
            {
                **common,
                "name": "Illuminance",
                "unique_id": f"hadash_{topics.panel}_illuminance",
                "object_id": f"{topics.panel}_illuminance",
                "state_topic": topics.light_state,
                "device_class": "illuminance",
                "state_class": "measurement",
                "unit_of_measurement": "lx",
            },
        ),
    ]


def viewer_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """sensor.<panel>_viewer: who Frigate's face recognition last saw at the
    screen (rules/looking.py), "none" once they have gone for a while.

    Only for a panel with a face camera set, so a screen nobody can be
    recognized at does not grow an entity that reads "none" forever.
    """
    return [
        (
            topics.discovery("sensor", "viewer"),
            {
                **common,
                "name": "Viewer",
                "unique_id": f"hadash_{topics.panel}_viewer",
                "object_id": f"{topics.panel}_viewer",
                "state_topic": topics.viewer_state,
                # person_id, score, at.
                "json_attributes_topic": topics.viewer_attributes,
                "icon": "mdi:account-eye",
            },
        ),
    ]


def motion_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """binary_sensor.<panel>_motion: movement the Homeframe app sees in its
    front camera's frames (docs/TABLET-APP.md, "Motion sensor").

    Only for a tablet whose camera is ever open (face wake, the security
    camera, or its motion sensor setting), so a tablet that never looks does
    not grow an entity that reads `unknown` forever.
    """
    return [
        (
            topics.discovery("binary_sensor", "motion"),
            {
                **common,
                "name": "Motion",
                "unique_id": f"hadash_{topics.panel}_motion",
                "object_id": f"{topics.panel}_motion",
                "state_topic": topics.motion_state,
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "motion",
            },
        ),
        # event.<panel>_motion: each time motion starts, for an automation
        # that should run once per arrival rather than read a state (#112).
        (
            topics.discovery("event", "motion"),
            {
                **common,
                "name": "Motion detected",
                "unique_id": f"hadash_{topics.panel}_motion_event",
                "object_id": f"{topics.panel}_motion_detected",
                "state_topic": topics.motion_event,
                "event_types": [MOTION_EVENT],
                "device_class": "motion",
            },
        ),
    ]


#: The one event type `event.<panel>_motion_detected` fires.
MOTION_EVENT = "motion"


def proximity_messages(topics: Topics, common: dict) -> list[tuple[str, dict]]:
    """binary_sensor.<panel>_proximity: something is close to the tablet's
    proximity sensor (a hand, a person leaning in), as the Homeframe app reads
    it while its kiosk is in front (docs/TABLET-APP.md, "Sensors in Home
    Assistant").

    Only for a tablet that has reported it, so a tablet with no proximity
    sensor does not grow an entity that never reads.
    """
    return [
        (
            topics.discovery("binary_sensor", "proximity"),
            {
                **common,
                "name": "Proximity",
                "unique_id": f"hadash_{topics.panel}_proximity",
                "object_id": f"{topics.panel}_proximity",
                "state_topic": topics.proximity_state,
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "occupancy",
            },
        ),
    ]


class PersonRoomTopics:
    """sensor.homeframe_<person>_room (where/service.py): which room a person
    is in. Not a panel's, so not under `Topics`: one entity per person, all on
    one "Homeframe" device.

    `homeframe_` leads the entity id because houses commonly already have a
    `sensor.<person>_room` template of their own (the thing this replaces), and
    a discovery payload that collided with it would get `_2` appended and be
    found by nobody.
    """

    def __init__(self, person: str, prefix: str = DEFAULT_PREFIX) -> None:
        self.person = slugify(person)
        self.base = f"{slugify(prefix)}/where/{self.person}"
        self.state = f"{self.base}/room/state"
        self.attributes = f"{self.base}/room/attributes"
        self.discovery = f"{DISCOVERY_PREFIX}/sensor/hadash_where_{self.person}/room/config"
        self.entity_id = f"sensor.homeframe_{self.person}_room"


def person_room_message(topics: PersonRoomTopics, *, name: str, version: str) -> tuple[str, dict]:
    return (
        topics.discovery,
        {
            # Device "Homeframe" + entity "<name> room" is the same entity id
            # `default_entity_id` asks for, so it lands there either way.
            "name": f"{name} room",
            "unique_id": f"hadash_where_{topics.person}_room",
            "default_entity_id": topics.entity_id,
            "state_topic": topics.state,
            # room_id, confidence, reason, since, candidate, person.
            "json_attributes_topic": topics.attributes,
            "icon": "mdi:map-marker-account",
            "device": {
                "identifiers": ["hadash_where"],
                "name": "Homeframe",
                "manufacturer": MANUFACTURER,
                "model": "Where is everyone",
                "sw_version": version,
            },
        },
    )


def discovery_messages(
    topics: Topics,
    *,
    name: str,
    version: str,
    url: str | None = None,
    battery: bool = False,
    viewer: bool = False,
    motion: bool = False,
    restart_screen: bool = False,
    charging: bool = False,
    light: bool = False,
    proximity: bool = False,
) -> list[tuple[str, dict]]:
    """(topic, payload) pairs for every entity one panel publishes."""
    device = device_block(topics.panel, name=name, version=version, url=url)
    common = {
        "device": device,
        # Without this a panel that drops off leaves its switch reading "on"
        # forever, and an automation checking `switch.bedroom_screen` believes
        # a dead panel is awake. Driven by the panel's heartbeat rather than an
        # MQTT last-will, because the server knows the panel's real liveness
        # and a broker only knows about its own socket.
        "availability_topic": topics.availability,
        "payload_available": "online",
        "payload_not_available": "offline",
    }

    optional = (
        (battery_messages(topics, common) if battery else [])
        + (viewer_messages(topics, common) if viewer else [])
        + (motion_messages(topics, common) if motion else [])
        + (charging_messages(topics, common) if charging else [])
        + (light_messages(topics, common) if light else [])
        + (proximity_messages(topics, common) if proximity else [])
    )
    messages = optional + [
        (
            topics.discovery("switch", "screen"),
            {
                **common,
                "name": "Screen",
                "unique_id": f"hadash_{topics.panel}_screen",
                "object_id": f"{topics.panel}_screen",
                "state_topic": topics.screen_state,
                "command_topic": topics.screen_command,
                # `held` and `held_until`: an "on" at night holds for an hour
                # or until the night window closes (rules/screen.py, #104).
                "json_attributes_topic": topics.screen_attributes,
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:monitor",
                # `switch`, not `light`: FR-P-3 drives this from the existing
                # sleep_state automations, which call switch.turn_off.
                "device_class": "switch",
            },
        ),
        (
            topics.discovery("number", "brightness"),
            {
                **common,
                "name": "Brightness",
                "unique_id": f"hadash_{topics.panel}_brightness",
                "object_id": f"{topics.panel}_brightness",
                "state_topic": topics.brightness_state,
                "command_topic": topics.brightness_command,
                # Minimum 1. A 0 leaves a screen that is on but invisible, and
                # the only way back would be the slider you cannot see; "off"
                # is the screen switch, which has a tap-to-wake path.
                "min": 1,
                "max": 100,
                "step": 1,
                "unit_of_measurement": "%",
                "mode": "slider",
                "icon": "mdi:brightness-6",
            },
        ),
        (
            topics.discovery("switch", "screensaver"),
            {
                **common,
                "name": "Screensaver",
                "unique_id": f"hadash_{topics.panel}_screensaver",
                "object_id": f"{topics.panel}_screensaver",
                "state_topic": topics.screensaver_state,
                "command_topic": topics.screensaver_command,
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:image-multiple",
            },
        ),
        (
            topics.discovery("binary_sensor", "touch"),
            {
                **common,
                "name": "Touch",
                "unique_id": f"hadash_{topics.panel}_touch",
                "object_id": f"{topics.panel}_touch",
                "state_topic": topics.touch_state,
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "occupancy",
                # Auto-clears, so a missed OFF cannot strand the sensor on and
                # leave a "someone is at the panel" automation running forever.
                "off_delay": 30,
            },
        ),
        (
            topics.discovery("sensor", "status"),
            {
                **common,
                "name": "Status",
                "unique_id": f"hadash_{topics.panel}_status",
                "object_id": f"{topics.panel}_status",
                "state_topic": topics.status_state,
                # Diagnostic: one word on whether the glass is right — the
                # morning check-in and any "panel is unwell" automation read
                # it (ok, no browser, page frozen, safe mode, no power control).
                "entity_category": "diagnostic",
                "icon": "mdi:monitor-dashboard",
            },
        ),
        (
            topics.discovery("sensor", "screen_mode"),
            {
                **common,
                "name": "Screen mode",
                "unique_id": f"hadash_{topics.panel}_screen_mode",
                "object_id": f"{topics.panel}_screen_mode",
                "state_topic": topics.screen_mode_state,
                # `night` and why: the screen scheduler is the one place that
                # decides a panel's mode (from sleep_state and its window), so
                # an automation that wants "is the bedroom panel in night" reads
                # it here instead of re-deriving night from the clock.
                "json_attributes_topic": topics.screen_mode_attributes,
                "icon": "mdi:theme-light-dark",
            },
        ),
        (
            topics.discovery("button", "reload"),
            {
                **common,
                "name": "Reload dashboard",
                "unique_id": f"hadash_{topics.panel}_reload",
                "object_id": f"{topics.panel}_reload",
                "command_topic": topics.reload_command,
                "icon": "mdi:refresh",
                "entity_category": "config",
            },
        ),
    ]
    if restart_screen:
        # The fix for a screen whose own controller hangs black while the Pi
        # sees it connected and every log looks healthy (the desk, 2026-11-02):
        # nothing can detect it, so the cure is one tap or one sentence away.
        messages.append((
            topics.discovery("button", "restart_screen"),
            {
                **common,
                "name": "Restart screen",
                "unique_id": f"hadash_{topics.panel}_restart_screen",
                "object_id": f"{topics.panel}_restart_screen",
                "command_topic": topics.restart_screen_command,
                "icon": "mdi:monitor-shimmer",
            },
        ))
    return messages
