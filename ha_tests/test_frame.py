"""A Frame's controls: Next/Previous photo buttons, the Paused switch, the Album picker."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.homeframe.const import DOMAIN
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import API, INFO, SCREENS, SERVER_ID, posted

FRAME_ID = "hall-frame"

# The shared screens plus one Frame showing its screensaver photos, and a
# library with two albums of the same name.
FRAME_SCREENS: dict[str, Any] = copy.deepcopy(SCREENS)
FRAME_SCREENS["screens"].append({
    "id": FRAME_ID, "name": "Hall Frame", "kind": "frame", "room": "hall",
    "room_name": "Hall", "online": True, "screen": "on", "mqtt": True,
    "frame": {"paused": False, "album": None, "albums": [], "transition": "fade"},
})
FRAME_SCREENS["albums"] = [
    {"id": "bundled", "name": "Built-in"},
    {"id": "alb-1", "name": "Trips"},
    {"id": "alb-2", "name": "Trips"},
]


@pytest.fixture
async def frame_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> MockConfigEntry:
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=FRAME_SCREENS)
    aioclient_mock.post(f"{API}/frame", json={"ok": True, "paused": True})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


def _entity_id(hass: HomeAssistant, platform: str, screen_id: str, key: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{SERVER_ID}:{screen_id}:{key}")


async def test_frame_controls_only_on_a_frame(
    hass: HomeAssistant, frame_entry: MockConfigEntry
) -> None:
    for platform, key in (
        ("button", "next_photo"), ("button", "previous_photo"),
        ("switch", "paused"), ("select", "album"),
    ):
        assert _entity_id(hass, platform, FRAME_ID, key) is not None, key
        # Not on a wall screen, a tablet or a TV.
        for other in ("kitchen", "hall-tablet", "tv:lounge-tv"):
            assert _entity_id(hass, platform, other, key) is None, (other, key)

    paused = hass.states.get(_entity_id(hass, "switch", FRAME_ID, "paused"))
    assert paused.state == "off"
    album = hass.states.get(_entity_id(hass, "select", FRAME_ID, "album"))
    assert album.state == "screensaver"
    # Duplicate names are told apart, in the library's order.
    assert album.attributes["options"] == ["screensaver", "Built-in", "Trips", "Trips (2)"]


async def test_buttons_step_the_slideshow(
    hass: HomeAssistant, frame_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    for key in ("next_photo", "previous_photo"):
        await hass.services.async_call(
            "button", "press", {"entity_id": _entity_id(hass, "button", FRAME_ID, key)},
            blocking=True,
        )
    assert posted(aioclient_mock, "frame") == [
        {"screen": FRAME_ID, "action": "next"},
        {"screen": FRAME_ID, "action": "previous"},
    ]


async def test_paused_switch_pauses_and_resumes(
    hass: HomeAssistant, frame_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    entity_id = _entity_id(hass, "switch", FRAME_ID, "paused")
    await hass.services.async_call("switch", "turn_on", {"entity_id": entity_id}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity_id}, blocking=True)
    assert posted(aioclient_mock, "frame") == [
        {"screen": FRAME_ID, "action": "pause"},
        {"screen": FRAME_ID, "action": "resume"},
    ]


async def test_album_picker_sends_the_album_id(
    hass: HomeAssistant, frame_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    entity_id = _entity_id(hass, "select", FRAME_ID, "album")
    for option in ("Trips (2)", "Built-in", "screensaver"):
        await hass.services.async_call(
            "select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True,
        )
    assert posted(aioclient_mock, "frame") == [
        {"screen": FRAME_ID, "action": "album", "album": "alb-2"},
        {"screen": FRAME_ID, "action": "album", "album": "bundled"},
        {"screen": FRAME_ID, "action": "album", "album": None},
    ]
