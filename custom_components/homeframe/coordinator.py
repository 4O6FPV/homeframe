"""Polls Homeframe for its screens: the devices, and whether each one is up."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import HomeframeAuthError, HomeframeClient, HomeframeError
from .const import DOMAIN, SCAN_INTERVAL

if TYPE_CHECKING:
    from .relay import Relay
    from .scoped_voice import ScopedVoiceManager

_LOGGER = logging.getLogger(__name__)


@dataclass
class HomeframeScreens:
    """What one poll found."""

    screens: dict[str, dict[str, Any]] = field(default_factory=dict)
    rooms: dict[str, str] = field(default_factory=dict)
    # The picture library's albums (id -> name), for a Frame's album picker.
    albums: dict[str, str] = field(default_factory=dict)
    # Whether to announce the server on this network for new screens
    # (relay.py). Absent on a server older than the switch: yes.
    relay: bool = True
    # What voice may decide without asking Homeframe (#241, intent.py): the
    # words Homeframe's own lists answer to, or None on a server that does not
    # say (ask every time); and whether any screen's voice is held to a Kid,
    # Guest or cautious profile (ask every time then, too).
    own_lists: frozenset[str] | None = None
    voice_held: bool = True
    # The official weather warnings Homeframe reads itself (NWS, DWD,
    # MeteoAlarm), most severe first, for the warnings sensors (weather_warnings.py,
    # #240). None on a server older than them: no such sensors.
    weather_alerts: list[dict[str, Any]] | None = None


@dataclass
class HomeframeData:
    """What a loaded config entry carries (entry.runtime_data)."""

    client: HomeframeClient
    coordinator: HomeframeCoordinator
    info: dict[str, Any]
    # Kid and Guest tablets' voice through the scoped agent (#68).
    voice: ScopedVoiceManager | None = None
    # The server announced on this network for new screens (relay.py).
    relay: Relay | None = None


type HomeframeConfigEntry = ConfigEntry[HomeframeData]


class HomeframeCoordinator(DataUpdateCoordinator[HomeframeScreens]):
    """Every screen Homeframe drives, polled every 30 seconds."""

    config_entry: HomeframeConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: HomeframeConfigEntry, client: HomeframeClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client

    async def _async_update_data(self) -> HomeframeScreens:
        try:
            body = await self.client.screens()
        except HomeframeAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HomeframeError as err:
            raise UpdateFailed(f"Homeframe did not answer: {err}") from err
        voice = body.get("voice")
        lists = voice.get("lists") if isinstance(voice, dict) else None
        alerts = body.get("weather_alerts")
        return HomeframeScreens(
            weather_alerts=([a for a in alerts if isinstance(a, dict)]
                            if isinstance(alerts, list) else None),
            own_lists=(frozenset(str(name).casefold() for name in lists)
                       if isinstance(lists, list) else None),
            voice_held=not isinstance(voice, dict) or voice.get("held") is not False,
            screens={
                str(screen["id"]): screen
                for screen in body.get("screens", [])
                if isinstance(screen, dict) and screen.get("id")
            },
            rooms={
                str(room["id"]): str(room.get("name") or room["id"])
                for room in body.get("rooms", [])
                if isinstance(room, dict) and room.get("id")
            },
            # Absent on a server older than Frames: no albums, no Frames either.
            albums={
                str(album["id"]): str(album.get("name") or album["id"])
                for album in body.get("albums") or []
                if isinstance(album, dict) and album.get("id")
            },
            relay=body.get("relay") is not False,
        )
