"""Scoped voice for Kid and Guest tablets (#68): the scoped agent asks Homeframe
before anything runs, and the manager routes those tablets' satellites through
the scoped pipeline (custom_components/homeframe/scoped_voice.py)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.homeframe.const import DOMAIN
from custom_components.homeframe.scoped_voice import NO_CHECK, NOT_UNDERSTOOD, PIPELINE_NAME

from .conftest import API, SERVER_ID, posted
from .harness import AiohttpClientMocker, MockConfigEntry, async_mock_service

KID_NO = {"allow": False, "scoped": True, "profile": "kid", "speech": "That needs a grown-up."}
YES = {"allow": True, "scoped": True, "profile": "kid"}


async def _house(hass: HomeAssistant) -> str:
    """A playroom with a lamp, a front door lock, and a satellite in the playroom."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    area = ar.async_get(hass).async_create("Playroom")
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    devices = dr.async_get(hass)
    satellite = devices.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("test", "satellite")}, name="Playroom tablet")
    devices.async_update_device(satellite.id, area_id=area.id)
    entities = er.async_get(hass)
    lamp = entities.async_get_or_create(
        "light", "test", "lamp", suggested_object_id="playroom_lamp", original_name="Playroom lamp")
    entities.async_update_entity(lamp.entity_id, area_id=area.id)
    hass.states.async_set(lamp.entity_id, "off", {"friendly_name": "Playroom lamp"})
    lock = entities.async_get_or_create(
        "lock", "test", "front", suggested_object_id="front_door", original_name="Front door")
    hass.states.async_set(lock.entity_id, "locked", {"friendly_name": "Front door"})
    for entity_id in (lamp.entity_id, lock.entity_id):
        async_expose_entity(hass, conversation.DOMAIN, entity_id, True)
    return satellite.id


def _agent(hass: HomeAssistant) -> str:
    agent = er.async_get(hass).async_get_entity_id(
        "conversation", DOMAIN, f"{SERVER_ID}:scoped_voice")
    assert agent is not None
    return agent


async def _say(hass: HomeAssistant, text: str, device_id: str) -> str:
    result = await conversation.async_converse(
        hass, text, None, Context(), agent_id=_agent(hass), device_id=device_id)
    return str(result.response.speech.get("plain", {}).get("speech", ""))


