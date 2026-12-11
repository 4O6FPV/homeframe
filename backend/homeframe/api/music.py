"""Music — search the library and put it somewhere.

Search and play are `require_viewer`, because a panel on a wall has to be able
to do both and panels are viewers. Configuration is admin-only, and the token
never comes back out: `GET /config` answers `has_token: true` and nothing more.

Errors are translated into something a panel can put on screen. The difference
that matters is between "the token is wrong" and "the server is not answering":
one sends somebody to the settings page and the other sends them to check
whether a container is running, and a single "music unavailable" would send
them to the wrong one half the time.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.music.client import RESULT_KINDS, MusicError, said

log = get_logger(__name__)

router = APIRouter(prefix="/api/music", tags=["music"])

# What an error code means to somebody standing in front of the panel.
_STATUS = {
    "not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
    "bad_config": status.HTTP_503_SERVICE_UNAVAILABLE,
    "not_connected": status.HTTP_502_BAD_GATEWAY,
    "timeout": status.HTTP_504_GATEWAY_TIMEOUT,
    "invalid_token": status.HTTP_502_BAD_GATEWAY,
    "auth_required": status.HTTP_502_BAD_GATEWAY,
    "bad_request": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _fail(exc: MusicError) -> HTTPException:
    return HTTPException(
        _STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY),
        {"error": str(exc), "code": exc.code},
    )


class MusicConfigRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    # Omitted on a save that only changes the URL — the admin form shows
    # "token stored" rather than the token, so treating an absent one as
    # "clear it" would log the panel out every time somebody fixed a port.
    token: str | None = Field(default=None, max_length=4096)


class PlayRequest(BaseModel):
    uri: str = Field(min_length=1, max_length=2048)
    # One speaker, or several. `player_id` stays for every existing caller;
    # `player_ids` is the multi-room form, where the first entry leads the
    # group. Exactly one of the two shapes has to name at least one speaker.
    player_id: str | None = Field(default=None, min_length=1, max_length=128)
    player_ids: list[str] = Field(default_factory=list, max_length=16)
    enqueue: str = Field(default="replace", pattern="^(play|replace|next|replace_next|add)$")
    radio_mode: bool = False

    def targets(self) -> list[str]:
        chosen = [player for player in self.player_ids if 0 < len(player) <= 128]
        if chosen:
            return chosen
        return [self.player_id] if self.player_id else []


@router.get("/config")
async def get_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """The connection as it stands now, not as it was last saved.

    `verified` was only ever set by the form's Test and save, so a connection
    that came in some other way (the server's environment at first start, a
    restored backup) read "configured, not connected" while the music widgets
    used it all day. Asked of the server itself, each time the page looks.
    """
    connection = ctx.music_config.get()
    if connection is not None and ctx.music_config.get_token():
        try:
            await ctx.music.command("players/all")
            live = True
        except MusicError:
            live = False
        if live != connection.verified:
            ctx.music_config.save(connection.base_url, verified=live)
    return ctx.music_config.to_public()


@router.put("/config")
async def save_config(
    payload: MusicConfigRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Store the connection and prove it works before calling it configured.

    Verified by actually connecting and authenticating rather than by pinging
    the host: a reachable Music Assistant that rejects the token looks
    identical from the outside, and "saved" against a credential that does not
    work is the least useful thing a settings page can say.
    """
    ctx.music_config.save(payload.base_url, token=payload.token, verified=False)
    # Drop any socket authenticated with the previous credentials.
    await ctx.music.close()

    try:
        await ctx.music.command("players/all")
    except MusicError as exc:
        log.warning("music_config_unverified", code=exc.code)
        # Kept, not discarded: the URL is probably right and the server is
        # probably starting. Throwing it away would make the admin retype it.
        code, sentence = said(exc.code)
        return {**ctx.music_config.to_public(), "error": sentence, "code": code}

    ctx.music_config.save(payload.base_url, verified=True)
    log.info("music_configured", base_url=payload.base_url)
    return ctx.music_config.to_public()


