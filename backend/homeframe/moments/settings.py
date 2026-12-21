"""The moments' settings (docs/MOMENTS.md): on out of the box, a few to shape them.

Kept in their own record (`moments` collection), read on every use, so a change
under Settings or `PUT /api/moments/settings` is in force at once.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "moments"
RECORD_ID = "settings"
SCHEMA_VERSION = 1
DINNER_TEXT = "Dinner's ready."
_CAMERA = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
#: What a tap says at the door, as it comes (docs/MOMENTS.md "Quick replies").
DOOR_REPLIES = ("Be right there", "Leave it at the door", "No thanks")
DOOR_REPLIES_MAX = 6
DOOR_REPLY_LENGTH = 80
#: What can speak at a door: a media player or a voice satellite.
SPEAKER_DOMAINS = ("media_player", "assist_satellite")


class MomentSettings(BaseModel):
    # --- the doorbell ---------------------------------------------------------
    #: The doorbell rings on the screens, the TVs and the phones of whoever is out.
    doorbell: bool = True
    #: The doorbells to listen to. Empty: every one Home Assistant has (an
    #: `event` entity of the doorbell class, or a `binary_sensor` named for one).
    doorbell_entities: list[str] = Field(default_factory=list, max_length=16)
    #: A doorbell's camera, by its entity id, when the one found is not it.
    doorbell_cameras: dict[str, str] = Field(default_factory=dict, max_length=16)
    #: The speaker at a doorbell's door, by the doorbell's entity id: a
    #: `media_player` or an `assist_satellite` out there. None for a doorbell:
    #: no quick replies on its ring (as before #211).
    doorbell_speakers: dict[str, str] = Field(default_factory=dict, max_length=16)
    #: Which of Home Assistant's text-to-speech entities speaks to a media
    #: player at a doorbell's door, by the doorbell's entity id. None for a
    #: doorbell: the first one, by id (a voice satellite speaks with its own).
    doorbell_tts: dict[str, str] = Field(default_factory=dict, max_length=16)
    #: The quick replies on the ring's card, in order: one tap says one at the
    #: door's speaker. Shown only for a doorbell that has a speaker.
    doorbell_replies: list[str] = Field(default_factory=lambda: list(DOOR_REPLIES),
                                        max_length=DOOR_REPLIES_MAX)
    #: The phones of whoever is out get "Someone is at the front door".
    doorbell_phones: bool = True
    #: When it rings, the server has the door camera's stream ready for a few
    #: seconds (frigate/client.py `warm`), so the card's picture starts at once.
    doorbell_warm: bool = True
    # --- dinner's ready ---------------------------------------------------------
    #: "Dinner's ready" in each screen's menu.
    dinner: bool = True
    dinner_text: str = Field(default=DINNER_TEXT, min_length=1, max_length=120)
    # --- a guest arrives ---------------------------------------------------------
    #: The guest room's lights come on when its Guest profile starts, or when the
    #: guest comes into the room, in the evening (moments/guest.py). Opt-in.
    guest_lights: bool = False
    #: The Wi-Fi card on a Guest screen, when the Wi-Fi is set (its name and
    #: password live in the secret store, `wifi_*`).
    guest_wifi: bool = True
    # --- morning ---------------------------------------------------------------------
    #: A bedroom's screen wakes with its people's day at their usual time or
    #: when they get up, alarm or not (moments/morning.py).
    morning_wake: bool = True
    #: Somebody who leaves a bedroom whose own screen stayed dark (somebody
    #: there still sleeps, or it has no screen) wakes the first screen they
    #: pass instead. Needs `morning_wake`.
    morning_wake_next: bool = True
    #: In a bedroom with only motion, back in motion within this many minutes
    #: of leaving it (before its usual time) was a trip, not the day.
    morning_trip_minutes: int = Field(default=15, ge=1, le=60)
    #: The kitchen's screen shows the brief of everyone at home in the morning.
    morning_kitchen: bool = True
    #: The house's kitchen, by room id. Empty: the room named Kitchen, if any.
    kitchen_room: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    #: In the morning while it is dark out, the lights of each room you walk into
    #: on your way to the kitchen come on. Opt-in.
    morning_lights: bool = False
    #: When the lights Homeframe turned on in the morning go back off, in a room
    #: that has been empty a while: "end" once the morning is over, "left" as
    #: soon as the room is left, "never". Only ever a light nothing has changed
    #: since Homeframe turned it on.
    morning_lights_off: Literal["never", "end", "left"] = "end"
    #: How long the room has to have been empty first, in minutes.
    morning_lights_off_minutes: int = Field(default=10, ge=1, le=120)
    #: Also in a room with no motion, occupancy or presence sensor, going by
    #: Where is everyone alone (somebody it does not follow may be there). Opt-in.
    morning_lights_off_no_sensor: bool = False

    @field_validator("doorbell_entities")
    @classmethod
    def _entities(cls, values: list[str]) -> list[str]:
        return validate_entity_ids(list(dict.fromkeys(v.strip() for v in values if v.strip())))

    @field_validator("doorbell_cameras")
    @classmethod
    def _cameras(cls, values: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for entity_id, camera in values.items():
            validate_entity_ids([entity_id])
            camera = str(camera).strip().removeprefix("camera.")
            if camera and not _CAMERA.match(camera):
                raise ValueError(f"{camera!r} is not a camera name")
            out[entity_id] = camera
        return out

    @field_validator("doorbell_speakers")
    @classmethod
    def _speakers(cls, values: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for entity_id, speaker in values.items():
            validate_entity_ids([entity_id])
            speaker = str(speaker).strip()
            if not speaker:
                continue
            validate_entity_ids([speaker])
            if speaker.split(".", 1)[0] not in SPEAKER_DOMAINS:
                raise ValueError(f"{speaker!r} is not a media player or a voice satellite")
            out[entity_id] = speaker
        return out

    @field_validator("doorbell_tts")
    @classmethod
    def _tts(cls, values: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for entity_id, tts in values.items():
            validate_entity_ids([entity_id])
            tts = str(tts).strip()
            if not tts:
                continue
            validate_entity_ids([tts])
            if tts.split(".", 1)[0] != "tts":
                raise ValueError(f"{tts!r} is not a text-to-speech entity")
            out[entity_id] = tts
        return out

    @field_validator("doorbell_replies")
    @classmethod
    def _replies(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            words = " ".join(str(value).split())
            if not words or words in out:
                continue
            if len(words) > DOOR_REPLY_LENGTH:
                raise ValueError(f"A quick reply is {DOOR_REPLY_LENGTH} characters at most.")
            out.append(words)
        return out

    @field_validator("dinner_text")
    @classmethod
    def _words(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Write what to say.")
        return value


def _collection(ctx: Any) -> Any:
    return ctx.store.collection(COLLECTION, current_version=SCHEMA_VERSION)


def load(ctx: Any) -> MomentSettings:
    """The settings now; the defaults when none were saved or they cannot be read."""
    try:
        record = _collection(ctx).get(RECORD_ID)
    except RecordNotFound:
        return MomentSettings()
    except (StorageError, AttributeError) as exc:
        log.error("moments_settings_unreadable", error=str(exc)[:200])
        return MomentSettings()
    try:
        return MomentSettings.model_validate(record)
    except ValueError as exc:
        log.error("moments_settings_invalid", error=str(exc)[:200])
        return MomentSettings()


def save(ctx: Any, settings: MomentSettings) -> MomentSettings:
    _collection(ctx).put(RECORD_ID, settings.model_dump(mode="json"))
    log.info("moments_settings_saved", doorbell=settings.doorbell, dinner=settings.dinner)
    return settings


# --- what the moments learned about the house ----------------------------------------

LEARNED_ID = "learned"


def learned(ctx: Any) -> dict[str, Any]:
    """Everything learned: `house_rings_doorbell` (a time), `lights_left_to_house`
    ({room: time}), `woke` ({room: [minutes after midnight, ...]}), and the
    rooms the morning lit and has yet to put out (`morning_lit`)."""
    try:
        return dict(_collection(ctx).get(LEARNED_ID))
    except (RecordNotFound, StorageError, AttributeError):
        return {}


def _learn(ctx: Any, **changes: Any) -> None:
    record = learned(ctx)
    record.pop("id", None)
    record.update(changes)
    try:
        _collection(ctx).put(LEARNED_ID, record)
    except (StorageError, AttributeError) as exc:
        log.error("moments_learned_unsaved", error=str(exc)[:200])


def house_rings_doorbell(ctx: Any) -> float | None:
    """When the house's own automation was found ringing its screens for the
    doorbell (moments/doorbell.py), or None: from then on it is left to it."""
    value = learned(ctx).get("house_rings_doorbell")
    return float(value) if isinstance(value, int | float) else None


def note_house_rings_doorbell(ctx: Any, when: float | None) -> None:
    """Remember (a time) or forget (None) that the house rings its own doorbell."""
    _learn(ctx, house_rings_doorbell=when)


def lights_left_to_house(ctx: Any) -> dict[str, float]:
    """Rooms whose lights the house's own automations look after in the morning
    (moments/morning.py): Homeframe does not touch them."""
    value = learned(ctx).get("lights_left_to_house")
    return {str(k): float(v) for k, v in value.items()} if isinstance(value, dict) else {}


def note_lights_left_to_house(ctx: Any, room: str, when: float | None) -> None:
    """Leave `room`'s lights to the house (a time), or take them back (None)."""
    rooms = lights_left_to_house(ctx)
    if when is None:
        rooms.pop(room, None)
    else:
        rooms[room] = when
    _learn(ctx, lights_left_to_house=rooms)


