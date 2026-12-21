"""Homeframe's voice intents: Seerr requests ("request Dune Part Two", "add The
Bear to the download queue", "download the new season of Severance") and
messages ("tell Sam dinner's ready", `HomeframeSendMessage`, #70, below).

`HomeframeRequestMedia` takes the title as said (a wildcard slot) and answers with
Homeframe's own sentence: "Requested Dune: Part Two (2024)", "Oppenheimer is
already in Plex", or a question when it isn't sure which title was meant (nothing
is requested then). Assist and the house's voice satellites reach it through the
sentences shipped in `sentences/en/homeframe_media.yaml`, copied into
`/config/custom_sentences/en/` (docs/help/seerr.md).

Household actions (#131), from `sentences/en/homeframe_actions.yaml`, or as an
AI agent's tools through Home Assistant's LLM API (every intent registered
here is one, with its `description` and slots), or fired by a custom agent:

- `HomeframeShowCamera`: "show the front door camera on the kitchen screen"
  (or "on the TV"). The camera by its name or the area it is in, the screens by
  a screen's name or a room; with no screen said, the room it was said in.
- `HomeframeShowOnScreen`: "put the calendar / the photos / the morning brief
  on the living room screen"; on a TV the weather and the cameras too, and
  "show the weather / the calendar / the shopping list" with no screen said,
  for the room it was said in (#241).
- `HomeframeClearScreen`: "take it off the TV", "close that" (#241).
- `HomeframeAddToList`: "add milk to the shopping list", when the list is one
  of Homeframe's own. Any other list is handed to Home Assistant's own to-do
  intent (`HassListAddItem`), which this does not replace: at once, without
  asking Homeframe, when the last poll said which lists are Homeframe's and
  that no screen's voice is held to a profile (`_theirs`, #241).
- `HomeframeWhatsOn`: "what's on today?", for the room it was said in, a room
  or a person, from Homeframe's calendar.
- `HomeframeGrantAccess`: "let Sam use the TV for an hour" (#239). Homeframe
  gives it only when the house's voice ID (or the conversation's user) says a
  grown-up is speaking, only to a kid or a guest, and never a lock, the
  alarm, the garage, a door or the cameras.

Each one is a single call to Homeframe (`voice/action`), with the satellite it
was said to; Homeframe finds the screens, holds a Kid or Guest screen's voice
to its profile (never a camera on another room's screen) and answers what to
say.

The speaker is known only when the conversation has a user (the companion app,
a typed Assist): their `person.*` goes along, and Homeframe never requests for a
Kid or Guest. A satellite's wake word has no user, so it is not limited.
"""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, intent

from .api import HomeframeError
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
    SCREEN_VIEWS,
)

NOT_CONNECTED = "Homeframe isn't connected, so I can't request anything right now."
NO_ANSWER = "I couldn't reach Homeframe to request that."
NO_MESSAGE = "I couldn't reach Homeframe to send that."
NOT_A_MESSAGE = "Sorry, I didn't understand that."
NOT_CONNECTED_ACTION = "Homeframe isn't connected right now."
NO_ACTION = "I couldn't reach Homeframe to do that."
#: Home Assistant's own intents a list that is not Homeframe's is handed to.
HASS_LIST_ADD = "HassListAddItem"
HASS_SHOPPING_ADD = "HassShoppingListAddItem"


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


# --- household actions (#131) ---------------------------------------------------


def _said(slots: dict[str, Any], key: str) -> str:
    """A slot's words, tidied (a wildcard keeps the spaces around it)."""
    return " ".join(str((slots.get(key) or {}).get("value") or "").split())


def where_said(hass: HomeAssistant, entry: Any, intent_obj: intent.Intent) -> dict[str, Any]:
    """Where and by whom it was said, as Homeframe places it: the tablet (when
    it is one of Homeframe's), the satellite, its device and area, the person
    Home Assistant knows is speaking, and whether it came through the scoped
    agent."""
    from .scoped_voice import SCOPED_REQUEST, satellite_area
    from .services import person_for_user

    satellite_id = getattr(intent_obj, "satellite_id", None)
    device_id = getattr(intent_obj, "device_id", None)
    out: dict[str, Any] = {}
    manager = getattr(entry.runtime_data, "voice", None)
    tablet = manager.tablet_for(satellite_id, device_id) if manager is not None else None
    if tablet is not None:
        out["panel"] = tablet.panel
        if tablet.esphome:
            out["esphome"] = tablet.esphome
    if satellite := _satellite(intent_obj):
        out["satellite"] = satellite
    if device_id:
        out["device"] = str(device_id)
    if area := satellite_area(hass, satellite_id, device_id):
        out["area"] = area
    user_id = intent_obj.context.user_id if intent_obj.context else None
    if speaker := person_for_user(hass, user_id):
        out["person"] = speaker
    if SCOPED_REQUEST.get():
        out["scoped"] = True
    return out


