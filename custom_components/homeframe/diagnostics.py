"""Diagnostics for a Homeframe config entry, with the API token redacted."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_TOKEN
from .coordinator import HomeframeConfigEntry

TO_REDACT = {CONF_TOKEN, "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HomeframeConfigEntry
) -> dict[str, Any]:
    data = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "server": async_redact_data(data.info, TO_REDACT),
        "screens": asdict(data.coordinator.data) if data.coordinator.data else None,
        "last_update_success": data.coordinator.last_update_success,
    }
