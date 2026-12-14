"""The Homeframe services: what replaces `script.house_alert` and `script.display`.

And what the TVs used to be sent through `script.homeframe_command`: `tv_command`.
`request_media` asks the house's Seerr for a movie or a show by name, and
answers with a sentence to speak (also the voice intent's, intent.py).
`notify_person` is a message for a person or a room rather than a device:
Homeframe picks the screen nearest them, their phone, or waits until they are
home. With `sender`, `satellite` or `dry_run` (or `person: everyone`) it is a
voice message (#70), as a house's own voice assistant sends one.
An alert's phone notifications (`notify`) are remembered by key, so that when
the alert is dismissed on a screen (Homeframe fires `homeframe_alert_dismissed`)
they are taken off the phones too.

Rooms are Home Assistant's areas (Homeframe's rooms are HA's areas, by the
same id), screens are the devices this integration makes, and a camera is a
camera entity (its object id is the camera's name in Homeframe, as Frigate's
integration names them) or the camera's name as text.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    Context,
    Event,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .api import HomeframeError
from .const import (
    ATTR_ACTIONS,
    ATTR_CAMERA,
    ATTR_CHIME,
    ATTR_COMMAND,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DATA,
    ATTR_DELIVER,
    ATTR_DRY_RUN,
    ATTR_HOURS,
    ATTR_KEY,
    ATTR_KIND,
    ATTR_MESSAGE,
    ATTR_NOTIFY,
    ATTR_PAGE,
    ATTR_PERSON,
    ATTR_ROOM,
    ATTR_ROOMS,
    ATTR_SATELLITE,
    ATTR_SCREENS,
    ATTR_SEASONS,
    ATTR_SECONDS,
    ATTR_SENDER,
    ATTR_SEVERITY,
    ATTR_SILENT,
    ATTR_TEXT,
    ATTR_TITLE,
    ATTR_TYPE,
    ATTR_URGENT,
    ATTR_WHAT,
    ATTR_YEAR,
    DISPLAY_KINDS,
    DOMAIN,
    EVENT_ALERT_DISMISSED,
    EVERYONE,
    MEDIA_TYPES,
    SERVICE_ALERT,
    SERVICE_ANNOUNCE,
    SERVICE_CLEAR_ALERT,
    SERVICE_DISPLAY,
    SERVICE_NOTE,
    SERVICE_NOTIFY_PERSON,
    SERVICE_REQUEST_MEDIA,
    SERVICE_SHOW_CAMERA,
    SERVICE_TV_COMMAND,
    SEVERITIES,
    TV_COMMANDS,
)
from .entity import screen_id_from_identifier

_ENTRY = vol.Optional(ATTR_CONFIG_ENTRY_ID)
_ROOMS = vol.Optional(ATTR_ROOMS)
_SCREENS = vol.Optional(ATTR_SCREENS)

_ACTION = vol.Schema(
    {
        vol.Required("label"): cv.string,
        vol.Required("service"): cv.service,
        vol.Optional("data", default={}): dict,
    }
)

NOTIFY_DOMAIN = "notify"


def _notify_service(value: Any) -> str:
    """A service of the notify domain and nothing else: the notify option only
    ever sends a notification, whoever calls the action."""
    service = cv.service(value)
    if service.split(".", 1)[0] != NOTIFY_DOMAIN:
        raise vol.Invalid(f"{service} is not a notify service (notify.<name>)")
    return service


ALERT_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_KEY): vol.All(cv.string, vol.Length(min=1, max=120)),
        vol.Optional(ATTR_TITLE, default=""): cv.string,
        vol.Optional(ATTR_MESSAGE, default=""): cv.string,
        vol.Optional(ATTR_SEVERITY, default="info"): vol.In(SEVERITIES),
        vol.Optional(ATTR_KIND, default="info"): cv.string,
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_CAMERA): cv.string,
        vol.Optional(ATTR_SECONDS, default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
        vol.Optional(ATTR_ACTIONS, default=[]): vol.All(cv.ensure_list, [_ACTION]),
        vol.Optional(ATTR_NOTIFY, default=[]): vol.All(cv.ensure_list, [_notify_service]),
    }
)

CLEAR_ALERT_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_KEY): vol.All(cv.string, vol.Length(min=1, max=120)),
        vol.Optional(ATTR_NOTIFY, default=[]): vol.All(cv.ensure_list, [_notify_service]),
    }
)

SHOW_CAMERA_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_CAMERA): cv.string,
        vol.Optional(ATTR_TITLE, default=""): cv.string,
        vol.Optional(ATTR_SECONDS, default=60): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
        _SCREENS: vol.All(cv.ensure_list, [cv.string]),
    }
)

DISPLAY_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_WHAT): vol.In(DISPLAY_KINDS),
        vol.Optional(ATTR_CAMERA): cv.string,
        vol.Optional(ATTR_TITLE, default=""): cv.string,
        vol.Optional(ATTR_MESSAGE, default=""): cv.string,
        vol.Optional(ATTR_PAGE, default=""): cv.string,
        vol.Optional(ATTR_SECONDS, default=60): vol.All(vol.Coerce(int), vol.Range(min=5, max=3600)),
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
        _SCREENS: vol.All(cv.ensure_list, [cv.string]),
    }
)

ANNOUNCE_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_MESSAGE): vol.All(cv.string, vol.Length(min=1, max=300)),
        vol.Optional(ATTR_TITLE, default=""): cv.string,
        vol.Optional(ATTR_SECONDS, default=60): vol.All(vol.Coerce(int), vol.Range(min=10, max=600)),
        vol.Optional(ATTR_CHIME, default=True): cv.boolean,
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
    }
)

NOTE_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_TEXT): vol.All(cv.string, vol.Length(min=1, max=300)),
        vol.Optional(ATTR_HOURS, default=24): vol.All(vol.Coerce(float), vol.Range(min=0, max=720)),
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
    }
)

NOTIFY_PERSON_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Optional(ATTR_PERSON): cv.string,
        vol.Optional(ATTR_ROOM): cv.string,
        vol.Required(ATTR_MESSAGE): vol.All(cv.string, vol.Length(min=1, max=300)),
        vol.Optional(ATTR_URGENT, default=False): cv.boolean,
        vol.Optional(ATTR_HOURS, default=24): vol.All(vol.Coerce(float), vol.Range(min=0, max=168)),
        # Unset: the person's own default in Homeframe (docs/MESSAGES.md).
        vol.Optional(ATTR_DELIVER): vol.In(("auto", "phone", "both")),
        vol.Optional(ATTR_SILENT, default=False): cv.boolean,
        # The screens it appears on instead of where the rules say (#241): a
        # person's message also goes to their phone with deliver both.
        _SCREENS: vol.All(cv.ensure_list, [cv.string]),
        # A voice message (#70): who it is from in words (else the speaker,
        # else the satellite's room), the satellite that heard it (a Kid or
        # Guest screen's room holds it to that profile), and a dry run that
        # checks everything and sends nothing.
        vol.Optional(ATTR_SENDER): vol.All(cv.string, vol.Length(max=128)),
        vol.Optional(ATTR_SATELLITE): cv.string,
        vol.Optional(ATTR_DRY_RUN, default=False): cv.boolean,
    }
)


def seasons_value(value: Any) -> str | list[int]:
    """`all`, `latest`, a season number, a list of them, or "1, 2" as text."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("all", "latest"):
            return text
        value = [part for part in text.replace(" ", ",").split(",") if part]
    numbers = [int(n) for n in cv.ensure_list(value)]
    if not numbers or any(n < 1 or n > 200 for n in numbers):
        raise vol.Invalid("seasons are all, latest, or season numbers from 1")
    return sorted(set(numbers))


