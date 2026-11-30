"""The services, as an automation calls them, and what reaches Homeframe."""

from __future__ import annotations

from conftest import device_for

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr

from custom_components.homeframe.const import DOMAIN
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import API, SERVER_ID, posted


async def test_alert_sends_the_house_alert_payload_and_tags_the_phones(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    phones: list[ServiceCall] = async_mock_service(hass, "notify", "mobile_app_phone")
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "washer_done",
        "title": "The washer is done",
        "message": "Move it to the dryer",
        "severity": "warn",
        "kind": "laundry",
        "rooms": ["kitchen"],
        "camera": "camera.utility_room",
        "seconds": 900,
        "actions": [{"label": "Snooze", "service": "script.snooze_washer"}],
        "notify": ["notify.mobile_app_phone"],
    }, blocking=True)

    assert posted(aioclient_mock, "alert") == [{
        "key": "washer_done", "title": "The washer is done", "message": "Move it to the dryer",
        "severity": "warn", "kind": "laundry", "rooms": ["kitchen"], "camera": "utility_room",
        "seconds": 900,
        "actions": [{"label": "Snooze", "service": "script.snooze_washer", "data": {}}],
    }]
    assert phones[0].data["data"] == {"tag": "washer_done"}


async def test_clear_alert_clears_the_key_and_the_phone_notification(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    phones = async_mock_service(hass, "notify", "mobile_app_phone")
    await hass.services.async_call(DOMAIN, "clear_alert", {
        "key": "washer_done", "notify": "notify.mobile_app_phone",
    }, blocking=True)
    assert posted(aioclient_mock, "alert") == [{"key": "washer_done", "clear": True}]
    assert phones[0].data == {"message": "clear_notification", "data": {"tag": "washer_done"}}


async def test_show_camera_on_screens_picked_as_devices(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    devices = dr.async_get(hass)
    tv = device_for(devices, (DOMAIN, f"{SERVER_ID}:tv:lounge-tv"), loaded_entry.entry_id)
    await hass.services.async_call(DOMAIN, "show_camera", {
        "camera": "camera.front_door", "screens": [tv.id], "rooms": ["hall"], "seconds": 30,
    }, blocking=True)
    assert posted(aioclient_mock, "display") == [{
        "what": "camera", "camera": "front_door", "title": "", "seconds": 30,
        "rooms": ["hall"], "screens": ["tv:lounge-tv"],
    }]


async def test_a_device_that_is_not_a_screen_is_refused(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    server = device_for(dr.async_get(hass), (DOMAIN, SERVER_ID), loaded_entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "show_camera", {
            "camera": "camera.front_door", "screens": [server.id],
        }, blocking=True)


async def test_display_a_message_and_a_page(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await hass.services.async_call(DOMAIN, "display", {
        "what": "message", "title": "Heads up", "message": "Bins go out tonight",
    }, blocking=True)
    await hass.services.async_call(DOMAIN, "display", {
        "what": "page", "page": "cameras", "screens": ["kitchen"],
    }, blocking=True)
    sent = posted(aioclient_mock, "display")
    assert sent[0]["what"] == "message" and sent[0]["message"] == "Bins go out tonight"
    assert sent[0]["rooms"] == [] and sent[0]["screens"] == []
    # A screen id typed in YAML passes straight through.
    assert sent[1]["page"] == "cameras" and sent[1]["screens"] == ["kitchen"]


async def test_display_needs_what_it_shows(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "display", {"what": "camera"}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "display", {"what": "page"}, blocking=True)


async def test_announce_and_note(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await hass.services.async_call(DOMAIN, "announce", {
        "message": "Dinner is ready", "rooms": ["kitchen", "living_room"], "chime": False,
    }, blocking=True)
    await hass.services.async_call(DOMAIN, "note", {"text": "Pick up milk", "hours": 2}, blocking=True)
    assert posted(aioclient_mock, "announce") == [{
        "message": "Dinner is ready", "title": "", "seconds": 60, "chime": False,
        "rooms": ["kitchen", "living_room"],
    }]
    assert posted(aioclient_mock, "note") == [{"text": "Pick up milk", "hours": 2.0, "rooms": []}]


async def test_the_response_is_returned_when_asked_for(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    response = await hass.services.async_call(
        DOMAIN, "note", {"text": "Pick up milk"}, blocking=True, return_response=True
    )
    assert response == {"ok": True}


async def test_a_refusal_from_homeframe_is_an_error_in_home_assistant(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/display", status=422, json={"detail": "Which camera?"})
    with pytest.raises(HomeAssistantError, match="Which camera"):
        await hass.services.async_call(DOMAIN, "show_camera", {"camera": "x"}, blocking=True)


async def test_with_no_server_loaded_the_services_say_so(hass: HomeAssistant, mock_api) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, DOMAIN, {})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "announce", {"message": "Hi"}, blocking=True)


async def test_a_tv_command_reaches_homeframe(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await hass.services.async_call(DOMAIN, "tv_command", {
        "command": "show_night", "data": {"minutes": 30}, "rooms": ["bedroom"],
    }, blocking=True)
    assert posted(aioclient_mock, "tv_command") == [{
        "command": "show_night", "data": {"minutes": 30}, "rooms": ["bedroom"], "screens": [],
    }]
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "tv_command", {"command": "restart_app"}, blocking=True)


async def test_an_alert_dismissed_on_a_screen_leaves_the_phones_too(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    phones = async_mock_service(hass, "notify", "mobile_app_phone")
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "garage_open", "title": "The garage is open", "notify": ["notify.mobile_app_phone"],
    }, blocking=True)
    hass.bus.async_fire("homeframe_alert_dismissed", {"key": "garage_open", "by": "panel:kitchen"})
    await hass.async_block_till_done()
    assert phones[-1].data == {"message": "clear_notification", "data": {"tag": "garage_open"}}
    # Once: a second dismissal has no phones left to clear.
    hass.bus.async_fire("homeframe_alert_dismissed", {"key": "garage_open"})
    await hass.async_block_till_done()
    assert len(phones) == 2
