"""The official weather warnings Homeframe reads itself, in Home Assistant (#240).

Homeframe can read warnings straight from the source: the National Weather
Service, Deutscher Wetterdienst and MeteoAlarm (Settings -> Calendars &
weather). Those never reached Home Assistant, so an automation could not
use them. They come with the 30-second poll (`weather_alerts`) and show as
entities on the server's device:

- **Weather warnings** (sensor): how many are in effect; the `warnings`
  attribute lists them, most severe first (event, headline, severity,
  urgency, certainty, onset, until, area, sender), and `highest` is the most
  severe one's severity (None when there is none). The long description and
  instruction stay on Homeframe's screens: Home Assistant's recorder warns
  about attributes that large.
- **Extreme / Severe / Moderate / Minor weather warning** (binary sensors,
  safety class): on while a warning of exactly that severity is in effect;
  `events` names them.

Warnings Homeframe reads from Home Assistant's own integrations are not
sent back: Home Assistant has those already. A server older than this sends
no `weather_alerts`, and then there are no such entities.
"""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import HomeframeCoordinator
from .entity import server_identifier

#: The severities a binary sensor is made for, most severe first ("unknown"
#: counts in the sensor only).
SEVERITIES = ("extreme", "severe", "moderate", "minor")
ORDER = (*SEVERITIES, "unknown")
#: What of each warning goes into the sensor's attributes.
FIELDS = ("event", "headline", "severity", "urgency", "certainty", "onset", "until", "area",
          "sender")


def warnings_of(coordinator: HomeframeCoordinator) -> list[dict[str, Any]]:
    """The warnings in effect as the last poll had them (none on an old server)."""
    data = coordinator.data
    return list(getattr(data, "weather_alerts", None) or [])


def highest(warnings: list[dict[str, Any]]) -> str | None:
    found = [str(w.get("severity") or "unknown") for w in warnings]
    ranked = [s for s in ORDER if s in found]
    return ranked[0] if ranked else None


class HomeframeServerEntity(CoordinatorEntity[HomeframeCoordinator]):
    """An entity on the Homeframe server's own device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: HomeframeCoordinator, key: str) -> None:
        super().__init__(coordinator)
        server_id = str(coordinator.config_entry.runtime_data.info["unique_id"])
        self._attr_unique_id = f"{server_id}:{key}"
        self._attr_device_info = DeviceInfo(identifiers={server_identifier(server_id)})