REQUEST_MEDIA_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_TITLE): vol.All(cv.string, vol.Length(min=1, max=200)),
        vol.Optional(ATTR_TYPE): vol.In(MEDIA_TYPES),
        vol.Optional(ATTR_YEAR): vol.All(vol.Coerce(int), vol.Range(min=1888, max=2100)),
        vol.Optional(ATTR_SEASONS): seasons_value,
        vol.Optional(ATTR_PERSON): cv.string,
        vol.Optional(ATTR_SATELLITE): cv.string,
    }
)


def person_for_user(hass: HomeAssistant, user_id: str | None) -> str | None:
    """The `person.*` whose user asked (a voice satellite's call has none)."""
    if not user_id:
        return None
    for state in hass.states.async_all("person"):
        if state.attributes.get("user_id") == user_id:
            return state.entity_id
    return None


async def request_media_for(
    hass: HomeAssistant, entry: Any, data: dict[str, Any], user_id: str | None
) -> dict[str, Any]:
    """Ask Homeframe to request a title; its answer has `speech` to say."""
    payload: dict[str, Any] = {"title": data[ATTR_TITLE]}
    for key in (ATTR_TYPE, ATTR_YEAR, ATTR_SEASONS):
        if data.get(key) not in (None, ""):
            payload[key] = data[key]
    person = (data.get(ATTR_PERSON) or "").strip() or person_for_user(hass, user_id)
    if await _non_admin(hass, user_id):
        # Only an administrator may ask in someone else's name: the person's
        # profile decides (a Kid or Guest is never requested for).
        person = person_for_user(hass, user_id)
    if person:
        payload["person"] = person
    # The voice satellite the words came from (#103): Homeframe refuses when
    # the screen in its room is a Kid or Guest screen.
    satellite = (data.get(ATTR_SATELLITE) or "").strip()
    if satellite:
        payload["satellite"] = satellite
    return await _send(entry, "request_media", payload)