async def _voice_action(
    intent_obj: intent.Intent, payload: dict[str, Any]
) -> tuple[intent.IntentResponse, dict[str, Any] | None]:
    """One household action, asked of Homeframe: the response with its answer
    spoken, and the answer (None when Homeframe could not be asked)."""
    hass = intent_obj.hass
    response = intent_obj.create_response()
    entries = _loaded(hass)
    if not entries:
        response.async_set_speech(NOT_CONNECTED_ACTION)
        return response, None
    body = {**payload, **where_said(hass, entries[0], intent_obj)}
    text = str(getattr(intent_obj, "text_input", None) or "").strip()
    if text:
        body["text"] = text[:1000]
    try:
        answer = await entries[0].runtime_data.client.voice_action(body)
    except HomeframeError:
        response.async_set_speech(NO_ACTION)
        return response, None
    response.async_set_speech(str(answer.get("speech") or NO_ACTION))
    return response, answer


def _camera_words(said: str) -> str:
    words = said.strip()
    lowered = words.casefold()
    if lowered.startswith("the "):
        words = words[4:]
    for tail in (" camera", " cam", " cameras"):
        if words.casefold().endswith(tail):
            words = words[: -len(tail)]
    return words.strip()


def find_camera(hass: HomeAssistant, said: str) -> tuple[str | None, str | None]:
    """(the camera's name for Homeframe, or None with a question to ask).

    A camera entity by its name or an alias, else the one camera in the area
    of that name; its object id is the camera's name in Homeframe, as for
    `homeframe.show_camera`. Several cameras in the area: which one is asked.
    No match in Home Assistant: the words go on as said, for the names
    Homeframe keeps itself (Frigate's, and what the household calls them)."""
    from .services import camera_name

    entity_id = said.strip().casefold()
    if entity_id.startswith("camera.") and hass.states.get(entity_id) is not None:
        # An AI agent may name the entity itself.
        return camera_name(entity_id), None
    words = _camera_words(said)
    if not words:
        return None, "Which camera?"
    for constraints in (
        intent.MatchTargetsConstraints(name=words, domains={"camera"}),
        intent.MatchTargetsConstraints(area_name=words, domains={"camera"}),
    ):
        result = intent.async_match_targets(
            hass, constraints, intent.MatchTargetsPreferences(area_id=None, floor_id=None))
        if not result.is_match or not result.states:
            continue
        found = sorted(result.states, key=lambda state: state.entity_id)
        if len(found) == 1:
            return camera_name(found[0].entity_id), None
        names = [str(state.name) for state in found[:4]]
        return None, f"Which camera: {', '.join(names[:-1])} or {names[-1]}?"
    return words, None


#: Arabic says the camera word first ("اعرض كاميرا X على شاشة Y"), so nothing
#: ends the camera's name, and Assist prefers the reading with the fewest
#: wildcards: "camera X on Y" arrives as one camera. It is split here, at the
#: first "على" (on), and the screen's kind word is put the way Homeframe hears it
#: (backend voice/actions.py): "تلفاز غرفة المعيشة" is "غرفة المعيشة tv".
_AR_ON = re.compile(r"^(?P<camera>.+?)\s+على\s+(?P<screen>.+)$")
_AR_KINDS = (
    (re.compile(r"^(?:ال)?(?:تلفاز|تلفزيون|تليفزيون)(?:\s+(?P<room>.+))?$"), "tv"),
    (re.compile(r"^(?:ال)?(?:شاشة|جهاز|لوحة)(?:\s+(?P<room>.+))?$"), "screen"),
)


def camera_on_screen(language: str | None, camera: str, screen: str) -> tuple[str, str]:
    """(the camera as said, the screen as said), with a screen the sentence
    could not tell apart taken out of the camera's words (Arabic, `_AR_ON`)."""
    if screen or not str(language or "").casefold().startswith("ar"):
        return camera, screen
    match = _AR_ON.match(" ".join(camera.split()))
    if match is None:
        return camera, screen
    camera, screen = match["camera"], match["screen"]
    for pattern, kind in _AR_KINDS:
        if (found := pattern.match(screen)) is not None:
            return camera, f"{found['room']} {kind}" if found["room"] else kind
    return camera, screen


