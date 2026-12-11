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


class FollowBody(BaseModel):
    on: bool
    # Who the music follows; left out, the sender's own person, or the only
    # person who can be followed.
    person: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,128}$")


def _own_person(principal: Any) -> str | None:
    """The signed-in sender's own person, to follow when none is named."""
    entity = getattr(principal, "person_entity_id", None)
    if not entity or isinstance(principal, dict):
        return None
    from homeframe.models.person import person_id_for

    return person_id_for(str(entity))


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


def caller_of(principal: Any) -> str | None:
    """A session command's sender as the permissions name callers
    (permissions/service.py): `tv:<id>`, `panel:<id>`, `user:<id>`; None for
    Home Assistant's integration token (the house's own configuration)."""
    if isinstance(principal, dict):
        ident = str(principal.get("id") or "")
        return f"tv:{ident}" if ident else None
    kind = {"User": "user", "Panel": "panel"}.get(type(principal).__name__)
    ident = str(getattr(principal, "id", "") or "")
    return f"{kind}:{ident}" if kind and ident else None


FULL_ACCESS: dict[str, Any] = {"level": "full", "play_next": True, "limit": 0, "who": ""}


def music_access(permissions: Any, principal: Any, category: str, what: str) -> dict[str, Any]:
    """Whether this sender may send a `category` music command (#67: `music`
    for every command but adding, `music_add` for adding), refused with the
    profile's words if not; else what it may do (`level`, `play_next`, ...).

    The main app's middleware asks the same of panels and people; asked here
    too so a TV (by its device token, on either listener) is held to it."""
    caller = caller_of(principal)
    if permissions is None or caller is None or not permissions.get().restricts_anything:
        return FULL_ACCESS
    refusal = permissions.check_route(caller, [category], f"/api/music/{what}")
    if refusal is not None:
        raise HTTPException(403, {"error": refusal.words, "code": "not_permitted",
                                  "reason": refusal.reason})
    return permissions.music_access(caller)


def guest_refused(exc: Any) -> HTTPException:
    return HTTPException(exc.status, {"error": str(exc), "code": exc.code,
                                      **({"reason": "guest_music"} if exc.code == "not_permitted"
                                         else {})})


async def guest_add(mode: MusicMode, access: dict[str, Any], uri: str, enqueue: str,
                    play) -> dict[str, Any]:
    """A "queue only" sender's add to the session's queue (#67): the end of
    it (or next, where allowed), a song at a time, within the room's limit."""
    from homeframe.music.guest import GuestRefused, check_enqueue

    try:
        check_enqueue(enqueue, play_next=bool(access.get("play_next")))
        mode.need_active()
        queue_id = mode.queue_id
        if not queue_id:
            raise GuestRefused("Music is not playing right now", code="not_active")
        added = await mode.guests.add(mode.music, queue_id, uri, enqueue,
                                      str(access.get("who") or "A guest"),
                                      int(access.get("limit") or 3), play)
    except GuestRefused as exc:
        raise guest_refused(exc) from exc
    added.pop("result", None)
    await mode.refresh_queue()
    return {**mode.state(),
            "added": {k: added[k] for k in ("position", "in_line", "waiting", "limit")}}


def _session_routes(router: APIRouter, service: Callable[..., MusicMode],
                    principal: Callable[..., Any],
                    permissions: Callable[[Request], Any]) -> None:
    """The session endpoints, on whichever router (and so whichever auth).
    `principal` is that router's auth dependency again (FastAPI runs it once
    per request): who sent the command, for the command log. `permissions`
    finds the house's profiles from the request (#67)."""

    async def checked(request: Request, mode: MusicMode, by: Any, action: str,
                      args: dict[str, Any], call: Callable[[], Any]) -> dict[str, Any]:
        """A command only "full" music may send (everything but adding)."""
        try:
            music_access(permissions(request), by, "music", f"mode/{action}")
        except HTTPException as exc:
            mode.record(action, args, who(by), error="not_permitted")
            raise exc from None
        return await _command(mode, by, action, args, call())

    @router.get("")
    async def get_state(mode: MusicMode = Depends(service)) -> dict:
        return await _run(mode.snapshot())

    @router.post("/start")
    async def start(body: StartBody, request: Request, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "start", body.model_dump(),
                             lambda: mode.start(body.rooms, body.uri, body.enqueue))

    @router.post("/rooms")
    async def rooms(body: RoomsBody, request: Request, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "rooms", body.model_dump(),
                             lambda: mode.change_rooms(add=body.add, remove=body.remove))

    @router.post("/transport")
    async def transport(body: TransportBody, request: Request,
                        mode: MusicMode = Depends(service), by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "transport", body.model_dump(),
                             lambda: mode.transport(body.action, body.position))

    @router.post("/mode")
    async def shuffle_repeat(body: ModeBody, request: Request,
                             mode: MusicMode = Depends(service),
                             by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "mode", body.model_dump(),
                             lambda: mode.mode(body.shuffle, body.repeat))

    @router.post("/volume")
    async def volume(body: VolumeBody, request: Request, mode: MusicMode = Depends(service),
                     by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "volume", body.model_dump(),
                             lambda: mode.volume(body.level, body.room))

    @router.post("/mute")
    async def mute(body: MuteBody, request: Request, mode: MusicMode = Depends(service),
                   by: Any = Depends(principal)) -> dict:
        # No room is every room: only an explicit "Mute all" sends that.
        return await checked(request, mode, by, "mute" if body.room else "mute_all",
                             body.model_dump(), lambda: mode.mute(body.muted, body.room))

    @router.post("/play")
    async def play(body: PlayBody, request: Request, mode: MusicMode = Depends(service),
                   by: Any = Depends(principal)) -> dict:
        args = body.model_dump()
        try:
            access = music_access(permissions(request), by, "music_add", "mode/play")
        except HTTPException:
            mode.record("play", args, who(by), error="not_permitted")
            raise
        if access["level"] == "full":
            return await _command(mode, by, "play", args, mode.play(body.uri, body.enqueue))
        # "Queue only" (#67): checked and counted, then the same play.
        return await _command(mode, by, "guest_add", args, guest_add(
            mode, access, body.uri, body.enqueue, lambda: mode.play(body.uri, body.enqueue)))

    @router.post("/queue")
    async def queue(body: QueueBody, request: Request, mode: MusicMode = Depends(service),
                    by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "queue", body.model_dump(),
                             lambda: mode.queue(body.action, body.item_id, body.to))

    @router.post("/follow")
    async def follow(body: FollowBody, request: Request, mode: MusicMode = Depends(service),
                     by: Any = Depends(principal)) -> dict:
        """Follow <name>, on or off for this session (music/follow.py)."""
        person = body.person or (_own_person(by) if body.on else None)
        return await checked(request, mode, by, "follow", {"on": body.on, "person": person},
                             lambda: mode.follow_set(body.on, person, who(by)["name"]))

    @router.post("/follow/resume")
    async def follow_resume(request: Request, mode: MusicMode = Depends(service),
                            by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "follow_resume", {},
                             lambda: mode.follow_resume())

    @router.post("/end")
    async def end(request: Request, mode: MusicMode = Depends(service),
                  by: Any = Depends(principal)) -> dict:
        return await checked(request, mode, by, "end", {}, lambda: mode.end())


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
def _permissions(request: Request) -> Any:
    return getattr(get_context(request), "permissions", None)


