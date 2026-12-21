"""The Home Assistant integration's API — `/api/integration/v1/...` — and its tokens.

Home Assistant used to reach the screens through hand-written YAML scripts:
`script.house_alert` fired a `house_alert` event (and a `homeframe_command`
for the TVs), `script.display` fired `display_request`, and announcements and
notes went through the TV hub. The Homeframe integration for Home Assistant
(custom_components/homeframe) replaces those scripts with services, and they
land here. Nothing below is a second implementation: every service is an
action of the automation layer (automation/, docs/AUTOMATION-API.md), which
the HTTP API, webhooks and the MCP server share, and each action goes into the
code path the HA events already use —

- `alert`    → `HouseContracts.on_house_alert` (the `house_alert` event) for
               the walls, and the `show_alert` / `clear_alert` TV command the
               script sent the TVs (`homeframe_command`), over the same hub;
- `display`  → `HouseContracts.display` (the `display_request` event) for the
               walls, and the matching TV command (`show_camera`,
               `show_message`, `close_overlay`), as the voice bridge sends it;
- `announce` → `tv.notes.announce` (the admin's and the bridge's);
- `note`     → `tv.notes.add` + `tv.notes.changed` (the action `add_note`);
- `notify_person` → `messages.service` (a message for a person or a room,
               routed to the screen nearest them: docs/MESSAGES.md);
- `tv_command` → one of the TV app's commands over the same hub, as the
               `homeframe_command` event (`script.homeframe_command`) sent it.
- `plex/feed/{name}` → the TVs' Plex rows and search results from a house
               publisher (seasons/feeds.py), which used to be files in Home
               Assistant's public `www/` folder.

What goes the other way — a TV's activity, an alert dismissed on a screen —
Home Assistant hears as events on its bus (`homeframe_tv_activity`,
`homeframe_alert_dismissed`), fired over the server's own HA connection.

Authentication is a machine API token (models/api_token.py) as
`Authorization: Bearer`, accepted here and nowhere else. Admins make and
revoke tokens at `/api/integration/tokens`, and every make, revoke and refused
token is in the audit trail, as is every call that changes something
(`automation.<action>`, via `integration`).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe import __version__
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.automation.core import ActionError, Caller
from homeframe.automation.core import run as run_action
from homeframe.automation.frames import FrameBody
from homeframe.automation.lists import NoteBody
from homeframe.automation.media import RequestMediaBody
from homeframe.automation.messages import NotifyPersonBody
from homeframe.automation.screens import AlertBody, AnnounceBody, DisplayBody
from homeframe.automation.targets import screens_listing
from homeframe.automation.tv import MusicTransportBody, MusicVolumeBody, TvCommandBody
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.api_token import INTEGRATION_SCOPE, ApiToken
from homeframe.provision.updates import software_of
from homeframe.seasons.feeds import MAX_FEED_BYTES as MAX_PLEX_FEED_BYTES

log = get_logger(__name__)

API_VERSION = 1

router = APIRouter(tags=["integration"])


# --- tokens (the admin) ------------------------------------------------------


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=64)


@router.get("/api/integration/tokens")
def list_tokens(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"tokens": [token.public() for token in ctx.api_tokens.list_of(INTEGRATION_SCOPE)]}


@router.post("/api/integration/tokens", status_code=status.HTTP_201_CREATED)
def create_token(
    body: NewToken,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the token a name.")
    token, plaintext = ctx.api_tokens.create(name, created_by=admin.id)
    ctx.audit.record(
        actor=admin.id,
        action="api_token.create",
        target=token.id,
        detail={"name": token.name, "scope": token.scope},
        request=request,
    )
    # The only time the token is ever sent: it is not stored, only its digest.
    return {**token.public(), "token": plaintext}


@router.delete("/api/integration/tokens/{token_id}")
def revoke_token(
    token_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    found = ctx.api_tokens.get(token_id)
    if found is None or found.scope != INTEGRATION_SCOPE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such token")
    token = ctx.api_tokens.revoke(token_id)
    if token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such token")
    ctx.audit.record(
        actor=admin.id,
        action="api_token.revoke",
        target=token.id,
        detail={"name": token.name},
        request=request,
    )
    return {"ok": True}


# --- the integration's sign-in ---------------------------------------------


def bearer_token(request: Request, ctx: AppContext, scope: str) -> ApiToken:
    """A live token of kind `scope` as `Authorization: Bearer`, or 401.

    A refusal is audited, once per address per minute's worth of failures:
    past that the client is told to wait (429) without another line, so a
    junk-token storm cannot roll the trail over. Home Assistant's tokens and
    the automation keys share the one limiter.
    """
    header = request.headers.get("authorization") or ""
    kind, _, presented = header.partition(" ")
    token = (
        ctx.api_tokens.authenticate(presented.strip(), scope=scope)
        if kind.lower() == "bearer" else None
    )
    if token is not None:
        return token
    refused(request, ctx, "missing" if not header else "invalid")
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "A valid Homeframe API token is needed (Authorization: Bearer).",
        headers={"WWW-Authenticate": "Bearer"},
    )


def refused(request: Request, ctx: AppContext, reason: str) -> None:
    """Write down a refused credential, or, past the limit, answer 429."""
    client = request.client.host if request.client else "unknown"
    if not ctx.api_tokens.failures.check(client):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many refused tokens; wait a minute.",
            headers={"Retry-After": str(ctx.api_tokens.failures.retry_after(client))},
        )
    ctx.audit.record(
        actor="integration",
        action="api_token.refused",
        target=request.url.path,
        detail={"reason": reason},
        request=request,
        outcome="failed 401",
    )


def require_integration_token(
    request: Request, ctx: AppContext = Depends(get_context)
) -> ApiToken:
    """A live integration token as `Authorization: Bearer`, or 401."""
    return bearer_token(request, ctx, INTEGRATION_SCOPE)


v1 = APIRouter(prefix=f"/api/integration/v{API_VERSION}", tags=["integration"])


# --- info ---------------------------------------------------------------------


@v1.get("/info")
def info(
    ctx: AppContext = Depends(get_context), _token: ApiToken = Depends(require_integration_token)
) -> dict[str, Any]:
    """Who this server is: Home Assistant's config entry is keyed on `unique_id`."""
    return {
        "name": "Homeframe",
        "version": __version__,
        "api": API_VERSION,
        "unique_id": ctx.api_tokens.server_id(),
        # Whether each wall screen is already published to Home Assistant over
        # MQTT discovery, so the integration does not make the same entities.
        "mqtt_entities": bool(getattr(ctx.mqtt, "connected", False)),
    }


