"""What each screen is showing, and what each TV is doing.

- **Screen** (on, off, the screensaver...): only for wall screens and tablets
  Homeframe does not publish over MQTT discovery (MQTT already has a "Screen"
  and a "Screen mode" for them). Not for TVs: whether a TV set is on is
  MQTT's `binary_sensor.<room>_tv_screen`.
- **Activity**, every TV: home, screensaver, playing, paused or idle, with the
  app, the title and whether the box is awake as attributes. It follows
  Homeframe's `homeframe_tv_activity` event the moment the TV reports a change
  (fast enough for "lights down when a film starts"); the 30-second poll keeps
  it right after a restart.
- **Battery**, **Battery temperature** and **Illuminance**, a tablet running
  the Homeframe app, each only once the tablet has reported it (a tablet with
  no light sensor has no Illuminance), and only where MQTT discovery does not
  already publish the same entities. They follow the 30-second poll.
- **Weather warnings**, on the server's device: the official warnings
  Homeframe reads itself, counted, with the list as an attribute
  (weather_warnings.py).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import LIGHT_LUX, PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EVENT_TV_ACTIVITY, TV_ACTIVITY_STATES
from .coordinator import HomeframeConfigEntry, HomeframeCoordinator
from .entity import HomeframeScreenEntity, new_readings
from .weather_warnings import FIELDS, HomeframeServerEntity, highest, warnings_of

# What the Activity sensor carries besides its state.
ACTIVITY_ATTRIBUTES = ("app", "app_name", "title", "subtitle", "media_state", "display",
                       "home_visible", "awake")

PARALLEL_UPDATES = 0


# key = the reading's name in `sensors`, and the end of the unique id.
TABLET_SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
    ),
    SensorEntityDescription(
        key="battery_temperature",
        translation_key="battery_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="illuminance",
        device_class=SensorDeviceClass.ILLUMINANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=LIGHT_LUX,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    known: set[str] = set()
    # (screen, reading) pairs already added: a reading can first appear in a
    # later poll (the light level, once the tablet's kiosk is in front).
    known_readings: set[tuple[str, str]] = set()
    # The weather warnings sensor, once the server sends them (weather_warnings.py).
    warnings_added: list[bool] = []

    @callback
    def add_new() -> None:
        readings = [
            TabletSensor(coordinator, screen_id, description)
            for screen_id, description in new_readings(
                coordinator.data.screens, TABLET_SENSORS, known_readings
            )
        ]
        if readings:
            async_add_entities(readings)
        new = [
            screen_id
            for screen_id, screen in coordinator.data.screens.items()
            if screen_id not in known
        ]
        known.update(new)
        screens = coordinator.data.screens
        entities: list[SensorEntity] = [
            HomeframeScreenState(coordinator, screen_id)
            for screen_id in new
            if not screens[screen_id].get("mqtt") and screens[screen_id].get("kind") != "tv"
        ]
        entities += [
            HomeframeTvActivity(coordinator, screen_id)
            for screen_id in new
            if screens[screen_id].get("kind") == "tv"
        ]
        if not warnings_added and coordinator.data.weather_alerts is not None:
            warnings_added.append(True)
            entities.append(HomeframeWeatherWarnings(coordinator))
        if entities:
            async_add_entities(entities)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class TabletSensor(HomeframeScreenEntity, SensorEntity):
    """One reading a tablet running the Homeframe app reports about itself."""

    def __init__(
        self,
        coordinator: HomeframeCoordinator,
        screen_id: str,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, screen_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | int | None:
        value = (self.screen.get("sensors") or {}).get(self.entity_description.key)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class HomeframeScreenState(HomeframeScreenEntity, SensorEntity):
    """The screen's state as Homeframe last heard it."""

    _attr_translation_key = "screen"

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "screen")

    @property
    def native_value(self) -> str | None:
        value = self.screen.get("screen")
        return str(value) if value else None


class HomeframeTvActivity(HomeframeScreenEntity, SensorEntity):
    """What the TV is doing, as it last told Homeframe."""

    _attr_translation_key = "activity"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = TV_ACTIVITY_STATES

    def __init__(self, coordinator: HomeframeCoordinator, screen_id: str) -> None:
        super().__init__(coordinator, screen_id, "activity")
        self._server_id = str(coordinator.config_entry.runtime_data.info["unique_id"])
        # The latest event, newer than the last poll until the next one.
        self._heard: dict[str, Any] | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT_TV_ACTIVITY, self._on_event, self._mine)
        )

    @callback
    def _mine(self, event_data: Any) -> bool:
        data = event_data.data if isinstance(event_data, Event) else event_data
        return (
            str(data.get("server") or "") == self._server_id
            and f"tv:{data.get('tv')}" == self.screen_id
        )

    @callback
    def _on_event(self, event: Event) -> None:
        self._heard = dict(event.data)
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._heard = None
        super()._handle_coordinator_update()

    @property
    def _activity(self) -> dict[str, Any]:
        return self._heard or self.screen.get("activity") or {}

    @property
    def native_value(self) -> str | None:
        state = self._activity.get("state")
        return state if state in TV_ACTIVITY_STATES else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        activity = self._activity
        return {key: activity.get(key) for key in ACTIVITY_ATTRIBUTES if key in activity}


class HomeframeWeatherWarnings(HomeframeServerEntity, SensorEntity):
    """How many official weather warnings Homeframe has read itself (weather_warnings.py)."""

    _attr_translation_key = "weather_warnings"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: HomeframeCoordinator) -> None:
        super().__init__(coordinator, "weather_warnings")

    @property
    def native_value(self) -> int:
        return len(warnings_of(self.coordinator))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        warnings = warnings_of(self.coordinator)
        return {
            "highest": highest(warnings),
            "warnings": [{key: w.get(key) for key in FIELDS} for w in warnings],
        }
