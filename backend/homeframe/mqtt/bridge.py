"""The MQTT bridge — one broker connection for every panel.

Why the server holds this rather than each Pi:

- **One credential, not N.** A per-panel broker account looked like isolation,
  but with no ACLs every panel's credential could read every other panel's
  traffic and Home Assistant's entire state stream. It was a second credential
  system with the security properties of a shared one, and panels already have
  a per-panel, revocable device token (FR-SEC-2) that is genuinely scoped.
- **It is the same argument FR-HA-2 makes** about the Home Assistant
  WebSocket: N panels must not mean N upstream connections.
- **Adding a panel stops touching the broker.** Register it in the admin, run
  the installer. No `mosquitto_passwd` per screen.

The bridge owns the *translation*: HA speaks MQTT, panels speak the directive
bus. A command arriving on `hadash/<panel>/screen/set` becomes a directive down
that panel's existing WebSocket; a panel's touch or state change becomes a
publish going the other way.

Availability comes from the panel's heartbeat rather than an MQTT last-will.
A last-will only knows whether the *broker's* socket is up, which on this
design is the server's socket and says nothing about whether the Pi in the
kitchen is alive.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.panel import Panel, looking_of, utcnow_iso
from homeframe.mqtt.config import MqttConnection
from homeframe.mqtt.discovery import (
    MANUFACTURER,
    MOTION_EVENT,
    PersonRoomTopics,
    Topics,
    discovery_messages,
    person_room_message,
    slugify,
)

log = get_logger(__name__)

AGENT_VERSION = "0.2.0"

#: Proximity changes one tablet may pass on in a row, and how long until it
#: may pass on one more (`publish_proximity`). A hand that comes and goes is
#: two changes; a sensor flickering at its threshold is ten a second.
PROXIMITY_BURST = 6
PROXIMITY_REFILL_S = 2.0
#: The clock that count goes by (a test's own, there).
_monotonic = time.monotonic


def dumps(payload: Any) -> str:
    """Compact JSON — discovery payloads are large and go over a home network."""
    return json.dumps(payload, separators=(",", ":"))


class MqttBridge:
    def __init__(
        self,
        panels,
        directives,
        *,
        transport=None,
        prefix: str = "hadash",
        base_url: str | None = None,
    ) -> None:
        self._panels = panels
        self._directives = directives
        self._transport = transport
        self._prefix = prefix
        self._base_url = base_url
        self._lock = threading.Lock()
        # When a message last arrived under each topic's first segment
        # ("frigate", "hadash"): the feature detection's "Frigate's events
        # reach Homeframe" check reads it.
        self.heard: dict[str, float] = {}
        self._announced: set[str] = set()
        # Panels whose battery entities have been announced (mqtt/discovery.py).
        self._battery_announced: set[str] = set()
        # Tablets whose motion sensor has been announced, and the last motion
        # each said (the app's `/api/agent/motion`, or its report).
        self._motion_announced: set[str] = set()
        self._motion: dict[str, bool] = {}
        # Tablets whose charging and illuminance entities have been announced
        # on this connection, the tablets that have ever reported a light
        # level (a tablet reports none while its kiosk is behind something,
        # and its entity must not go for that), and the level last published
        # for each: a new one is published only when it moved (`light_moved`).
        self._charging_announced: set[str] = set()
        self._light_announced: set[str] = set()
        self._light_seen: set[str] = set()
        self._light: dict[str, float] = {}
        # Tablets whose proximity sensor has been announced, and what each
        # last said (the app's `/api/agent/proximity`, or its report). A
        # tablet in here has a proximity sensor: its entity stays while the
        # app says nothing (its kiosk behind something).
        self._proximity_announced: set[str] = set()
        self._proximity: dict[str, bool] = {}
        # How many changes each tablet may still pass on at once, and when
        # that was counted (`_proximity_allowed`): a sensor that flickers at
        # its threshold is not a message to the broker per flicker.
        self._proximity_budget: dict[str, tuple[float, float]] = {}
        # When each tablet's motion last began (this run), for the
        # integration's motion event where there is no broker.
        self._motion_began_at: dict[str, str] = {}
        # The screen scheduler, attached after construction (it is built
        # later in the context). Without it screen commands go straight on
        # the bus — which is how an HA automation's screen-off left the
        # scheduler believing the panel awake, so the next touch
        # short-circuited on "no change" and never woke it.
        self._screens = None
        self.connected = False
        # When `connected` last changed (the Integrations page's "since").
        self.since: float | None = None
        # Why the last connect could not even start (a refused socket), if it did not.
        self.connect_error: str | None = None
        # TV id -> (name, screen on?): re-announced on every (re)connect.
        self._tv_screens: dict[str, tuple[str, bool | None]] = {}
        # Panel id -> (viewer state, attributes): who is looking (rules/looking.py),
        # re-published with the panel's discovery so a reconnect keeps it.
        self._viewers: dict[str, tuple[str, dict]] = {}
        # Person slug -> (name, room state, attributes): where is everyone.
        self._person_rooms: dict[str, tuple[str, str, dict]] = {}
        # Topics that are not a panel's: key -> (filters, handler). Frigate's
        # face recognition (rules/looking.py) listens here, on the same broker
        # connection Home Assistant's commands arrive on.
        self._listeners: dict[str, tuple[tuple[str, ...], Callable[[str, str], None]]] = {}
        # Retained messages a feature outside this bridge owns (chores/publish.py):
        # key -> builder(prefix) -> [(topic, payload)], re-sent on every (re)connect.
        self._retained: dict[str, Callable[[str], list[tuple[str, str]]]] = {}

    # --- lifecycle --------------------------------------------------------

    def attach(self, transport) -> None:
        self._transport = transport

    def attach_screens(self, screens) -> None:
        self._screens = screens
        screens.on_target = self.publish_screen_mode
        screens.on_hold = self.publish_screen_hold

    def topics_for(self, panel_id: str) -> Topics:
        return Topics(panel_id, self._prefix)

    def on_connect(self) -> None:
        """Announce every panel and subscribe to their command topics.

        Runs on every (re)connect. Discovery messages are retained so this is
        usually redundant — but if the broker's retained store is cleared, or
        HA is rebuilt, the entities come back without anyone having to restart
        the server.
        """
        if not self.connected:
            self.since = time.time()
        self.connected = True
        with self._lock:
            self._announced.clear()
            self._battery_announced.clear()
            self._motion_announced.clear()
            self._charging_announced.clear()
            self._light_announced.clear()
            self._proximity_announced.clear()
        # A broker that lost its retained store gets every level again.
        self._light.clear()
        for panel in self._panels.list():
            self.announce(panel)
        for tv_id, (name, on) in list(self._tv_screens.items()):
            self._send_tv_screen(tv_id, name, on)
        for person, (name, state, attributes) in list(self._person_rooms.items()):
            self._send_person_room(person, name, state, attributes)
        for build in list(self._retained.values()):
            self._send_retained(build(self._prefix))
        if self._transport is not None:
            for topic in self._topics():
                self._transport.subscribe(topic)
        log.info("mqtt_bridge_connected", panels=len(self._panels.list()))

    def on_disconnect(self) -> None:
        if self.connected or self.since is None:
            self.since = time.time()
        self.connected = False

    # --- topics that are not a panel's ------------------------------------

    def listen(self, key: str, topics: list[str], handler: Callable[[str, str], None]) -> None:
        """Hear `topics` (MQTT filters; `+` and `#` work) on this connection.

        Under `key`, replacing whatever that key listened to before, so a
        changed Frigate topic prefix moves the subscription rather than adding
        a second one. Subscribed now when connected, and again on every
        reconnect (the session is clean). A message no listener matches falls
        through to the panels' command topics.

        Two listeners may hear the same topic — who's-looking and the camera
        rule both read Frigate's events — and each gets every message; the
        broker is asked for a topic once.
        """
        already = self._topics()
        self._listeners[key] = (tuple(topics), handler)
        if self._transport is not None and self.connected:
            for topic in topics:
                if topic not in already:
                    self._transport.subscribe(topic)

    def _topics(self) -> list[str]:
        """Every listener's filters, each once, in the order they were added."""
        return list(dict.fromkeys(t for filters, _ in self._listeners.values() for t in filters))

    def _listeners_for(self, topic: str) -> list[Callable[[str, str], None]]:
        return [
            handler
            for filters, handler in self._listeners.values()
            if any(topic_matches(pattern, topic) for pattern in filters)
        ]

    # --- outbound: panels -> HA -------------------------------------------

    def announce(self, panel: Panel) -> None:
        """Publish discovery + current state for one panel."""
        if self._transport is None:
            return
        topics = self.topics_for(panel.id)
        motion = _motion_capable(panel)
        charging = _charging(panel) is not None
        light = self._has_light(panel)
        proximity = self._has_proximity(panel)
        for topic, payload in discovery_messages(
            topics,
            name=panel.name,
            version=AGENT_VERSION,
            url=self._base_url,
            battery=_battery(panel) is not None,
            viewer=looking_of(panel).active,
            motion=motion,
            restart_screen=bool(panel.screen_usb_port) and panel.kind == "agent",
            charging=charging,
            light=light,
            proximity=proximity,
        ):
            self._transport.publish(topic, dumps(payload), retain=True)
        if looking_of(panel).active:
            state, attributes = self._viewers.get(panel.id, ("none", {}))
            self._send_viewer(topics, state, attributes)
        if not motion and panel.platform == "android":
            # A tablet that no longer looks through its camera: its motion
            # sensor goes from Home Assistant rather than reading stale.
            self._transport.publish(topics.discovery("binary_sensor", "motion"), "", retain=True)
            self._transport.publish(topics.discovery("event", "motion"), "", retain=True)
            self._motion.pop(panel.id, None)
            self._motion_began_at.pop(panel.id, None)

        for topic in topics.commands:
            self._transport.subscribe(topic)

        with self._lock:
            self._announced.add(panel.id)
            if _battery(panel) is not None:
                self._battery_announced.add(panel.id)
            if motion:
                self._motion_announced.add(panel.id)
            else:
                self._motion_announced.discard(panel.id)
            if charging:
                self._charging_announced.add(panel.id)
            if light:
                self._light_announced.add(panel.id)
            if proximity:
                self._proximity_announced.add(panel.id)
        # The entities may be new to Home Assistant: the level again, not
        # only once it has moved.
        self._light.pop(panel.id, None)
        self.publish_state(panel)
        if self._screens is not None:
            # Retained, so a restart (which forgets every hold) must say so.
            self.publish_screen_hold(panel.id, self._screens.hold(panel.id))

    # --- outbound: TVs -> HA ------------------------------------------------

    def publish_tv_screen(self, tv_id: str, name: str, on: bool | None) -> None:
        """binary_sensor.<tv>_tv_screen: whether the TV set itself is on (HDMI hot-plug,
        read by the server over ADB), which a toggle-only IR remote cannot know."""
        self._tv_screens[tv_id] = (name, on)
        self._send_tv_screen(tv_id, name, on)

    def _send_tv_screen(self, tv_id: str, name: str, on: bool | None) -> None:
        if self._transport is None or not self.connected:
            return
        slug = slugify(tv_id)
        state = f"{self._prefix}/tv/{slug}/screen/state"
        config = {
            # with the device "<Room> TV": binary_sensor.<room>_tv_screen
            "name": "Screen",
            "unique_id": f"hadash_tv_{slug}_screen",
            "device_class": "power",
            "state_topic": state,
            "payload_on": "ON",
            "payload_off": "OFF",
            "device": {
                "identifiers": [f"hadash_tv_{slug}"],
                "name": f"{name} TV",
                "manufacturer": MANUFACTURER,
                "model": "Homeframe TV",
            },
        }
        self._transport.publish(
            f"homeassistant/binary_sensor/hadash_tv_{slug}/screen/config",
            dumps(config),
            retain=True,
        )
        payload = "None" if on is None else ("ON" if on else "OFF")
        self._transport.publish(state, payload, retain=True)

    # --- outbound: where is everyone -> HA -----------------------------------

    def publish_person_room(self, person: str, name: str, state: str, attributes: dict) -> None:
        """sensor.homeframe_<person>_room (where/service.py), retained, and
        remembered so a reconnect re-announces it."""
        self._person_rooms[person] = (name, state, attributes)
        self._send_person_room(person, name, state, attributes)

    def retire_person_room(self, person: str) -> None:
        """A person no longer placed: their room sensor goes from HA."""
        self._person_rooms.pop(person, None)
        if self._transport is None or not self.connected:
            return
        self._transport.publish(PersonRoomTopics(person, self._prefix).discovery, "", retain=True)

    def _send_person_room(self, person: str, name: str, state: str, attributes: dict) -> None:
        if self._transport is None or not self.connected:
            return
        topics = PersonRoomTopics(person, self._prefix)
        topic, config = person_room_message(topics, name=name, version=AGENT_VERSION)
        self._transport.publish(topic, dumps(config), retain=True)
        self._transport.publish(topics.attributes, dumps(attributes), retain=True)
        self._transport.publish(topics.state, state, retain=True)

    # --- outbound: retained messages another feature owns ---------------------

    def publish_retained(self, key: str, build: Callable[[str], list[tuple[str, str]]]) -> None:
        """Send `build(prefix)`'s messages retained, and again on every reconnect.

        For entities that are not a panel's or a person's room (chores/): the
        feature keeps its payloads, the bridge keeps the connection."""
        self._retained[key] = build
        self._send_retained(build(self._prefix))

    def retire_retained(self, key: str, build: Callable[[str], list[tuple[str, str]]]) -> None:
        """Stop re-sending `key`, and send `build(prefix)` once (the empty configs)."""
        self._retained.pop(key, None)
        self._send_retained(build(self._prefix))

    def send(self, topic: str, payload: str, *, retain: bool = False) -> bool:
        """Publish one message on this connection; False when not connected.

        For commands to devices that are not Homeframe's own (kiosk/mqtt.py:
        an adopted FreeKiosk, TouchKio or WallPanel), which take their orders
        on their own topics.
        """
        if self._transport is None or not self.connected:
            return False
        self._transport.publish(topic, payload, retain=retain)
        return True

    def _send_retained(self, messages: list[tuple[str, str]]) -> None:
        if self._transport is None or not self.connected:
            return
        for topic, payload in messages:
            self._transport.publish(topic, payload, retain=True)

    def forget(self, panel_id: str) -> None:
        """Remove a deleted panel's entities from HA.

        An empty retained payload on a discovery topic is how MQTT discovery
        says "this device is gone". Without it a deleted panel leaves six
        orphan entities in HA forever, and the person who deletes a panel is
        rarely the person who later wonders what `switch.spare_screen` is.
        """
        # Kept with or without a broker (the integration reads it).
        self._motion_began_at.pop(panel_id, None)
        if self._transport is None:
            return
        topics = self.topics_for(panel_id)
        # Every entity a panel can have, from the same list `announce` publishes,
        # so a new entity can never be left behind (screen_mode once was).
        for topic, _payload in discovery_messages(
            topics, name="", version="", battery=True, viewer=True, motion=True,
            restart_screen=True, charging=True, light=True, proximity=True,
        ):
            self._transport.publish(topic, "", retain=True)
        with self._lock:
            self._announced.discard(panel_id)
            self._motion_announced.discard(panel_id)
            self._charging_announced.discard(panel_id)
            self._light_announced.discard(panel_id)
            self._proximity_announced.discard(panel_id)
        self._light_seen.discard(panel_id)
        self._light.pop(panel_id, None)
        self._proximity.pop(panel_id, None)
        self._proximity_budget.pop(panel_id, None)
        self._viewers.pop(panel_id, None)
        self._motion.pop(panel_id, None)

    def publish_availability(self, panel_id: str, online: bool) -> None:
        if self._transport is None:
            return
        topics = self.topics_for(panel_id)
        self._transport.publish(topics.availability, "online" if online else "offline", retain=True)

    def publish_state(
        self,
        panel: Panel,
        *,
        brightness: int | None = None,
        screensaver: bool | None = None,
    ) -> None:
        """Publish every entity's state, not just the screen switch.

        Home Assistant shows an entity as `unknown` until something publishes
        a state for it, and an automation reading `number.<panel>_brightness`
        gets None. The agent reports these values on every heartbeat, so there
        is no reason for them to be blank.
        """
        # Remembered with or without a broker: the integration's screens
        # listing reads it too (`motion`).
        reported = _said(panel.android, "motion")
        # Motion that began between two reports, with no word from the app's
        # own `/api/agent/motion` (it was lost): still one event. Only after
        # a heard "no motion", so a server restart is not somebody arriving.
        began = False
        if reported is not None and _motion_capable(panel):
            began = bool(reported) and self._motion.get(panel.id) is False
            self._motion[panel.id] = reported
            if began:
                self._motion_began_at[panel.id] = utcnow_iso()
        near = _said(panel.android, "proximity")
        if near is not None and panel.platform == "android":
            self._proximity[panel.id] = bool(near)
        if self._transport is None:
            return
        topics = self.topics_for(panel.id)
        screen_on = (panel.screen_state or "on") != "off"
        self._transport.publish(topics.screen_state, "ON" if screen_on else "OFF", retain=True)
        if brightness is not None:
            self._transport.publish(
                topics.brightness_state, str(max(1, min(100, int(brightness)))), retain=True
            )
        if screensaver is not None:
            self._transport.publish(
                topics.screensaver_state, "ON" if screensaver else "OFF", retain=True
            )
        charge = _battery(panel)
        motion = _motion_capable(panel)
        charging = _charging(panel)
        light = self._has_light(panel)
        proximity = self._has_proximity(panel)
        with self._lock:
            fresh = (
                (charge is not None and panel.id not in self._battery_announced)
                or (motion and panel.id not in self._motion_announced)
                or (charging is not None and panel.id not in self._charging_announced)
                or (light and panel.id not in self._light_announced)
                or (proximity and panel.id not in self._proximity_announced)
            )
            if charge is not None:
                self._battery_announced.add(panel.id)
            if motion:
                self._motion_announced.add(panel.id)
            if charging is not None:
                self._charging_announced.add(panel.id)
            if light:
                self._light_announced.add(panel.id)
            if proximity:
                self._proximity_announced.add(panel.id)
        if fresh:
            # A panel that became a tablet after it was announced (a Fully
            # tablet switched to the app), a tablet whose camera started
            # looking, or one that said for the first time whether it is
            # charging or how light the room is, gets those entities now.
            self.announce(panel)
            return
        if charging is not None:
            self._transport.publish(
                topics.charging_state, "ON" if charging else "OFF", retain=True
            )
        lux = _lux(panel)
        if lux is not None and light_moved(self._light.get(panel.id), lux):
            # Not every heartbeat: a light sensor never reads the same twice,
            # and each state Home Assistant hears is a row in its recorder.
            self._light[panel.id] = lux
            self._transport.publish(topics.light_state, light_text(lux), retain=True)
        if motion:
            if panel.id in self._motion:
                self._transport.publish(
                    topics.motion_state, "ON" if self._motion[panel.id] else "OFF", retain=True
                )
            if began:
                self._motion_began(topics)
        if proximity:
            self._transport.publish(
                topics.proximity_state, "ON" if self._proximity[panel.id] else "OFF", retain=True
            )
        if charge is not None:
            level, plugged, temp = charge
            if level is not None:
                self._transport.publish(topics.battery_state, str(level), retain=True)
            if plugged is not None:
                self._transport.publish(
                    topics.plugged_state, "ON" if plugged else "OFF", retain=True
                )
            if temp is not None:
                self._transport.publish(topics.battery_temp_state, f"{temp:.1f}", retain=True)
        self._transport.publish(
            topics.attributes,
            dumps(
                {
                    "panel_id": panel.id,
                    "room_id": panel.room_id,
                    "dashboard_id": panel.dashboard_id,
                    "last_seen": panel.last_seen,
                }
            ),
            retain=True,
        )

    def _has_light(self, panel: Panel) -> bool:
        """Whether this tablet has ever reported a light level (this run)."""
        if _lux(panel) is not None:
            self._light_seen.add(panel.id)
        return panel.id in self._light_seen

    def _has_proximity(self, panel: Panel) -> bool:
        """Whether this tablet has ever said what its proximity sensor reads
        (this run): the app's own change, or its report."""
        return panel.platform == "android" and panel.id in self._proximity

    def proximity(self, panel: Panel) -> bool | None:
        """Whether something is close to the tablet, as last heard; `None`
        for a tablet that never said (no proximity sensor, or an older app)."""
        if panel.platform != "android":
            return None
        return self._proximity.get(panel.id)

    def publish_proximity(self, panel: Panel, near: bool) -> bool:
        """binary_sensor.<tablet>_proximity, the moment the app says it
        changed. Retained, as motion is: the app ends it itself (it says "far"
        when its kiosk leaves the front), and the panel's availability covers
        a tablet that died.

        Chatter is put up with (#247): the value it already has is not passed
        on again, and a tablet that says more changes than `PROXIMITY_BURST`
        in a row (a sensor flickering at its threshold, an app from before it
        waited for a reading to hold) has the rest kept and not published,
        one more every `PROXIMITY_REFILL_S`. What was kept is what the
        integration reads, and the tablet's next report publishes it, half a
        minute later at most. True when the change was passed on."""
        if panel.platform != "android":
            return False
        near = bool(near)
        with self._lock:
            announced = panel.id in self._proximity_announced
        if self._proximity.get(panel.id) is near and (announced or self._transport is None):
            return False
        self._proximity[panel.id] = near
        if not self._proximity_allowed(panel.id):
            return False
        if self._transport is None:
            return True
        if not announced:
            self.announce(panel)
            return True
        self._transport.publish(
            self.topics_for(panel.id).proximity_state, "ON" if near else "OFF", retain=True
        )
        return True

    def _proximity_allowed(self, panel_id: str) -> bool:
        """Whether this tablet may pass on one more proximity change now: a
        few at once, then one every `PROXIMITY_REFILL_S`."""
        now = _monotonic()
        left, at = self._proximity_budget.get(panel_id, (float(PROXIMITY_BURST), now))
        left = min(float(PROXIMITY_BURST), left + (now - at) / PROXIMITY_REFILL_S)
        allowed = left >= 1.0
        self._proximity_budget[panel_id] = (left - 1.0 if allowed else left, now)
        return allowed

    def motion_started(self, panel: Panel) -> str | None:
        """When this tablet's motion last began, as an ISO time; `None` when
        none has since the server started, or it never looks. A value that
        changed is one more motion: what the integration's motion event
        goes by, where a poll cannot carry the event itself."""
        if not _motion_capable(panel):
            return None
        return self._motion_began_at.get(panel.id)

    def _motion_began(self, topics: Topics) -> None:
        """event.<tablet>_motion_detected: one event each time motion starts.
        Not retained: an event is not a state, and a retained one would fire
        again at every Home Assistant restart."""
        self._transport.publish(topics.motion_event, dumps({"event_type": MOTION_EVENT}))

    def motion(self, panel: Panel) -> bool | None:
        """The tablet's motion as last heard: the app's own change
        (`publish_motion`), else its last report; `None` when it never looks."""
        if not _motion_capable(panel):
            return None
        said = self._motion.get(panel.id)
        return said if said is not None else _said(panel.android, "motion")

    def publish_status(self, panel_id: str, status: str) -> None:
        """The panel's one-word health (models.panel.status_text), retained."""
        if self._transport is None:
            return
        self._transport.publish(self.topics_for(panel_id).status_state, status, retain=True)

    def publish_screen_mode(self, panel_id: str, mode: str, night: bool, reason: str) -> None:
        """What the screen scheduler applied, retained: awake, a resting face,
        off or dim — with whether it is night for the panel, and why."""
        if self._transport is None:
            return
        topics = self.topics_for(panel_id)
        self._transport.publish(
            topics.screen_mode_attributes,
            dumps({"night": night, "reason": reason}),
            retain=True,
        )
        self._transport.publish(topics.screen_mode_state, mode, retain=True)

    def publish_screen_hold(self, panel_id: str, until: datetime | None) -> None:
        """The screen switch's attributes, retained: whether a person's "on"
        is holding the panel through its night window, and until when (#104)."""
        if self._transport is None:
            return
        self._transport.publish(
            self.topics_for(panel_id).screen_attributes,
            dumps({
                "held": until is not None,
                "held_until": until.isoformat() if until is not None else None,
            }),
            retain=True,
        )

    def publish_viewer(
        self,
        panel_id: str,
        name: str | None,
        *,
        person_id: str | None = None,
        score: float | None = None,
        at: str | None = None,
    ) -> None:
        """sensor.<panel>_viewer: the person looking at the screen, or "none".

        Retained, and remembered here, so a Home Assistant restart or a broker
        reconnect reads the same answer rather than `unknown`.
        """
        state = name or "none"
        attributes = {
            "person_id": person_id if name else None,
            "score": round(score, 3) if name and score is not None else None,
            "at": at,
        }
        self._viewers[panel_id] = (state, attributes)
        if self._transport is None:
            return
        self._send_viewer(self.topics_for(panel_id), state, attributes)

    def retire_viewer(self, panel_id: str) -> None:
        """A panel whose who's-looking was switched off: its viewer sensor goes."""
        self._viewers.pop(panel_id, None)
        if self._transport is None:
            return
        topic = self.topics_for(panel_id).discovery("sensor", "viewer")
        self._transport.publish(topic, "", retain=True)

    def _send_viewer(self, topics: Topics, state: str, attributes: dict) -> None:
        if self._transport is None:
            return
        self._transport.publish(topics.viewer_attributes, dumps(attributes), retain=True)
        self._transport.publish(topics.viewer_state, state, retain=True)

    def publish_motion(self, panel: Panel, on: bool) -> None:
        """binary_sensor.<tablet>_motion, the moment the app says it changed.

        Retained, unlike a touch: motion is a state the app ends itself (it
        sends OFF after a quiet spell), and a dead tablet's sensor is covered
        by the panel's availability rather than left reading ON.
        """
        if not _motion_capable(panel):
            return
        began = on and self._motion.get(panel.id) is not True
        self._motion[panel.id] = on
        if began:
            self._motion_began_at[panel.id] = utcnow_iso()
        if self._transport is None:
            return
        topics = self.topics_for(panel.id)
        with self._lock:
            fresh = panel.id not in self._motion_announced
        if fresh:
            self.announce(panel)
        else:
            self._transport.publish(topics.motion_state, "ON" if on else "OFF", retain=True)
        if began:
            self._motion_began(topics)

    def publish_touch(self, panel_id: str) -> None:
        if self._transport is None:
            return
        # Not retained: a touch is an event, and a retained "ON" would make
        # every HA restart look like someone just walked up to the panel.
        self._transport.publish(self.topics_for(panel_id).touch_state, "ON")

    # --- inbound: HA -> panels --------------------------------------------

    def on_message(self, topic: str, payload: str) -> None:
        self.heard[topic.split("/", 1)[0]] = time.time()
        listeners = self._listeners_for(topic)
        if listeners:
            for listener in listeners:
                try:
                    listener(topic, payload)
                except Exception:  # noqa: BLE001 - one listener's bug must not deafen the other
                    log.exception("mqtt_listener_failed", topic=topic)
            return
        panel = self._panel_for(topic)
        if panel is None:
            log.debug("mqtt_message_for_unknown_panel", topic=topic)
            return

        topics = self.topics_for(panel.id)
        text = payload.strip()
        truthy = text.upper() in ("ON", "TRUE", "1")

        if topic == topics.screen_command:
            # Through the scheduler, not around it, where one is attached: it
            # owns the applied-target cache, and a command it never hears
            # leaves that cache wrong — a dark panel the server believes
            # awake, whose next touch short-circuits on "no change". `awake`
            # behaves like a tap; `off` is a sticky override the tick honors
            # rather than reverting five seconds later.
            if self._screens is not None:
                self._screens.force(panel.id, "awake" if truthy else "off", source="mqtt")
            else:
                self._directives.screensaver(panel.id, "off" if truthy else "on", mode="black")
                self._directives.screen_power(panel.id, truthy)
        elif topic == topics.screensaver_command:
            # The panel's own resting face, not the directive's `black` default.
            #
            # Found by driving this switch at the desk: it published ON, the
            # page went flat black, and the panel is configured
            # `idle_mode: ambient`. So the screensaver switch in Home Assistant
            # and letting the panel simply go idle produced two different
            # screens — one with the clock, the weather, who is home and what
            # is next, and one with nothing at all.
            #
            # `rules/screen.py` has always sent `policy.idle_mode` down the
            # timeout path. This is the same question asked from a different
            # door, so it deserves the same answer — and, with a scheduler
            # attached, recorded in the same cache for the same reason as the
            # screen switch above.
            if self._screens is not None:
                self._screens.force(
                    panel.id, panel.screen.idle_mode if truthy else "awake", source="mqtt"
                )
            else:
                self._directives.screensaver(
                    panel.id,
                    "on" if truthy else "off",
                    mode=panel.screen.idle_mode,
                    appearance=panel.screen.idle_appearance,
                )
        elif topic == topics.brightness_command:
            try:
                self._directives.brightness(panel.id, int(float(text)))
            except ValueError:
                log.warning("mqtt_bad_brightness", panel=panel.id, payload=text[:40])
        elif topic == topics.navigate_command:
            self._directives.navigate(panel.id, text)
        elif topic == topics.reload_command:
            self._directives.reload(panel.id)
        elif topic == topics.restart_screen_command:
            if panel.screen_usb_port and panel.kind == "agent":
                self._directives.send(
                    panel.id, {"type": "screen_cycle", "port": panel.screen_usb_port}
                )
                log.info("mqtt_restart_screen", panel=panel.id)
        else:
            log.debug("mqtt_unhandled_topic", topic=topic)

    def _panel_for(self, topic: str) -> Panel | None:
        for panel in self._panels.list():
            if topic.startswith(self.topics_for(panel.id).base + "/"):
                return panel
        return None


