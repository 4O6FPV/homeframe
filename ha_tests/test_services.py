"""The services, as an automation calls them, and what reaches Homeframe."""

from __future__ import annotations

from .conftest import device_for

import pytest
import voluptuous as vol

from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr

from custom_components.homeframe.const import DOMAIN
from .harness import AiohttpClientMocker, MockConfigEntry, async_mock_service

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


async def test_notify_person_sends_a_message_for_a_person(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "The package is here",
    }, blocking=True)
    await hass.services.async_call(DOMAIN, "notify_person", {
        "room": "kitchen", "message": "Dinner in five", "urgent": True, "hours": 1,
    }, blocking=True)
    assert posted(aioclient_mock, "notify_person") == [
        {"person": "person.sam", "message": "The package is here", "urgent": False, "hours": 24.0},
        {"room": "kitchen", "message": "Dinner in five", "urgent": True, "hours": 1.0},
    ]


async def test_notify_person_says_where_it_goes(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "Call me", "deliver": "phone",
    }, blocking=True)
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "Dinner", "deliver": "both",
    }, blocking=True)
    assert [body.get("deliver") for body in posted(aioclient_mock, "notify_person")] == [
        "phone", "both",
    ]
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "notify_person", {
            "person": "person.sam", "message": "Hi", "deliver": "pager",
        }, blocking=True)


async def test_notify_person_on_chosen_screens(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    devices = dr.async_get(hass)
    tv = device_for(devices, (DOMAIN, f"{SERVER_ID}:tv:lounge-tv"), loaded_entry.entry_id)
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "Dinner", "deliver": "both",
        "screens": [tv.id, "kitchen"],
    }, blocking=True)
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "Hi", "screens": [],
    }, blocking=True)
    sent = posted(aioclient_mock, "notify_person")
    assert sent[0]["screens"] == ["tv:lounge-tv", "kitchen"] and sent[0]["deliver"] == "both"
    # None chosen: where the rules say, and nothing extra in the body.
    assert "screens" not in sent[1]


async def test_notify_person_screens_are_screens_and_not_for_a_voice_message(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    server = device_for(dr.async_get(hass), (DOMAIN, SERVER_ID), loaded_entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "notify_person", {
            "person": "person.sam", "message": "Hi", "screens": [server.id],
        }, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "notify_person", {
            "person": "person.sam", "message": "Hi", "screens": ["kitchen"], "sender": "Alex",
        }, blocking=True)
    assert posted(aioclient_mock, "notify_person") == []
    assert posted(aioclient_mock, "voice_message") == []


async def test_notify_person_wants_a_person_or_a_room(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "notify_person", {"message": "Hi"}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "notify_person", {
            "person": "person.sam", "room": "kitchen", "message": "Hi",
        }, blocking=True)
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "notify_person", {"person": "person.sam"}, blocking=True)
    assert posted(aioclient_mock, "notify_person") == []


async def test_notify_person_says_who_is_unknown_and_answers_where_it_went(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/notify_person", status=422,
                        json={"detail": "There is nobody called Robin here."})
    with pytest.raises(HomeAssistantError, match="nobody called Robin"):
        await hass.services.async_call(DOMAIN, "notify_person", {
            "person": "person.robin", "message": "Hi",
        }, blocking=True)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/notify_person", json={
        "ok": True, "id": "0123456789ab", "status": "waiting", "reason": "Waiting until Sam is home"})
    response = await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "person.sam", "message": "Hi",
    }, blocking=True, return_response=True)
    assert response["status"] == "waiting" and response["id"] == "0123456789ab"


@pytest.mark.parametrize("action", ["alert", "clear_alert"])
@pytest.mark.parametrize(
    "service", ["homeassistant.restart", "script.open_garage", "notifyx.phone", "notify"]
)
async def test_the_notify_option_takes_notify_services_only(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    action: str,
    service: str,
) -> None:
    """Anything outside the notify domain is refused by the schema, before the
    house is told anything and before any service is called."""
    domain = service.split(".", 1)[0]
    other = async_mock_service(hass, domain, service.split(".", 1)[-1])
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, action, {
            "key": "washer_done", "notify": ["notify.mobile_app_phone", service],
        }, blocking=True)
    assert other == []
    assert posted(aioclient_mock, "alert") == []


async def test_the_notify_option_calls_with_the_callers_context(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    phones = async_mock_service(hass, "notify", "mobile_app_phone")
    context = Context(user_id="someone")
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "washer_done", "notify": ["notify.mobile_app_phone"],
    }, blocking=True, context=context)
    await hass.services.async_call(DOMAIN, "clear_alert", {
        "key": "washer_done", "notify": ["notify.mobile_app_phone"],
    }, blocking=True, context=context)
    assert [call.context.user_id for call in phones] == ["someone", "someone"]


async def _user(hass: HomeAssistant, admin: bool) -> str:
    # The first user Home Assistant creates becomes its owner (an administrator).
    if not any(not u.system_generated for u in await hass.auth.async_get_users()):
        await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
    group = "system-admin" if admin else "system-users"
    user = await hass.auth.async_create_user("Someone", group_ids=[group])
    assert user.is_admin is admin
    return user.id


BUTTON = [{"label": "Got it", "service": "recorder.purge"}]


async def test_alert_buttons_from_a_non_admin_are_refused(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """A button runs its service over the server's administrator connection, so a
    user who isn't an administrator can't set one; nothing reaches the house."""
    context = Context(user_id=await _user(hass, admin=False))
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "alert", {
            "key": "washer_done", "actions": BUTTON,
        }, blocking=True, context=context)
    assert posted(aioclient_mock, "alert") == []


async def test_alert_buttons_from_an_unknown_user_are_refused(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "alert", {
            "key": "washer_done", "actions": BUTTON,
        }, blocking=True, context=Context(user_id="gone"))
    assert posted(aioclient_mock, "alert") == []


async def test_alert_buttons_from_an_admin_or_an_automation_go_through(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    admin = Context(user_id=await _user(hass, admin=True))
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "a", "actions": BUTTON,
    }, blocking=True, context=admin)
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "b", "actions": BUTTON,
    }, blocking=True, context=Context())
    assert [p["key"] for p in posted(aioclient_mock, "alert")] == ["a", "b"]


async def test_a_non_admin_can_still_raise_an_alert_without_buttons(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    context = Context(user_id=await _user(hass, admin=False))
    await hass.services.async_call(DOMAIN, "alert", {
        "key": "washer_done", "title": "The washer is done",
    }, blocking=True, context=context)
    assert [p["key"] for p in posted(aioclient_mock, "alert")] == ["washer_done"]