_session_routes(screens_router, _service, viewer_or_tv, _permissions)


# --- a wall screen's sound as the source (music/screen_sound.py, #265) ---------

SCREEN_ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class ScreenSoundBody(BaseModel):
    # Whose sound; left out, the screen that asks.
    screen: str | None = Field(default=None, pattern=SCREEN_ID)
    # Where; left out, the rooms the session already plays in.
    rooms: list[str] | None = Field(default=None, max_length=64)


def _screen_sound(request: Request) -> Any:
    from homeframe.music.mode_link import screen_sound_of

    return screen_sound_of(get_context(request))


def _screen_of(by: Any, named: str | None) -> str:
    """The screen whose sound is meant: the one named, else the panel asking."""
    if named:
        return named
    if type(by).__name__ == "Panel" and getattr(by, "id", None):
        return str(by.id)
    raise HTTPException(422, {"error": "Which screen?", "code": "no_screen"})


def _may_use_music(request: Request, mode: MusicMode, by: Any, action: str,
                   args: dict[str, Any]) -> None:
    """The music's own rule (a Kid's hours, a guest's "queue only"), as for
    every other session command."""
    try:
        music_access(_permissions(request), by, "music", f"mode/{action}")
    except HTTPException:
        mode.record(action, args, who(by), error="not_permitted")
        raise


@screens_router.get("/screen-sound")
async def screen_sound_choices(request: Request,
                               screen: str | None = Query(None, pattern=SCREEN_ID),
                               by: Any = Depends(viewer_or_tv)) -> dict:
    """The rooms a screen's sound can be played in, for its picker.
    `available: false` wherever the feature is off or the screen cannot."""
    service = _screen_sound(request)
    if not service.enabled():
        return {"available": False}
    return await _run(service.choices(_screen_of(by, screen)))


@screens_router.post("/screen-sound/start")
async def screen_sound_start(body: ScreenSoundBody, request: Request,
                             mode: MusicMode = Depends(_service),
                             by: Any = Depends(viewer_or_tv)) -> dict:
    """Play a screen's sound in rooms. Refused while the feature is off."""
    service = _screen_sound(request)
    screen = _screen_of(by, body.screen)
    args = {"screen": screen, "rooms": body.rooms}
    _may_use_music(request, mode, by, "screen_sound", args)
    return await _command(mode, by, "screen_sound", args, service.start(screen, body.rooms))


@screens_router.post("/screen-sound/stop")
async def screen_sound_stop(request: Request, mode: MusicMode = Depends(_service),
                            by: Any = Depends(viewer_or_tv)) -> dict:
    """Stop it: the session it was the source of ends, and the screen stops
    serving its sound."""
    _may_use_music(request, mode, by, "screen_sound_stop", {})
    return await _command(mode, by, "screen_sound_stop", {}, _screen_sound(request).stop())


# --- the TVs' listener ---------------------------------------------------------

# Bound by tv/server.py: the TV listener is its own app, without the main
# app's context on its request state.
tv_service: MusicMode | None = None
# The house's profiles (permissions/service.py), bound by tv/server.py too.
tv_permissions: Any = None


def _tv_mode() -> MusicMode:
    if tv_service is None:
        raise HTTPException(503, {"error": "Music mode is not ready", "code": "not_ready"})
    return tv_service


tv_router = APIRouter(prefix="/api/music/mode", tags=["music"],
                      dependencies=[Depends(_tv_auth)])
_session_routes(tv_router, _tv_mode, _tv_auth, lambda _request: tv_permissions)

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
