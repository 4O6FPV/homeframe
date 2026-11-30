"""Presence and sleep in Home Assistant, over MQTT discovery (retained).

- `sensor.homeframe_<panel>_people` and `sensor.homeframe_<panel>_dogs`: a
  tablet's counts (the presence contract), "unknown" when its last report is
  older than two minutes or counting is off.
- `binary_sensor.homeframe_<room>_occupied`: the sticky occupancy
  (sleep/model.py), attributes `reason` and `since`.
- `sensor.homeframe_<room>_sleep`: `empty | awake | in_bed | asleep`,
  attributes `reasons`, `since` (ISO) and `confidence`.

`in_bed` and `asleep` are the sleep states where/ already reads (a person's
`where.sleep` entity), so this sensor can be a person's sleep entity.
"""

from __future__ import annotations

import json
from typing import Any

from homeframe.mqtt.discovery import DISCOVERY_PREFIX, MANUFACTURER, slugify

UNKNOWN = "unknown"
VALUE_TEMPLATE = "{{ None if value == 'unknown' else value }}"


def _dumps(payload: Any) -> str:
    return json.dumps(payload, separators=(",", ":"))


def _device(version: str) -> dict:
    return {
        "identifiers": ["hadash_sleep"],
        "name": "Homeframe presence and sleep",
        "manufacturer": MANUFACTURER,
        "model": "Room presence",
        "sw_version": version,
    }


class CountTopics:
    def __init__(self, panel: str, what: str, prefix: str) -> None:
        self.panel = slugify(panel)
        self.what = what
        self.state = f"{slugify(prefix)}/presence/{self.panel}/{what}/state"
        node = f"hadash_presence_{self.panel}"
        self.discovery = f"{DISCOVERY_PREFIX}/sensor/{node}/{what}/config"
        self.unique_id = f"{node}_{what}"
        self.entity = f"sensor.homeframe_{self.panel}_{what}"


class RoomTopics:
    def __init__(self, room: str, prefix: str) -> None:
        self.room = slugify(room)
        base = f"{slugify(prefix)}/sleep/{self.room}"
        self.occupied_state = f"{base}/occupied/state"
        self.occupied_attributes = f"{base}/occupied/attributes"
        self.sleep_state = f"{base}/sleep/state"
        self.sleep_attributes = f"{base}/sleep/attributes"
        node = f"hadash_sleep_{self.room}"
        self.occupied_discovery = f"{DISCOVERY_PREFIX}/binary_sensor/{node}/occupied/config"
        self.sleep_discovery = f"{DISCOVERY_PREFIX}/sensor/{node}/sleep/config"
        self.occupied_entity = f"binary_sensor.homeframe_{self.room}_occupied"
        self.sleep_entity = f"sensor.homeframe_{self.room}_sleep"


def count_messages(
    prefix: str, *, panel: str, name: str, what: str, count: int | None, version: str,
) -> list[tuple[str, str]]:
    """`what` is "people" or "dogs"; `count` None is unknown."""
    topics = CountTopics(panel, what, prefix)
    config = {
        "name": f"{name} {what}",
        "unique_id": topics.unique_id,
        "default_entity_id": topics.entity,
        "state_topic": topics.state,
        "value_template": VALUE_TEMPLATE,
        "state_class": "measurement",
        "icon": "mdi:account-multiple" if what == "people" else "mdi:dog",
        "device": _device(version),
    }
    return [
        (topics.discovery, _dumps(config)),
        (topics.state, UNKNOWN if count is None else str(count)),
    ]


def retire_count_messages(prefix: str, *, panel: str) -> list[tuple[str, str]]:
    return [(CountTopics(panel, what, prefix).discovery, "") for what in ("people", "dogs")]


def room_messages(
    prefix: str, *, room: str, name: str, occupied: bool,
    occupied_attributes: dict, sleep: str, sleep_attributes: dict, version: str,
) -> list[tuple[str, str]]:
    topics = RoomTopics(room, prefix)
    occupied_config = {
        "name": f"{name} occupied",
        "unique_id": f"hadash_sleep_{topics.room}_occupied",
        "default_entity_id": topics.occupied_entity,
        "state_topic": topics.occupied_state,
        "json_attributes_topic": topics.occupied_attributes,
        "payload_on": "ON",
        "payload_off": "OFF",
        "device_class": "occupancy",
        "device": _device(version),
    }
    sleep_config = {
        "name": f"{name} sleep",
        "unique_id": f"hadash_sleep_{topics.room}_sleep",
        "default_entity_id": topics.sleep_entity,
        "state_topic": topics.sleep_state,
        "json_attributes_topic": topics.sleep_attributes,
        "device_class": "enum",
        "options": ["empty", "awake", "in_bed", "asleep"],
        "icon": "mdi:bed",
        "device": _device(version),
    }
    return [
        (topics.occupied_discovery, _dumps(occupied_config)),
        (topics.sleep_discovery, _dumps(sleep_config)),
        (topics.occupied_attributes, _dumps(occupied_attributes)),
        (topics.occupied_state, "ON" if occupied else "OFF"),
        (topics.sleep_attributes, _dumps(sleep_attributes)),
        (topics.sleep_state, sleep),
    ]


def retire_room_messages(prefix: str, *, room: str) -> list[tuple[str, str]]:
    topics = RoomTopics(room, prefix)
    return [(topics.occupied_discovery, ""), (topics.sleep_discovery, "")]