async def test_an_allowed_request_runs_after_homeframe_says_yes(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    turned_on = async_mock_service(hass, "light", "turn_on")
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    await _say(hass, "turn on the playroom lamp", satellite)
    checked = posted(aioclient_mock, "voice/check")
    assert len(checked) == 1
    assert checked[0]["intent"] == "HassTurnOn"
    assert checked[0]["targets"] == ["light.playroom_lamp"]
    assert checked[0]["device"] == satellite
    assert [call.data["entity_id"] for call in turned_on] == [["light.playroom_lamp"]]


async def test_a_refused_request_runs_nothing_and_says_why(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    unlocked = async_mock_service(hass, "lock", "unlock")
    aioclient_mock.post(f"{API}/voice/check", json=KID_NO)
    speech = await _say(hass, "unlock the front door", satellite)
    assert speech == "That needs a grown-up."
    checked = posted(aioclient_mock, "voice/check")
    assert checked[0]["targets"] == ["lock.front_door"]
    assert unlocked == []


async def test_words_nothing_understood_are_not_sent_on(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    assert await _say(hass, "blorp the flarp quickly", satellite) == NOT_UNDERSTOOD
    assert posted(aioclient_mock, "voice/check") == []


async def test_nothing_runs_when_homeframe_cannot_check(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    turned_on = async_mock_service(hass, "light", "turn_on")
    aioclient_mock.post(f"{API}/voice/check", status=500, json={"detail": "boom"})
    assert await _say(hass, "turn on the playroom lamp", satellite) == NO_CHECK
    assert turned_on == []


async def test_a_question_with_no_target_is_checked_by_its_intent(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/check", json=KID_NO)
    await _say(hass, "what time is it", satellite)
    checked = posted(aioclient_mock, "voice/check")
    assert checked[0]["intent"] == "HassGetCurrentTime"
    assert checked[0]["targets"] == []


async def test_a_song_for_the_queue_goes_to_homeframe(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/queue_song",
                        json={"ok": True, "speech": "Added Yellow Submarine. It's 2nd in line."})
    speech = await _say(hass, "add Yellow Submarine to the queue", satellite)
    assert speech == "Added Yellow Submarine. It's 2nd in line."
    assert posted(aioclient_mock, "voice/queue_song")[0]["song"] == "Yellow Submarine"
    assert posted(aioclient_mock, "voice/check") == []


async def test_an_answer_that_asks_back_keeps_the_satellite_listening(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Fast conversation (#241): "Which song?" opens the microphone again
    without the wake word; a plain refusal does not."""
    satellite = await _house(hass)
    aioclient_mock.post(f"{API}/voice/queue_song", json={"ok": False, "speech": "Which song?"})
    asked = await conversation.async_converse(
        hass, "add something to the queue", None, Context(), agent_id=_agent(hass),
        device_id=satellite)
    assert asked.continue_conversation is True
    aioclient_mock.post(f"{API}/voice/check", json=KID_NO)
    refused = await conversation.async_converse(
        hass, "unlock the front door", None, Context(), agent_id=_agent(hass),
        device_id=satellite)
    assert refused.continue_conversation is False


def _reading(intent_name: str, **slots: str) -> Any:
    """One of the built-in matcher's readings, as hassil gives it."""
    return SimpleNamespace(
        intent=SimpleNamespace(name=intent_name), unmatched_entities={},
        entities_list=[SimpleNamespace(name=k, value=v, text=v) for k, v in slots.items()])


async def test_every_reading_home_assistant_might_act_on_is_checked(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Home Assistant 2026.12 can give two readings (the area first, the name as
    # a fallback) and acts on the first that finds its targets: both are checked.
    satellite = await _house(hass)
    readings = [_reading("HassTurnOn", name="Front door"),
                _reading("HassTurnOn", name="Playroom lamp")]

    async def recognize(_hass: HomeAssistant, _user_input: Any) -> list[Any]:
        return readings

    monkeypatch.setattr("custom_components.homeframe.conversation.async_recognize", recognize)
    aioclient_mock.post(f"{API}/voice/check", json=KID_NO)
    assert await _say(hass, "turn on the lamp", satellite) == "That needs a grown-up."
    # Refused at the first: nothing more asked.
    assert [c["targets"] for c in posted(aioclient_mock, "voice/check")] == [["lock.front_door"]]

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/check", json=YES)
    readings[:] = [_reading("HassTurnOn", name="Playroom lamp"),
                   _reading("HassTurnOn", name="Playroom lamp")]
    await _say(hass, "turn on the lamp", satellite)
    # The same reading twice is asked about once.
    assert [c["targets"] for c in posted(aioclient_mock, "voice/check")] == [
        ["light.playroom_lamp"]]


class FakePipelines:
    """Assist pipelines without speech-to-text and text-to-speech engines."""

    def __init__(self) -> None:
        self.made: Any = None

    def available(self) -> bool:
        return True

    def find(self, name: str) -> Any:
        return self.made if self.made is not None and self.made.name == name else None

    def count(self, name: str) -> int:
        return 1 if self.find(name) is not None else 0

    async def create(self, name: str, agent: str) -> Any:
        self.made = SimpleNamespace(name=name, conversation_engine=agent,
                                    prefer_local_intents=False)
        return self.made

    async def configure(self, pipeline: Any, agent: str, like: Any = None) -> None:
        pipeline.conversation_engine = agent
        pipeline.prefer_local_intents = False


def _answer(aioclient_mock: AiohttpClientMocker, scope: str | None) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/voice/report", json={"screens": [
        {"panel": "playroom", "name": "Playroom", "room": "playroom",
         "esphome": "homeframe-playroom", "scope": scope}]})


async def test_a_kid_tablet_is_routed_through_the_scoped_pipeline_and_back(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    esphome = MockConfigEntry(domain="esphome", data={"device_name": "homeframe-playroom"})
    esphome.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=esphome.entry_id, identifiers={("esphome", "aabbcc")},
        name="Homeframe playroom")
    entities = er.async_get(hass)
    select = entities.async_get_or_create(
        "select", "esphome", "aa:bb:cc-pipeline", device_id=device.id,
        config_entry=esphome, suggested_object_id="playroom_assistant")
    satellite = entities.async_get_or_create(
        "assist_satellite", "esphome", "aa:bb:cc-assist_satellite", device_id=device.id,
        config_entry=esphome, suggested_object_id="playroom_satellite")
    hass.states.async_set(select.entity_id, "Kitchen brain")
    chosen: list[str] = []

    async def select_option(call: ServiceCall) -> None:
        chosen.append(call.data["option"])
        hass.states.async_set(call.data["entity_id"], call.data["option"])

    hass.services.async_register("select", "select_option", select_option)
    manager = loaded_entry.runtime_data.voice
    manager.pipelines = FakePipelines()

    _answer(aioclient_mock, "kid")
    await manager.async_sync()
    assert chosen == [PIPELINE_NAME]
    report = posted(aioclient_mock, "voice/report")[-1]
    assert report["ready"] is True and report["pipeline"] == PIPELINE_NAME
    assert report["agent"] == _agent(hass)
    assert report["screens"]["playroom"] == {
        "routed": True, "satellite": satellite.entity_id, "select": select.entity_id}
    assert manager.tablet_for(None, device.id).panel == "playroom"

    # Changed by hand in Home Assistant: put back at once.
    hass.states.async_set(select.entity_id, "preferred")
    await hass.async_block_till_done()
    assert chosen[-1] == PIPELINE_NAME

    # Back to Adult: what was chosen before comes back.
    _answer(aioclient_mock, None)
    await manager.async_sync()
    assert chosen[-1] == "Kitchen brain"
    assert posted(aioclient_mock, "voice/report")[-1]["screens"]["playroom"]["routed"] is False


async def test_a_kid_tablet_home_assistant_does_not_know_is_reported_not_routed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    manager = loaded_entry.runtime_data.voice
    manager.pipelines = FakePipelines()
    _answer(aioclient_mock, "guest")
    await manager.async_sync()
    report = posted(aioclient_mock, "voice/report")[-1]
    assert report["screens"]["playroom"]["routed"] is False
    assert "homeframe-playroom" in report["screens"]["playroom"]["problem"]
