"""Whether each screen is up.

Only for screens whose entities Homeframe does not already publish over MQTT
discovery: a wall screen with MQTT set up already has its availability, status
and screen entities from there, so a second "online" here would be the same
fact twice. A TV's app connection is never published over MQTT (only whether
the TV set is on), so every TV gets one.

A tablet running the Homeframe app also gets **Plugged in**, **Charging**,
**Motion** (only when its camera is ever open: face wake, the security camera
or its motion sensor setting) and **Proximity** (only a tablet with a
proximity sensor), each once the tablet has reported it and, again, only
where MQTT discovery does not already publish them. They follow the 30-second
poll; over MQTT, motion arrives at once. Motion starting is an event too
(event.py).
"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeScreenEntity, new_readings

PARALLEL_UPDATES = 0

# key = the reading's name in a tablet's `sensors`, and the end of the unique id.
TABLET_BINARY_SENSORS: tuple[BinarySensorEntityDescription, ...] = (
    BinarySensorEntityDescription(
        key="plugged", translation_key="plugged", device_class=BinarySensorDeviceClass.PLUG
    ),
    BinarySensorEntityDescription(
        key="charging", device_class=BinarySensorDeviceClass.BATTERY_CHARGING
    ),
    BinarySensorEntityDescription(key="motion", device_class=BinarySensorDeviceClass.MOTION),
    BinarySensorEntityDescription(
        key="proximity",
        translation_key="proximity",
        device_class=BinarySensorDeviceClass.OCCUPANCY,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()
    known_readings: set[tuple[str, str]] = set()

    @callback
    def add_new() -> None:
        readings = [
            TabletBinarySensor(coordinator, screen_id, description)
            for screen_id, description in new_readings(
                coordinator.data.screens, TABLET_BINARY_SENSORS, known_readings
            )
        ]
        if readings:
            async_add_entities(readings)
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


class TabletBinarySensor(HomeframeScreenEntity, BinarySensorEntity):
    """Something a tablet running the Homeframe app says is so, or not."""

    def __init__(
        self,
        coordinator: HomeframeCoordinator,
        screen_id: str,
        description: BinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, screen_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        value = (self.screen.get("sensors") or {}).get(self.entity_description.key)
        return value if isinstance(value, bool) else None
