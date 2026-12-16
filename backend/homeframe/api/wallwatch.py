"""Watching on the wall screen itself: the routes (#234, media/wallwatch.py).

Two callers:

- **The screen** (`/api/media/here/...`, its device token and nothing else: a
  person's session cannot play "here", there is no here). "Play here" answers
  with addresses under a ticket; the file, Plex's converted stream, its
  subtitle files and the poster are relayed from Plex by this server, which adds the Plex token. The
  token is in no address, header or body the page ever sees.
- **The admin** (`/api/panels/{id}/watch...`): send a YouTube link to a
  screen, and pause, stop or set the volume of what it plays.

Home Assistant's half is `/api/integration/v1/screen_watch` (api/integration.py).
"""

from __future__ import annotations

import re
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from homeframe.auth.deps import current_panel, get_context, require_admin, require_csrf
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.media import subtitle_extract
from homeframe.media.wallwatch import (
    SUBTITLE_BYTES,
    SUBTITLE_CODECS,
    Ticket,
    WatchRefused,
    to_webvtt,
)
from homeframe.seasons.plex import PlexError, said

log = get_logger(__name__)

router = APIRouter(tags=["wall-watch"])

_REFUSED = {
    "unknown_screen": status.HTTP_404_NOT_FOUND,
    "not_found": status.HTTP_404_NOT_FOUND,
    "no_ticket": status.HTTP_404_NOT_FOUND,
    "no_subtitles": status.HTTP_404_NOT_FOUND,
    "subtitles_failed": status.HTTP_502_BAD_GATEWAY,
    "no_audio": status.HTTP_404_NOT_FOUND,
    "audio_failed": status.HTTP_502_BAD_GATEWAY,
    "not_capable": status.HTTP_409_CONFLICT,
    "off": status.HTTP_409_CONFLICT,
    "youtube_off": status.HTTP_409_CONFLICT,
    "youtube_feature_off": status.HTTP_409_CONFLICT,
    "offline": status.HTTP_409_CONFLICT,
    "plex_not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
    "not_youtube": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "bad_command": status.HTTP_422_UNPROCESSABLE_CONTENT,
}

#: What of Plex's transcoder a ticket may fetch: the playlist it starts with,
#: and that session's own playlists and segments. Never `..`, never a query.
_HLS_PATH = re.compile(r"^(start\.m3u8|session/[A-Za-z0-9_-]+(/[A-Za-z0-9_.-]+){1,4})$")
#: Headers of Plex's answer worth passing on, and nothing else of them.
_PASS = ("content-type", "content-length", "content-range", "accept-ranges", "last-modified")


def refused(exc: WatchRefused) -> HTTPException:
    return HTTPException(
        _REFUSED.get(exc.code, status.HTTP_400_BAD_REQUEST),
        {"error": str(exc), "code": exc.code},
    )


def _plex_failed(exc: PlexError) -> HTTPException:
    # The sentence, never the HTTP library's text (it can carry an address).
    log.warning("wall_watch_plex_failed", code=exc.code)
    return HTTPException(status.HTTP_502_BAD_GATEWAY, {"error": said(exc.code), "code": exc.code})


def the_screen(panel: Any = Depends(current_panel), _csrf: None = Depends(require_csrf)) -> Any:
    """The calling screen, by its device token."""
    if panel is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A screen's own request")
    return panel


def _ticket(ctx: AppContext, token: str, panel: Any) -> Ticket:
    try:
        return ctx.wall_watch.ticket(token, panel.id)
    except WatchRefused as exc:
        raise refused(exc) from exc


# --- the screen ----------------------------------------------------------------


class PlayHereBody(BaseModel):
    media_type: Literal["movie", "tv"]
    title: str = Field(min_length=1, max_length=200)
    year: int | None = Field(default=None, ge=1870, le=2200)


