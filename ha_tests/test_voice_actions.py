"""Household actions by voice (#131): a camera or the calendar on a screen, an
item on a Homeframe list, today's calendar, as standard Home Assistant intents.

Heard three ways, all pinned here: Assist's own recognizer with the sentences
the integration ships (copied into this Home Assistant's `custom_sentences`, as
a household copies them), an AI agent's tool call through Home Assistant's LLM
API, and the scoped agent on a Kid or Guest tablet. Homeframe finds the screens
and decides (backend voice/actions.py); here is what reaches it and what is
said back."""

from __future__ import annotations

import inspect
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
import yaml

from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    intent,
    llm,
)
from homeassistant.setup import async_setup_component

from custom_components.homeframe.const import (
    INTENT_ADD_TO_LIST,
    INTENT_CLEAR_SCREEN,
    INTENT_GRANT_ACCESS,
    INTENT_REQUEST_MEDIA,
    INTENT_SEND_MESSAGE,
    INTENT_SHOW_CAMERA,
    INTENT_SHOW_ON_SCREEN,
    INTENT_WHATS_ON,
)
from custom_components.homeframe.intent import NO_ACTION, NOT_CONNECTED_ACTION
from custom_components.homeframe.scoped_voice import Tablet

from .conftest import API, SCREENS, posted
from .harness import AiohttpClientMocker, MockConfigEntry
from .test_scoped_voice import YES, _agent

SENTENCES = (Path(__file__).parent.parent / "custom_components" / "homeframe" / "sentences"
             / "en")
OURS = (INTENT_SHOW_CAMERA, INTENT_SHOW_ON_SCREEN, INTENT_ADD_TO_LIST, INTENT_WHATS_ON,
        INTENT_CLEAR_SCREEN, INTENT_GRANT_ACCESS)
SHOWN = {"handled": True, "ok": True,
         "speech": "Okay, the front door camera is on the kitchen screen."}
KID_NO = {"handled": True, "ok": False, "speech": "That needs a grown-up.", "why": "room",
          "profile": "kid"}


@pytest.fixture
async def kitchen(
    hass: HomeAssistant, tmp_path: Path, mock_api: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> str:
    """A Home Assistant with the integration, its sentence files copied where a
    household copies them, two cameras, and a satellite in the kitchen (its
    device id is returned)."""
    copied = tmp_path / "custom_sentences" / "en"
    copied.mkdir(parents=True)
    for path in SENTENCES.glob("*.yaml"):
        shutil.copy(path, copied / path.name)
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "conversation", {})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    areas = ar.async_get(hass)
    # The integration made the kitchen's area with its screens (Homeframe's rooms).
    kitchen_area = areas.async_get_area_by_name("Kitchen") or areas.async_create("Kitchen")
    garage = areas.async_create("Garage")
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    devices = dr.async_get(hass)
    satellite = devices.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("test", "satellite")},
        name="Kitchen speaker")
    devices.async_update_device(satellite.id, area_id=kitchen_area.id)
    entities = er.async_get(hass)
    front = entities.async_get_or_create(
        "camera", "test", "front", suggested_object_id="front_door", original_name="Front Door")
    hass.states.async_set(front.entity_id, "idle", {"friendly_name": "Front Door"})
    cam = entities.async_get_or_create(
        "camera", "test", "garage", suggested_object_id="garage_cam", original_name="Bay 1")
    entities.async_update_entity(cam.entity_id, area_id=garage.id)
    hass.states.async_set(cam.entity_id, "idle", {"friendly_name": "Bay 1"})
    return satellite.id


async def _say(hass: HomeAssistant, text: str, device_id: str | None = None,
               context: Context | None = None) -> str:
    """Said to Home Assistant's own assistant (Assist)."""
    result = await conversation.async_converse(
        hass, text, None, context or Context(), language="en", device_id=device_id)
    return str(result.response.speech.get("plain", {}).get("speech", ""))


def _actions(aioclient_mock: AiohttpClientMocker) -> list[dict[str, Any]]:
    return posted(aioclient_mock, "voice/action")


