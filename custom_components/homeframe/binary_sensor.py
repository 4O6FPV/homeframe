"""Whether each screen is up.

Only for screens whose entities Homeframe does not already publish over MQTT
discovery: a wall screen with MQTT set up already has its availability, status
and screen entities from there, so a second "online" here would be the same
fact twice. A TV's app connection is never published over MQTT (only whether
the TV set is on), so every TV gets one.
"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeScreenEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            screen_id
            for screen_id, screen in coordinator.data.screens.items()
            if screen_id not in known and not screen.get("mqtt")
        ]
        known.update(new)
        if new:
            async_add_entities(HomeframeOnline(coordinator, screen_id) for screen_id in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class HomeframeOnline(HomeframeScreenEntity, BinarySensorEntity):
    """The screen is reporting to Homeframe."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "online"

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "online")

    @property
    def is_on(self) -> bool:
        return bool(self.screen.get("online"))
