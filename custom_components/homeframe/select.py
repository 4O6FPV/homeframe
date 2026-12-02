"""A Frame's Album picker: one album from the picture library, or the
screen's screensaver photos.

The options are album names (what a person picks), mapped back to ids here.
Names are not unique in the library, so a repeated name gets " (2)", " (3)"
in the library's order (oldest first), which keeps each option stable. The
screensaver choice is the fixed option `screensaver`, translated in the UI
("Screensaver photos"), so an automation can name it in any language.
"""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeFrameEntity, add_frame_entities

PARALLEL_UPDATES = 0

# The option for "no album: the screen's screensaver photos" (album null).
SCREENSAVER = "screensaver"


def album_options(albums: dict[str, str]) -> dict[str, str | None]:
    """Option -> album id (None for the screensaver photos), in display order."""
    options: dict[str, str | None] = {SCREENSAVER: None}
    for album_id, name in albums.items():
        option, n = name, 1
        while option in options:
            n += 1
            option = f"{name} ({n})"
        options[option] = album_id
    return options


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_frame_entities(
        entry,
        async_add_entities,
        lambda coordinator, screen_id: (HomeframeFrameAlbum(coordinator, screen_id),),
    )


class HomeframeFrameAlbum(HomeframeFrameEntity, SelectEntity):
    """Which album the Frame shows."""

    _attr_translation_key = "album"

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "album")
        # The album just picked, shown until the next poll confirms it.
        self._optimistic: str | None = None

    @property
    def _options(self) -> dict[str, str | None]:
        return album_options(self.coordinator.data.albums)

    @property
    def options(self) -> list[str]:
        return list(self._options)

    @property
    def current_option(self) -> str | None:
        if self._optimistic is not None:
            return self._optimistic
        albums = self.frame.get("albums") or []
        if not albums:
            return SCREENSAVER
        if len(albums) > 1:
            return None  # several albums (set in the admin): none of the options
        by_id = {album_id: option for option, album_id in self._options.items()}
        return by_id.get(albums[0])

    async def async_select_option(self, option: str) -> None:
        await self._frame("album", album=self._options[option])
        self._optimistic = option
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._optimistic = None
        super()._handle_coordinator_update()
