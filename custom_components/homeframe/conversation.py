"""The scoped conversation agent for Kid and Guest tablets (#68): scoped_voice.py
says how it works. One per Homeframe server, "Homeframe Scoped voice"."""

from __future__ import annotations

import logging
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import HomeframeError
from .coordinator import HomeframeConfigEntry
from .entity import server_identifier
from .scoped_voice import (
    HOME_ASSISTANT_AGENT,
    MESSAGE_START,
    NO_CHECK,
    NOT_UNDERSTOOD,
    QUEUE_SONG,
    SCOPED_REQUEST,
    ScopedVoiceUnavailable,
    async_recognize,
    heard_from,
    satellite_area,
)
from .services import person_for_user

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeframeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ScopedVoiceAgent(entry)])


class ScopedVoiceAgent(conversation.ConversationEntity):
    """Checks each request with Homeframe, then hands the allowed ones to Home
    Assistant's built-in agent."""

    _attr_has_entity_name = True
    _attr_translation_key = "scoped_voice"

    def __init__(self, entry: HomeframeConfigEntry) -> None:
        self._entry = entry
        server_id = str(entry.runtime_data.info["unique_id"])
        self._attr_unique_id = f"{server_id}:scoped_voice"
        self._attr_device_info = DeviceInfo(identifiers={server_identifier(server_id)})

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        manager = self._entry.runtime_data.voice
        if manager is not None:
            # The routing can start now that the agent has an entity id.
            self.hass.async_create_task(manager.async_sync())

    async def async_process(
        self, user_input: conversation.ConversationInput
    ) -> conversation.ConversationResult:
        speech = await self._handle(user_input)
        if speech is None:
            # Allowed: Home Assistant's built-in agent does it, as it would anywhere.
            marked = SCOPED_REQUEST.set(True)
            try:
                return await conversation.async_converse(
                    self.hass,
                    user_input.text,
                    user_input.conversation_id,
                    user_input.context,
                    language=user_input.language,
                    agent_id=HOME_ASSISTANT_AGENT,
                    device_id=user_input.device_id,
                    satellite_id=user_input.satellite_id,
                )
            finally:
                SCOPED_REQUEST.reset(marked)
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(speech)
        return answer(response, user_input.conversation_id, speech)

    def _where(self, user_input: conversation.ConversationInput) -> dict[str, Any]:
        manager = self._entry.runtime_data.voice
        tablet = manager.tablet_for(user_input.satellite_id, user_input.device_id) \
            if manager is not None else None
        out: dict[str, Any] = {}
        if tablet is not None:
            out.update({"panel": tablet.panel, "esphome": tablet.esphome})
        if user_input.satellite_id:
            out["satellite"] = user_input.satellite_id
        if user_input.device_id:
            out["device"] = user_input.device_id
        person = person_for_user(
            self.hass, user_input.context.user_id if user_input.context else None)
        if person:
            out["person"] = person
        return out

    async def _handle(self, user_input: conversation.ConversationInput) -> str | None:
        """None to hand on; else what to say (refused, or not understood)."""
        client = self._entry.runtime_data.client
        where = self._where(user_input)
        song = QUEUE_SONG.match(user_input.text.strip())
        if song:
            try:
                answer = await client.voice_queue_song(
                    {"song": song.group("song"),
                     **{k: v for k, v in where.items() if k != "person"}})
            except HomeframeError:
                return NO_CHECK
            return str(answer.get("speech") or NO_CHECK)
        if MESSAGE_START.match(user_input.text.strip()):
            # "Tell Sam dinner's ready" (#70): Homeframe takes it apart and holds
            # it to this screen's profile; not a message ("tell me a joke") goes on.
            try:
                answer = await client.voice_message({"text": user_input.text, **where})
            except HomeframeError:
                return NO_CHECK
            if answer.get("handled"):
                return str(answer.get("speech") or NO_CHECK)
        try:
            results = await async_recognize(self.hass, user_input)
        except ScopedVoiceUnavailable:
            _LOGGER.warning("The scoped voice agent can't recognize requests on this "
                            "Home Assistant; nothing is run")
            return NO_CHECK
        area = satellite_area(self.hass, user_input.satellite_id, user_input.device_id)
        heard = heard_from(self.hass, results, area)
        if not heard:
            return NOT_UNDERSTOOD
        # Usually one reading; when Home Assistant gives more (2026.12), each one
        # it might act on must be allowed.
        for reading in heard:
            try:
                verdict = await client.voice_check({
                    "intent": reading.intent, "targets": reading.targets,
                    "text": user_input.text, **where,
                })
            except HomeframeError as err:
                _LOGGER.warning("Homeframe did not answer the scoped voice check: %s", err)
                return NO_CHECK
            if verdict.get("allow") is not True:
                return str(verdict.get("speech") or NO_CHECK)
        return None


def answer(response: intent.IntentResponse, conversation_id: str | None,
           speech: str) -> conversation.ConversationResult:
    """Our own answer. One that asks something back ("Which song?") keeps the
    satellite listening without the wake word (#241, fast conversation):
    `continue_conversation`, Home Assistant 2025.4 and later; an older one
    gets the plain answer."""
    asks = speech.rstrip().endswith("?")
    try:
        return conversation.ConversationResult(
            response=response, conversation_id=conversation_id,
            continue_conversation=asks)
    except TypeError:
        return conversation.ConversationResult(
            response=response, conversation_id=conversation_id)
