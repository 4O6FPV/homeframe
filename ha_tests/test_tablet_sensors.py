"""A tablet's own sensors as entities: battery, charging, the room's light, motion (#85),
and motion starting as an event (#247)."""

from __future__ import annotations

import copy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.homeframe.const import DOMAIN

from .conftest import API, INFO, SCREENS, SERVER_ID
from .harness import AiohttpClientMocker, MockConfigEntry

TABLET = "hall-tablet"
READINGS = (
    ("sensor", "battery"), ("sensor", "battery_temperature"), ("sensor", "illuminance"),
    ("binary_sensor", "plugged"), ("binary_sensor", "charging"), ("binary_sensor", "motion"),
    ("binary_sensor", "proximity"),
)


def _screens(sensors: dict[str, Any] | None, *, mqtt: bool = False) -> dict[str, Any]:
    body = copy.deepcopy(SCREENS)
    for screen in body["screens"]:
        if screen["id"] == TABLET:
            screen.update({"online": True, "screen": "on", "mqtt": mqtt, "sensors": sensors})
    return body


async def _setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry,
    screens: dict[str, Any],
) -> None:
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=screens)
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(
    hass: HomeAssistant, platform: str, key: str, screen_id: str = TABLET
) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{SERVER_ID}:{screen_id}:{key}"
    )


async def test_a_tablets_readings_are_entities_on_its_device(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry, _screens({
        "battery": 82, "plugged": True, "charging": False, "battery_temperature": 31.5,
        "illuminance": 142, "motion": True, "proximity": False,
    }))
    entities = er.async_get(hass)
    devices = {entities.async_get(_entity_id(hass, platform, key)).device_id
               for platform, key in READINGS}
    online = entities.async_get(_entity_id(hass, "binary_sensor", "online"))
    assert devices == {online.device_id}

    battery = hass.states.get(_entity_id(hass, "sensor", "battery"))
    assert battery.state == "82"
    assert battery.attributes["device_class"] == "battery"
    assert battery.attributes["unit_of_measurement"] == "%"
    light = hass.states.get(_entity_id(hass, "sensor", "illuminance"))
    assert light.state == "142"
    assert light.attributes["device_class"] == "illuminance"
    assert light.attributes["unit_of_measurement"] == "lx"
    assert light.attributes["state_class"] == "measurement"
    temperature = hass.states.get(_entity_id(hass, "sensor", "battery_temperature"))
    assert temperature.attributes["device_class"] == "temperature"
    assert float(temperature.state) == 31.5

    plugged = hass.states.get(_entity_id(hass, "binary_sensor", "plugged"))
    assert (plugged.state, plugged.attributes["device_class"]) == ("on", "plug")
    charging = hass.states.get(_entity_id(hass, "binary_sensor", "charging"))
    assert (charging.state, charging.attributes["device_class"]) == ("off", "battery_charging")
    motion = hass.states.get(_entity_id(hass, "binary_sensor", "motion"))
    assert (motion.state, motion.attributes["device_class"]) == ("on", "motion")
    proximity = hass.states.get(_entity_id(hass, "binary_sensor", "proximity"))
    assert (proximity.state, proximity.attributes["device_class"]) == ("off", "occupancy")

    # Nothing of the kind on a wall screen or a TV.
    for other in ("kitchen", "tv:lounge-tv"):
        for platform, key in READINGS:
            assert _entity_id(hass, platform, key, other) is None, (other, key)


async def test_only_what_the_tablet_reports_and_never_beside_mqtt(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    # No light sensor, a camera that never looks: a battery and its cable only.
    await _setup(hass, aioclient_mock, config_entry, _screens({"battery": 60, "plugged": False}))
    assert _entity_id(hass, "sensor", "battery") is not None
    assert _entity_id(hass, "binary_sensor", "plugged") is not None
    for platform, key in (("sensor", "illuminance"), ("binary_sensor", "motion"),
                          ("binary_sensor", "charging"), ("sensor", "battery_temperature")):
        assert _entity_id(hass, platform, key) is None, key


async def test_mqtt_already_publishes_them(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry,
                 _screens({"battery": 60, "plugged": False, "illuminance": 12}, mqtt=True))
    for platform, key in READINGS:
        assert _entity_id(hass, platform, key) is None, key


async def test_a_reading_that_arrives_later_gets_its_entity_and_follows_the_poll(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry, _screens({"battery": 60}))
    assert _entity_id(hass, "sensor", "illuminance") is None

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/screens", json=_screens({"battery": 59, "illuminance": 7.5}))
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    await config_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(_entity_id(hass, "sensor", "battery")).state == "59"
    assert hass.states.get(_entity_id(hass, "sensor", "illuminance")).state == "7.5"

    # The kiosk goes behind something: no level for now, the entity stays.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/screens", json=_screens({"battery": 59}))
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    await config_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_entity_id(hass, "sensor", "illuminance")).state == "unknown"


