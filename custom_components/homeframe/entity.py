"""The device a Homeframe screen is in Home Assistant, and its entities' base."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import HomeframeError
from .const import DOMAIN, KIND_MODEL
from .coordinator import HomeframeConfigEntry, HomeframeCoordinator


def server_identifier(server_id: str) -> tuple[str, str]:
    return (DOMAIN, server_id)


def screen_identifier(server_id: str, screen_id: str) -> tuple[str, str]:
    return (DOMAIN, f"{server_id}:{screen_id}")


def screen_id_from_identifier(server_id: str, identifier: str) -> str | None:
    prefix = f"{server_id}:"
    return identifier[len(prefix):] if identifier.startswith(prefix) else None


def device_name(screen: dict[str, Any]) -> str:
    """The screen's name inside its room's area. Home Assistant puts the area
    first in an entity id, so a TV called "Bedroom" in the Bedroom is "TV"
    (binary_sensor.bedroom_tv_online, not bedroom_bedroom_online), and
    "Kitchen Panel" in the Kitchen is "Panel"."""
    name = str(screen.get("name") or screen["id"]).strip()
    room = str(screen.get("room_name") or "").strip()
    if not room or not name.casefold().startswith(room.casefold()):
        return name
    rest = name[len(room):]
    if rest and rest[0].isalnum():
        return name  # "Dennis's TV" is not in the Den
    return rest.strip(" -:\u2013\u2014") or KIND_MODEL.get(str(screen.get("kind")), "Screen")


def screen_device_info(server_id: str, screen: dict[str, Any]) -> DeviceInfo:
    """One device per screen, in its room's area. Its link to the server's device
    is made where the device is created (`__init__.sync_devices`), by device id:
    Home Assistant 2026.10 deprecates linking by identifier."""
    info = DeviceInfo(
        identifiers={screen_identifier(server_id, str(screen["id"]))},
        name=device_name(screen),
        manufacturer="Homeframe",
        model=KIND_MODEL.get(str(screen.get("kind")), "Screen"),
    )
    if screen.get("room_name"):
        info["suggested_area"] = str(screen["room_name"])
    if screen.get("version"):
        info["sw_version"] = str(screen["version"])
    return info


class HomeframeScreenEntity(CoordinatorEntity[HomeframeCoordinator]):
    """An entity about one screen."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.screen_id = screen_id
        server_id = coordinator.config_entry.runtime_data.info["unique_id"]
        self._attr_unique_id = f"{server_id}:{screen_id}:{key}"
        self._attr_device_info = screen_device_info(server_id, self.screen)

    @property
    def screen(self) -> dict[str, Any]:
        return self.coordinator.data.screens.get(self.screen_id, {"id": self.screen_id})

    @property
    def available(self) -> bool:
        return super().available and self.screen_id in self.coordinator.data.screens


def new_readings(
    screens: dict[str, dict[str, Any]], descriptions: tuple[Any, ...], known: set[tuple[str, str]]
) -> list[tuple[str, Any]]:
    """The (screen, description) pairs whose reading a tablet now reports and
    that have no entity yet; `known` is updated. Never for a screen whose
    entities MQTT discovery already publishes."""
    found = []
    for screen_id, screen in screens.items():
        sensors = screen.get("sensors")
        if screen.get("mqtt") or not isinstance(sensors, dict):
            continue
        for description in descriptions:
            pair = (screen_id, description.key)
            if pair not in known and sensors.get(description.key) is not None:
                known.add(pair)
                found.append((screen_id, description))
    return found


class HomeframeFrameEntity(HomeframeScreenEntity):
    """A control on a Frame (a display-only photo frame): next, previous,
    pause, album. Each one is a POST to /frame."""

    @property
    def frame(self) -> dict[str, Any]:
        return self.screen.get("frame") or {}

    @property
    def available(self) -> bool:
        # A screen that stopped being a Frame keeps its entities until it is
        # removed; they go unavailable rather than send commands it refuses.
        return super().available and bool(self.screen.get("frame"))

    async def _frame(self, action: str, **extra: Any) -> dict[str, Any]:
        client = self.coordinator.config_entry.runtime_data.client
        try:
            return await client.frame({"screen": self.screen_id, "action": action, **extra})
        except HomeframeError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err


def add_frame_entities(
    entry: HomeframeConfigEntry,
    async_add_entities: Callable[[Iterable[Entity]], None],
    make: Callable[[HomeframeCoordinator, str], Iterable[Entity]],
) -> None:
    """Add a platform's Frame entities for every Frame, now and as new ones
    appear in a poll. MQTT or not: MQTT discovery has no Frame controls."""
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            screen_id
            for screen_id, screen in coordinator.data.screens.items()
            if screen_id not in known and screen.get("kind") == "frame"
        ]
        known.update(new)
        entities = [entity for screen_id in new for entity in make(coordinator, screen_id)]
        if entities:
            async_add_entities(entities)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
