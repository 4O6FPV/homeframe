"""A Frame's Paused switch: on holds the current photo, off resumes the slideshow."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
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
        lambda coordinator, screen_id: (HomeframeFramePaused(coordinator, screen_id),),
    )


class HomeframeFramePaused(HomeframeFrameEntity, SwitchEntity):
    """Whether the Frame's slideshow is paused."""

    _attr_translation_key = "paused"

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "paused")
        # What Homeframe answered the last command, shown until the next poll
        # (otherwise the switch would flick back for up to 30 seconds).
        self._optimistic: bool | None = None

    @property
    def is_on(self) -> bool:
        if self._optimistic is not None:
            return self._optimistic
        return bool(self.frame.get("paused"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, paused: bool) -> None:
        answer = await self._frame("pause" if paused else "resume")
        self._optimistic = bool(answer.get("paused", paused))
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    @callback
    def _handle_coordinator_update(self) -> None:
        # A poll is the server's word: it replaces the optimistic state.
        self._optimistic = None
        super()._handle_coordinator_update()