def _what(body: dict[str, Any]) -> dict[str, Any]:
    """What was asked, without where it was said."""
    return {k: v for k, v in body.items()
            if k not in ("satellite", "device", "area", "text", "person", "panel", "esphome")}


# --- Assist's recognizer, with the shipped sentences ----------------------------


async def test_a_camera_by_name_on_a_rooms_screen(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    said = "show the front door camera on the kitchen screen"
    assert await _say(hass, said, kitchen) == SHOWN["speech"]
    [body] = _actions(aioclient_mock)
    assert body == {
        "action": "show_camera", "camera": "front_door", "screen": "kitchen screen",
        "satellite": kitchen, "device": kitchen, "area": "kitchen", "text": said}


async def test_a_camera_by_its_area_on_the_tv(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await _say(hass, "put the garage camera on the tv", kitchen)
    await _say(hass, "show me the camera in the garage on the living room tv", kitchen)
    assert [_what(body) for body in _actions(aioclient_mock)] == [
        {"action": "show_camera", "camera": "garage_cam", "screen": "tv"},
        {"action": "show_camera", "camera": "garage_cam", "screen": "living room tv"}]


async def test_a_camera_home_assistant_does_not_have_goes_on_as_said(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    # Homeframe keeps its own names (Frigate's, and what the household calls them).
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await _say(hass, "show the driveway camera", kitchen)
    assert [_what(body) for body in _actions(aioclient_mock)] == [
        {"action": "show_camera", "camera": "driveway"}]


async def test_two_cameras_in_the_area_are_asked_about(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    entities = er.async_get(hass)
    second = entities.async_get_or_create(
        "camera", "test", "garage2", suggested_object_id="garage_side", original_name="Side")
    garage = ar.async_get(hass).async_get_area_by_name("Garage")
    assert garage is not None
    entities.async_update_entity(second.entity_id, area_id=garage.id)
    hass.states.async_set(second.entity_id, "idle", {"friendly_name": "Side"})
    assert await _say(hass, "show the garage camera on the tv", kitchen) == (
        "Which camera: Bay 1 or Side?")
    assert _actions(aioclient_mock) == []


@pytest.mark.parametrize(("said", "what", "screen"), [
    ("put the calendar on the living room screen", "calendar", "living room screen"),
    ("show the family calendar on the kitchen tablet", "calendar", "kitchen tablet"),
    ("put the photos on the tv", "photos", "tv"),
    ("show the morning brief on the bedroom tv", "brief", "bedroom tv"),
    # On a TV (#241).
    ("put the calendar on the TV", "calendar", "TV"),
    ("put the weather on the living room TV", "weather", "living room TV"),
    ("show me the forecast on the tv", "weather", "tv"),
    ("show the cameras on the tv", "cameras", "tv"),
    ("pull up all the cameras on the living room tv", "cameras", "living room tv"),
    ("show the shopping list on the kitchen screen", "shopping", "kitchen screen"),
])
async def test_the_calendar_the_photos_and_the_brief_on_a_screen(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, what: str, screen: str,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Okay, it's there."})
    assert await _say(hass, said, kitchen) == "Okay, it's there."
    assert [_what(body) for body in _actions(aioclient_mock)] == [
        {"action": "show", "what": what, "screen": screen}]


@pytest.mark.parametrize(("said", "what"), [
    ("show the weather", "weather"),
    ("show me the forecast", "weather"),
    ("show the shopping list", "shopping"),
    ("pull up my grocery list", "shopping"),
    ("show the calendar", "calendar"),
    ("show me the morning brief", "brief"),
    ("show all the cameras", "cameras"),
])
async def test_no_screen_said_is_the_room_it_was_said_in(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, what: str,
) -> None:
    """"Show the weather" (#241): no screen in the words, so none is sent, and
    Homeframe picks the room's screen from where it was said."""
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Okay, it's there."})
    assert await _say(hass, said, kitchen) == "Okay, it's there."
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "show", "what": what}
    assert body["area"] == "kitchen" and body["satellite"] == kitchen


async def test_nothing_to_show_is_said_back(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    """Homeframe's own answer when a screen had nothing to show (#241) is what
    the satellite says, never a quiet "Done"."""
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": False, "speech": "The shopping list is empty."})
    assert await _say(hass, "show the shopping list", kitchen) == "The shopping list is empty."


async def test_an_item_for_a_homeframe_list(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Added milk to the shopping list."})
    assert await _say(hass, "add milk to the shopping list", kitchen) == (
        "Added milk to the shopping list.")
    assert [_what(body) for body in _actions(aioclient_mock)] == [
        {"action": "add_to_list", "item": "milk", "list": "shopping"}]


@pytest.mark.parametrize(("said", "screen"), [
    ("take it off the TV", "tv"),
    ("take that off the living room TV", "living room tv"),
    ("clear the living room tv", "living room tv"),
    ("close the tv", "tv"),
    ("get it off the kitchen screen", "kitchen screen"),
    ("close that", None),
    ("take it down", None),
])
async def test_take_it_off_the_tv_and_close_that(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, screen: str | None,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Okay, the TV is clear."})
    assert await _say(hass, said, kitchen) == "Okay, the TV is clear."
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "clear", **({"screen": screen} if screen else {})}
    # With no screen said, Homeframe is told where it was said.
    assert body["device"] == kitchen and body["area"] == "kitchen"


@pytest.mark.parametrize(("said", "asked"), [
    ("let Sam use the TV for an hour", {"who": "Sam", "access": "the TV", "duration": "an hour"}),
    ("allow Mia to have the lights for 30 minutes",
     {"who": "Mia", "access": "the lights", "duration": "30 minutes"}),
    ("let Sam use the playroom TV for 2 hours",
     {"who": "Sam", "access": "the playroom TV", "duration": "2 hours"}),
    ("let Sam watch TV for half an hour",
     {"who": "Sam", "access": "tv", "duration": "half an hour"}),
    # "give ...": the shipped sentences win over Home Assistant's own (#239).
    ("give Sam the TV for an hour", {"who": "Sam", "access": "TV", "duration": "an hour"}),
    ("give Sam the playroom TV for 2 hours",
     {"who": "Sam", "access": "playroom TV", "duration": "2 hours"}),
    ("give Mia access to the lights for 30 minutes",
     {"who": "Mia", "access": "lights", "duration": "30 minutes"}),
    ("give the TV to Sam for an hour", {"who": "Sam", "access": "TV", "duration": "an hour"}),
    ("give Sam TV time for an hour", {"who": "Sam", "access": "tv", "duration": "an hour"}),
])
async def test_a_grown_up_gives_a_kid_something_for_a_while(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, asked: dict[str, str],
) -> None:
    """Homeframe decides who is speaking and what may be given (#239,
    backend voice/grant.py); here is what reaches it and what is said back."""
    answer = "Okay, Sam can use the TV and music for 1 hour, until 7:45 PM."
    aioclient_mock.post(f"{API}/voice/action", json={"handled": True, "ok": True,
                                                     "speech": answer})
    assert await _say(hass, said, kitchen) == answer
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "grant", **asked}
    assert body["device"] == kitchen and body["text"] == said


async def test_a_refused_grant_is_said_as_homeframe_says_it(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    no = "Only a grown-up I recognize can give access by voice."
    aioclient_mock.post(f"{API}/voice/action", json={"handled": True, "ok": False,
                                                     "speech": no})
    assert await _say(hass, "let Sam use the front door for an hour", kitchen) == no


@pytest.mark.parametrize("said", [
    "close the garage door", "close the blinds", "turn off the tv", "clear the table"])
async def test_closing_anything_else_is_not_ours(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker, said: str
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await _say(hass, said, kitchen)
    assert _actions(aioclient_mock) == []


class _HassListAdd(intent.IntentHandler):
    """Home Assistant's own to-do intent, standing in for the todo integration's."""

    intent_type = "HassListAddItem"
    slot_schema = {vol.Required("item"): cv.string, vol.Required("name"): cv.string}

    def __init__(self) -> None:
        self.added: list[tuple[str, str]] = []

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        if slots["name"]["value"] != "chores list":
            raise intent.IntentHandleError("no such list")
        self.added.append((slots["name"]["value"], slots["item"]["value"]))
        response = intent_obj.create_response()
        response.async_set_speech("Added by Home Assistant")
        return response


async def test_a_home_assistant_list_is_left_to_home_assistants_own_intent(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": False, "ok": False, "speech": None, "list": "chores"})
    assert await _say(hass, "add sweep the hall to the chores list", kitchen) == (
        "I couldn't find a list called chores.")
    theirs = _HassListAdd()
    intent.async_register(hass, theirs)
    assert await _say(hass, "add sweep the hall to the chores list", kitchen) == (
        "Added by Home Assistant")
    assert theirs.added == [("chores list", "sweep the hall")]


def _polled(config_entry: MockConfigEntry, *, own: list[str] | None, held: bool) -> None:
    """What the last poll said voice may decide without asking (#241)."""
    seen = config_entry.runtime_data.coordinator.data
    seen.own_lists = None if own is None else frozenset(own)
    seen.voice_held = held


async def test_a_home_assistant_list_is_added_without_asking_homeframe(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """One hop (#241): the poll said which lists are Homeframe's and that no
    voice is held to a profile, so a list that is not Homeframe's goes straight
    to Home Assistant's own intent."""
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Added milk to the shopping list."})
    theirs = _HassListAdd()
    intent.async_register(hass, theirs)
    _polled(config_entry, own=["shopping", "errands"], held=False)
    assert await _say(hass, "add sweep the hall to the chores list", kitchen) == (
        "Added by Home Assistant")
    assert theirs.added == [("chores list", "sweep the hall")]
    assert _actions(aioclient_mock) == []
    # A list of Homeframe's own is still Homeframe's, by its name or its id.
    assert await _say(hass, "add milk to the shopping list", kitchen) == (
        "Added milk to the shopping list.")
    assert await _say(hass, "add stamps to my Errands list", kitchen) == (
        "Added milk to the shopping list.")
    assert [body["list"].casefold() for body in _actions(aioclient_mock)] == [
        "shopping", "errands"]
    assert len(theirs.added) == 1


@pytest.mark.parametrize(("own", "held"), [
    (None, False),          # a server that does not say: asked, as before
    (["shopping"], True),   # a Kid or Guest voice somewhere: Homeframe decides
])
async def test_homeframe_is_still_asked_when_the_poll_cannot_settle_it(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry, own: list[str] | None, held: bool,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=KID_NO)
    theirs = _HassListAdd()
    intent.async_register(hass, theirs)
    _polled(config_entry, own=own, held=held)
    assert await _say(hass, "add candy to the chores list", kitchen) == KID_NO["speech"]
    assert len(_actions(aioclient_mock)) == 1 and theirs.added == []


async def test_a_list_home_assistant_does_not_have_is_asked_of_homeframe_after_all(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """A list made in Homeframe since the last poll is not lost."""
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Added tape to the hardware list."})
    _polled(config_entry, own=["shopping"], held=False)
    assert await _say(hass, "add tape to the hardware list", kitchen) == (
        "Added tape to the hardware list.")
    assert len(_actions(aioclient_mock)) == 1


async def test_the_poll_carries_what_voice_may_decide(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    coordinator = config_entry.runtime_data.coordinator
    # The fixture's server says nothing about voice: every request is asked.
    assert coordinator.data.own_lists is None and coordinator.data.voice_held is True
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/screens", json={
        **SCREENS, "voice": {"lists": ["Shopping", "to do"], "held": False}})
    await coordinator.async_refresh()
    assert coordinator.data.own_lists == frozenset({"shopping", "to do"})
    assert coordinator.data.voice_held is False


async def test_a_title_for_the_download_list_is_still_a_request(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/request_media", json={"speech": "Requested Dune (2021)."})
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    assert await _say(hass, "add Dune to the download list", kitchen) == "Requested Dune (2021)."
    assert _actions(aioclient_mock) == []


@pytest.mark.parametrize(("said", "who"), [
    ("What's on today?", None),
    ("what is on the calendar today", None),
    ("what does Sam have today", "Sam"),
    ("what's on Sam's calendar today", "Sam's"),
    ("what's happening today in the kitchen", "kitchen"),
])
async def test_whats_on_today_for_the_room_a_person_or_a_room(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker,
    said: str, who: str | None,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Today: Dentist at 3 PM."})
    assert await _say(hass, said, kitchen) == "Today: Dentist at 3 PM."
    wanted: dict[str, Any] = {"action": "whats_on"}
    if who:
        wanted["who"] = who.casefold()
    # The words as said; their case is Homeframe's to ignore.
    assert [{k: v.casefold() for k, v in _what(body).items()}
            for body in _actions(aioclient_mock)] == [wanted]


# --- who and where ------------------------------------------------------------------


async def test_the_speaker_and_a_homeframe_tablet_go_along(
    hass: HomeAssistant, kitchen: str, config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    hass.states.async_set("person.alex", "home", {"user_id": "user-alex"})
    config_entry.runtime_data.voice.tablets = {"playroom": Tablet(
        panel="playroom", esphome="homeframe-playroom", scope="kid", device_id=kitchen)}
    await intent.async_handle(
        hass, "test", INTENT_WHATS_ON, {"who": {"value": " me "}},
        context=Context(user_id="user-alex"), device_id=kitchen)
    [body] = _actions(aioclient_mock)
    assert body == {
        "action": "whats_on", "who": "me", "panel": "playroom",
        "esphome": "homeframe-playroom", "satellite": kitchen, "device": kitchen,
        "area": "kitchen", "person": "person.alex"}


async def test_homeframe_away_or_not_set_up_is_said_plainly(
    hass: HomeAssistant, kitchen: str, config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    aioclient_mock.post(f"{API}/voice/action", status=500, json={"detail": "boom"})
    response = await intent.async_handle(
        hass, "test", INTENT_SHOW_ON_SCREEN, {"what": {"value": "calendar"}})
    assert response.speech["plain"]["speech"] == NO_ACTION
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    response = await intent.async_handle(
        hass, "test", INTENT_SHOW_ON_SCREEN, {"what": {"value": "calendar"}})
    assert response.speech["plain"]["speech"] == NOT_CONNECTED_ACTION
    with pytest.raises(intent.InvalidSlotInfo):
        await intent.async_handle(
            hass, "test", INTENT_SHOW_ON_SCREEN, {"what": {"value": "the front door lock"}})


# --- a Kid or Guest tablet's scoped agent ------------------------------------------


async def _say_scoped(hass: HomeAssistant, text: str, device_id: str) -> str:
    result = await conversation.async_converse(
        hass, text, None, Context(), agent_id=_agent(hass), device_id=device_id)
    return str(result.response.speech.get("plain", {}).get("speech", ""))


async def test_through_the_scoped_agent_homeframe_is_told_and_its_refusal_is_said(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    aioclient_mock.post(f"{API}/voice/action", json=KID_NO)
    said = "show the front door camera on the living room tv"
    assert await _say_scoped(hass, said, kitchen) == "That needs a grown-up."
    # Checked as an intent first (the profile's voice may be off), no targets:
    # Homeframe finds the screens itself when the action runs.
    [checked] = posted(aioclient_mock, "voice/check")
    assert (checked["intent"], checked["targets"]) == (INTENT_SHOW_CAMERA, [])
    [body] = _actions(aioclient_mock)
    assert body["scoped"] is True and body["camera"] == "front_door"
    # The house's own assistant is not marked.
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await _say(hass, said, kitchen)
    assert "scoped" not in _actions(aioclient_mock)[0]


async def test_the_scoped_agent_runs_nothing_homeframe_refused_at_the_check(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/check", json={
        "allow": False, "scoped": True, "profile": "guest",
        "speech": "That's not available on this screen."})
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    assert await _say_scoped(hass, "put the calendar on the kitchen screen", kitchen) == (
        "That's not available on this screen.")
    assert _actions(aioclient_mock) == []


# --- an AI agent, through Home Assistant's LLM API ------------------------------


def _llm_context(device_id: str) -> Any:
    wanted = {"platform": "test", "context": Context(), "language": "en",
              "assistant": "conversation", "device_id": device_id, "user_prompt": "show it"}
    known = inspect.signature(llm.LLMContext).parameters
    return llm.LLMContext(**{k: v for k, v in wanted.items() if k in known})


def _said(result: Any) -> str:
    """What a tool call answered: HA 2026.12 wraps it in a ToolResult, earlier a dict."""
    return json.dumps(getattr(result, "data", result))


async def test_every_intent_is_a_tool_for_an_ai_agent(
    hass: HomeAssistant, kitchen: str, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    api = await llm.async_get_api(hass, "assist", _llm_context(kitchen))
    # HA 2026.12 names a tool `<integration>__<Intent>` (ours: `homeframe__`);
    # earlier releases used the bare intent name.
    tools = {tool.name.casefold().removeprefix("homeframe__"): tool for tool in api.tools}
    for name in (*OURS, INTENT_REQUEST_MEDIA, INTENT_SEND_MESSAGE):
        assert name.casefold() in tools, name
        assert tools[name.casefold()].description
    tool = tools[INTENT_SHOW_CAMERA.casefold()]
    assert "screen" in tool.description and "camera" in tool.description
    assert {str(key) for key in tool.parameters.schema} >= {"camera", "screen"}

    result = await api.async_call_tool(llm.ToolInput(
        tool_name=tool.name, tool_args={"camera": "Front Door", "screen": "kitchen"}))
    assert SHOWN["speech"] in _said(result)
    [body] = _actions(aioclient_mock)
    assert _what(body) == {"action": "show_camera", "camera": "front_door", "screen": "kitchen"}
    # Where the agent was spoken to goes along, so Homeframe can hold it to the room.
    assert body["device"] == kitchen and body["area"] == "kitchen"

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/action", json=SHOWN)
    await api.async_call_tool(llm.ToolInput(
        tool_name=tool.name, tool_args={"camera": "camera.garage_cam", "screen": "tv"}))
    assert _what(_actions(aioclient_mock)[0]) == {
        "action": "show_camera", "camera": "garage_cam", "screen": "tv"}

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/action", json={
        "handled": True, "ok": True, "speech": "Sam has Dentist at 3 PM today."})
    result = await api.async_call_tool(llm.ToolInput(
        tool_name=tools[INTENT_WHATS_ON.casefold()].name, tool_args={"who": "Sam"}))
    assert "Dentist" in _said(result)
    assert _what(_actions(aioclient_mock)[0]) == {"action": "whats_on", "who": "Sam"}


# --- the file --------------------------------------------------------------------


def test_the_sentences_ship_with_the_integration() -> None:
    data = yaml.safe_load((SENTENCES / "homeframe_actions.yaml").read_text())
    assert data["language"] == "en"
    assert set(data["intents"]) == set(OURS)
    assert all(data["lists"][name] == {"wildcard": True}
               for name in ("camera", "screen", "item", "list", "who"))
    views = {block["slots"]["what"] for block in data["intents"][INTENT_SHOW_ON_SCREEN]["data"]}
    assert views == {"calendar", "photos", "brief", "weather", "cameras", "shopping"}
    assert data["lists"]["room"] == {"wildcard": True}
    assert data["lists"]["access"] == data["lists"]["duration"] == {"wildcard": True}


def test_every_language_shipped_can_put_a_camera_on_a_screen() -> None:
    """A language the integration ships sentences in has the camera ones (#241):
    a camera alone and a camera on a named screen, in its own folder's language."""
    folders = sorted(path for path in SENTENCES.parent.iterdir() if path.is_dir())
    assert [folder.name for folder in folders] == ["ar", "en"]  # a new language joins this test
    for folder in folders:
        data = yaml.safe_load((folder / "homeframe_actions.yaml").read_text())
        assert data["language"] == folder.name
        said = [sentence for block in data["intents"][INTENT_SHOW_CAMERA]["data"]
                for sentence in block["sentences"]]
        assert any("{camera}" in s and "{screen}" in s for s in said)
        assert any("{camera}" in s and "{screen}" not in s for s in said)
        assert data["lists"]["camera"] == data["lists"]["screen"] == {"wildcard": True}
