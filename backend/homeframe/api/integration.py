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
from typing import Any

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


# --- screens -------------------------------------------------------------------


@v1.get("/screens")
def screens(
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Every screen — walls, tablets and TVs — with its room and whether it is up,
    and the house's rooms, for Home Assistant's devices and pickers."""
    return screens_listing(ctx)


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