# --- the actions (automation/) -------------------------------------------------
#
# Each route below is the action of the same name, run by the automation layer
# (automation/core.py): the same validation, permissions, safety rules and
# audit trail as the HTTP API, webhooks and the MCP server. The bodies are the
# actions' own models, so FastAPI validates them before the route runs.


async def _run(ctx: AppContext, name: str, body: Any, token: ApiToken, request: Request) -> dict:
    try:
        return await run_action(ctx, name, body, Caller(token, "integration", request))
    except ActionError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@v1.post("/alert")
async def alert(
    body: AlertBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Raise (or, with `clear`, clear) a house alert by `key`, on every screen."""
    return await _run(ctx, "alert", body, token, request)


@v1.post("/display")
async def display(
    body: DisplayBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A camera, a message or a page on the screens in some rooms (or named
    screens, or every screen), or take it down."""
    return await _run(ctx, "display", body, token, request)


@v1.post("/announce")
async def announce(
    body: AnnounceBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Over whatever is on, on every screen in `rooms` (all when empty)."""
    return await _run(ctx, "announce", body, token, request)


@v1.post("/note")
async def note(
    body: NoteBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A family note, shown quietly by every screen in its rooms until it expires."""
    return await _run(ctx, "add_note", body, token, request)


@v1.post("/notify_person")
async def notify_person(
    body: NotifyPersonBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A message to a person (the screen nearest them, else their phone, else
    it waits until they are home) or to a room's screens (messages/route.py)."""
    return await _run(ctx, "notify_person", body, token, request)


@v1.post("/request_media")
async def request_media(
    body: RequestMediaBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Ask Seerr for a movie or a show by name (automation/media.py): requested when
    one match is clear, else a question to speak back with the candidates."""
    return await _run(ctx, "request_media", body, token, request)


@v1.post("/tv_command")
async def tv_command(
    body: TvCommandBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """One of the TV app's commands, on the TVs in `rooms` / `screens` (all when
    neither): what `script.homeframe_command`'s `homeframe_command` event did."""
    return await _run(ctx, "tv_command", body, token, request)


@v1.post("/music_volume")
async def music_volume(
    body: MusicVolumeBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """One step of music mode's volume. Music mode off (or the room not in it): nothing
    changes, and the answer says so; a button pressed then is the TV's business, not ours."""
    return await _run(ctx, "music_volume", body, token, request)


@v1.post("/music_transport")
async def music_transport(
    body: MusicTransportBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Next or previous track in music mode; with music mode off nothing happens."""
    return await _run(ctx, "music_transport", body, token, request)


# --- scoped voice (#68) -----------------------------------------------------------
#
# A Kid or Guest tablet's voice runs through the integration's scoped agent
# (voice/scoped.py, docs/PERMISSIONS.md "Voice"). The integration reports how it
# routed each tablet's satellite and hears back which ones need it; the agent
# asks `check` before each request runs.


class VoiceReport(BaseModel):
    #: Only asking which tablets need the scoped assistant; nothing is reported.
    query: bool = False
    #: The scoped agent's entity and the pipeline that uses it.
    agent: str | None = Field(default=None, max_length=255)
    pipeline: str | None = Field(default=None, max_length=255)
    #: The integration can route satellites through the scoped pipeline.
    ready: bool = False
    #: Why not, in words (no Assist pipeline, a pipeline someone changed...).
    problem: str | None = Field(default=None, max_length=300)
    #: panel id -> {routed, satellite, select, problem}.
    screens: dict[str, dict[str, Any]] = Field(default_factory=dict, max_length=256)


class VoiceCheck(BaseModel):
    intent: str = Field(default="", max_length=120)
    targets: list[str] = Field(default_factory=list, max_length=64)
    text: str = Field(default="", max_length=1000)
    #: Which satellite: the panel (when the integration knows it), the ESPHome
    #: name, the assist_satellite entity, the device id.
    panel: str | None = Field(default=None, max_length=64)
    esphome: str | None = Field(default=None, max_length=64)
    satellite: str | None = Field(default=None, max_length=255)
    device: str | None = Field(default=None, max_length=64)
    #: The person Home Assistant knows is speaking, if any.
    person: str | None = Field(default=None, max_length=255)


class VoiceSong(BaseModel):
    song: str = Field(min_length=1, max_length=200)
    panel: str | None = Field(default=None, max_length=64)
    esphome: str | None = Field(default=None, max_length=64)
    satellite: str | None = Field(default=None, max_length=255)
    device: str | None = Field(default=None, max_length=64)


class VoiceMessage(BaseModel):
    """A voice message (#70, voice/message.py): the words as said (`text`), or
    already taken apart (`to` a person, a room or "everyone", and `message`)."""

    text: str = Field(default="", max_length=1000)
    to: str = Field(default="", max_length=128)
    message: str = Field(default="", max_length=300)
    deliver: Literal["auto", "phone", "both"] | None = None
    #: Who it is from, in words; unset: the speaker, else the room.
    sender: str = Field(default="", max_length=128)
    urgent: bool = False
    hours: float | None = Field(default=None, ge=0, le=7 * 24)
    silent: bool = False
    #: Check everything and say what would be sent, but send nothing.
    dry_run: bool = False
    panel: str | None = Field(default=None, max_length=64)
    esphome: str | None = Field(default=None, max_length=64)
    satellite: str | None = Field(default=None, max_length=255)
    device: str | None = Field(default=None, max_length=64)
    #: The room it was said in, when there is no satellite to place it.
    area: str | None = Field(default=None, max_length=64)
    #: The person Home Assistant knows is speaking, if any.
    person: str | None = Field(default=None, max_length=255)


class VoiceAction(BaseModel):
    """A household action by voice (#131, voice/actions.py): what and where in
    the words as said; Homeframe finds the camera, the screens, the list or the
    person by name, holds a Kid or Guest screen's voice to its profile, and
    answers `speech`."""

    action: Literal["show_camera", "show", "add_to_list", "whats_on", "clear", "grant"]
    #: show_camera: the camera's name (Frigate's, Home Assistant's object id,
    #: or what the household calls it).
    camera: str = Field(default="", max_length=128)
    #: show: the calendar, the photos or the morning brief; on a TV the
    #: weather and the camera wall too (#241).
    what: Literal["calendar", "photos", "brief", "weather", "cameras", "shopping"] | None = None
    #: show_camera, show, clear: a screen's name, a room, "the TV"; unset: the screens
    #: of the room it was said in.
    screen: str = Field(default="", max_length=128)
    seconds: int = Field(default=60, ge=5, le=3600)
    #: add_to_list: the list's name (unset: shopping) and the item.
    list: str = Field(default="", max_length=128)
    item: str = Field(default="", max_length=255)
    #: whats_on: a person or a room; unset: the room it was said in.
    #: grant: the person it is for (#239).
    who: str = Field(default="", max_length=128)
    #: grant: what, and for how long, as said ("the TV", "an hour").
    access: str = Field(default="", max_length=128)
    duration: str = Field(default="", max_length=64)
    #: The words as said, for the audit trail's line of a refusal.
    text: str = Field(default="", max_length=1000)
    panel: str | None = Field(default=None, max_length=64)
    esphome: str | None = Field(default=None, max_length=64)
    satellite: str | None = Field(default=None, max_length=255)
    device: str | None = Field(default=None, max_length=64)
    area: str | None = Field(default=None, max_length=64)
    person: str | None = Field(default=None, max_length=255)
    #: It came through the scoped agent: a satellite Homeframe can't place is
    #: held to the strictest defaults, as `voice/check` holds it.
    scoped: bool = False


@v1.post("/voice/action")
async def voice_action(
    body: VoiceAction,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """"Show the front door camera on the kitchen screen", "put the calendar on
    the living room screen", "add milk to the shopping list", "what's on
    today?", "take it off the TV", and a grown-up's "let Sam use the TV for an
    hour" (#239, voice/grant.py): the integration's intents (#131, #241).
    `handled` false: not Homeframe's (a Home Assistant list); else `ok` and
    `speech` to say."""
    from homeframe.automation.core import integration_write_allowed
    from homeframe.voice.actions import voice_actions_of

    # A camera and a list item are automation actions, counted when they run.
    if body.action in ("show", "clear", "grant") and not integration_write_allowed(token.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many changes from this key; wait a minute.")
    return await voice_actions_of(ctx).run(
        body.model_dump(), Caller(token, "integration", request))


@v1.post("/voice/message")
async def voice_message(
    body: VoiceMessage,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """"Tell Sam dinner's ready": a message through the messages service, held
    to a Kid or Guest screen's voice profile. `handled` false: not a message
    (the assistant should answer it); else `speech` to say, and what was sent."""
    from homeframe.automation.core import integration_write_allowed
    from homeframe.voice.message import voice_messages_of

    if not body.dry_run and not integration_write_allowed(token.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many changes from this key; wait a minute.")
    answer = await voice_messages_of(ctx).send(body.model_dump())
    if answer.get("ok") and not answer.get("dry_run"):
        ctx.audit.record(
            actor=f"apikey:{token.id}", action="voice.message",
            target=", ".join(answer.get("to") or []) or None,
            detail={"via": "integration", "key": token.name, "deliver": answer.get("deliver"),
                    "sender": answer.get("sender"), "ids": answer.get("ids")},
            request=request, outcome="ok",
        )
    return answer


@v1.post("/voice/report")
def voice_report(
    body: VoiceReport,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """How the integration routed each tablet's satellite; answers which tablets
    need the scoped assistant (`screens[].scope`: kid, guest or null)."""
    from homeframe.voice.scoped import scoped_voice_of

    scoped = scoped_voice_of(ctx)
    if body.query:
        return {"screens": scoped.scopes()}
    return scoped.report(body.model_dump())


@v1.post("/voice/check")
def voice_check(
    body: VoiceCheck,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """May this satellite's voice do this? `allow`, and `speech` when not."""
    from homeframe.voice.scoped import scoped_voice_of

    return scoped_voice_of(ctx).check(body.model_dump())


@v1.post("/voice/queue_song")
async def voice_queue_song(
    body: VoiceSong,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """"Add <song> to the queue" from a scoped screen: one song to the end of its
    room's queue, held to the screen's music level (#67). `speech` says how it went."""
    from homeframe.voice.scoped import scoped_voice_of

    return await scoped_voice_of(ctx).queue_song(body.model_dump())


# --- screens -------------------------------------------------------------------


@v1.get("/screens")
def screens(
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Every screen — walls, tablets and TVs — with its room and whether it is up,
    and the house's rooms, for Home Assistant's devices and pickers. `relay`:
    whether Home Assistant should announce this server on its own network for
    new screens (the integration's relay.py), the house switch the screens
    follow too."""
    try:
        relay = software_of(ctx).relay_policy().enabled
    except Exception:  # noqa: BLE001 - a setting must not fail the poll
        relay = True
    from homeframe.voice.actions import voice_facts

    try:
        voice = voice_facts(ctx)
    except Exception:  # noqa: BLE001 - without it the integration asks every time
        log.exception("integration_voice_facts_failed")
        voice = None
    # `weather_alerts`: the official warnings Homeframe reads itself (NWS,
    # DWD, MeteoAlarm; standalone/hub.py `direct_alerts`), for the
    # integration's weather warnings sensors (#240). Absent: none read here.
    try:
        local = getattr(ctx, "local", None)
        warnings = local.direct_alerts() if local is not None else None
    except Exception:  # noqa: BLE001 - the screens are the poll; the warnings can wait
        log.exception("integration_weather_alerts_failed")
        warnings = None
    # `voice`: what the integration may answer without asking (#241): the
    # words Homeframe's own lists answer to, and whether any screen's voice is
    # held to a profile (voice/actions.py `voice_facts`).
    return {**screens_listing(ctx), "relay": relay, **({"voice": voice} if voice else {}),
            **({"weather_alerts": warnings} if warnings is not None else {})}


class ScreenWatchBody(BaseModel):
    """A wall screen's own video (#234): play a YouTube link there, or pause,
    resume, stop, seek (seconds), set the volume (0 to 100) or mute what it plays."""

    screen: str = Field(min_length=1, max_length=64)
    action: Literal["play", "pause", "resume", "stop", "seek", "volume", "mute"]
    url: str | None = Field(default=None, max_length=500)
    value: float | bool | None = None


@v1.post("/screen_watch")
def screen_watch(
    body: ScreenWatchBody,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Home Assistant's media player for a wall screen that plays video itself
    (media/wallwatch.py). `play` takes a YouTube link and only that: the
    screen must have both "Watch on this screen" and YouTube switched on."""
    from homeframe.api.wallwatch import refused
    from homeframe.media.wallwatch import WatchRefused

    try:
        if body.action == "play":
            item = ctx.wall_watch.play_youtube(body.screen, body.url or "", by=f"api:{token.id}")
            return {"ok": True, "item": item}
        return {"ok": ctx.wall_watch.command(body.screen, body.action, body.value)}
    except WatchRefused as exc:
        raise refused(exc) from exc


@v1.post("/frame")
async def frame(
    body: FrameBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A Frame's Next photo, Previous photo, Paused and Album (automation/frames.py)."""
    return await _run(ctx, "frame", body, token, request)


# --- the TVs' Plex rows -------------------------------------------------------------


@v1.put("/plex/feed/{name}")
async def plex_feed(
    name: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """The TVs' Plex rows (`rows`, `new`) or one search's results (`search-<id>`), as
    a JSON object the TVs read back from `/api/tv/plex/feed/{name}` (seasons/feeds.py)."""
    feeds = ctx.plex_feeds
    if feeds is None or not feeds.valid_name(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such feed")
    raw = await request.body()
    if len(raw) > MAX_PLEX_FEED_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Feed too large")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Send a JSON object.") from exc
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Send a JSON object.")
    # Homeframe set to build the rows itself (Connections → Plex): a publisher's rows
    # and New are noted and not kept (seasons/rows_source.py).
    source = getattr(ctx, "plex_rows", None)
    if name in ("rows", "new") and source is not None and not source.takes_publisher():
        feeds.saw_publisher()
        return {"ok": True, "bytes": 0, "kept": False}
    try:
        size = feeds.put(name, body)
    except ValueError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    return {"ok": True, "bytes": size}