async def _voice_message(
    hass: HomeAssistant, entry: Any, call: ServiceCall, payload: dict[str, Any]
) -> ServiceResponse:
    """notify_person as a voice message (#70): Homeframe notes the sender, holds
    a Kid or Guest screen's room to its profile, and answers `speech` to say.
    Refused: the answer (`ok` false, `speech`) with `response_variable`, else an
    error with the reason."""
    body: dict[str, Any] = {
        "to": payload.get("person") or payload.get("room"),
        "message": payload["message"],
        "dry_run": call.data[ATTR_DRY_RUN],
        "urgent": payload["urgent"],
        "hours": payload["hours"],
        "silent": bool(payload.get("silent")),
    }
    keys = [ATTR_DELIVER, ATTR_SENDER, ATTR_SATELLITE]
    if await _non_admin(hass, call.context.user_id):
        # Only an administrator may say who a message is from; anyone else's
        # message is from their own person.
        keys.remove(ATTR_SENDER)
    for key in keys:
        if call.data.get(key):
            body[key] = call.data[key]
    if speaker := person_for_user(hass, call.context.user_id):
        body["person"] = speaker
    result = await _send(entry, "voice_message", body)
    if not result.get("ok") and not call.return_response:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="request_failed",
            translation_placeholders={"error": str(result.get("speech") or "not sent")},
        )
    return result if call.return_response else None


TV_COMMAND_SCHEMA = vol.Schema(
    {
        _ENTRY: cv.string,
        vol.Required(ATTR_COMMAND): vol.In(TV_COMMANDS),
        vol.Optional(ATTR_DATA, default={}): dict,
        _ROOMS: vol.All(cv.ensure_list, [cv.string]),
        _SCREENS: vol.All(cv.ensure_list, [cv.string]),
    }
)

# hass.data key: alert key -> the notify services its phone notification went to.
NOTIFIED = f"{DOMAIN}_notified"
# Kept per key until cleared or dismissed; a bound, not a log.
MAX_NOTIFIED = 200


def _entry(hass: HomeAssistant, call: ServiceCall) -> Any:
    """The Homeframe server a call is for: the one named, or the only one."""
    wanted = call.data.get(ATTR_CONFIG_ENTRY_ID)
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED and (not wanted or entry.entry_id == wanted)
    ]
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="which_server"
        )
    return entries[0]


def camera_name(value: str | None) -> str:
    """`camera.front_door` → `front_door`; a bare name stays as it is."""
    if not value:
        return ""
    value = value.strip()
    return value.split(".", 1)[1] if value.startswith("camera.") else value


def _screens(hass: HomeAssistant, entry: Any, call: ServiceCall) -> list[str]:
    """Device ids from the screen picker → Homeframe screen ids (or ids as text)."""
    server_id = str(entry.runtime_data.info["unique_id"])
    registry = dr.async_get(hass)
    out: list[str] = []
    for value in call.data.get(ATTR_SCREENS) or []:
        device = registry.async_get(value)
        if device is None:
            # Not a device id: a screen id typed in YAML.
            out.append(value)
            continue
        ids = [
            screen_id_from_identifier(server_id, identifier)
            for domain, identifier in device.identifiers
            if domain == DOMAIN
        ]
        screen = next((s for s in ids if s), None)
        if screen is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_screen",
                translation_placeholders={"device": device.name or value},
            )
        out.append(screen)
    return out


async def _send(entry: Any, method: str, payload: dict[str, Any]) -> dict[str, Any]:
    client = entry.runtime_data.client
    try:
        return await getattr(client, method)(payload)
    except HomeframeError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="request_failed",
            translation_placeholders={"error": str(err)},
        ) from err