class ShowCameraIntent(intent.IntentHandler):
    """"Show the front door camera on the kitchen screen" (#131)."""

    intent_type = INTENT_SHOW_CAMERA
    description = (
        "Shows a camera's live picture on Homeframe screens (wall screens, tablets, TVs) for "
        "a minute. camera: the camera's name or the area it watches. screen: a screen's name, "
        "a room, or 'tv'; leave it out for the screens in the room the request came from. "
        "Viewing only: it opens, unlocks and arms nothing."
    )
    slot_schema = {
        vol.Required("camera"): cv.string,
        vol.Optional("screen"): cv.string,
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        said, screen = camera_on_screen(
            intent_obj.language, _said(slots, "camera"), _said(slots, "screen"))
        camera, question = find_camera(intent_obj.hass, said)
        if camera is None:
            response = intent_obj.create_response()
            response.async_set_speech(question or "Which camera?")
            return response
        payload: dict[str, Any] = {"action": "show_camera", "camera": camera}
        if screen:
            payload["screen"] = screen
        response, _answer = await _voice_action(intent_obj, payload)
        return response


class ShowOnScreenIntent(intent.IntentHandler):
    """"Put the calendar on the living room screen" (#131)."""

    intent_type = INTENT_SHOW_ON_SCREEN
    description = (
        "Puts the family calendar, the weather, the photos or the morning brief on Homeframe "
        "screens, the shopping list on a wall screen or tablet, or every camera at once on a "
        "TV. what: calendar, photos, brief, weather, shopping or cameras. screen: a screen's "
        "name, a room, or 'tv'; leave it out for the screens in the room the request came "
        "from. The answer says when there was nothing to show."
    )
    slot_schema = {
        vol.Required("what"): vol.In(SCREEN_VIEWS),
        vol.Optional("screen"): cv.string,
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        payload: dict[str, Any] = {"action": "show", "what": slots["what"]["value"]}
        if screen := _said(slots, "screen"):
            payload["screen"] = screen
        response, _answer = await _voice_action(intent_obj, payload)
        return response


class ClearScreenIntent(intent.IntentHandler):
    """"Take it off the TV", "close that" (#241)."""

    intent_type = INTENT_CLEAR_SCREEN
    description = (
        "Takes down what was put on Homeframe screens: a TV goes back to its home screen, a "
        "wall screen or tablet drops the camera or message over it. screen: a screen's name, "
        "a room, or 'tv'; leave it out for the screens in the room the request came from."
    )
    #: `room` and `kind` are how the shipped sentences say a screen ("the
    #: living room" + "tv"); an agent or a script gives `screen`.
    slot_schema = {
        vol.Optional("screen"): cv.string,
        vol.Optional("room"): cv.string,
        vol.Optional("kind"): vol.In(["tv", "screen"]),
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        payload: dict[str, Any] = {"action": "clear"}
        screen = _said(slots, "screen") or " ".join(
            part for part in (_said(slots, "room"), _said(slots, "kind")) if part)
        if screen:
            payload["screen"] = screen
        response, _answer = await _voice_action(intent_obj, payload)
        return response


def list_words(said: str) -> str:
    """A list's name as Homeframe hears it (backend voice/actions.py): no
    article, no "list", lower case; shopping when nothing was said."""
    words = " ".join(said.split()).strip(" .!?,").casefold()
    for article in ("the ", "my ", "our "):
        if words.startswith(article):
            words = words[len(article):].strip()
            break
    if words.endswith(" list"):
        words = words[: -len(" list")].strip()
    return words or "shopping"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")


class AddToListIntent(intent.IntentHandler):
    """"Add milk to the shopping list", for a Homeframe list (#131). A list
    that is not Homeframe's goes to Home Assistant's own to-do intent."""

    intent_type = INTENT_ADD_TO_LIST
    description = (
        "Adds an item to one of Homeframe's own lists (shopping, to-do) by the list's name; "
        "a list that is a Home Assistant to-do entity is passed to Home Assistant's own "
        "to-do intent. list: the list's name, shopping when left out."
    )
    slot_schema = {
        vol.Required("item"): cv.string,
        vol.Optional("list"): cv.string,
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        item = _said(slots, "item")
        wanted = _said(slots, "list")
        payload: dict[str, Any] = {"action": "add_to_list", "item": item}
        if wanted:
            payload["list"] = wanted
        if item and self._theirs(intent_obj, wanted):
            # Home Assistant's own list: its intent, with no trip to Homeframe.
            handed = await self._hand_on(intent_obj, item, list_words(wanted))
            if handed is not None:
                return handed
            # No such list in Home Assistant either: Homeframe is asked after
            # all (a list made there since the last poll), as before.
        response, answer = await _voice_action(intent_obj, payload)
        if answer is None or answer.get("handled") is not False:
            return response
        # Not a Homeframe list: Home Assistant's own intents have it.
        name = str(answer.get("list") or wanted or "shopping")
        handed = await self._hand_on(intent_obj, item, name)
        if handed is not None:
            return handed
        response.async_set_speech(f"I couldn't find a list called {name}.")
        return response

    @staticmethod
    def _theirs(intent_obj: intent.Intent, wanted: str) -> bool:
        """Is this list known not to be Homeframe's, with nothing for Homeframe
        to decide (#241)? Only when the last poll named Homeframe's own lists
        and said no screen's voice is held to a Kid, Guest or cautious
        profile, and the request did not come through the scoped agent.
        Anything else is asked of Homeframe, as it always was."""
        from .scoped_voice import SCOPED_REQUEST

        entries = _loaded(intent_obj.hass)
        if not entries or SCOPED_REQUEST.get():
            return False
        coordinator = entries[0].runtime_data.coordinator
        seen = coordinator.data if coordinator.last_update_success else None
        own = getattr(seen, "own_lists", None)
        if own is None or getattr(seen, "voice_held", True):
            return False
        words = list_words(wanted)
        return words not in own and _slug(words) not in own

    async def _hand_on(
        self, intent_obj: intent.Intent, item: str, name: str
    ) -> intent.IntentResponse | None:
        tries: list[tuple[str, dict[str, Any]]] = [
            (HASS_LIST_ADD, {"item": {"value": item}, "name": {"value": said}})
            for said in (name, f"{name} list")
        ]
        if name.casefold() in ("shopping", "groceries", "grocery"):
            tries.append((HASS_SHOPPING_ADD, {"item": {"value": item}}))
        for intent_type, slots in tries:
            try:
                return await intent.async_handle(
                    intent_obj.hass, DOMAIN, intent_type, slots,
                    text_input=getattr(intent_obj, "text_input", None),
                    context=intent_obj.context,
                    language=intent_obj.language,
                    assistant=getattr(intent_obj, "assistant", None),
                    device_id=getattr(intent_obj, "device_id", None),
                )
            except HomeAssistantError:
                # No such intent here, or no list by that name: the next one.
                continue
        return None


class WhatsOnIntent(intent.IntentHandler):
    """"What's on today?" (#131), from Homeframe's calendar."""

    intent_type = INTENT_WHATS_ON
    description = (
        "Says what is on the household's calendar today, from Homeframe's calendars. who: a "
        "person's name or a room; leave it out for the room the request came from. A "
        "person's own calendar is said only where that person shares it."
    )
    slot_schema = {vol.Optional("who"): cv.string}

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        payload: dict[str, Any] = {"action": "whats_on"}
        if who := _said(slots, "who"):
            payload["who"] = who
        response, _answer = await _voice_action(intent_obj, payload)
        return response


class GrantAccessIntent(intent.IntentHandler):
    """"Let Sam use the TV for an hour" (#239)."""

    intent_type = INTENT_GRANT_ACCESS
    description = (
        "Lets a kid or a guest in the household use one kind of thing for a while: the "
        "lights, fans, blinds, heating, the TV, the music, the lists or the calendars. who: "
        "the person's name. access: what, as said ('the TV', 'the lights', 'the playroom "
        "TV'). duration: how long, as said ('an hour', '30 minutes'), at most a day. "
        "Homeframe gives it only when it recognizes a grown-up speaking, and never gives "
        "locks, the alarm, the garage, doors or the cameras by voice."
    )
    slot_schema = {
        vol.Required("who"): cv.string,
        vol.Required("access"): cv.string,
        vol.Optional("duration"): cv.string,
    }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        slots = self.async_validate_slots(intent_obj.slots)
        payload: dict[str, Any] = {"action": "grant", "who": _said(slots, "who"),
                                   "access": _said(slots, "access")}
        if duration := _said(slots, "duration"):
            payload["duration"] = duration
        response, _answer = await _voice_action(intent_obj, payload)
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
    for handler in (ShowCameraIntent(), ShowOnScreenIntent(), ClearScreenIntent(),
                    AddToListIntent(), WhatsOnIntent(), GrantAccessIntent()):
        if handler.intent_type not in known:
            intent.async_register(hass, handler)
