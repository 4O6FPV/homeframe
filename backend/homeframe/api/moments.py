"""Signature moments (moments/, docs/MOMENTS.md).

  GET  /api/moments                        admin: the settings, the doorbells found with their
                                           cameras and speakers, what is left to Home Assistant, the
                                           guests' Wi-Fi (never its password), the rooms
  PUT  /api/moments/settings               admin: change them
  POST /api/moments/doorbell/test          admin: "Try it": ring as a press would, marked a test
                                           (`silent`, one `screen`, `tvs`)
  POST /api/moments/doorbell/speaker-test  admin: "Try the speaker": one line at a door's speaker
  POST /api/moments/doorbell/take-back     admin: Homeframe rings the doorbell again
  POST /api/moments/lights/{room}/take-back
                                           admin: the morning lights may light that room again
  PUT  /api/moments/wifi                   admin: the guests' Wi-Fi (the secret store)
  GET  /api/moments/wifi                   a Guest screen: its Wi-Fi card (404 elsewhere)
  POST /api/moments/dinner                 a screen or a signed-in phone: "Dinner's ready"
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from homeframe.auth.deps import current_panel, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.moments import house
from homeframe.moments import settings as moment_settings
from homeframe.moments.dinner import call_dinner
from homeframe.moments.doorbell import SPEAKER_TEST_WORDS, doorbell_of
from homeframe.moments.guest import wifi_for_screen
from homeframe.moments.morning import morning_of
from homeframe.moments.settings import MomentSettings

router = APIRouter(prefix="/api/moments", tags=["moments"])
log = get_logger(__name__)


class WifiBody(BaseModel):
    #: Empty: forget the guests' Wi-Fi.
    ssid: str = Field(default="", max_length=32)
    #: None keeps the one kept; empty removes it (an open network).
    password: str | None = Field(default=None, max_length=63)
    security: Literal["WPA", "WEP", "nopass"] = "WPA"


class DoorbellTestBody(BaseModel):
    #: The card without the chime.
    silent: bool = False
    #: One screen (its panel id) instead of all of them.
    screen: str | None = Field(default=None, max_length=64)
    #: The TVs show it too (they do not for a test, unless asked).
    tvs: bool = False
    #: Ring the chosen screens even in quiet hours (a test only).
    anyway: bool = False


class SpeakerTestBody(BaseModel):
    #: The speaker to try: a media player or a voice satellite, as in the form
    #: (saved or not).
    speaker: str = Field(min_length=3, max_length=255)
    #: The text-to-speech entity for a media player; empty: the first one.
    tts: str = Field(default="", max_length=255)
    #: What to say; empty: Homeframe's own test line.
    words: str = Field(default="", max_length=moment_settings.DOOR_REPLY_LENGTH)

    @field_validator("speaker", "tts")
    @classmethod
    def _entity(cls, value: str, info: ValidationInfo) -> str:
        value = value.strip()
        if not value and info.field_name == "tts":
            return value
        validate_entity_ids([value])
        domain = value.split(".", 1)[0]
        allowed = ("tts",) if info.field_name == "tts" else moment_settings.SPEAKER_DOMAINS
        if domain not in allowed:
            raise ValueError(f"{value!r} cannot be used here")
        return value

    @field_validator("words")
    @classmethod
    def _words(cls, value: str) -> str:
        return " ".join(value.split())


def _cameras(ctx: AppContext) -> list[str]:
    names: set[str] = set()
    frigate = getattr(ctx, "frigate", None)
    try:
        names |= {c.name for c in (frigate.cached_cameras() or []) if c.enabled}
    except Exception as exc:  # noqa: BLE001 - no Frigate: Home Assistant's cameras alone
        log.debug("moments_frigate_cameras_unknown", error=str(exc)[:200])
    snapshot = getattr(getattr(ctx, "registry", None), "snapshot", None)
    for entity in (getattr(snapshot, "entities", None) or {}).values():
        if entity.domain == "camera" and not entity.disabled:
            names.add(entity.entity_id.split(".", 1)[1])
    return sorted(names)


def _speakers(ctx: AppContext) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """What could speak at a door (media players and voice satellites, by
    name), and Home Assistant's text-to-speech entities for a media player,
    by id: the first is the one used where none is chosen."""
    snapshot = getattr(getattr(ctx, "registry", None), "snapshot", None)
    entities = [e for e in (getattr(snapshot, "entities", None) or {}).values()
                if not e.disabled]
    found = [{"entity_id": e.entity_id, "name": e.name or e.entity_id}
             for e in entities if e.domain in moment_settings.SPEAKER_DOMAINS]
    voices = [{"entity_id": e.entity_id, "name": e.name or e.entity_id}
              for e in entities if e.domain == "tts"]
    return (sorted(found, key=lambda s: (s["name"].lower(), s["entity_id"])),
            sorted(voices, key=lambda s: s["entity_id"]))


def _overview(ctx: AppContext) -> dict[str, Any]:
    settings = moment_settings.load(ctx)
    rooms = {room.id: room.name for room in ctx.panels.list_rooms()}
    wifi = moment_settings.wifi(ctx)
    speakers, voices = _speakers(ctx)
    left = moment_settings.lights_left_to_house(ctx)
    return {
        "settings": settings.model_dump(mode="json"),
        "doorbells": doorbell_of(ctx).status(),
        # The house's own automation rings its doorbell: left to it (docs/MOMENTS.md).
        "doorbell_left_to_house": moment_settings.house_rings_doorbell(ctx) is not None,
        "lights_left_to_house": [{"room": room, "name": rooms.get(room, room)}
                                 for room in sorted(left)],
        # Rooms the morning lit and still tends (moments/morning.py `tending`).
        "lights_tending": [{**v, "name": rooms.get(v["room"], v["room"])}
                           for v in morning_of(ctx).tending()],
        "wifi": ({"ssid": wifi["ssid"], "security": wifi["security"],
                  "has_password": bool(wifi["password"])} if wifi else None),
        "screens": [{"id": p.id, "name": p.name} for p in
                    sorted(ctx.panels.list(), key=lambda p: (p.name or "").lower())],
        "rooms": [{"id": i, "name": n} for i, n in sorted(rooms.items(), key=lambda p: p[1])],
        "kitchen": house.kitchen(ctx, settings.kitchen_room),
        "cameras": _cameras(ctx),
        # For "Speaker at the door" (#211): what could speak there, and whether
        # a media player among them could be spoken to (`tts.speak`).
        "speakers": speakers,
        "tts": bool(voices),
        # For "Voice" (#261): which of them speaks at a door; the first unless chosen.
        "tts_entities": voices,
    }


@router.get("")
def overview(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return _overview(ctx)


@router.put("/settings")
async def save_settings(
    body: MomentSettings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    moment_settings.save(ctx, body)
    await doorbell_of(ctx).refresh()
    ctx.audit.record(actor=admin.id, action="moments.settings", target=None,
                     detail={"doorbell": body.doorbell, "dinner": body.dinner,
                             "guest_lights": body.guest_lights,
                             "morning_lights": body.morning_lights},
                     request=request, outcome="ok")
    return _overview(ctx)


@router.post("/doorbell/test")
def test_doorbell(
    request: Request,
    body: DoorbellTestBody | None = None,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """"Try it": the doorbell's ring on the screens (and signed-in phones), as a
    press would, marked "Test ring". `rang` is how many were rung: 0 when every
    screen is asleep, busy or has no page open; `skipped` says which and why
    (quiet, busy, no_page, access). `anyway` rings through quiet hours. Never a
    missed call."""
    body = body or DoorbellTestBody()
    if body.screen is not None and not any(p.id == body.screen for p in ctx.panels.list()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such screen")
    result = doorbell_of(ctx).test_ring(silent=body.silent, screen=body.screen, tvs=body.tvs,
                                          anyway=body.anyway)
    ctx.audit.record(actor=admin.id, action="moments.doorbell.test", target=body.screen,
                     detail={"silent": body.silent, "anyway": body.anyway,
                             "rang": result["rang"]}, request=request)
    return result


@router.post("/doorbell/speaker-test")
async def test_doorbell_speaker(
    body: SpeakerTestBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """"Try the speaker": say one short line at a door's speaker, the way a
    quick reply is said (`assist_satellite.announce`, or `tts.speak` for a
    media player). No ring, no card, no TV. `ok`, and when not, `code`:
    `no_tts` (a media player, and Home Assistant has no text-to-speech) or
    `failed`."""
    words = body.words or SPEAKER_TEST_WORDS
    why = await doorbell_of(ctx).try_speaker(body.speaker, body.tts, words)
    ctx.audit.record(actor=admin.id, action="moments.doorbell.speaker_test", target=body.speaker,
                     detail={"code": why}, request=request,
                     outcome="ok" if why is None else "failed")
    return {"ok": why is None, "code": why, "said": words}


@router.post("/doorbell/take-back")
def take_doorbell_back(
    request: Request, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict[str, Any]:
    """Homeframe rings the doorbell again, where it had left it to the house's own
    automation (remove that automation first, or both will ring)."""
    moment_settings.note_house_rings_doorbell(ctx, None)
    ctx.audit.record(actor=admin.id, action="moments.doorbell.take_back", request=request)
    return _overview(ctx)


@router.post("/lights/{room}/take-back")
def take_lights_back(
    room: str, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    moment_settings.note_lights_left_to_house(ctx, room[:64], None)
    ctx.audit.record(actor=admin.id, action="moments.lights.take_back", target=room[:64],
                     request=request)
    return _overview(ctx)


@router.put("/wifi")
def save_wifi(
    body: WifiBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    ssid = body.ssid.strip()
    if body.security == "WPA" and body.password is not None and 0 < len(body.password) < 8:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "A WPA password is at least 8 characters.")
    moment_settings.set_wifi(ctx, ssid, body.password, body.security)
    # The name only: the password never reaches the audit trail.
    ctx.audit.record(actor=admin.id, action="moments.wifi", target=ssid or None, request=request)
    return _overview(ctx)


@router.get("/wifi")
def wifi_here(
    ctx: AppContext = Depends(get_context),
    _viewer: Any = Depends(require_viewer),
    panel: Any = Depends(current_panel),
) -> dict[str, Any]:
    """A Guest screen's Wi-Fi card: the name, the password and the text its
    code carries. Any other screen (or nothing set) is a 404."""
    found = wifi_for_screen(ctx, panel.id) if panel is not None else None
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Wi-Fi card here")
    return {"wifi": found}


@router.post("/dinner")
async def dinner(
    ctx: AppContext = Depends(get_context),
    viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict[str, Any]:
    """"Dinner's ready" from this screen (its menu) or this phone: `said` is
    what the screen shows ("Told Sam and Jamie.")."""
    person = None
    if panel is None:
        person = getattr(viewer, "person_entity_id", None) or None
    return call_dinner(ctx, panel=panel, person=person).wire()
