"""YouTube on wall screens (#265): the Watch page's part and the admin's key.

Everything a screen or a phone asks is under `/api/media/youtube`, and a Kid
or Guest screen is held to its profile's `media` rule before any of it runs
(permissions/http.py), as for "Watch on <room>" and "Play here". The video
itself is never here: the screen's page embeds YouTube's own player
(media/wallwatch.py `play_youtube`).

- `GET /api/media/youtube`: whether the feature is on, whether search is
  (a key is set), the screens a video can be sent to and the recent row.
- `POST /api/media/youtube/play`: a link (a video or a playlist, any form),
  a video id, a phone share's words or a search result, to this screen or
  the one named.
- `GET /api/media/youtube/search?kind=video|playlist`: with the household's
  own API key only.
- `GET /api/media/youtube/picture?url=`: a search result's picture, fetched
  by this server from YouTube's picture host and nowhere else (#240).
- `DELETE /api/media/youtube/recent`: forget the row.
- `/api/media/youtube/config` (admin): whether a key is set; set it; remove it.
  The key itself is never sent back.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from homeframe.api.wallwatch import refused
from homeframe.auth.deps import current_panel, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.media.wallwatch import WatchRefused
from homeframe.media.youtube import YouTubeError
from homeframe.media.youtube_links import parse as parse_link

router = APIRouter(prefix="/api/media/youtube", tags=["youtube"])

_STATUS = {
    "off": status.HTTP_409_CONFLICT,
    "no_key": status.HTTP_409_CONFLICT,
    "quota": status.HTTP_429_TOO_MANY_REQUESTS,
    "bad_key": status.HTTP_502_BAD_GATEWAY,
    "unreachable": status.HTTP_502_BAD_GATEWAY,
    "not_a_picture": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _failed(exc: YouTubeError) -> HTTPException:
    return HTTPException(
        _STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY), {"error": str(exc), "code": exc.code}
    )


@router.get("")
def youtube_status(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
    panel: Any = Depends(current_panel),
) -> dict:
    found = ctx.youtube.status()
    here = getattr(panel, "id", None)
    screens = [{**screen, "here": screen["id"] == here} for screen in found["screens"]]
    return {**found, "screens": screens, "here": any(screen["here"] for screen in screens)}


class PlayBody(BaseModel):
    # A YouTube link (a video, a playlist, a video in one), a video id, or a
    # phone share's words with a link in them (media/youtube_links.py). Only
    # the ids (and a start time) are used.
    url: str = Field(min_length=1, max_length=2000)
    # The screen to play on; this screen where it is left out.
    screen: str | None = Field(default=None, max_length=64)
    # What a search result said of it, for the first moment and the recent row.
    title: str = Field(default="", max_length=200)
    channel: str = Field(default="", max_length=120)
    live: bool = False


@router.post("/play")
async def play(
    body: PlayBody,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
    panel: Any = Depends(current_panel),
) -> dict:
    target = body.screen or getattr(panel, "id", None)
    if not target:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"error": "Which screen?", "code": "no_screen"}
        )
    by = f"panel:{panel.id}" if panel is not None else f"user:{getattr(user, 'id', '')}"
    # Whether it has captions, where YouTube can say so in time (#240): the
    # player's CC button is then hidden for a video without any.
    found = parse_link(body.url)
    video = found.video_id if found else None
    captions = await ctx.youtube.captions_of(video) if video and not found.list_id else None
    try:
        item = await run_in_threadpool(
            ctx.youtube.play, target, body.url, by=by, title=body.title,
            channel=body.channel, live=body.live, captions=captions,
        )
    except WatchRefused as exc:
        raise refused(exc) from exc
    return {"ok": True, "item": item}


@router.get("/search")
async def search(
    q: str = Query(min_length=1, max_length=100),
    kind: str = Query(default="video", pattern="^(video|playlist)$"),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"results": await ctx.youtube.search(q, kind)}
    except YouTubeError as exc:
        raise _failed(exc) from exc


@router.get("/picture")
async def picture(
    url: str = Query(min_length=1, max_length=300),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> Response:
    """A search result's picture (media/youtube.py `picture`): only ever one of
    YouTube's, so the screens never load anything from YouTube themselves."""
    try:
        body, kind = await ctx.youtube.picture(url)
    except YouTubeError as exc:
        raise _failed(exc) from exc
    return Response(
        content=body, media_type=kind,
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/recent")
def clear_recent(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    ctx.youtube.clear_recent()
    return {"ok": True}


# --- the admin: the household's own API key ---------------------------------------


class KeyBody(BaseModel):
    api_key: str = Field(min_length=10, max_length=200, pattern=r"^[A-Za-z0-9_-]+$")


@router.get("/config")
def config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"enabled": ctx.youtube.enabled(), "key_set": ctx.youtube.has_key(),
            "recent": len(ctx.youtube.recent())}


@router.post("/config")
async def save_key(
    body: KeyBody,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Keep a key once YouTube has accepted it (one unit of its quota)."""
    try:
        await ctx.youtube.check_key(body.api_key)
    except YouTubeError as exc:
        raise _failed(exc) from exc
    ctx.youtube.set_key(body.api_key)
    return {"enabled": ctx.youtube.enabled(), "key_set": True}


@router.delete("/config")
def remove_key(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    ctx.youtube.clear_key()
    return {"enabled": ctx.youtube.enabled(), "key_set": False}
