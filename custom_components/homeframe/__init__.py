"""Homeframe: Home Assistant connected to the house's wall screens, tablets and TVs.

The Homeframe server (installed with Docker, or as the Home Assistant add-on)
drives the screens; this integration connects Home Assistant to it with an API
token made in Homeframe's admin. It gives automations services — raise and
clear an alert, show a camera, show a message or page, announce, leave a note,
send the TVs a command, request a movie or a show in Seerr (and its voice
intent) — a device per screen to aim them at, each TV's
activity as a sensor, and a Frame's controls (next, previous, pause, album).
"""

from __future__ import annotations

import inspect
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_URL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import HomeframeAuthError, HomeframeClient, HomeframeError
from .const import CONF_TOKEN, DOMAIN, KIND_MODEL
from .coordinator import HomeframeConfigEntry, HomeframeCoordinator, HomeframeData
from .entity import screen_device_info, screen_id_from_identifier, server_identifier
from .intent import async_setup_intents
from .relay import Relay
from .scoped_voice import ScopedVoiceManager
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CONVERSATION,
    Platform.EVENT,
    Platform.MEDIA_PLAYER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """The services exist whether or not a server is loaded (they say so)."""
    async_setup_services(hass)
    await async_setup_intents(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HomeframeConfigEntry) -> bool:
    client = HomeframeClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN]
    )
    try:
        info = await client.info()
    except HomeframeAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except HomeframeError as err:
        raise ConfigEntryNotReady(f"Homeframe did not answer: {err}") from err

    coordinator = HomeframeCoordinator(hass, entry, client)
    entry.runtime_data = HomeframeData(client=client, coordinator=coordinator, info=info)
    await coordinator.async_config_entry_first_refresh()

    server_id = str(info["unique_id"])
    registry = dr.async_get(hass)
    server_device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={server_identifier(server_id)},
        name=str(info.get("name") or "Homeframe"),
        manufacturer="Homeframe",
        model="Homeframe server",
        sw_version=str(info.get("version") or "") or None,
        configuration_url=f"{client.url}/admin",
    )

    @callback
    def sync_devices() -> None:
        # A device per screen, entities or not: it is what the services' screen
        # picker lists, even for a wall screen whose entities come from MQTT.
        for screen in coordinator.data.screens.values():
            registry.async_get_or_create(
                config_entry_id=entry.entry_id,
                **screen_device_info(server_id, screen),
                **_under(registry, server_device, server_id),
            )

    sync_devices()
    entry.async_on_unload(coordinator.async_add_listener(sync_devices))

    # Kid and Guest tablets' voice through the scoped agent (#68): kept in step
    # with Homeframe on every poll (scoped_voice.py).
    def agent_entity_id() -> str | None:
        return er.async_get(hass).async_get_entity_id(
            "conversation", DOMAIN, f"{server_id}:scoped_voice")

    voice = ScopedVoiceManager(hass, entry.entry_id, client, agent_entity_id)
    entry.runtime_data.voice = voice
    entry.async_on_unload(voice.async_stop)

    @callback
    def sync_voice() -> None:
        entry.async_create_background_task(hass, voice.async_sync(), "homeframe_scoped_voice")

    entry.async_on_unload(coordinator.async_add_listener(sync_voice))

    # New screens on Home Assistant's network find the server through it
    # (relay.py): announced while Homeframe wants it, withdrawn on unload.
    relay = Relay(hass, client.url, server_id)
    entry.runtime_data.relay = relay
    entry.async_on_unload(relay.async_stop)

    @callback
    def sync_relay() -> None:
        entry.async_create_background_task(
            hass, relay.async_set(coordinator.data.relay), "homeframe_relay"
        )

    await relay.async_set(coordinator.data.relay)
    entry.async_on_unload(coordinator.async_add_listener(sync_relay))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _under(registry: dr.DeviceRegistry, server: dr.DeviceEntry, server_id: str) -> dict[str, Any]:
    """The screen's link to the server's device: by device id where Home Assistant
    takes one (2026.10 deprecates `via_device`, removing it in 2027.8), by
    identifier on the releases before."""
    if "via_device_id" in inspect.signature(registry.async_get_or_create).parameters:
        return {"via_device_id": server.id}
    return {"via_device": server_identifier(server_id)}


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 → 1.2: TVs' screen ids gained "tv:", so the bedroom's wall and its TV
    (both "bedroom" before) are two devices. A TV is the device whose model
    is TV, and the screen whose only entity is "online" (a tablet also has
    "screen"; an MQTT wall has none here)."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        server_id = str(entry.unique_id)
        entities = er.async_get(hass)
        mine = er.async_entries_for_config_entry(entities, entry.entry_id)
        keys: dict[str, set[str]] = {}
        for item in mine:
            screen, _sep, key = item.unique_id.removeprefix(f"{server_id}:").rpartition(":")
            if screen:
                keys.setdefault(screen, set()).add(key)
        tvs = {
            screen for screen, found in keys.items()
            if found == {"online"} and not screen.startswith("tv:")
        }
        devices = dr.async_get(hass)
        listed = dr.async_entries_for_config_entry(devices, entry.entry_id)
        by_identifier = {i: d for d in listed for i in d.identifiers}
        for device in listed:
            for domain, identifier in device.identifiers:
                screen = screen_id_from_identifier(server_id, identifier)
                if domain != DOMAIN or not screen or screen.startswith("tv:"):
                    continue
                if device.model == KIND_MODEL["tv"]:
                    tvs.add(screen)
                if screen not in tvs:
                    continue
                moved = (DOMAIN, f"{server_id}:tv:{screen}")
                # The server upgraded first: this integration, still the old one,
                # made the TV again under its new id. Keep the original (its
                # entity ids, history, area) and drop the copy.
                copy = by_identifier.get(moved)
                if copy is not None and copy.id != device.id:
                    for item in er.async_entries_for_device(entities, copy.id, True):
                        entities.async_remove(item.entity_id)
                    devices.async_remove_device(copy.id)
                devices.async_update_device(device.id, new_identifiers={moved})
        for item in mine:
            screen, _sep, key = item.unique_id.removeprefix(f"{server_id}:").rpartition(":")
            if screen not in tvs:
                continue
            unique_id = f"{server_id}:tv:{screen}:{key}"
            copy_id = entities.async_get_entity_id(item.domain, DOMAIN, unique_id)
            if copy_id is not None and copy_id != item.entity_id:
                entities.async_remove(copy_id)
            entities.async_update_entity(item.entity_id, new_unique_id=unique_id)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomeframeConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry
) -> bool:
    """A screen's device may be deleted once Homeframe no longer has the screen."""
    data: HomeframeData = entry.runtime_data
    server_id = str(data.info["unique_id"])
    for domain, identifier in device.identifiers:
        if domain != DOMAIN:
            continue
        if identifier == server_id:
            return False
        screen_id = screen_id_from_identifier(server_id, identifier)
        if screen_id is not None and screen_id in data.coordinator.data.screens:
            return False
    return True
