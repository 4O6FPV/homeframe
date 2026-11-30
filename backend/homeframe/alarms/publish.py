"""Alarms in Home Assistant: next-alarm sensors over MQTT, and events on the bus.

`sensor.homeframe_<person>_next_alarm` is the next time that person's alarm
rings, and `sensor.homeframe_next_alarm_<panel>` the next time that screen
rings, both `device_class: timestamp`, so "start the coffee ten minutes
before" is an ordinary template trigger. The state is ISO 8601 with the
house's offset, or "unknown" when nothing is set; the discovery config's
`value_template` turns "unknown" into the sensor's real unknown state, since
a timestamp sensor would otherwise refuse the word.

The event `homeframe_alarm` carries every turn an alarm takes (ringing,
snoozed, dismissed, skipped, timed_out) on Home Assistant's own bus over the
one WebSocket, like chores/publish.py's events: no broker needed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import tzinfo
from typing import Any

from homeframe.alarms.model import Alarm
from homeframe.alarms.schedule import iso
from homeframe.mqtt.discovery import DISCOVERY_PREFIX, MANUFACTURER, slugify

EVENT = "homeframe_alarm"
UNKNOWN = "unknown"
VALUE_TEMPLATE = "{{ None if value == 'unknown' else value }}"


def _dumps(payload: Any) -> str:
    return json.dumps(payload, separators=(",", ":"))


def _device(version: str) -> dict:
    return {
        "identifiers": ["hadash_alarms"],
        "name": "Homeframe alarms",
        "manufacturer": MANUFACTURER,
        "model": "Alarm clocks",
        "sw_version": version,
    }


class SensorTopics:
    """One next-alarm sensor: `kind` "person" or "panel", and whose."""

    def __init__(self, kind: str, owner: str, prefix: str) -> None:
        self.kind = kind
        self.owner = slugify(owner)
        self.state = f"{slugify(prefix)}/alarms/{kind}/{self.owner}/next/state"
        node = f"hadash_alarms_{kind}_{self.owner}"
        self.discovery = f"{DISCOVERY_PREFIX}/sensor/{node}/next_alarm/config"
        self.unique_id = f"{node}_next_alarm"
        self.entity = (
            f"sensor.homeframe_{self.owner}_next_alarm"
            if kind == "person"
            else f"sensor.homeframe_next_alarm_{self.owner}"
        )


def sensor_messages(
    prefix: str, *, kind: str, owner: str, name: str, at_iso: str | None, version: str
) -> list[tuple[str, str]]:
    """(topic, payload) pairs, both retained: the discovery config and the state."""
    topics = SensorTopics(kind, owner, prefix)
    config = {
        "name": f"{name} next alarm",
        "unique_id": topics.unique_id,
        "default_entity_id": topics.entity,
        "state_topic": topics.state,
        "value_template": VALUE_TEMPLATE,
        "device_class": "timestamp",
        "icon": "mdi:alarm",
        "device": _device(version),
    }
    return [
        (topics.discovery, _dumps(config)),
        (topics.state, at_iso or UNKNOWN),
    ]


def retire_messages(prefix: str, *, kind: str, owner: str) -> list[tuple[str, str]]:
    """An empty retained discovery payload is how MQTT says the entity is gone."""
    return [(SensorTopics(kind, owner, prefix).discovery, "")]


def person_slug(entity_id: str, person_id: str) -> str:
    """The `<person>` in `sensor.homeframe_<person>_next_alarm`: `person.alex` -> `alex`,
    the same name chores/household.py gives the person's chore sensors."""
    if entity_id.startswith("person."):
        return entity_id.split(".", 1)[1]
    return person_id.removeprefix("person_")


def next_alarm_sensors(
    alarms: list[Alarm],
    upcoming: list[dict[str, Any]],
    people: dict[str, str],
    panel_name: Callable[[str], str],
    zone: tzinfo,
) -> dict[tuple[str, str], tuple[str, str | None]]:
    """`{(kind, owner): (name, ISO time or None)}`: the soonest ring per person and panel.

    Every person and panel that has an alarm gets a sensor, even when none
    of its alarms will ring (all off, or away): "unknown" is an answer an
    automation can test, where a vanished entity is not.
    """
    at_of = {u["alarm_id"]: u["at"] for u in upcoming}
    soonest: dict[tuple[str, str], int | None] = {}
    for alarm in alarms:
        at = at_of.get(alarm.id)
        owners = [("panel", p) for p in alarm.panels]
        if alarm.person and alarm.person in people:
            owners.append(("person", person_slug(people[alarm.person], alarm.person)))
        for owner in owners:
            best = soonest.get(owner)
            soonest[owner] = at if best is None else (best if at is None else min(at, best))
    out: dict[tuple[str, str], tuple[str, str | None]] = {}
    for (kind, owner), at in soonest.items():
        name = (panel_name(owner) if kind == "panel" else "") or owner.replace("_", " ").title()
        out[(kind, owner)] = (name, iso(at, zone))
    return out
