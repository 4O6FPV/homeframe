"""Music mode's API (docs/MUSIC-MODE.md): the session, its settings, its pushes.

The session routes are for any screen: panels, signed-in people (`require_viewer`,
as for the rest of `/api/music`) and, on the TVs' own listener, a TV by its
device token (`tv_router`, mounted by tv/tv_api.py). Settings and discovery are
admin-only: they name the house's players and TVs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import (
    current_panel,
    current_user,
    get_context,
    require_admin,
    require_csrf,
    require_viewer,
)
from homeframe.core.logging import get_logger
from homeframe.music.client import MusicError
from homeframe.music.mode import ModeError, MusicMode
from homeframe.music.mode_link import music_mode_of
from homeframe.music.mode_settings import ModeSettings

log = get_logger(__name__)

ENQUEUE = "^(play|next|add|replace|replace_next)$"


class StartBody(BaseModel):
    rooms: list[str] | Literal["all"] = Field(default="all")
    uri: str | None = Field(default=None, min_length=1, max_length=2048)
    enqueue: str | None = Field(default=None, pattern=ENQUEUE)


class RoomsBody(BaseModel):
    add: list[str] = Field(default_factory=list, max_length=64)
    remove: list[str] = Field(default_factory=list, max_length=64)


class TransportBody(BaseModel):
    action: Literal["play", "pause", "toggle", "next", "previous", "seek"]
    position: float | None = Field(default=None, ge=0)


class ModeBody(BaseModel):
    shuffle: bool | None = None
    repeat: Literal["off", "one", "all"] | None = None


class VolumeBody(BaseModel):
    level: int = Field(ge=0, le=100)
    room: str | None = Field(default=None, max_length=64)


class MuteBody(BaseModel):
    muted: bool
    room: str | None = Field(default=None, max_length=64)


class PlayBody(BaseModel):
    uri: str = Field(min_length=1, max_length=2048)
    enqueue: str = Field(default="play", pattern=ENQUEUE)


class QueueBody(BaseModel):
    action: Literal["play_index", "move", "remove", "clear"]
    item_id: str | None = Field(default=None, max_length=200)
    to: int | None = Field(default=None, ge=0)


async def _run(call) -> dict[str, Any]:
    try:
        return await call
    except ModeError as exc:
        raise HTTPException(exc.status, {"error": str(exc), "code": exc.code}) from exc
    except MusicError as exc:
        # The same translation as the rest of /api/music (api/music.py `_fail`),
        # imported here rather than at the top: api/music.py mounts this module.
        from homeframe.api.music import _fail

        raise _fail(exc) from exc


def who(principal: Any) -> dict[str, Any]:
    """Whoever sent a session command, as the command log names them: a TV
    (its row from the tvs table), a panel, a signed-in person, or one of
    Home Assistant's integration tokens."""
    if isinstance(principal, dict):
        return {"kind": "tv", "id": str(principal.get("id") or ""),
                "name": str(principal.get("name") or "")}
    kind = {"User": "user", "Panel": "panel", "ApiToken": "token"}.get(
        type(principal).__name__, "unknown")
    return {"kind": kind, "id": str(getattr(principal, "id", "") or ""),
            "name": str(getattr(principal, "name", "") or "")}


async def _command(mode: MusicMode, principal: Any, action: str, args: dict[str, Any],
                   call) -> dict[str, Any]:
    """Run one session command and put it in the command log, refused or not."""
    try:
        result = await _run(call)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        mode.record(action, args, who(principal), error=str(detail.get("code") or exc.status_code))
        raise
    mode.record(action, args, who(principal))
    return result


def _session_routes(router: APIRouter, service: Callable[..., MusicMode],
                    principal: Callable[..., Any]) -> None:
    """The session endpoints, on whichever router (and so whichever auth).
    `principal` is that router's auth dependency again (FastAPI runs it once
    per request): who sent the command, for the command log."""

    @router.get("")
    async def get_state(mode: MusicMode = Depends(service)) -> dict:
        return await _run(mode.snapshot())

    @router.post("/start")
    async def start(body: StartBody, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "start", body.model_dump(),
                              mode.start(body.rooms, body.uri, body.enqueue))

    @router.post("/rooms")
    async def rooms(body: RoomsBody, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "rooms", body.model_dump(),
                              mode.change_rooms(add=body.add, remove=body.remove))

    @router.post("/transport")
    async def transport(body: TransportBody, mode: MusicMode = Depends(service),
                        by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "transport", body.model_dump(),
                              mode.transport(body.action, body.position))

    @router.post("/mode")
    async def shuffle_repeat(body: ModeBody, mode: MusicMode = Depends(service),
                             by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "mode", body.model_dump(),
                              mode.mode(body.shuffle, body.repeat))

    @router.post("/volume")
    async def volume(body: VolumeBody, mode: MusicMode = Depends(service),
                     by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "volume", body.model_dump(),
                              mode.volume(body.level, body.room))

    @router.post("/mute")
    async def mute(body: MuteBody, mode: MusicMode = Depends(service),
                   by: Any = Depends(principal)) -> dict:
        # No room is every room: only an explicit "Mute all" sends that.
        return await _command(mode, by, "mute" if body.room else "mute_all", body.model_dump(),
                              mode.mute(body.muted, body.room))

    @router.post("/play")
    async def play(body: PlayBody, mode: MusicMode = Depends(service),
                   by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "play", body.model_dump(),
                              mode.play(body.uri, body.enqueue))

    @router.post("/queue")
    async def queue(body: QueueBody, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "queue", body.model_dump(),
                              mode.queue(body.action, body.item_id, body.to))

    @router.post("/end")
    async def end(mode: MusicMode = Depends(service), by: Any = Depends(principal)) -> dict:
        return await _command(mode, by, "end", {}, mode.end())


