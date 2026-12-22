"""YouTube Music in music mode, through Music Assistant (music/youtube_music.py).

- `GET /api/music/youtube`: whether Music Assistant has YouTube Music.
- `GET /api/music/youtube/search?q=`: YouTube Music's songs, albums,
  playlists and artists, as music mode lists them.
- `GET /api/music/youtube/link?text=`: a YouTube or YouTube Music link (or a
  phone share's words with one in them) as the item music mode plays.

Reading only, like `/api/music/search`. Playing goes through music mode's own
routes (`/api/music/mode/start`, `/api/music/mode/play`, `/api/music/play`),
which hold a Kid's hours and a guest's "queue only" (permissions/http.py).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from homeframe.auth.deps import get_context, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.music.client import MusicError
from homeframe.music.youtube_music import YouTubeMusic

router = APIRouter(prefix="/api/music/youtube", tags=["music"])

_STATUS = {
    "not_youtube": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "no_youtube_music": status.HTTP_409_CONFLICT,
    "not_configured": status.HTTP_409_CONFLICT,
}
_SAID = {
    "not_youtube": "That is not a YouTube link",
    "no_youtube_music": "Music Assistant has no YouTube Music",
}


def youtube_music_of(ctx: AppContext) -> YouTubeMusic:
    """The house's one, made on first use (it keeps what Music Assistant said)."""
    found = getattr(ctx, "_youtube_music", None)
    if found is None:
        found = YouTubeMusic(ctx.music)
        ctx._youtube_music = found  # type: ignore[attr-defined]  # noqa: SLF001
    return found


def _failed(exc: MusicError) -> HTTPException:
    words = _SAID.get(exc.code, "Music Assistant did not answer")
    return HTTPException(_STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY),
                         {"error": words, "code": exc.code})


@router.get("")
async def youtube_music_status(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    return {"available": await youtube_music_of(ctx).available()}


@router.get("/search")
async def youtube_music_search(
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=12, ge=1, le=30),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return await youtube_music_of(ctx).search(q, limit=limit)
    except MusicError as exc:
        raise _failed(exc) from exc


@router.get("/link")
async def youtube_music_link(
    text: str = Query(min_length=1, max_length=2000),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return await youtube_music_of(ctx).resolve(text)
    except MusicError as exc:
        raise _failed(exc) from exc
