"""The device a Homeframe screen is in Home Assistant, and its entities' base."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, KIND_MODEL
from .coordinator import HomeframeCoordinator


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
