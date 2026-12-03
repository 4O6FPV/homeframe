"""The voice intent for Seerr requests: "request Dune Part Two", "add The Bear to the
download queue", "download the new season of Severance".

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

from .const import DOMAIN, INTENT_REQUEST_MEDIA

NOT_CONNECTED = "Homeframe isn't connected, so I can't request anything right now."
NO_ANSWER = "I couldn't reach Homeframe to request that."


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
        entries = [
            entry for entry in hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED
        ]
        if not entries:
            response.async_set_speech(NOT_CONNECTED)
            return response
        data: dict[str, Any] = {"title": str(slots["title"]["value"]).strip()}
        for key in ("type", "year"):
            if key in slots:
                data[key] = slots[key]["value"]
        # Which satellite heard it (#103): its entity, else its device.
        satellite = getattr(intent_obj, "satellite_id", None) or getattr(
            intent_obj, "device_id", None)
        if satellite:
            data["satellite"] = str(satellite)
        try:
            user_id = intent_obj.context.user_id if intent_obj.context else None
            result = await request_media_for(hass, entries[0], data, user_id)
        except HomeAssistantError:
            response.async_set_speech(NO_ANSWER)
            return response
        response.async_set_speech(str(result.get("speech") or NO_ANSWER))
        return response


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Register the intent once. Home Assistant's intent integration calls this
    itself (this module is an intent platform), and so does `async_setup`, for
    a Home Assistant that loads the intent integration after this one."""
    if any(h.intent_type == INTENT_REQUEST_MEDIA for h in intent.async_get(hass)):
        return
    intent.async_register(hass, RequestMediaIntent())