def topic_matches(pattern: str, topic: str) -> bool:
    """MQTT filter matching: `+` is one level, a trailing `#` the rest."""
    want = pattern.split("/")
    have = topic.split("/")
    for index, part in enumerate(want):
        if part == "#":
            return True
        if index >= len(have):
            return False
        if part not in ("+", have[index]):
            return False
    return len(want) == len(have)


def _battery(panel: Panel) -> tuple[int | None, bool | None, float | None] | None:
    """(charge %, on the charger, temperature °C) for a panel with a battery:
    the Homeframe app's report, else Fully's; `None` for a Pi."""
    android = panel.android
    if android is not None:
        return android.battery, android.plugged, android.battery_temp_c
    fully = panel.fully_health
    if panel.kind == "fully" and fully is not None:
        return fully.battery_level, fully.plugged_in, None
    kiosk = panel.kiosk_health
    if panel.kind == "kiosk" and kiosk is not None and kiosk.battery_level is not None:
        # An adopted app that reports a battery (FreeKiosk, WallPanel, a
        # TouchKio on battery hardware); "plugged" is its "charging".
        return kiosk.battery_level, kiosk.charging, None
    return None


def _charging(panel: Panel) -> bool | None:
    """Whether a tablet running the app is charging right now, when it says."""
    return _said(panel.android, "charging")


