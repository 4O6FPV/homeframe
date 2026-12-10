"""A wall screen that plays video on itself, as a media player.

Only for a screen whose "Watch on this screen" is on and whose hardware can
(Homeframe says which: the screen's `watch` in /screens). `play_media` takes a
YouTube link, which the screen plays in YouTube's own embedded player, and
only where the screen also allows YouTube. Pause, play, stop, seek and volume
work on whatever the screen is playing, a film from Plex included.

State comes with the poll (up to 30 seconds behind); a command's result is
shown at once and the next poll is asked for.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import HomeframeError
from .const import DOMAIN
from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeScreenEntity

PARALLEL_UPDATES = 0

_STATES = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "buffering": MediaPlayerState.BUFFERING,
}
_APPS = {"plex": "Plex", "youtube": "YouTube"}
_CONTROL = (
    MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.SEEK
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_MUTE
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """A media player for every screen that can watch, now and as one is switched on."""
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            screen_id
            for screen_id, screen in coordinator.data.screens.items()
            if screen_id not in known and isinstance(screen.get("watch"), dict)
        ]
        known.update(new)
        if new:
            async_add_entities(HomeframeScreenPlayer(coordinator, screen_id) for screen_id in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class HomeframeScreenPlayer(HomeframeScreenEntity, MediaPlayerEntity):
    """What a wall screen is playing on itself."""

    _attr_translation_key = "screen_player"
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_media_content_type = MediaType.VIDEO

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "player")
        # A command's result, shown until the next poll says what is so.
        self._optimistic: dict[str, Any] = {}
        self._seen_at: datetime | None = None

    @property
    def watch(self) -> dict[str, Any] | None:
        found = self.screen.get("watch")
        return found if isinstance(found, dict) else None

    @property
    def playing(self) -> dict[str, Any]:
        found = (self.watch or {}).get("playing")
        return {**(found if isinstance(found, dict) else {}), **self._optimistic}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # Tells a Homeframe screen from a TV: the phone's mini player offers a
        # wall screen's video (it is `tv`-class, which music surfaces skip).
        return {"homeframe_screen": self.screen_id}

    @property
    def available(self) -> bool:
        # "Watch on this screen" switched off: the entity stays, unavailable.
        return super().available and self.watch is not None and bool(self.screen.get("online"))

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = _CONTROL
        if (self.watch or {}).get("youtube"):
            features |= MediaPlayerEntityFeature.PLAY_MEDIA
        return features

    @property
    def state(self) -> MediaPlayerState:
        return _STATES.get(str(self.playing.get("state")), MediaPlayerState.IDLE)

    @property
    def media_title(self) -> str | None:
        return self.playing.get("title") or None

    @property
    def app_name(self) -> str | None:
        return _APPS.get(str(self.playing.get("kind")))

    @property
    def media_duration(self) -> float | None:
        return self.playing.get("duration_s") or None

    @property
    def media_position(self) -> float | None:
        return self.playing.get("position_s") if self.playing.get("state") else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self._seen_at if self.playing.get("state") else None

    @property
    def volume_level(self) -> float | None:
        level = self.playing.get("volume", (self.watch or {}).get("volume"))
        return None if level is None else max(0.0, min(1.0, float(level) / 100))

    @property
    def is_volume_muted(self) -> bool | None:
        return bool(self.playing.get("muted")) if self.playing.get("state") else None

    async def _send(
        self, action: str, optimistic: dict[str, Any] | None = None, **extra: Any
    ) -> None:
        client = self.coordinator.config_entry.runtime_data.client
        try:
            await client.screen_watch({"screen": self.screen_id, "action": action, **extra})
        except HomeframeError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if optimistic:
            self._optimistic.update(optimistic)
            self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_play_media(self, media_type: str, media_id: str, **kwargs: Any) -> None:
        """Play a YouTube link on the screen (YouTube's own embedded player)."""
        await self._send("play", {"state": "buffering", "kind": "youtube"}, url=media_id)

    async def async_media_pause(self) -> None:
        await self._send("pause", {"state": "paused"} if self.playing.get("state") else None)

    async def async_media_play(self) -> None:
        await self._send("resume", {"state": "playing"} if self.playing.get("state") else None)

    async def async_media_stop(self) -> None:
        await self._send("stop", {"state": None})

    async def async_media_seek(self, position: float) -> None:
        await self._send("seek", {"position_s": position}, value=position)

    async def async_set_volume_level(self, volume: float) -> None:
        await self._send("volume", {"volume": round(volume * 100)}, value=round(volume * 100))

    async def async_mute_volume(self, mute: bool) -> None:
        await self._send("mute", {"muted": mute}, value=mute)

    @callback
    def _handle_coordinator_update(self) -> None:
        # A poll is the server's word: it replaces the optimistic state.
        self._optimistic = {}
        self._seen_at = dt_util.utcnow()
        super()._handle_coordinator_update()
