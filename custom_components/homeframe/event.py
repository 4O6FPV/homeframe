"""Motion detected: an event each time a tablet's motion starts.

For a tablet running the Homeframe app whose camera ever looks (it has a
**Motion** sensor), and only where MQTT discovery does not already publish
`event.<tablet>_motion_detected`. An automation that should run once per
arrival triggers on this; one that reads a state uses the Motion sensor.

The integration polls, and an event is not a state, so Homeframe says when
motion last began (`sensors.motion_started`) and the event fires when that
time has changed: at the next poll, within 30 seconds, and once however often
motion began in between. Motion that was already on when Home Assistant or
Homeframe started is not somebody arriving, and fires nothing. Over MQTT the
event arrives at once. A Homeframe server from before `motion_started` gets
the next best thing: the event when a poll finds Motion on after a poll that
found it off.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeScreenEntity

PARALLEL_UPDATES = 0

#: The one event type, the same as MQTT discovery's.
MOTION_EVENT = "motion"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def add_new() -> None:
        # A tablet gets it with its Motion sensor: once it has said whether
        # anything moves, which can be in a later poll.
        new = [
            screen_id
            for screen_id, screen in coordinator.data.screens.items()
            if screen_id not in known
            and not screen.get("mqtt")
            and isinstance(screen.get("sensors"), dict)
            and screen["sensors"].get("motion") is not None
        ]
        known.update(new)
        if new:
            async_add_entities(TabletMotionEvent(coordinator, screen_id) for screen_id in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class TabletMotionEvent(HomeframeScreenEntity, EventEntity):
    """Motion started in front of a tablet."""

    _attr_device_class = EventDeviceClass.MOTION
    _attr_event_types = [MOTION_EVENT]
    _attr_translation_key = "motion_detected"

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "motion_detected")
        # What the poll that made this entity found: where things stand, not
        # something that just happened.
        self._started, self._moving = self._read()

    def _read(self) -> tuple[str | None, bool | None]:
        """(when motion last began, whether anything moves now), as the last
        poll has them; None for what the tablet or the server did not say."""
        sensors: Any = self.screen.get("sensors")
        if not isinstance(sensors, dict):
            return None, None
        started, moving = sensors.get("motion_started"), sensors.get("motion")
        return (
            started if isinstance(started, str) and started else None,
            moving if isinstance(moving, bool) else None,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        started, moving = self._read()
        if started is not None:
            began = started != self._started
        elif self._started is not None:
            # The server started again and has seen no motion begin yet.
            began = False
        else:
            # A server that does not say when: off at one poll, on at the next.
            began = moving is True and self._moving is False
        if self.screen_id in self.coordinator.data.screens:
            self._started, self._moving = started, moving
        if began:
            self._trigger_event(MOTION_EVENT)
        super()._handle_coordinator_update()