# --- the main app: panels, people, admin ---------------------------------------

def _tv_auth(x_device_token: str | None = Header(None)) -> dict:
    """A TV by its device token, as every TV route checks it (tv/tv_api.py)."""
    from homeframe.tv.tv_api import tv_for_token

    try:
        return tv_for_token(x_device_token)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - no TV side on this server
        raise HTTPException(401, "unknown device token") from exc


def viewer_or_tv(request: Request, x_device_token: str | None = Header(None)) -> Any:
    """Any screen: a signed-in person or a panel (`require_viewer`, CSRF and
    all), a TV by its `x-device-token`, or Home Assistant by the integration's
    bearer token. A device or bearer token is a header nothing sends on a
    browser's behalf, so it needs no CSRF pairing, as on the TV routes."""
    if x_device_token:
        return _tv_auth(x_device_token)
    ctx = get_context(request)
    if (request.headers.get("authorization") or "").lower().startswith("bearer "):
        # Home Assistant's voice automations, by the integration's API token
        # (api/integration.py): "start music mode", "add the garage".
        from homeframe.api.integration import require_integration_token

        return require_integration_token(request, ctx)
    user = current_user(request, ctx)
    panel = current_panel(request, ctx)
    require_csrf(request)
    return require_viewer(user, panel, None)


# Relative to /api/music: api/music.py includes both (admin first).
router = APIRouter(prefix="/mode", tags=["music"])
screens_router = APIRouter(prefix="/mode", tags=["music"],
                           dependencies=[Depends(viewer_or_tv)])


def _service(request: Request) -> MusicMode:
    return music_mode_of(get_context(request))


def _settings_body(mode: MusicMode) -> dict[str, Any]:
    stored = mode.settings
    return {
        "settings": stored.model_dump(mode="json"),
        # What the session actually uses: the admin's rooms, or the discovered ones.
        "rooms": [room.model_dump(mode="json") for room in mode.rooms()],
        "discovered": stored.rooms is None,
    }


@router.get("/settings")
async def get_settings(request: Request, _admin=Depends(require_admin)) -> dict:
    mode = _service(request)
    if mode.settings.rooms is None:
        await _run(_discover(mode))
    return _settings_body(mode)


@router.put("/settings")
async def put_settings(body: ModeSettings, request: Request,
                       _admin=Depends(require_admin)) -> dict:
    mode = _service(request)
    mode._settings.save(body)  # noqa: SLF001 - the store is the service's own
    mode.settings_changed()
    # the rooms' TV volume entities may have changed: watch the new ones
    mirror = getattr(get_context(request), "_tv_volume_mirror", None)
    if mirror is not None:
        await mirror.start()
    log.info("music_mode_settings_saved", rooms=len(body.rooms or []))
    return _settings_body(mode)


async def _discover(mode: MusicMode) -> dict[str, Any]:
    return await mode.discover()


@router.get("/log")
async def command_log(request: Request, _admin=Depends(require_admin)) -> dict:
    """The last session commands, newest first: what, from whom, refused or not
    (and music mode's own, such as a stream it restarted)."""
    return {"entries": _service(request).commands()}


@router.get("/discovered")
async def discovered(request: Request, _admin=Depends(require_admin)) -> dict:
    """Music Assistant's players (with `can_group_with`), the TVs, the house's
    rooms and the registry they would make: what the admin's pickers offer."""
    return await _run(_discover(_service(request)))


# After the admin routes on purpose: both routers share the prefix and
# api/music.py mounts `router` first.
_session_routes(screens_router, _service, viewer_or_tv)


# --- the TVs' listener ---------------------------------------------------------

# Bound by tv/server.py: the TV listener is its own app, without the main
# app's context on its request state.
tv_service: MusicMode | None = None


def _tv_mode() -> MusicMode:
    if tv_service is None:
        raise HTTPException(503, {"error": "Music mode is not ready", "code": "not_ready"})
    return tv_service


tv_router = APIRouter(prefix="/api/music/mode", tags=["music"],
                      dependencies=[Depends(_tv_auth)])
_session_routes(tv_router, _tv_mode, _tv_auth)

# The covers in the session state (`/api/media/cover?...`), on the TVs'
# listener too, so a TV draws them from the address it already talks to.
tv_data_dir: Any = None
tv_cover_router = APIRouter(dependencies=[Depends(_tv_auth)])


@tv_cover_router.get("/api/media/cover")
async def tv_cover(
    url: str = Query(min_length=8, max_length=2048),
    w: int = Query(default=256, ge=16, le=1024),
) -> Response:
    from homeframe.media import covers

    if tv_data_dir is None:
        raise HTTPException(503, "not ready")
    try:
        body = await covers.cover(url, w, tv_data_dir / "cache" / "covers")
    except covers.CoverError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return Response(content=body, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=604800"})