async def _notify(
    hass: HomeAssistant, services: list[str], data: dict[str, Any], context: Context | None = None
) -> None:
    """Phones, as the old notify wrapper did: tagged by the alert's key, so a
    clear takes the notification away again. Only notify services are called
    (the schema refuses anything else; checked again here), with the caller's
    context so Home Assistant applies the caller's own permissions."""
    for service in services:
        domain, name = service.split(".", 1)
        if domain != NOTIFY_DOMAIN:
            continue
        await hass.services.async_call(domain, name, data, blocking=True, context=context)


def _remember(hass: HomeAssistant, key: str, services: list[str]) -> None:
    notified: dict[str, list[str]] = hass.data.setdefault(NOTIFIED, {})
    notified.pop(key, None)
    notified[key] = list(services)
    while len(notified) > MAX_NOTIFIED:
        notified.pop(next(iter(notified)))


async def _clear_phones(
    hass: HomeAssistant, key: str, services: list[str], context: Context | None = None
) -> None:
    await _notify(hass, services, {"message": "clear_notification", "data": {"tag": key}}, context)


async def _non_admin(hass: HomeAssistant, user_id: str | None) -> bool:
    """A call made by a Home Assistant user who isn't an administrator (an
    automation or a voice satellite has no user and is not one)."""
    if not user_id:
        return False
    user = await hass.auth.async_get_user(user_id)
    return user is None or not user.is_admin


