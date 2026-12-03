"""The media command center's backend — #111.

Three data sources meet here and the panel sees one origin:

- **Overseerr** for what exists and what to request. Search, request, and the
  recently-added rail are proxied so the API key never reaches a panel.
- **Posters** relayed from the configured Overseerr origin only, so panels
  never fetch the internet and the CSP stays tight (the Frigate snapshot rule,
  applied to TMDB artwork).
- **Home Assistant** for what is *playable*: the Plex library is browsed
  through the media_player entities HA already has, so no second Plex
  credential exists anywhere. Casting itself is not here at all — the widget
  drives `media_player.play_media` over the normal callService path.

Read/act paths are `require_viewer`, because a wall tablet is a viewer.
Configuration is admin-only, and the key never comes back out.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from homeframe.api.music_mode import viewer_or_tv
from homeframe.auth.deps import caller_of, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha.errors import HAError, HAInvalidURL, HANotConnected
from homeframe.ha.urls import normalize_base_url
from homeframe.media import covers
from homeframe.media.watch import (
    DEFAULT_WAIT_SECONDS,
    WatchConfigError,
    WatchInProgress,
    WatchTarget,
    room_first,
    with_tvs,
)
from homeframe.overseerr.client import OverseerrError

log = get_logger(__name__)

router = APIRouter(prefix="/api/media", tags=["media-center"])

# What an error code means to somebody standing in front of the tablet: a
# rejected key sends them to the settings page, an unreachable server to a
# container, a duplicate back to the button they just pressed.
_STATUS = {
    "not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
    "unreachable": status.HTTP_502_BAD_GATEWAY,
    "invalid_key": status.HTTP_502_BAD_GATEWAY,
    "upstream": status.HTTP_502_BAD_GATEWAY,
    "bad_response": status.HTTP_502_BAD_GATEWAY,
    "rejected": status.HTTP_502_BAD_GATEWAY,
    "duplicate": status.HTTP_409_CONFLICT,
    "bad_request": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _fail(exc: OverseerrError) -> HTTPException:
    return HTTPException(
        _STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY),
        {"error": str(exc), "code": exc.code},
    )


class MediaConfigRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    # Omitted on a save that only changes the URL — the admin form shows "key
    # stored" rather than the key (same contract as the Music Assistant token).
    api_key: str | None = Field(default=None, max_length=512)


class MediaRequestBody(BaseModel):
    media_type: str = Field(pattern="^(movie|tv)$")
    media_id: int = Field(ge=1)
    # For a series: which seasons. Absent means Overseerr's default (all).
    seasons: list[int] | None = Field(default=None, max_length=100)


class WatchTargetBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    # Without a TV (tv_id) every entity is required (media/watch.py checks);
    # with one, Harmony power is optional and the rest unused.
    power_remote: str = Field(default="", max_length=255)
    power_activity: str = Field(default="", max_length=128)
    app_remote: str = Field(default="", max_length=255)
    app_activity: str = Field(default="", max_length=128)
    plex_entity: str = Field(default="", max_length=255)
    tv_id: str = Field(default="", max_length=64)
    wait_seconds: int = Field(default=DEFAULT_WAIT_SECONDS, ge=1, le=120)
    # Empty: Plex's own first movie and show library (media/watch.py libraries_for).
    movie_library: str = Field(default="", max_length=128)
    show_library: str = Field(default="", max_length=128)


class WatchTargetsRequest(BaseModel):
    targets: list[WatchTargetBody] = Field(max_length=20)


class WatchRequestBody(BaseModel):
    target: str = Field(min_length=1, max_length=64)
    media_type: str = Field(pattern="^(movie|tv)$")
    # Title and year exactly as the Overseerr search result the widget shows
    # them — they become HA's Plex title search.
    title: str = Field(min_length=1, max_length=512)
    year: int | None = Field(default=None, ge=1888, le=2100)


# --- configuration (admin) --------------------------------------------------


@router.get("/config")
async def get_media_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """As Frigate's: `verified` is Overseerr answering now (core/reprobe.py)."""
    from homeframe.core.reprobe import probe_overseerr

    await probe_overseerr(ctx)
    return ctx.overseerr_config.to_public()


