"""The official weather warnings Homeframe reads itself (NWS, DWD, MeteoAlarm)
as entities on the server's device (#240, weather_warnings.py)."""

from __future__ import annotations

import copy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.homeframe.const import DOMAIN

from .conftest import API, INFO, SCREENS, SERVER_ID, device_for
from .harness import AiohttpClientMocker, MockConfigEntry

STORM = {"id": "dwd-1", "event": "STURMBÖEN", "headline": "Amtliche WARNUNG vor STURMBÖEN",
         "severity": "moderate", "urgency": "immediate", "certainty": "likely",
         "onset": "2026-12-21T06:00:00+00:00", "until": "2026-12-21T18:00:00+00:00",
         "sent": "2026-12-21T05:40:00+00:00", "area": "Hörnum (Sylt)",
         "sender": "Deutscher Wetterdienst", "description": "Es treten Sturmböen auf. " * 40,
         "instruction": "Achten Sie auf herabstürzende Äste."}
HEAT = {**STORM, "id": "dwd-2", "event": "STARKE HITZE", "headline": "Amtliche WARNUNG vor HITZE",
        "severity": "severe"}
SEVERITIES = ("extreme", "severe", "moderate", "minor")


def _screens(alerts: list[dict[str, Any]] | None) -> dict[str, Any]:
    body = copy.deepcopy(SCREENS)
    if alerts is not None:
        body["weather_alerts"] = alerts
    return body


async def _setup(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker,
                 entry: MockConfigEntry, body: dict[str, Any]) -> None:
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=body)
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, platform: str, key: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{SERVER_ID}:{key}")


async def test_the_warnings_are_a_sensor_and_one_binary_sensor_per_severity(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry, _screens([HEAT, STORM]))
    count = hass.states.get(_entity_id(hass, "sensor", "weather_warnings"))
    assert count.state == "2"
    assert count.attributes["highest"] == "severe"
    first, second = count.attributes["warnings"]
    assert first["event"] == "STARKE HITZE" and second["area"] == "Hörnum (Sylt)"
    assert second["sender"] == "Deutscher Wetterdienst" and second["until"] == STORM["until"]
    # The long words stay on the screens: Home Assistant's recorder keeps attributes small.
    assert "description" not in first and "instruction" not in first

    states = {sev: hass.states.get(_entity_id(hass, "binary_sensor", f"weather_warning_{sev}"))
              for sev in SEVERITIES}
    assert {sev: s.state for sev, s in states.items()} == {
        "extreme": "off", "severe": "on", "moderate": "on", "minor": "off"}
    assert states["severe"].attributes["device_class"] == "safety"
    assert states["severe"].attributes["events"] == ["Amtliche WARNUNG vor HITZE"]
    assert states["severe"].attributes["friendly_name"] == "Homeframe Severe weather warning"

    # On the server's own device, not a screen's.
    entities, devices = er.async_get(hass), dr.async_get(hass)
    server = device_for(devices, (DOMAIN, SERVER_ID), config_entry.entry_id)
    for platform, key in (("sensor", "weather_warnings"),
                          *(("binary_sensor", f"weather_warning_{s}") for s in SEVERITIES)):
        assert entities.async_get(_entity_id(hass, platform, key)).device_id == server.id

    # The storm ends, the heat goes extreme: the next poll says so.
    await _setup_poll(hass, aioclient_mock, config_entry, [{**HEAT, "severity": "extreme"}])
    assert hass.states.get(_entity_id(hass, "sensor", "weather_warnings")).state == "1"
    assert hass.states.get(_entity_id(hass, "sensor", "weather_warnings")).attributes[
        "highest"] == "extreme"
    on = {sev for sev in SEVERITIES if hass.states.get(
        _entity_id(hass, "binary_sensor", f"weather_warning_{sev}")).state == "on"}
    assert on == {"extreme"}

    # None in effect: zero, every one off.
    await _setup_poll(hass, aioclient_mock, config_entry, [])
    count = hass.states.get(_entity_id(hass, "sensor", "weather_warnings"))
    assert (count.state, count.attributes["highest"], count.attributes["warnings"]) == (
        "0", None, [])
    assert all(hass.states.get(_entity_id(hass, "binary_sensor", f"weather_warning_{s}"))
               .state == "off" for s in SEVERITIES)


async def _setup_poll(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker,
                      entry: MockConfigEntry, alerts: list[dict[str, Any]]) -> None:
    aioclient_mock.clear_requests()  # the next poll answers anew
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=_screens(alerts))
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_a_server_that_sends_no_warnings_gets_no_such_entities(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, aioclient_mock, config_entry, _screens(None))
    assert _entity_id(hass, "sensor", "weather_warnings") is None
    assert all(_entity_id(hass, "binary_sensor", f"weather_warning_{s}") is None
               for s in SEVERITIES)
    # Once it does (Homeframe updated), they appear, once.
    await _setup_poll(hass, aioclient_mock, config_entry, [STORM])
    await _setup_poll(hass, aioclient_mock, config_entry, [STORM])
    assert hass.states.get(_entity_id(hass, "sensor", "weather_warnings")).state == "1"
    assert len([e for e in er.async_entries_for_config_entry(er.async_get(hass),
                                                             config_entry.entry_id)
                if e.unique_id.startswith(f"{SERVER_ID}:weather_warning")]) == 1 + len(SEVERITIES)
