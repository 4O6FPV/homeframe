"""Homeframe's voice intents as tools for an AI agent (Home Assistant's LLM API).

Home Assistant 2026.12 no longer turns every registered intent into a tool: each
integration offers its own through an `llm` platform, named `<domain>__<tool>`.
Older releases expose every registered intent by themselves and never load this
module, so both reach the same tools: each intent's `description` and slots.
"""

from __future__ import annotations

from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import intent
from homeassistant.helpers.llm import LLM_API_ASSIST, IntentTool, LLMContext, ToolAnnotations

from .const import (
    DOMAIN,
    INTENT_ADD_TO_LIST,
    INTENT_CLEAR_SCREEN,
    INTENT_GRANT_ACCESS,
    INTENT_REQUEST_MEDIA,
    INTENT_SEND_MESSAGE,
    INTENT_SHOW_CAMERA,
    INTENT_SHOW_ON_SCREEN,
    INTENT_WHATS_ON,
)

# intent type: (title, annotations). Nothing here opens, unlocks or arms anything.
_ADDS = ToolAnnotations(destructive=False)
_READ_ONLY = ToolAnnotations(read_only=True, destructive=False, idempotent=True)
LLM_INTENTS = {
    INTENT_REQUEST_MEDIA: ("Request a movie or show", _ADDS),
    INTENT_SEND_MESSAGE: ("Send a message", _ADDS),
    INTENT_SHOW_CAMERA: ("Show a camera on a screen", _ADDS),
    INTENT_SHOW_ON_SCREEN: ("Show something on a screen", _ADDS),
    INTENT_ADD_TO_LIST: ("Add to a Homeframe list", _ADDS),
    INTENT_WHATS_ON: ("What is on the calendar", _READ_ONLY),
    INTENT_CLEAR_SCREEN: ("Take it off a screen", _ADDS),
    # Homeframe gives it only when the voice ID says a grown-up is speaking.
    INTENT_GRANT_ACCESS: ("Give a kid or guest access for a while", _ADDS),
}


@callback
def async_get_tools(
    hass: HomeAssistant, llm_context: LLMContext, api_id: str
) -> LLMTools | None:
    """Homeframe's intents, as tools of the Assist API."""
    if api_id != LLM_API_ASSIST:
        return None
    tools = [
        IntentTool(
            f"{DOMAIN}__{handler.intent_type}",
            handler,
            title=LLM_INTENTS[handler.intent_type][0],
            integration=DOMAIN,
            annotations=LLM_INTENTS[handler.intent_type][1],
        )
        for handler in intent.async_get(hass)
        if handler.intent_type in LLM_INTENTS
    ]
    return LLMTools(tools=tools) if tools else None