def _lux(panel: Panel) -> float | None:
    """The room's light off the tablet's own light sensor, when it reports one."""
    return _said(panel.android, "light_lux")


def _said(android: Any, key: str) -> Any:
    # A record loaded via model_construct carries a plain dict here.
    return android.get(key) if isinstance(android, dict) else getattr(android, key, None)


def light_moved(previous: float | None, lux: float) -> bool:
    """Whether a light level is worth telling Home Assistant: the first one,
    or one that moved by 15% of the last told and by at least 2 lux."""
    if previous is None:
        return True
    return abs(lux - previous) >= max(2.0, 0.15 * previous)


def light_text(lux: float) -> str:
    """A level as it is published: whole lux, a tenth under ten."""
    return f"{lux:.1f}" if lux < 10 else str(round(lux))


def _motion_capable(panel: Panel) -> bool:
    """A tablet running the app whose front camera is ever open: face wake,
    the security camera in any mode, or its motion sensor setting. Motion is
    read only off frames the camera already takes, unless that last is on."""
    if panel.platform != "android":
        return False
    display = panel.tablet_display
    face_wake = display.get("face_wake", True) if isinstance(display, dict) else getattr(
        display, "face_wake", True
    )
    camera = panel.camera_stream
    if isinstance(camera, dict):
        mode = camera.get("mode") or ("always" if camera.get("enabled") else "off")
        sensor = bool(camera.get("motion_sensor"))
    else:
        mode = getattr(camera, "mode", "off")
        sensor = bool(getattr(camera, "motion_sensor", False))
    return bool(face_wake) or mode != "off" or sensor


def make_transport_factory(
    connection: MqttConnection, password: str | None, *, loop=None
) -> Callable:
    """Build a paho transport for this connection, lazily.

    A factory rather than a client so `AppContext` can be constructed without
    importing paho or opening a socket — the tests build hundreds of contexts.
    `loop` is the event loop the transport marshals its callbacks onto; the
    bridge itself stays synchronous and never sees paho's thread.
    """

    def build(on_connect, on_message, on_disconnect):
        from homeframe.mqtt.transport import PahoTransport

        return PahoTransport(
            host=connection.host,
            port=connection.port,
            username=connection.username,
            password=password,
            tls=connection.tls,
            on_connect=on_connect,
            on_message=on_message,
            on_disconnect=on_disconnect,
            loop=loop,
        )

    return build
