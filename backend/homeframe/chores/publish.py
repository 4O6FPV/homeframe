"""Chores in Home Assistant: two sensors per person, and events on the bus.

`sensor.homeframe_<person>_points` is the balance; `sensor.homeframe_<person>
_chores_due` is how many of today's chores are still open, with their names
as attributes — so "remind whoever still has chores at 19:00" is an ordinary
automation. `homeframe_` leads for the same reason the room sensor's does
(mqtt/discovery.py `PersonRoomTopics`): a house may already have its own
`sensor.<person>_points`.

The events (`homeframe_chore_completed`, `homeframe_routine_completed`,
`homeframe_reward_redeemed`, `homeframe_goal_reached`) go on Home Assistant's own bus over the one
WebSocket, so they need no broker: an automation triggers on the event type.
"""

from __future__ import annotations

import json
from typing import Any

from homeframe.mqtt.discovery import DISCOVERY_PREFIX, MANUFACTURER, slugify

EVENT_CHORE = "homeframe_chore_completed"
EVENT_ROUTINE = "homeframe_routine_completed"
EVENT_REWARD = "homeframe_reward_redeemed"
# #145: a sensor made a chore; finishing chores switched something; a pet was fed.
EVENT_OPENED = "homeframe_chore_created"
EVENT_UNLOCK = "homeframe_chores_unlocked"
EVENT_FED = "homeframe_pet_fed"
# #136: a person's points reached the reward they are saving for.
EVENT_GOAL = "homeframe_goal_reached"


def _dumps(payload: Any) -> str:
    return json.dumps(payload, separators=(",", ":"))


class PersonChoreTopics:
    def __init__(self, person: str, prefix: str) -> None:
        self.person = slugify(person)
        self.base = f"{slugify(prefix)}/chores/{self.person}"
        self.points_state = f"{self.base}/points/state"
        self.due_state = f"{self.base}/due/state"
        self.due_attributes = f"{self.base}/due/attributes"
        node = f"hadash_chores_{self.person}"
        self.points_discovery = f"{DISCOVERY_PREFIX}/sensor/{node}/points/config"
        self.due_discovery = f"{DISCOVERY_PREFIX}/sensor/{node}/chores_due/config"
        self.points_entity = f"sensor.homeframe_{self.person}_points"
        self.due_entity = f"sensor.homeframe_{self.person}_chores_due"


def _device(version: str) -> dict:
    return {
        "identifiers": ["hadash_chores"],
        "name": "Homeframe chores",
        "manufacturer": MANUFACTURER,
        "model": "Chores and rewards",
        "sw_version": version,
    }


def person_messages(
    prefix: str, *, slug: str, name: str, points: int, due: int, attributes: dict, version: str
) -> list[tuple[str, str]]:
    """(topic, payload) pairs, every one retained: two discovery configs, two states."""
    topics = PersonChoreTopics(slug, prefix)
    points_config = {
        "name": f"{name} points",
        "unique_id": f"hadash_chores_{topics.person}_points",
        "default_entity_id": topics.points_entity,
        "state_topic": topics.points_state,
        "unit_of_measurement": "points",
        # A balance goes down as well as up: `total`, not `total_increasing`.
        "state_class": "total",
        "icon": "mdi:star-circle",
        "device": _device(version),
    }
    due_config = {
        "name": f"{name} chores due",
        "unique_id": f"hadash_chores_{topics.person}_chores_due",
        "default_entity_id": topics.due_entity,
        "state_topic": topics.due_state,
        "json_attributes_topic": topics.due_attributes,
        "state_class": "measurement",
        "icon": "mdi:broom",
        "device": _device(version),
    }
    return [
        (topics.points_discovery, _dumps(points_config)),
        (topics.due_discovery, _dumps(due_config)),
        (topics.points_state, str(points)),
        (topics.due_attributes, _dumps(attributes)),
        (topics.due_state, str(due)),
    ]


def retire_messages(prefix: str, slug: str) -> list[tuple[str, str]]:
    """An empty retained discovery payload is how MQTT says the entity is gone."""
    topics = PersonChoreTopics(slug, prefix)
    return [(topics.points_discovery, ""), (topics.due_discovery, "")]