async def _require_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    """Buttons on an alert run a service over the Homeframe server's own Home
    Assistant connection (an administrator's token), so only an administrator
    may set them. A call with no user (an automation started by a state change,
    a script) keeps working; everyone can still raise alerts without buttons."""
    if await _non_admin(hass, call.context.user_id):
        raise Unauthorized(context=call.context)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def dismissed(event: Event) -> None:
        """Dismissed on a screen: the phones it was sent to lose it too."""
        key = str(event.data.get("key") or "")
        services = hass.data.get(NOTIFIED, {}).pop(key, None)
        if services:
            await _clear_phones(hass, key, services, event.context)

    hass.bus.async_listen(EVENT_ALERT_DISMISSED, dismissed)

    async def alert(call: ServiceCall) -> ServiceResponse:
        if call.data[ATTR_ACTIONS]:
            await _require_admin(hass, call)
        entry = _entry(hass, call)
        payload: dict[str, Any] = {
            "key": call.data[ATTR_KEY],
            "title": call.data[ATTR_TITLE],
            "message": call.data[ATTR_MESSAGE],
            "severity": call.data[ATTR_SEVERITY],
            "kind": call.data[ATTR_KIND],
            "rooms": call.data.get(ATTR_ROOMS) or [],
            "camera": camera_name(call.data.get(ATTR_CAMERA)),
            "seconds": call.data[ATTR_SECONDS],
            "actions": call.data[ATTR_ACTIONS],
        }
        result = await _send(entry, "alert", payload)
        if call.data[ATTR_NOTIFY]:
            _remember(hass, call.data[ATTR_KEY], call.data[ATTR_NOTIFY])
            await _notify(hass, call.data[ATTR_NOTIFY], {
                "title": call.data[ATTR_TITLE] or call.data[ATTR_KEY],
                "message": call.data[ATTR_MESSAGE] or call.data[ATTR_TITLE] or call.data[ATTR_KEY],
                "data": {"tag": call.data[ATTR_KEY]},
            }, call.context)
        return result if call.return_response else None

    async def clear_alert(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        result = await _send(entry, "alert", {"key": call.data[ATTR_KEY], "clear": True})
        remembered = hass.data.get(NOTIFIED, {}).pop(call.data[ATTR_KEY], [])
        phones = list(dict.fromkeys([*call.data[ATTR_NOTIFY], *remembered]))
        if phones:
            await _clear_phones(hass, call.data[ATTR_KEY], phones, call.context)
        return result if call.return_response else None

    async def show_camera(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        result = await _send(entry, "display", {
            "what": "camera",
            "camera": camera_name(call.data[ATTR_CAMERA]),
            "title": call.data[ATTR_TITLE],
            "seconds": call.data[ATTR_SECONDS],
            "rooms": call.data.get(ATTR_ROOMS) or [],
            "screens": _screens(hass, entry, call),
        })
        return result if call.return_response else None

    async def display(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        what = call.data[ATTR_WHAT]
        if what == "camera" and not call.data.get(ATTR_CAMERA):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="need_camera")
        if what == "page" and not call.data[ATTR_PAGE]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="need_page")
        result = await _send(entry, "display", {
            "what": what,
            "camera": camera_name(call.data.get(ATTR_CAMERA)),
            "title": call.data[ATTR_TITLE],
            "message": call.data[ATTR_MESSAGE],
            "page": call.data[ATTR_PAGE],
            "seconds": call.data[ATTR_SECONDS],
            "rooms": call.data.get(ATTR_ROOMS) or [],
            "screens": _screens(hass, entry, call),
        })
        return result if call.return_response else None

    async def announce(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        result = await _send(entry, "announce", {
            "message": call.data[ATTR_MESSAGE],
            "title": call.data[ATTR_TITLE],
            "seconds": call.data[ATTR_SECONDS],
            "chime": call.data[ATTR_CHIME],
            "rooms": call.data.get(ATTR_ROOMS) or [],
        })
        return result if call.return_response else None

    async def note(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        result = await _send(entry, "note", {
            "text": call.data[ATTR_TEXT],
            "hours": call.data[ATTR_HOURS],
            "rooms": call.data.get(ATTR_ROOMS) or [],
        })
        return result if call.return_response else None

    async def notify_person(call: ServiceCall) -> ServiceResponse:
        """A message for a person or a room; Homeframe decides which screen
        (the one nearest them, their phone, or later: docs/MESSAGES.md)."""
        entry = _entry(hass, call)
        person = (call.data.get(ATTR_PERSON) or "").strip()
        room = (call.data.get(ATTR_ROOM) or "").strip()
        if bool(person) == bool(room):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="need_person_or_room"
            )
        payload: dict[str, Any] = {
            "message": call.data[ATTR_MESSAGE],
            "urgent": call.data[ATTR_URGENT],
            "hours": call.data[ATTR_HOURS],
        }
        payload["person" if person else "room"] = person or room
        if call.data.get(ATTR_DELIVER):
            payload["deliver"] = call.data[ATTR_DELIVER]
        if call.data[ATTR_SILENT]:
            payload["silent"] = True
        voice = bool(call.data.get(ATTR_SENDER) or call.data.get(ATTR_SATELLITE)
                     or call.data[ATTR_DRY_RUN] or person.casefold() == EVERYONE)
        if call.data.get(ATTR_SCREENS):
            if voice:
                # A voice message goes where the rules say (a Kid's screen
                # chooses no screens either): refused rather than ignored.
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="screens_not_by_voice"
                )
            payload["screens"] = _screens(hass, entry, call)
        if voice:
            return await _voice_message(hass, entry, call, payload)
        result = await _send(entry, "notify_person", payload)
        return result if call.return_response else None

    async def tv_command(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass, call)
        result = await _send(entry, "tv_command", {
            "command": call.data[ATTR_COMMAND],
            "data": call.data[ATTR_DATA],
            "rooms": call.data.get(ATTR_ROOMS) or [],
            "screens": _screens(hass, entry, call),
        })
        return result if call.return_response else None

    async def request_media(call: ServiceCall) -> ServiceResponse:
        """A movie or a show by name, through Homeframe's Seerr connection: requested
        when one match is clear, else a question back (docs/help/seerr.md)."""
        entry = _entry(hass, call)
        result = await request_media_for(hass, entry, dict(call.data), call.context.user_id)
        return result if call.return_response else None

    for name, handler, schema in (
        (SERVICE_ALERT, alert, ALERT_SCHEMA),
        (SERVICE_CLEAR_ALERT, clear_alert, CLEAR_ALERT_SCHEMA),
        (SERVICE_SHOW_CAMERA, show_camera, SHOW_CAMERA_SCHEMA),
        (SERVICE_DISPLAY, display, DISPLAY_SCHEMA),
        (SERVICE_ANNOUNCE, announce, ANNOUNCE_SCHEMA),
        (SERVICE_NOTE, note, NOTE_SCHEMA),
        (SERVICE_NOTIFY_PERSON, notify_person, NOTIFY_PERSON_SCHEMA),
        (SERVICE_TV_COMMAND, tv_command, TV_COMMAND_SCHEMA),
        (SERVICE_REQUEST_MEDIA, request_media, REQUEST_MEDIA_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema=schema, supports_response=SupportsResponse.OPTIONAL
        )
