"""Homeframe's voice intents: Seerr requests ("request Dune Part Two", "add The
Bear to the download queue", "download the new season of Severance") and
messages ("tell Sam dinner's ready", `HomeframeSendMessage`, #70, below).

`HomeframeRequestMedia` takes the title as said (a wildcard slot) and answers with
Homeframe's own sentence: "Requested Dune: Part Two (2024)", "Oppenheimer is
already in Plex", or a question when it isn't sure which title was meant (nothing
is requested then). Assist and the house's voice satellites reach it through the
sentences shipped in `sentences/en/homeframe_media.yaml`, copied into
`/config/custom_sentences/en/` (docs/help/seerr.md).

The speaker is known only when the conversation has a user (the companion app,
a typed Assist): their `person.*` goes along, and Homeframe never requests for a
Kid or Guest. A satellite's wake word has no user, so it is not limited.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, intent

from .api import HomeframeError
from .const import DOMAIN, INTENT_REQUEST_MEDIA, INTENT_SEND_MESSAGE

NOT_CONNECTED = "Homeframe isn't connected, so I can't request anything right now."
NO_ANSWER = "I couldn't reach Homeframe to request that."
NO_MESSAGE = "I couldn't reach Homeframe to send that."
NOT_A_MESSAGE = "Sorry, I didn't understand that."


def _loaded(hass: HomeAssistant) -> list[Any]:
    return [
        entry for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


def _satellite(intent_obj: intent.Intent) -> str | None:
    """Which satellite heard it (#103): its entity, else its device."""
    satellite = getattr(intent_obj, "satellite_id", None) or getattr(
        intent_obj, "device_id", None)
    return str(satellite) if satellite else None


class RequestMediaIntent(intent.IntentHandler):
    """Ask Homeframe's Seerr for a title by name."""

    intent_type = INTENT_REQUEST_MEDIA
    description = "Requests a movie or a show in Seerr (Overseerr/Jellyseerr) by its name"
    slot_schema = {
        vol.Required("title"): cv.string,
        vol.Optional("type"): vol.In(["movie", "show"]),
        vol.Optional("year"): vol.Coerce(int),
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        from .services import request_media_for

        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        response = intent_obj.create_response()
        entries = _loaded(hass)
        if not entries:
            response.async_set_speech(NOT_CONNECTED)
            return response
        data: dict[str, Any] = {"title": str(slots["title"]["value"]).strip()}
        for key in ("type", "year"):
            if key in slots:
                data[key] = slots[key]["value"]
        if satellite := _satellite(intent_obj):
            data["satellite"] = satellite
        try:
            user_id = intent_obj.context.user_id if intent_obj.context else None
            result = await request_media_for(hass, entries[0], data, user_id)
        except HomeAssistantError:
            response.async_set_speech(NO_ANSWER)
            return response
        response.async_set_speech(str(result.get("speech") or NO_ANSWER))
        return response


class SendMessageIntent(intent.IntentHandler):
    """"Tell Sam dinner's ready" (#70): a message through Homeframe's messages
    (the screen in Sam's room, else their phone), from the sentences in
    `sentences/en/homeframe_messages.yaml`. Homeframe takes the words apart
    itself, against the household's names, so the slots are only a guide; it
    holds a satellite in a Kid or Guest screen's room to that profile, notes
    who spoke (or the room), and answers what to say ("Okay, I'll tell Sam.")."""

    intent_type = INTENT_SEND_MESSAGE
    description = "Sends a short message to a person in the household, or to everyone at home"
    slot_schema = {
        vol.Optional("who"): cv.string,
        vol.Optional("message"): cv.string,
        vol.Optional("words"): cv.string,
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        hass = intent_obj.hass
        response = intent_obj.create_response()
        entries = _loaded(hass)
        if not entries:
            response.async_set_speech(NO_MESSAGE)
            return response
        text = str(getattr(intent_obj, "text_input", None) or "").strip()
        if not text:
            # An intent fired without the sentence (a test, a script): the slots.
            slots = self.async_validate_slots(intent_obj.slots)
            said = [str((slots.get(key) or {}).get("value") or "").strip()
                    for key in ("who", "message", "words")]
            text = " ".join(["tell", *[part for part in said if part]])
        payload: dict[str, Any] = {"text": text}
        if satellite := _satellite(intent_obj):
            payload["satellite"] = satellite
        if getattr(intent_obj, "device_id", None):
            payload["device"] = str(intent_obj.device_id)
        from .services import person_for_user

        user_id = intent_obj.context.user_id if intent_obj.context else None
        if speaker := person_for_user(hass, user_id):
            payload["person"] = speaker
        try:
            answer = await entries[0].runtime_data.client.voice_message(payload)
        except HomeframeError:
            response.async_set_speech(NO_MESSAGE)
            return response
        if not answer.get("handled"):
            response.async_set_speech(NOT_A_MESSAGE)
            return response
        response.async_set_speech(str(answer.get("speech") or NO_MESSAGE))
        return response


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Register the intents once. Home Assistant's intent integration calls this
    itself (this module is an intent platform), and so does `async_setup`, for
    a Home Assistant that loads the intent integration after this one."""
    known = {h.intent_type for h in intent.async_get(hass)}
    if INTENT_REQUEST_MEDIA not in known:
        intent.async_register(hass, RequestMediaIntent())
    if INTENT_SEND_MESSAGE not in known:
        intent.async_register(hass, SendMessageIntent())