@router.delete("/config")
async def clear_config(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    ctx.music_config.clear()
    await ctx.music.close()
    return ctx.music_config.to_public()


@router.get("/status")
async def music_status(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """Whether a panel should offer music at all.

    Deliberately cheap and never an error: a panel asks this to decide whether
    to draw a search box, and a 502 here would mean handling a failure to
    answer a question whose answer is "no".

    The two fields answer different questions and are allowed to disagree.
    `available` is about configuration — is there a server to ask, should the
    search box exist — and this route never opens a socket to find out.
    `server` is about the connection we are holding right now, so it is empty
    whenever we are not holding one. It answered
    `{"available":true,"server":"2.9.0b9"}` after that server had been upgraded
    in place to 2.10.0b10 and its container recreated — a build that no longer
    existed anywhere, and one nothing on this path would ever have corrected,
    because this route opens no socket. The version is now cleared with the
    connection that earned it (see `MusicAssistant._ensure`), so empty here
    means "not connected at the moment", never "not configured".
    """
    public = ctx.music_config.to_public()
    return {
        "available": bool(public["configured"] and public["has_token"]),
        "server": ctx.music.server_info.get("server_version", ""),
    }


@router.get("/search")
async def search(
    q: str = Query(min_length=1, max_length=256),
    limit: int = Query(default=8, ge=1, le=50),
    kinds: str = Query(default=""),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    wanted = [kind for kind in kinds.split(",") if kind in RESULT_KINDS] or None
    try:
        return await ctx.music.search(q, limit=limit, kinds=wanted)
    except MusicError as exc:
        raise _fail(exc) from exc


@router.get("/library")
async def library(
    limit: int = Query(default=24, ge=1, le=60),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """What is already here, so the music tab opens ready to play.

    The tab used to open on an empty search box: a surface that asks a question
    rather than offering an answer. This is the answer — recently played, the
    playlists somebody made, and the albums they own.
    """
    try:
        return {"shelves": await ctx.music.library(limit=limit)}
    except MusicError as exc:
        raise _fail(exc) from exc


@router.get("/players")
async def players(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"players": await ctx.music.players()}
    except MusicError as exc:
        raise _fail(exc) from exc


@router.get("/up-next")
async def up_next(
    entity: str = Query(pattern=r"^media_player\.[a-z0-9_]+$", max_length=200),
    limit: int = Query(default=3, ge=1, le=10),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """The next few songs on a Music Assistant speaker's queue, for the Now
    Playing card outside a music mode session (#202, music/upnext.py). Never
    an error: a speaker with no queue to read answers `available: false`."""
    from homeframe.music.upnext import up_next_of

    return await up_next_of(ctx).read(entity, limit)


@router.post("/play")
async def play(
    payload: PlayRequest,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    targets = payload.targets()
    if not targets:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"error": "No speaker to play it on", "code": "bad_request"},
        )
    from homeframe.api.music_mode import music_access

    access = music_access(getattr(ctx, "permissions", None), user, "music_add", "play")
    if access["level"] != "full":
        return await _guest_play(ctx, access, payload, targets)
    try:
        if len(targets) == 1:
            await ctx.music.play(
                payload.uri,
                targets[0],
                enqueue=payload.enqueue,
                radio_mode=payload.radio_mode,
            )
        else:
            # Grouped, not fanned out: play-to-each would give N queues
            # drifting out of sync. See MusicAssistant.play_group.
            await ctx.music.play_group(
                payload.uri,
                targets,
                enqueue=payload.enqueue,
                radio_mode=payload.radio_mode,
            )
    except MusicError as exc:
        raise _fail(exc) from exc
    _queues_changed(ctx, targets)
    return {"ok": True}


def _queues_changed(ctx: AppContext, queue_ids: list[str]) -> None:
    """A queue was edited through Homeframe: the Now Playing lists are read
    again at once, not on the next track (#241, music/upnext.py)."""
    from homeframe.music.upnext import up_next_of

    service = up_next_of(ctx)
    for queue_id in queue_ids:
        service.changed(queue_id)


async def _guest_play(ctx: AppContext, access: dict, payload: PlayRequest,
                      targets: list[str]) -> dict:
    """A "queue only" add from the music sheet (#67): one song to the end of
    the queue of one speaker that is already playing (or next, where the
    screen allows it). Choosing where music plays is the hosts'."""
    from homeframe.api.music_mode import guest_refused
    from homeframe.music.guest import GuestRefused, check_enqueue
    from homeframe.music.mode_link import music_mode_of

    try:
        check_enqueue(payload.enqueue, play_next=bool(access.get("play_next")))
        if len(targets) != 1 or payload.radio_mode:
            raise GuestRefused("Guests can add songs to a room that is already playing",
                               code="not_permitted", status=403)
        player_id = targets[0]
        players = await ctx.music.command("players/all") or []
        player = next((p for p in players
                       if isinstance(p, dict) and p.get("player_id") == player_id), None)
        state = (player or {}).get("playback_state") or (player or {}).get("state")
        if state not in ("playing", "paused"):
            raise GuestRefused("Nothing is playing there. Ask your host to start the music.",
                               code="not_active")
        guests = music_mode_of(ctx).guests
        added = await guests.add(
            ctx.music, player_id, payload.uri, payload.enqueue,
            str(access.get("who") or "A guest"), int(access.get("limit") or 3),
            lambda: ctx.music.play(payload.uri, player_id, enqueue=payload.enqueue,
                                   radio_mode=False))
    except GuestRefused as exc:
        raise guest_refused(exc) from exc
    except MusicError as exc:
        raise _fail(exc) from exc
    _queues_changed(ctx, [player_id])
    return {"ok": True,
            "added": {k: added[k] for k in ("position", "in_line", "waiting", "limit")}}


# --- playlists (music mode, docs/MUSIC-MODE.md) -------------------------------


class NewPlaylist(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class PlaylistUris(BaseModel):
    uris: list[str] = Field(min_length=1, max_length=500)


class PlaylistPositions(BaseModel):
    positions: list[int] = Field(min_length=1, max_length=500)


_PLAYLIST_ID = r"^[A-Za-z0-9_.:-]{1,128}$"


@router.get("/playlists")
async def playlists(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"playlists": await ctx.music.playlists()}
    except MusicError as exc:
        raise _fail(exc) from exc


@router.get("/playlists/{playlist_id}/tracks")
async def playlist_tracks(
    playlist_id: str = Path(pattern=_PLAYLIST_ID),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"tracks": await ctx.music.playlist_tracks(playlist_id)}
    except MusicError as exc:
        raise _fail(exc) from exc


@router.post("/playlists")
async def create_playlist(
    payload: NewPlaylist,
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        return {"playlist": await ctx.music.create_playlist(payload.name)}
    except MusicError as exc:
        raise _fail(exc) from exc


@router.post("/playlists/{playlist_id}/tracks")
async def add_playlist_tracks(
    payload: PlaylistUris,
    playlist_id: str = Path(pattern=_PLAYLIST_ID),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        await ctx.music.add_playlist_tracks(playlist_id, payload.uris)
    except MusicError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


@router.delete("/playlists/{playlist_id}/tracks")
async def remove_playlist_tracks(
    payload: PlaylistPositions,
    playlist_id: str = Path(pattern=_PLAYLIST_ID),
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    try:
        await ctx.music.remove_playlist_tracks(playlist_id, payload.positions)
    except MusicError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


# Music mode's session, settings and discovery under /api/music/mode
# (api/music_mode.py). At the bottom: that module imports this one's `_fail`
# lazily, and its routes must exist before they are included.
from homeframe.api import music_mode as _music_mode_api  # noqa: E402

router.include_router(_music_mode_api.router)
router.include_router(_music_mode_api.screens_router)