def morning_lit(ctx: Any) -> dict[str, dict[str, Any]]:
    """The rooms Homeframe lit this morning and has not put out or let go of
    yet (moments/morning.py `Lit`), kept so a restart does not forget them."""
    value = learned(ctx).get("morning_lit")
    if not isinstance(value, dict):
        return {}
    return {str(k): dict(v) for k, v in value.items() if isinstance(v, dict)}


def note_morning_lit(ctx: Any, rooms: dict[str, dict[str, Any]]) -> None:
    _learn(ctx, morning_lit=rooms)


def wake_times(ctx: Any) -> dict[str, list[int]]:
    """Per room, the minutes after midnight somebody got up there, latest last."""
    value = learned(ctx).get("woke")
    if not isinstance(value, dict):
        return {}
    return {str(k): [int(m) for m in v if isinstance(m, int | float)]
            for k, v in value.items() if isinstance(v, list)}


def note_wake_time(ctx: Any, room: str, minute: int, *, keep: int = 14) -> None:
    times = wake_times(ctx)
    times[room] = (times.get(room, []) + [int(minute)])[-keep:]
    _learn(ctx, woke=times)


def drop_wake_time(ctx: Any, room: str, minute: int) -> None:
    """Take back a getting-up time noted this morning (they went back to bed):
    the latest one at that minute."""
    times = wake_times(ctx)
    kept = times.get(room, [])
    for at in range(len(kept) - 1, -1, -1):
        if kept[at] == int(minute):
            del kept[at]
            times[room] = kept
            _learn(ctx, woke=times)
            return


