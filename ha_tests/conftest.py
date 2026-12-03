"""Fixtures for the Homeframe integration's tests (pytest-homeassistant-custom-component)."""

from __future__ import annotations

from typing import Any

import pytest

from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.homeframe.const import CONF_TOKEN, DOMAIN
from .harness import AiohttpClientMocker, MockConfigEntry

URL = "http://homeframe.local:8080"
TOKEN = "hfm_test-token"  # noqa: S105 - a test value
SERVER_ID = "0123456789abcdef0123456789abcdef"
API = f"{URL}/api/integration/v1"

INFO: dict[str, Any] = {
    "name": "Homeframe",
    "version": "0.1.0",
    "api": 1,
    "unique_id": SERVER_ID,
    "mqtt_entities": True,
}

SCREENS: dict[str, Any] = {
    "screens": [
        # A wall screen already published over MQTT discovery: a device, no entities.
        {"id": "kitchen", "name": "Kitchen", "kind": "wall", "room": "kitchen",
         "room_name": "Kitchen", "online": True, "screen": "on", "mqtt": True},
        # A tablet with no MQTT: online and screen entities.
        {"id": "hall-tablet", "name": "Hall Tablet", "kind": "tablet", "room": "hall",
         "room_name": "Hall", "online": False, "screen": "off", "mqtt": False},
        # A TV: online, and what it is doing.
        {"id": "tv:lounge-tv", "name": "Living Room", "kind": "tv", "room": "living_room",
         "room_name": "Living Room", "online": True, "screen": "on", "version": "1.4.0",
         "mqtt": False, "activity": {"state": "home", "app": "", "title": "", "awake": True}},
    ],
    "rooms": [
        {"id": "hall", "name": "Hall"},
        {"id": "kitchen", "name": "Kitchen"},
        {"id": "living_room", "name": "Living Room"},
    ],
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/homeframe in every test."""


@pytest.fixture(autouse=True)
async def core_integration(hass: HomeAssistant) -> None:
    """Home Assistant's own core integration, always loaded in a real Home
    Assistant: the scoped voice agent's conversation integration needs it."""
    assert await async_setup_component(hass, "homeassistant", {})


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=SCREENS)
    for path in ("alert", "display", "announce", "note", "tv_command", "notify_person"):
        aioclient_mock.post(f"{API}/{path}", json={"ok": True})
    # Scoped voice (#68): no Kid or Guest tablet unless a test says so.
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    return aioclient_mock


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Homeframe",
        minor_version=2,
        unique_id=SERVER_ID,
        data={CONF_URL: URL, CONF_TOKEN: TOKEN},
    )


@pytest.fixture
async def loaded_entry(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> MockConfigEntry:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


def posted(aioclient_mock: AiohttpClientMocker, path: str) -> list[dict[str, Any]]:
    """The JSON bodies POSTed to one API path, in order."""
    return [
        call[2]
        for call in aioclient_mock.mock_calls
        if call[0] == "POST" and str(call[1]).endswith(f"/api/integration/v1/{path}")
    ]


def device_for(registry: Any, identifier: tuple[str, str], entry_id: str) -> Any:
    """The device with this identifier under one config entry, on Home Assistant
    before and after 2026.10 (which deprecates `async_get_device(identifiers=...)`:
    identifiers are no longer unique across config entries)."""
    find = getattr(registry, "async_get_device_by_identifier", None)
    if find is not None:
        return find(identifier, entry_id)
    return registry.async_get_device(identifiers={identifier})