# --- motion as an event (#247) -------------------------------------------------


async def _poll(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, entry: MockConfigEntry,
    sensors: dict[str, Any] | None,
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/screens", json=_screens(sensors))
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_motion_starting_is_an_event_on_the_tablets_device(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    # Motion already on as Home Assistant starts: nobody arrived just now.
    await _setup(hass, aioclient_mock, config_entry, _screens({
        "battery": 82, "motion": True, "motion_started": "2026-12-10T08:00:00+00:00",
    }))
    entity_id = _entity_id(hass, "event", "motion_detected")
    assert entity_id is not None
    entities = er.async_get(hass)
    motion = entities.async_get(_entity_id(hass, "binary_sensor", "motion"))
    assert entities.async_get(entity_id).device_id == motion.device_id
    state = hass.states.get(entity_id)
    assert state.state == "unknown", "nothing has happened yet"
    assert state.attributes["device_class"] == "motion"
    assert state.attributes["event_types"] == ["motion"]

    # The same motion at the next poll: still nothing.
    await _poll(hass, aioclient_mock, config_entry, {
        "battery": 82, "motion": False, "motion_started": "2026-12-10T08:00:00+00:00",
    })
    assert hass.states.get(entity_id).state == "unknown"

    # Motion began again: one event.
    await _poll(hass, aioclient_mock, config_entry, {
        "battery": 82, "motion": True, "motion_started": "2026-12-10T08:05:10+00:00",
    })
    first = hass.states.get(entity_id)
    assert first.state != "unknown"
    assert first.attributes["event_type"] == "motion"

    # It goes on, then stops: no second event.
    for moving in (True, False):
        await _poll(hass, aioclient_mock, config_entry, {
            "battery": 82, "motion": moving, "motion_started": "2026-12-10T08:05:10+00:00",
        })
        assert hass.states.get(entity_id).state == first.state

    # Motion that began and ended between two polls is an event all the same.
    await _poll(hass, aioclient_mock, config_entry, {
        "battery": 82, "motion": False, "motion_started": "2026-12-10T08:07:00+00:00",
    })
    second = hass.states.get(entity_id)
    assert second.state not in ("unknown", first.state)

    # Homeframe restarts (it has seen no motion begin yet) with motion on: nothing.
    await _poll(hass, aioclient_mock, config_entry, {"battery": 82, "motion": True})
    assert hass.states.get(entity_id).state == second.state
    # And the first motion after that is an event.
    await _poll(hass, aioclient_mock, config_entry, {
        "battery": 82, "motion": True, "motion_started": "2026-12-10T09:00:00+00:00",
    })
    assert hass.states.get(entity_id).state != second.state


async def test_the_motion_event_only_with_a_motion_sensor_and_never_beside_mqtt(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    # A camera that never looks: no Motion, no event. Nothing on a wall screen or a TV.
    await _setup(hass, aioclient_mock, config_entry, _screens({"battery": 60}))
    for screen_id in (TABLET, "kitchen", "tv:lounge-tv"):
        assert _entity_id(hass, "event", "motion_detected", screen_id) is None
    # The camera starts looking: the event entity arrives with the sensor, quiet.
    await _poll(hass, aioclient_mock, config_entry, {"battery": 60, "motion": False})
    entity_id = _entity_id(hass, "event", "motion_detected")
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "unknown"


async def test_mqtt_already_publishes_the_motion_event(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry, _screens(
        {"motion": True, "motion_started": "2026-12-10T08:00:00+00:00"}, mqtt=True))
    assert _entity_id(hass, "event", "motion_detected") is None


async def test_an_older_server_gets_the_event_when_a_poll_finds_motion_on(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A Homeframe from before `motion_started`: off at one poll, on at the next."""
    await _setup(hass, aioclient_mock, config_entry, _screens({"motion": True}))
    entity_id = _entity_id(hass, "event", "motion_detected")
    assert hass.states.get(entity_id).state == "unknown"
    await _poll(hass, aioclient_mock, config_entry, {"motion": True})
    assert hass.states.get(entity_id).state == "unknown"
    await _poll(hass, aioclient_mock, config_entry, {"motion": False})
    assert hass.states.get(entity_id).state == "unknown"
    await _poll(hass, aioclient_mock, config_entry, {"motion": True})
    fired = hass.states.get(entity_id).state
    assert fired != "unknown"
    await _poll(hass, aioclient_mock, config_entry, {"motion": True})
    assert hass.states.get(entity_id).state == fired
