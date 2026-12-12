"""Devices people already own (#148): the catalog is honest and whole
(panels/devices.py), a screen's own relays become tiles the room offers
(core/window_plan.py), and a device's tier is the screen's (panels/tiering.py)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from homeframe.core.window_plan import plan_room
from homeframe.models.panel import MAX_OWN_ENTITIES, Panel
from homeframe.panels import devices
from homeframe.panels.tiering import panel_tier

REPO = Path(__file__).resolve().parents[3]


def test_the_apps_minimum_android_is_the_build_files() -> None:
    gradle = (REPO / "tv-app" / "tablet" / "build.gradle.kts").read_text(encoding="utf-8")
    found = re.search(r"minSdk\s*=\s*(\d+)", gradle)
    assert found is not None
    assert int(found.group(1)) == devices.MIN_APP_SDK


def test_every_device_says_its_limits_its_steps_and_where_they_were_read() -> None:
    assert len({d.id for d in devices.DEVICES}) == len(devices.DEVICES)
    for device in devices.catalog():
        assert device["level"] == "beta", "nobody has run any of these yet"
        assert device["limits"] and device["steps"], device["id"]
        assert device["sources"], device["id"]
        for source in device["sources"]:
            assert source["url"].startswith("https://"), source
        assert device["read_on"] == "2026-12-12"
        for sentence in (*device["limits"], *device["steps"]):
            assert sentence.rstrip().endswith((".", ":")) or "adb " in sentence, sentence


def test_how_a_device_is_added_follows_its_android() -> None:
    way = {d.id: d.way for d in devices.DEVICES}
    # Android 8.1: under the app's minimum, so a browser.
    assert way["nspanel_pro"] == way["nspanel_pro_120"] == "browser"
    # Not confirmed: never promised the app.
    assert way["nspanel_pro_gen2"] == "browser"
    assert way["shelly_wall_display_xl"] == way["shelly_wall_display_x2i"] == "app"
    # Nothing documented puts a page on the first Wall Display.
    assert way["shelly_wall_display"] == "none"
    assert way["frameo_11"] == "app" and way["frameo_old"] == "browser"
    assert devices.get("frameo_11").frame and devices.get("frameo_old").frame


def test_only_the_shelly_displays_must_keep_their_home_app() -> None:
    keep = {d.id for d in devices.DEVICES if d.keep_home}
    assert keep == {"shelly_wall_display_xl", "shelly_wall_display_x2i"}
    for device_id in keep:
        assert any("home screen" in limit for limit in devices.get(device_id).limits)


def test_the_density_is_worked_out_from_the_glass() -> None:
    assert devices.get("nspanel_pro").ppi == 172
    assert devices.get("shelly_wall_display_xl").ppi == 147
    assert devices.get("frameo_11").ppi is None


def test_an_auto_screen_takes_its_devices_tier() -> None:
    profile = SimpleNamespace(resolved_tier="high")
    plain = Panel(id="hall", name="Hall")
    assert panel_tier(None, plain, profile) == "high"
    panel = Panel(id="hall", name="Hall", device_model="nspanel_pro")
    assert panel_tier(None, panel, profile) == "low"
    pinned = panel.model_copy(update={"performance_tier": "standard"})
    assert panel_tier(None, pinned, profile) == "standard"


def test_a_screens_own_entities_are_relays_buttons_and_sensors() -> None:
    panel = Panel(id="hall", name="Hall", own_entities=[
        "switch.hall_display_relay", "event.hall_display_button_1",
        "switch.hall_display_relay", "sensor.hall_display_illuminance",
    ])
    assert panel.own_entities == [
        "switch.hall_display_relay", "event.hall_display_button_1",
        "sensor.hall_display_illuminance",
    ]
    assert panel.public()["own_entities"] == panel.own_entities
    with pytest.raises(ValidationError, match="relay, button or sensor"):
        Panel(id="hall", name="Hall", own_entities=["lock.front_door"])
    with pytest.raises(ValidationError, match="not a valid Home Assistant entity id"):
        Panel(id="hall", name="Hall", own_entities=["switch.Hall-Relay"])
    with pytest.raises(ValidationError):
        Panel(id="hall", name="Hall",
              own_entities=[f"switch.r{i}" for i in range(MAX_OWN_ENTITIES + 1)])


def _plan(own: list[str], states: dict, area_entities: list | None = None) -> list[dict]:
    return plan_room(
        area_id="hall", area_name="Hall", area_entities=area_entities or [], states=states,
        frigate_cameras=[], tv_rooms=set(), own_entities=own,
    )["candidates"]


def test_the_room_offers_its_screens_own_relays_as_tiles() -> None:
    states = {
        "switch.hall_display_relay": {"state": "off",
                                      "attributes": {"friendly_name": "Hall display relay"}},
        "light.hall_display_output": {"state": "on", "attributes": {}},
        "climate.hall_display": {"state": "heat", "attributes": {}},
        "sensor.hall_display_temperature": {"state": "20.5", "attributes": {}},
        "event.hall_display_button_1": {"state": "unknown", "attributes": {}},
    }
    own = [c for c in _plan(list(states) + ["switch.gone"], states) if c["key"].startswith("own:")]
    by_key = {c["key"]: c for c in own}
    # A press has no state worth a tile, and an entity Home Assistant no longer has is left out.
    # The thermostat is already offered as the house's heat, so not a second time.
    assert set(by_key) == {
        "own:switch.hall_display_relay", "own:light.hall_display_output",
        "own:sensor.hall_display_temperature",
    }
    assert "climate:climate.hall_display" in {c["key"] for c in _plan(list(states), states)}
    relay = by_key["own:switch.hall_display_relay"]
    assert relay["kind"] == "entity" and relay["label"] == "Hall display relay"
    assert relay["entity"] == "switch.hall_display_relay"
    light = by_key["own:light.hall_display_output"]
    assert light["kind"] == "light" and light["entities"] == ["light.hall_display_output"]
    assert light["label"] == "Hall display output"
    # Offered, never picked for anybody.
    assert all(c["default"] is False for c in own)


def test_a_relay_the_room_already_has_is_not_offered_twice() -> None:
    entity = SimpleNamespace(
        entity_id="light.hall_display_output", domain="light", device_id=None, name=None,
        device_class=None, disabled=False, hidden=False, entity_category=None,
        platform="shelly", area_id="hall",
    )
    states = {"light.hall_display_output": {"state": "on", "attributes": {}}}
    candidates = _plan(["light.hall_display_output"], states, [entity])
    assert [c["key"] for c in candidates] == ["lights"]
