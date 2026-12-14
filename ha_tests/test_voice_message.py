"""Messages by voice (#70): "tell Sam dinner's ready" through the intent, the
scoped agent on a Kid or Guest tablet, and `homeframe.notify_person` as a house's
own voice assistant calls it. Homeframe takes the words apart and answers what to
say; here is what reaches it and what is spoken back."""

from __future__ import annotations

from typing import Any

import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent

from custom_components.homeframe.const import DOMAIN, INTENT_SEND_MESSAGE
from custom_components.homeframe.scoped_voice import MESSAGE_START, NOT_UNDERSTOOD

from .conftest import API, posted
from .harness import AiohttpClientMocker, MockConfigEntry
from .test_scoped_voice import YES, _house, _say

SENT: dict[str, Any] = {
    "handled": True, "ok": True, "dry_run": False, "speech": "Okay, I'll tell Sam.",
    "to": ["Sam"], "ids": ["0123456789ab"], "message": "Dinner's ready.", "deliver": None,
    "sender": "Kitchen",
}
NOT_A_MESSAGE: dict[str, Any] = {"handled": False, "ok": False, "speech": None}


async def test_the_intent_sends_the_words_as_said_and_speaks_the_answer(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/message", json=SENT)
    response = await intent.async_handle(
        hass, "test", INTENT_SEND_MESSAGE, {"words": {"value": "Sam dinner's ready"}},
        text_input="tell Sam dinner's ready", context=Context(), device_id="dev-kitchen",
    )
    assert response.speech["plain"]["speech"] == "Okay, I'll tell Sam."
    assert posted(aioclient_mock, "voice/message") == [{
        "text": "tell Sam dinner's ready", "satellite": "dev-kitchen", "device": "dev-kitchen"}]


async def test_the_intent_names_the_speaker_when_home_assistant_knows_them(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/message", json=SENT)
    hass.states.async_set("person.alex", "home", {"user_id": "user-alex"})
    await intent.async_handle(
        hass, "test", INTENT_SEND_MESSAGE, {"who": {"value": "Sam"}, "message": {"value": "hi"}},
        context=Context(user_id="user-alex"),
    )
    # No sentence (an intent fired by hand): the slots, as a sentence.
    assert posted(aioclient_mock, "voice/message") == [
        {"text": "tell Sam hi", "person": "person.alex"}]


async def test_the_intent_says_so_when_it_was_not_a_message_or_homeframe_is_away(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/message", json=NOT_A_MESSAGE)
    response = await intent.async_handle(
        hass, "test", INTENT_SEND_MESSAGE, {"words": {"value": "me a joke"}},
        text_input="tell me a joke")
    assert response.speech["plain"]["speech"] == "Sorry, I didn't understand that."
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/message", status=500, json={"detail": "boom"})
    response = await intent.async_handle(
        hass, "test", INTENT_SEND_MESSAGE, {"words": {"value": "Sam hi"}},
        text_input="tell Sam hi")
    assert "couldn't reach Homeframe" in response.speech["plain"]["speech"]


async def test_notify_person_with_a_satellite_is_a_voice_message(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/message", json={**SENT, "dry_run": True, "ids": []})
    response = await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "Sam", "message": "Dinner's ready", "satellite": "assist_satellite.kitchen",
        "deliver": "phone", "sender": "Alex", "dry_run": True,
    }, blocking=True, return_response=True)
    assert response["speech"] == "Okay, I'll tell Sam." and response["dry_run"] is True
    assert posted(aioclient_mock, "voice/message") == [{
        "to": "Sam", "message": "Dinner's ready", "dry_run": True, "urgent": False,
        "hours": 24.0, "silent": False, "deliver": "phone", "sender": "Alex",
        "satellite": "assist_satellite.kitchen"}]
    # The plain service is unchanged.
    assert posted(aioclient_mock, "notify_person") == []


async def test_notify_person_to_everyone_is_a_voice_message(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API}/voice/message", json={**SENT, "to": ["Sam", "Robin"]})
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "everyone", "message": "Dinner's ready"}, blocking=True)
    assert posted(aioclient_mock, "voice/message")[0]["to"] == "everyone"


async def test_a_refused_voice_message_is_an_answer_or_an_error(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    refused = {"handled": True, "ok": False, "speech": "That needs a grown-up."}
    aioclient_mock.post(f"{API}/voice/message", json=refused)
    call = {"person": "Sam", "message": "Hi", "satellite": "assist_satellite.playroom"}
    response = await hass.services.async_call(
        DOMAIN, "notify_person", call, blocking=True, return_response=True)
    assert response == refused
    with pytest.raises(HomeAssistantError, match="needs a grown-up"):
        await hass.services.async_call(DOMAIN, "notify_person", call, blocking=True)


async def test_the_scoped_agent_hears_a_message_itself(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/message", json=SENT)
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    assert await _say(hass, "tell Sam dinner's ready", satellite) == "Okay, I'll tell Sam."
    sent = posted(aioclient_mock, "voice/message")
    assert sent[0]["text"] == "tell Sam dinner's ready" and sent[0]["device"] == satellite
    assert posted(aioclient_mock, "voice/check") == []


async def test_the_scoped_agent_passes_on_what_is_not_a_message(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/message", json=NOT_A_MESSAGE)
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    speech = await _say(hass, "tell me the time", satellite)
    assert len(posted(aioclient_mock, "voice/message")) == 1
    # Not a message: recognized and checked as any other request (or, when Home
    # Assistant has no such sentence, not understood), never Homeframe's answer.
    assert speech != SENT["speech"]
    assert posted(aioclient_mock, "voice/check") or speech == NOT_UNDERSTOOD


def test_only_a_message_verb_asks_homeframe() -> None:
    for said in ("tell Sam dinner's ready", "Please let Sam know I'm home",
                 "can you remind Sam to feed the dog", "send a message to Sam hi",
                 "text Sam call me"):
        assert MESSAGE_START.match(said), said
    for said in ("turn on the lights", "what time is it", "tell", "telly on"):
        assert not MESSAGE_START.match(said), said


async def test_the_sentences_ship_with_the_integration() -> None:
    from pathlib import Path

    import yaml

    path = (Path(__file__).parent.parent / "custom_components" / "homeframe" / "sentences"
            / "en" / "homeframe_messages.yaml")
    data = yaml.safe_load(path.read_text())
    assert data["language"] == "en"
    said = [s for block in data["intents"][INTENT_SEND_MESSAGE]["data"]
            for s in block["sentences"]]
    assert "tell {words}" in said and "let {who} know [that] {message}" in said
    assert all(data["lists"][name] == {"wildcard": True} for name in ("who", "message", "words"))


async def test_a_non_admin_cannot_say_who_a_message_is_from(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Anyone else's message is from their own person, whatever `sender` says."""
    aioclient_mock.post(f"{API}/voice/message", json=SENT)
    if not any(not u.system_generated for u in await hass.auth.async_get_users()):
        await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
    kid = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    hass.states.async_set("person.kid", "home", {"user_id": kid.id})
    await hass.services.async_call(DOMAIN, "notify_person", {
        "person": "Sam", "message": "No school today", "sender": "Mom",
    }, blocking=True, context=Context(user_id=kid.id))
    sent = posted(aioclient_mock, "voice/message")[-1]
    assert "sender" not in sent and sent["person"] == "person.kid"