# --- the guests' Wi-Fi (the secret store) ------------------------------------------------

WIFI_KEYS = ("wifi_ssid", "wifi_password", "wifi_security")
SECURITY = ("WPA", "WEP", "nopass")


def wifi(ctx: Any) -> dict[str, str] | None:
    """The guests' Wi-Fi: {ssid, password, security}, or None when not set."""
    secrets = getattr(ctx, "secrets", None)
    if secrets is None:
        return None
    ssid = secrets.get("wifi_ssid") or ""
    if not ssid:
        return None
    security = secrets.get("wifi_security") or "WPA"
    return {"ssid": ssid, "password": secrets.get("wifi_password") or "",
            "security": security if security in SECURITY else "WPA"}


def set_wifi(ctx: Any, ssid: str, password: str | None, security: str) -> None:
    """Keep the guests' Wi-Fi; `password` None keeps the one kept; an empty
    `ssid` forgets it all."""
    secrets = ctx.secrets
    if not ssid:
        for key in WIFI_KEYS:
            if secrets.has(key):
                secrets.delete(key)
        return
    secrets.set("wifi_ssid", ssid)
    secrets.set("wifi_security", security if security in SECURITY else "WPA")
    if password is not None:
        if password:
            secrets.set("wifi_password", password)
        elif secrets.has("wifi_password"):
            secrets.delete("wifi_password")


def _escape(value: str) -> str:
    return "".join("\\" + c if c in '\\;,:"' else c for c in value)


def wifi_qr_text(details: dict[str, str]) -> str:
    """What a phone's camera reads to join: `WIFI:T:WPA;S:<name>;P:<password>;;`."""
    security = details.get("security") or "WPA"
    parts = [f"T:{security}", f"S:{_escape(details['ssid'])}"]
    if security != "nopass" and details.get("password"):
        parts.append(f"P:{_escape(details['password'])}")
    return "WIFI:" + ";".join(parts) + ";;"
