"""A Frame's Next photo and Previous photo buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeFrameEntity, add_frame_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    add_frame_entities(
        entry,
        async_add_entities,
        lambda coordinator, screen_id: (
            HomeframeFrameButton(coordinator, screen_id, "next"),
            HomeframeFrameButton(coordinator, screen_id, "previous"),
        ),
    )


class HomeframeFrameButton(HomeframeFrameEntity, ButtonEntity):
    """Step the Frame's slideshow one photo forward or back."""

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str, action: str) -> None:
        key = f"{action}_photo"
        super().__init__(coordinator, screen_id, key)
        self._attr_translation_key = key
        self._action = action

    async def async_press(self) -> None:
        await self._frame(self._action)
