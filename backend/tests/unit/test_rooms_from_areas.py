"""Rooms are Home Assistant's areas — the desk sat in no room because only the
kitchen had ever been typed in by hand."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.core.rooms import sync_rooms_from_areas
from homeframe.models.panel import Room
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore


def _registry(areas, synced=True):
    return SimpleNamespace(
        snapshot=SimpleNamespace(
            is_synced=synced, areas={a: SimpleNamespace(name=n) for a, n in areas.items()}
        )
    )


def test_every_area_becomes_a_room_by_the_same_id(tmp_path) -> None:
    panels = PanelStore(JsonStore(tmp_path))
    changed = sync_rooms_from_areas(
        panels, _registry({"office": "Office", "living_room": "Living Room"})
    )
    assert sorted(changed) == ["living_room", "office"]
    assert {r.id: r.name for r in panels.list_rooms()} == {
        "office": "Office",
        "living_room": "Living Room",
    }


def test_a_rename_in_ha_renames_the_room_and_keeps_its_sensors(tmp_path) -> None:
    panels = PanelStore(JsonStore(tmp_path))
    panels.save_room(
        Room(
            id="kitchen",
            name="Kitchen",
            occupancy_sources=["binary_sensor.kitchen_presence_occupancy"],
        )
    )
    assert sync_rooms_from_areas(panels, _registry({"kitchen": "Kitchen & bar"})) == ["kitchen"]
    room = panels.get_room("kitchen")
    assert room.name == "Kitchen & bar"
    assert room.occupancy_sources == ["binary_sensor.kitchen_presence_occupancy"]


def test_a_room_ha_no_longer_has_is_kept(tmp_path) -> None:
    panels = PanelStore(JsonStore(tmp_path))
    panels.save_room(Room(id="den", name="Den"))
    sync_rooms_from_areas(panels, _registry({"office": "Office"}))
    assert panels.get_room("den") is not None


def test_nothing_happens_before_the_registry_has_synced(tmp_path) -> None:
    panels = PanelStore(JsonStore(tmp_path))
    assert sync_rooms_from_areas(panels, _registry({"office": "Office"}, synced=False)) == []
    assert panels.list_rooms() == []


def test_an_area_id_that_cannot_be_a_room_id_is_skipped(tmp_path) -> None:
    panels = PanelStore(JsonStore(tmp_path))
    sync_rooms_from_areas(panels, _registry({"_hidden": "Hidden", "garage": "Garage"}))
    assert [r.id for r in panels.list_rooms()] == ["garage"]
