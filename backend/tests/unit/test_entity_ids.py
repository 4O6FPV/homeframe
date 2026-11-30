"""Entity id validation — the guard in front of the shared `subscribe_entities`.

One malformed id in any panel's `wake_on`, a room's occupancy sources, a
rule's trigger or an alert's list used to poison the one upstream
subscription every panel rides on: Home Assistant answers `invalid_format`
for the whole command. These tests pin the regex to HA's own `valid_entity_id`
and put the validator at every boundary a bad id can enter through.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from homeframe.ha.entity_ids import HA_ENTITY_ID_RE, valid_entity_id, validate_entity_ids
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from tests.doubles.recording_log import RecordingLog


@pytest.mark.parametrize(
    "good",
    ["sensor.a_b", "binary_sensor.kitchen_presence_occupancy", "light.k1", "panel.kitchen"],
)
def test_ha_shaped_ids_pass(good: str) -> None:
    assert HA_ENTITY_ID_RE.match(good)
    assert valid_entity_id(good)


@pytest.mark.parametrize(
    "bad",
    [
        "binary_sensor.Kitchen-Presence",
        "sensor.foo_",
        "sensor.a__b",
        "_sensor.x",
        "sensor",
        "sensor.",
        ".x",
        "sensor.x.y",
        "",
        None,
        42,
    ],
)
def test_malformed_ids_are_refused(bad: object) -> None:
    assert not valid_entity_id(bad)


def test_validate_names_the_first_bad_id() -> None:
    with pytest.raises(ValueError, match="binary_sensor.Kitchen-Presence"):
        validate_entity_ids(["light.ok", "binary_sensor.Kitchen-Presence", "sensor.foo_"])
    assert validate_entity_ids(["light.ok"]) == ["light.ok"]
    assert validate_entity_ids([]) == []


# --- the boundaries ----------------------------------------------------------


def test_a_screen_policy_refuses_a_malformed_wake_entity() -> None:
    from homeframe.models.panel import ScreenPolicy

    with pytest.raises(ValidationError, match="Kitchen-Presence"):
        ScreenPolicy(wake_on=["binary_sensor.Kitchen-Presence"])
    assert ScreenPolicy(wake_on=["binary_sensor.kitchen_presence"]).wake_on == [
        "binary_sensor.kitchen_presence"
    ]


def test_a_room_and_a_room_request_refuse_a_malformed_occupancy_source() -> None:
    from homeframe.api.panels import RoomRequest
    from homeframe.models.panel import Room

    for model in (Room, RoomRequest):
        with pytest.raises(ValidationError, match="a__b"):
            model(id="kitchen", name="Kitchen", occupancy_sources=["sensor.a__b"])


def test_a_rule_trigger_and_condition_refuse_a_malformed_entity() -> None:
    from homeframe.models.rules import Condition, Trigger

    with pytest.raises(ValidationError, match="_sensor.x"):
        Trigger(entity_id="_sensor.x")
    with pytest.raises(ValidationError, match="foo_"):
        Condition(entity_id="sensor.foo_")
    # Absent is not malformed: a time or event trigger names no entity.
    assert Trigger(entity_id=None).entity_id is None
    assert Trigger(type="time", at="07:00").entity_id is None
    assert Condition(type="time_window", after="07:00").entity_id is None


def test_an_alert_rule_refuses_a_malformed_entity() -> None:
    from homeframe.models.alert import AlertRule

    with pytest.raises(ValidationError, match="Kitchen-Presence"):
        AlertRule(
            id="x", name="X", entity_ids=["binary_sensor.Kitchen-Presence"], states=["on"]
        )


# --- the stores skip what they cannot read ----------------------------------


def test_the_panel_store_skips_and_logs_an_unreadable_record(tmp_path, monkeypatch) -> None:
    """A hand-edited record with a bad wake entity must not take every other
    panel off the schedule and out of the liveness scan with it."""
    from homeframe.models.panel import (
        PANEL_COLLECTION,
        PANEL_SCHEMA_VERSION,
        ROOM_COLLECTION,
        Room,
    )

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.storage.panels.log", recorder)
    json_store = JsonStore(tmp_path / "store")
    store = PanelStore(json_store)
    store.create("kitchen", "Kitchen")
    store.save_room(
        Room(id="kitchen", name="Kitchen", occupancy_sources=["binary_sensor.kitchen_motion"])
    )
    json_store.collection(PANEL_COLLECTION, current_version=PANEL_SCHEMA_VERSION).put(
        "broken",
        {
            "id": "broken",
            "name": "Broken",
            "screen": {"wake_on": ["binary_sensor.Kitchen-Presence"]},
            "schema_version": PANEL_SCHEMA_VERSION,
        },
    )
    json_store.collection(ROOM_COLLECTION, current_version=PANEL_SCHEMA_VERSION).put(
        "hall", {"id": "hall", "name": "Hall", "occupancy_sources": ["sensor.a__b"]}
    )

    assert [panel.id for panel in store.list()] == ["kitchen"]
    assert [room.id for room in store.list_rooms()] == ["kitchen"]
    invalid = recorder.events("panel_record_invalid")
    assert [line["panel_id"] for line in invalid if "panel_id" in line] == ["broken"]
    assert [line["room_id"] for line in invalid if "room_id" in line] == ["hall"]