@router.post("/config")
async def save_media_config(
    body: MediaConfigRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        base_url = normalize_base_url(body.base_url)
    except HAInvalidURL as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    ctx.overseerr_config.save(base_url, api_key=body.api_key, verified=False)
    from homeframe.core.reprobe import probe_overseerr

    # The key was stored above; the probe's save keeps it.
    result = await probe_overseerr(ctx) or {"ok": False}
    log.info("overseerr_config_saved", base_url=base_url, ok=result.get("ok"))
    return {**result, "connection": ctx.overseerr_config.to_public()}


@router.delete("/config")
def clear_media_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    ctx.overseerr_config.clear()
    ctx.status.clear("overseerr")
    return {"ok": True}


# --- discovery (viewer) -----------------------------------------------------


@router.get("/status")
def media_status(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Whether a panel should offer the media center at all.

    Deliberately cheap and never an error, like `/api/music/status`: a panel
    asks this to decide whether to draw the widget's request surface.
    """
    return {
        "available": ctx.overseerr_config.is_configured,
        "version": ctx.overseerr.last_version,
    }


@router.get("/search")
async def search(
    q: str = Query(min_length=1, max_length=256),
    page: int = Query(default=1, ge=1, le=50),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return await ctx.overseerr.search(q, page=page)
    except OverseerrError as exc:
        raise _fail(exc) from exc


@router.get("/recent")
async def recently_added(
    limit: int = Query(default=12, ge=1, le=20),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"items": await ctx.overseerr.recently_added(limit=limit)}
    except OverseerrError as exc:
        raise _fail(exc) from exc


@router.post("/request")
async def request_media(
    body: MediaRequestBody,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    try:
        result = await ctx.overseerr.request_media(
            body.media_type, body.media_id, seasons=body.seasons
        )
    except OverseerrError as exc:
        raise _fail(exc) from exc
    log.info(
        "media_requested",
        media_type=body.media_type,
        media_id=body.media_id,
        by=user.id,
    )
    return {"ok": True, **result}


# --- watch on TV (the orchestrated chain) -----------------------------------


@router.get("/watch/targets")
def watch_targets(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """The rooms a title can be watched in.

    Viewer, not admin: the widget renders one button per target, and the
    payload is names, entity ids and activity strings — exactly the kind of
    thing panels already see, never a credential.
    """
    return {"targets": [target.to_public() for target in _targets(ctx, _user)]}


def _targets(ctx: AppContext, who: object) -> list[WatchTarget]:
    """The admin's targets and every Homeframe TV, the asking screen's room first."""
    tvs = ctx.watch.tv_list()
    targets = with_tvs(ctx.watch_targets.list(), tvs)
    room = getattr(who, "room_id", None) if not isinstance(who, User) else None
    return room_first(targets, tvs, room)


@router.post("/watch/targets")
def save_watch_targets(
    body: WatchTargetsRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        targets = ctx.watch_targets.save([t.model_dump() for t in body.targets])
    except WatchConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    log.info("watch_targets_saved", count=len(targets))
    return {"ok": True, "targets": [target.to_public() for target in targets]}


@router.get("/watch/progress")
def watch_progress(
    target: str = Query(min_length=1, max_length=64),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """The chain's live step ladder for one target.

    POST /watch answers once, when the whole chain has run — up to
    `wait_seconds` later. The widget polls this while it waits so the card
    can animate the artifact's step chain (§02: "each step reports honestly —
    a spinner is not") from the real steps as the orchestrator appends them.
    A target this process has never run answers idle-and-empty, not 404:
    "nothing has happened yet" is a normal state.
    """
    record = ctx.watch.progress(target)
    if record is None:
        return {"running": False, "ok": None, "steps": []}
    return record


@router.post("/watch")
async def watch(
    body: WatchRequestBody,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    """Run the power → app → wait → play chain for one target.

    Always answers 200 with the step log once the chain has run — a chain
    that failed at "wait" is a *result*, and the widget shows which rung
    broke. Only refusals (unknown target, already running) are HTTP errors.
    """
    target = next((t for t in _targets(ctx, user) if t.name == body.target), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": f"No watch target named {body.target!r}",
                    "code": "unknown_target"},
        )
    try:
        ok, steps = await ctx.watch.watch(
            target,
            media_type=body.media_type,
            title=body.title,
            year=body.year,
            caller=caller_of(user),
        )
    except WatchInProgress as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": str(exc), "code": "busy"},
        ) from exc
    log.info(
        "media_watch",
        target=target.name,
        media_type=body.media_type,
        title=body.title,
        ok=ok,
        by=user.id,
    )
    return {"ok": ok, "steps": [step.to_public() for step in steps]}


# --- posters ----------------------------------------------------------------


@router.get("/poster")
async def poster(
    path: str = Query(min_length=1, max_length=256),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    """Relay one poster from the configured Overseerr origin.

    The client validates the path against the exact TMDB shape and builds the
    URL from the stored base — a dashboard (or anything else) naming an
    absolute URL, another host, or a traversal gets a 422, not a fetch.
    """
    try:
        body, content_type = await ctx.overseerr.poster(path)
    except OverseerrError as exc:
        raise _fail(exc) from exc
    # A poster for a given TMDB path never changes; let the panel keep it.
    return Response(
        content=body,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/cover")
async def cover(
    url: str = Query(min_length=8, max_length=2048),
    w: int = Query(default=256, ge=16, le=1024),
    ctx: AppContext = Depends(get_context),
    _screen: Any = Depends(viewer_or_tv),
) -> Response:
    """An album or playlist cover shrunk to about `w` px (media/covers.py).
    A TV may ask too, by its device token: music mode's state names covers
    here (api/music_mode.py `viewer_or_tv`)."""
    try:
        body = await covers.cover(url, w, ctx.settings.data_dir / "cache" / "covers")
    except covers.CoverError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    # A cover URL's image does not change under it; the screens keep it a week.
    return Response(
        content=body, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"}
    )


# --- what's on Plex (through Home Assistant) --------------------------------


@router.get("/browse")
async def browse(
    entity_id: str = Query(min_length=1, max_length=255),
    media_content_id: str | None = Query(default=None, max_length=1024),
    media_content_type: str | None = Query(default=None, max_length=128),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """One level of a media_player's browse tree (HA `media_player/browse_media`).

    This is how "what's on Plex" works without a second Plex credential: HA's
    Plex integration already holds one, and its media_player entities publish
    a browsable tree whose leaves carry the `media_content_id` that
    `media_player.play_media` accepts.
    """
    if not entity_id.startswith("media_player."):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Expected a media_player entity, got {entity_id!r}",
        )

    payload: dict = {"entity_id": entity_id}
    # Both or neither: HA browses the root when no content is named.
    if media_content_id is not None and media_content_type is not None:
        payload["media_content_id"] = media_content_id
        payload["media_content_type"] = media_content_type

    try:
        result = await ctx.ha.send_command("media_player/browse_media", **payload)
    except HANotConnected as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Home Assistant is not connected",
        ) from exc
    except HAError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc

    return _public_browse(result if isinstance(result, dict) else {})


def _public_browse(node: dict) -> dict:
    """Only what the widget renders. HA's thumbnails are deliberately dropped:
    they are URLs on the HA host, which a panel cannot (and must not) fetch."""
    return {
        "title": node.get("title") or "",
        "media_content_id": node.get("media_content_id") or "",
        "media_content_type": node.get("media_content_type") or "",
        "media_class": node.get("media_class") or "",
        "can_play": bool(node.get("can_play")),
        "can_expand": bool(node.get("can_expand")),
        "children": [
            _public_browse(child)
            for child in (node.get("children") or [])
            if isinstance(child, dict)
        ],
    }