@router.post("/api/media/here/play")
async def play_here(
    body: PlayHereBody,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """"Play here": the title's ticket and the addresses the page plays from.

    A Kid or Guest screen is held to its profile before this runs
    (permissions/http.py: the same `media` rule as "Watch on <room>").
    """
    try:
        return await ctx.wall_watch.play_plex(
            panel.id, media_type=body.media_type, title=body.title, year=body.year
        )
    except WatchRefused as exc:
        raise refused(exc) from exc
    except PlexError as exc:
        raise _plex_failed(exc) from exc


async def _relay(
    ctx: AppContext,
    path: str,
    *,
    params: dict | None = None,
    range_header: str | None = None,
    asked_as: dict[str, str] | None = None,
) -> Response:
    """One of Plex's answers, streamed through: Plex's token is added here.
    `asked_as`: the screen's own client name, for its conversion (never for
    a file: media/wallwatch.py `player_id`)."""
    plex = ctx.seasons.library
    try:
        client = plex.client()
    except PlexError as exc:
        raise _plex_failed(exc) from exc
    # As it is stored: a compressed answer's length would not be the length sent on.
    headers = {"Accept": "*/*", "Accept-Encoding": "identity", **(asked_as or {})}
    if range_header:
        headers["Range"] = range_header
    try:
        upstream = await client.send(
            client.build_request("GET", path, params=params, headers=headers), stream=True
        )
    except httpx.HTTPError as exc:
        await client.aclose()
        raise _plex_failed(PlexError("unreachable", code="unreachable")) from exc

    async def close() -> None:
        await upstream.aclose()
        await client.aclose()

    if upstream.status_code >= 400:
        await close()
        code = "invalid_token" if upstream.status_code in (401, 403) else "upstream"
        raise _plex_failed(PlexError("refused", code=code))
    passed = {name: upstream.headers[name] for name in _PASS if name in upstream.headers}
    if "content-encoding" in upstream.headers:
        # Sent compressed anyway: it is decoded here, so its length is not ours.
        passed.pop("content-length", None)
    # A film is this screen's and this moment's: never a shared cache's.
    passed["cache-control"] = "private, no-store"
    return StreamingResponse(
        upstream.aiter_bytes(),
        status_code=upstream.status_code,
        headers=passed,
        background=BackgroundTask(close),
    )


@router.get("/api/media/here/{token}/file")
async def file(
    token: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> Response:
    """The film's own file, byte ranges and all (direct play)."""
    ticket = _ticket(ctx, token, panel)
    if not ticket.direct or not ticket.part_key.startswith("/library/parts/"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not played directly")
    return await _relay(ctx, ticket.part_key, range_header=request.headers.get("range"))


@router.get("/api/media/here/{token}/hls/{rest:path}")
async def hls(
    token: str,
    rest: str,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> Response:
    """Plex's converted stream (HLS): the playlist, then its own segments.

    Plex's playlists name their parts relative to themselves, so they resolve
    under this route unchanged and nothing in them is rewritten. A start is
    preceded by Plex's decision (media/wallwatch.py `prepare`): that is when
    Plex reads which tracks are chosen.
    """
    ticket = _ticket(ctx, token, panel)
    if not _HLS_PATH.match(rest) or ".." in rest:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not part of this stream")
    params = None
    if rest == "start.m3u8":
        await ctx.wall_watch.prepare(ticket)
        params = ctx.wall_watch.hls_params(ticket)
    return await _relay(
        ctx, f"/video/:/transcode/universal/{rest}", params=params, asked_as=ticket.as_player()
    )


@router.get("/api/media/here/{token}/poster")
async def poster(
    token: str,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> Response:
    ticket = _ticket(ctx, token, panel)
    if not ticket.thumb:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No poster")
    try:
        data, media_type = await ctx.seasons.library.image(ticket.thumb, 480, 720)
    except PlexError as exc:
        raise _plex_failed(exc) from exc
    return Response(data, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/api/media/here/{token}/subtitles/{stream_id}.vtt")
async def subtitles(
    token: str,
    stream_id: str,
    at: float | None = Query(default=None, ge=0, le=172_800),
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> Response:
    """One of the film's text subtitle tracks, as WebVTT (media/wallwatch.py
    `subtitle_tracks`): only a stream the ticket listed, never an address
    from the page. A track inside the film's file is read out of it first,
    which can take a while for a large film. With `at` (where the film is,
    in seconds) the answer does not wait for that: it is the whole track
    where it was read out before, else the few minutes around that moment
    (`X-Homeframe-Subtitles: part`), and the page asks `.../state` for when
    the whole is there. Without `at` it waits for the whole, as it always did."""
    ticket = _ticket(ctx, token, panel)
    track = ticket.subtitle(stream_id)
    if track is None or track["kind"] == "picture":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such subtitles")
    if track["kind"] == "inside":
        whole = True
        try:
            if at is None:
                text = await ctx.wall_watch.subtitle_inside(ticket, track)
            else:
                text, whole = await ctx.wall_watch.subtitle_window(ticket, track, at)
        except (subtitle_extract.ExtractFailed, PlexError, httpx.HTTPError) as exc:
            log.info("wall_watch_subtitles_failed", code=getattr(exc, "code", "unreachable"))
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                {"error": "These subtitles could not be read", "code": "subtitles_failed"},
            ) from exc
        return Response(
            text,
            media_type="text/vtt; charset=utf-8",
            headers={"Cache-Control": "private, no-store",
                     "X-Homeframe-Subtitles": "whole" if whole else "part"},
        )
    try:
        async with ctx.seasons.library.client() as client:
            answer = await client.get(track["key"], headers={"Accept": "*/*"})
    except PlexError as exc:
        raise _plex_failed(exc) from exc
    except httpx.HTTPError as exc:
        raise _plex_failed(PlexError("unreachable", code="unreachable")) from exc
    if answer.status_code >= 400:
        code = "invalid_token" if answer.status_code in (401, 403) else "upstream"
        raise _plex_failed(PlexError("refused", code=code))
    raw = answer.content
    if len(raw) > SUBTITLE_BYTES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such subtitles")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        # An old SubRip file in a Western code page: every byte has a letter.
        text = raw.decode("cp1252", errors="replace")
    if track["codec"] in SUBTITLE_CODECS:
        vtt = to_webvtt(text, track["codec"])
    else:
        # A format a browser does not read (ASS): its words, times, styling
        # and placement as styled WebVTT (media/subtitle_ass.py).
        try:
            vtt = await subtitle_extract.from_text(text.encode("utf-8"), track["codec"])
        except subtitle_extract.ExtractFailed as exc:
            log.info("wall_watch_subtitles_failed", code=exc.code)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                {"error": "These subtitles could not be read", "code": "subtitles_failed"},
            ) from exc
    return Response(
        vtt,
        media_type="text/vtt; charset=utf-8",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/api/media/here/{token}/subtitles/{stream_id}/state")
async def subtitles_state(
    token: str,
    stream_id: str,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """Where the read of a track inside the film stands, for a page showing
    a part of it: `ready` (the whole track is there now) or `reading`. A
    track that needs no reading is ready."""
    ticket = _ticket(ctx, token, panel)
    track = ticket.subtitle(stream_id)
    if track is None or track["kind"] == "picture":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such subtitles")
    if track["kind"] != "inside":
        return {"ready": True, "reading": False}
    return ctx.wall_watch.subtitle_state(ticket, track)


class SubtitleChoice(BaseModel):
    # One of the ticket's tracks, or null for Off.
    id: str | None = Field(default=None, max_length=20, pattern=r"^\d+$")


@router.post("/api/media/here/{token}/subtitles")
async def choose_subtitles(
    token: str,
    body: SubtitleChoice,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """The viewer chose a subtitle track, or Off. Answers with where the film
    plays from now, and `restart` where that changed: a picture track is
    burned into Plex's converted picture (media/wallwatch.py `choose_subtitle`)."""
    try:
        return await ctx.wall_watch.choose_subtitle(token, panel.id, body.id)
    except WatchRefused as exc:
        raise refused(exc) from exc


class AudioChoice(BaseModel):
    # One of the ticket's audio tracks.
    id: str = Field(max_length=20, pattern=r"^\d+$")


@router.post("/api/media/here/{token}/audio")
async def choose_audio(
    token: str,
    body: AudioChoice,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """The viewer chose an audio track. Answers with where the film plays
    from now, and `restart` where the sound changed: any track but the one a
    browser plays of the file itself comes from Plex's conversion
    (media/wallwatch.py `choose_audio`)."""
    try:
        return await ctx.wall_watch.choose_audio(token, panel.id, body.id)
    except WatchRefused as exc:
        raise refused(exc) from exc


class CaptionsBody(BaseModel):
    on: bool


@router.put("/api/media/here/youtube-captions")
def youtube_captions(
    body: CaptionsBody,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """The screen's CC for YouTube, pressed on its player: kept on the
    screen's record and sent back in its hello's `watch` (#240)."""
    try:
        return {"on": ctx.wall_watch.set_youtube_captions(panel.id, body.on)}
    except WatchRefused as exc:
        raise refused(exc) from exc


class StateBody(BaseModel):
    """What the screen is playing, in its own words."""

    kind: Literal["plex", "youtube"] | None = None
    state: Literal["playing", "paused", "buffering", "idle"] = "idle"

    @field_validator("state", mode="before")
    @classmethod
    def _loading(cls, value: Any) -> Any:
        """The page calls a playback that has not started "loading"."""
        return "buffering" if value == "loading" else value

    title: str = Field(default="", max_length=200)
    position_s: float = Field(default=0, ge=0, le=172_800)
    duration_s: float = Field(default=0, ge=0, le=172_800)
    volume: int = Field(default=0, ge=0, le=100)
    muted: bool = False
    # A Plex playback's ticket, so Plex hears where it is (resume, watched).
    ticket: str | None = Field(default=None, max_length=64)
    # It played to its end (not stopped part-way): Plex marks it watched.
    ended: bool = False


@router.post("/api/media/here/state")
async def state(
    body: StateBody,
    ctx: AppContext = Depends(get_context),
    panel: Any = Depends(the_screen),
) -> dict:
    """The screen says what it plays: kept for Home Assistant and the admin,
    and passed to Plex as the position. Never fails the page over Plex."""
    ticket = None
    if body.ticket:
        try:
            ticket = ctx.wall_watch.ticket(body.ticket, panel.id)
        except WatchRefused:
            ticket = None
    if ticket is not None:
        await _tell_plex(ctx, ticket, body)
    kept = ctx.wall_watch.report(
        panel.id, body.model_dump(exclude={"ticket", "ended"}), ticket=body.ticket
    )
    return {"ok": True, "state": kept["state"]}


async def _tell_plex(ctx: AppContext, ticket: Ticket, body: StateBody) -> None:
    """Plex's timeline: where the film is, so it resumes there on any player,
    and counts as watched once it is (Plex decides that from the position)."""
    plex = ctx.seasons.library
    now = ctx.wall_watch.clock()
    stopped = body.state == "idle"
    if not stopped and body.state == "playing" and now - ticket.last_timeline < 10:
        return
    ticket.last_timeline = now
    plex_state = {"playing": "playing", "paused": "paused", "buffering": "buffering"}.get(
        body.state, "stopped"
    )
    try:
        async with plex.client() as client:
            await client.get(
                "/:/timeline",
                params={
                    "ratingKey": ticket.rating_key,
                    "key": f"/library/metadata/{ticket.rating_key}",
                    "state": plex_state,
                    "time": int(body.position_s * 1000),
                    "duration": ticket.duration_ms or int(body.duration_s * 1000),
                    # The playback's own name, the same across conversions:
                    # one line in what Plex lists as playing, gone at the stop.
                    "X-Plex-Session-Identifier": ticket.playback,
                },
                headers=ticket.as_player(),
            )
            if stopped:
                # Ends Plex's conversion if one ran (a direct file's fallback too).
                await client.get(
                    "/video/:/transcode/universal/stop",
                    params={"session": ticket.session}, headers=ticket.as_player(),
                )
        if stopped and body.ended:
            await plex.scrobble(ticket.rating_key, watched=True)
    except (PlexError, httpx.HTTPError) as exc:
        log.info("wall_watch_timeline_failed", error=type(exc).__name__)


# --- the admin --------------------------------------------------------------------


class SendBody(BaseModel):
    # A YouTube link (or a video id). Only the id in it is used.
    url: str = Field(min_length=1, max_length=500)


@router.post("/api/panels/{panel_id}/watch")
def send_to_screen(
    panel_id: str,
    body: SendBody,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Send a YouTube video to a screen that may play one."""
    try:
        item = ctx.wall_watch.play_youtube(panel_id, body.url, by=f"user:{admin.id}")
    except WatchRefused as exc:
        raise refused(exc) from exc
    return {"ok": True, "item": item}


class CommandBody(BaseModel):
    action: Literal["pause", "resume", "stop", "seek", "volume", "mute"]
    value: float | bool | None = None


@router.post("/api/panels/{panel_id}/watch/command")
def command(
    panel_id: str,
    body: CommandBody,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        delivered = ctx.wall_watch.command(panel_id, body.action, body.value)
    except WatchRefused as exc:
        raise refused(exc) from exc
    return {"ok": delivered}


@router.get("/api/panels/{panel_id}/watch")
def now_watching(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """What the screen is playing on itself, or `{"playing": null}`."""
    return {"playing": ctx.wall_watch.session(panel_id)}
