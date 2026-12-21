"""The admin's TV routes (ported from the Homeframe hub's admin API).

Behind Homeframe's admin login (session + CSRF) at /api/tv-hub, and only on the
main listener: the TVs' LAN port (8520) carries tv_api.py alone.

TVs: create (returns the device token once), edit config (pushed live), send
commands, ADB discovery/deploy/default/rollback. Albums: upload, Immich link,
delete. Icons, family notes, HA entity lists for the editor's pickers.

The routes translate HTTP; what each one does is in the services beside it:
tvs.py (records, config, commands, pickers, health), devices.py (ADB setup and
the remote), deploy.py (builds, deploys, tokens, the idle-update queue) and
pictures.py (albums, pictures, icons). Their refusals (core/errors.py) are
said as HTTP by app.py.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.screen_url import screen_host
from homeframe.models.dashboard import ID_PATTERN
from homeframe.pictures import library
from homeframe.seasons.plex import PlexError, said
from homeframe.tv import deploy, devices, health, notes, pictures, tvs
from homeframe.tv import store as tv_db
from homeframe.tv.deploy import resume_idle_updates as resume_idle_updates
from homeframe.tv.devices import REMOTE_KEYS as REMOTE_KEYS
from homeframe.tv.devices import AdbTarget
from homeframe.tv.tvs import bind as bind
from homeframe.tv.tvs import push_config as push_config

log = get_logger(__name__)

router = APIRouter(prefix="/api/tv-hub", tags=["tv"], dependencies=[Depends(require_admin)])


# -- TVs ---------------------------------------------------------------------
class NewTv(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    room: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    # Start as a copy of this TV's settings (its own room's bits come from the house).
    copy_from: str | None = Field(default=None, pattern=ID_PATTERN)


@router.get("/tvs")
async def list_tvs() -> list[dict[str, Any]]:
    return tvs.listing()


@router.post("/tvs")
async def create_tv(body: NewTv) -> dict[str, Any]:
    token = await tvs.create(body.id, body.room, body.name, body.copy_from)
    return {
        "id": body.id,
        "token": token,
        "note": "Shown once; the deploy step hands it to the TV.",
    }


@router.post("/tvs/{tv_id}/token")
async def rotate_token(tv_id: str) -> dict[str, Any]:
    return {"id": tv_id, "token": await deploy.rotate_token(tv_id)}


@router.get("/tvs/{tv_id}")
async def get_tv(tv_id: str) -> dict[str, Any]:
    return tvs.get(tv_id)


@router.put("/tvs/{tv_id}/config")
async def put_config(tv_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    cfg, pushed = await tvs.put_config(tv_id, patch)
    return {"ok": True, "config": cfg, "pushed": pushed}


class TvPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    room: str | None = Field(default=None, min_length=1, max_length=64)


@router.patch("/tvs/{tv_id}")
async def update_tv(tv_id: str, body: TvPatch) -> dict[str, Any]:
    """Rename a TV or move it to another room (a room from the house's list)."""
    return await tvs.update(tv_id, body.name, body.room)


@router.delete("/tvs/{tv_id}")
async def delete_tv(tv_id: str) -> dict[str, Any]:
    await deploy.remove(tv_id)
    return {"ok": True}


class Command(BaseModel):
    action: str
    data: dict[str, Any] = {}


@router.post("/tvs/{tv_id}/command")
async def command(tv_id: str, body: Command) -> dict[str, Any]:
    return {"sent": await tvs.command(tv_id, body.action, body.data)}


# -- ADB -----------------------------------------------------------------------
@router.post("/tvs/{tv_id}/adb/discover")
async def adb_discover(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    return await devices.discover(tv_id, body)


@router.post("/tvs/{tv_id}/adb/check")
async def adb_check(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    """The setup guide's poll: unreachable / unauthorized / offline / ready, never an error
    for the TV's part (the guide says what to do about each)."""
    return await devices.check(tv_id, body)


class Pairing(BaseModel):
    ip: str = Field(min_length=1, max_length=64)
    pair_port: int = Field(ge=1, le=65535)
    code: str = Field(min_length=6, max_length=6)
    # The connect port from the Wireless debugging screen, when already known.
    port: int | None = Field(default=None, ge=1, le=65535)


@router.post("/tvs/{tv_id}/adb/pair")
async def adb_pair(tv_id: str, body: Pairing) -> dict[str, Any]:
    """Wireless debugging's pairing code (Google TV), then — given the connect port — a check."""
    return await devices.pair(tv_id, body.ip, body.pair_port, body.code, body.port)


@router.post("/tvs/{tv_id}/adb/keep-authorized")
async def adb_keep_authorized(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    """Turn the 7-day authorization timeout off, so the TV never needs Allow pressed again."""
    return {"keeps_authorization": await devices.keep_authorized(tv_id, body)}


@router.post("/tvs/{tv_id}/adb/deploy")
async def adb_deploy(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    # One at a time per TV (deploy.py `_tv_lock`).
    return await deploy.deploy(tv_id, body)


@router.post("/deploy-all")
async def deploy_all() -> dict[str, Any]:
    """Install the newest uploaded build on every TV that has been set up, one at a time."""
    return await deploy.deploy_all()


# -- update when idle ----------------------------------------------------------------
@router.post("/deploy-when-idle")
async def deploy_when_idle(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Queue set-up TVs (all, or body {"tvs": [...]}) for the newest build; each installs when it's
    next idle (checked every 2 min)."""
    return {"queued": deploy.deploy_when_idle((body or {}).get("tvs"))}


@router.get("/deploy-when-idle")
async def deploy_queue() -> dict[str, Any]:
    return {"queued": deploy.queued()}


@router.post("/tvs/{tv_id}/adb/open")
async def adb_open(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    return {"out": await devices.open_side_by_side(tv_id, body)}


@router.post("/tvs/{tv_id}/adb/make-default")
async def adb_make_default(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    return {"done": await devices.make_default(tv_id, body)}


@router.post("/tvs/{tv_id}/adb/keyboard")
async def adb_keyboard(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    """"Use the on-screen keyboard": Gboard (or Leanback) as the default input method again,
    for a TV whose default is the phone bridge (keyboards.py). Only when the admin asks."""
    return await devices.use_on_screen_keyboard(tv_id, body)


@router.post("/tvs/{tv_id}/adb/rollback")
async def adb_rollback(tv_id: str, body: AdbTarget) -> dict[str, Any]:
    return {"done": await devices.rollback(tv_id, body)}


@router.post("/apk")
async def upload_apk(file: UploadFile = File(...)) -> dict[str, Any]:
    return {"ok": True, "apk": await deploy.save_apk(await file.read())}


# -- albums, images, icons, notes ------------------------------------------------
class NewAlbum(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    # `immich_favorites`: every photo marked favorite in Immich;
    # `immich_person`: every photo of one person (their id in immich_album_id).
    kind: Literal["upload", "immich", "immich_favorites", "immich_person", "icloud",
                  "links", "nextcloud"] = "upload"
    immich_album_id: str = Field(default="", max_length=128)
    # icloud: the shared album's public link; links: picture links, one per line;
    # nextcloud: "<account id>:<folder>", a connected Nextcloud's folder (#239).
    source: str = Field(default="", max_length=200_000)


@router.get("/albums")
async def albums() -> list[dict[str, Any]]:
    from homeframe.pictures import remote

    for album in tv_db.q("select * from albums where kind in ('icloud', 'links', 'nextcloud')"):
        await remote.album_keys(dict(album))
    return pictures.albums()


@router.post("/albums")
async def new_album(body: NewAlbum) -> dict[str, Any]:
    return {"id": pictures.new_album(body.name, body.kind, body.immich_album_id, body.source)}


@router.delete("/albums/{album_id}")
async def delete_album(album_id: str, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    pictures.delete_album(ctx, album_id)
    return {"ok": True}


class Drawings(BaseModel):
    # The child whose drawings the album holds; empty: an album of photos.
    by: str = Field(default="", max_length=80)


@router.put("/albums/{album_id}/drawings")
async def album_drawings(album_id: str, body: Drawings,
                         ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """Mark an album as a child's drawings (#240): on every screen that shows
    it they are captioned with the name and the month, and shown whole."""
    name = await pictures.set_drawings(album_id, body.by)
    # A Frame showing the album draws its corner again, with room for the line.
    from homeframe.core import frames

    for panel in ctx.panels.list():
        if frames.is_frame(panel) and album_id in frames.photo_plan(ctx, panel).albums:
            ctx.directives.reload(panel.id)
    return {"ok": True, "drawings_by": name}


@router.post("/albums/{album_id}/images")
async def upload_images(album_id: str, files: list[UploadFile] = File(...)) -> dict[str, Any]:
    saved, skipped = await pictures.save_pictures(album_id, [(f.filename, f.read) for f in files])
    return {"saved": saved, "skipped": skipped}


@router.delete("/images/{image_id}")
async def delete_image(image_id: str) -> dict[str, Any]:
    library.delete_image(image_id)
    return {"ok": True}


@router.get("/immich/albums")
async def immich_albums() -> list[dict[str, Any]]:
    return await library.immich_albums()


@router.get("/immich/people")
async def immich_people() -> list[dict[str, Any]]:
    """The people Immich has named, to make an album of one of them."""
    return await library.immich_people()


@router.post("/icons/{package}")
async def upload_icon(
    package: str = Path(pattern=r"^[A-Za-z0-9_.]{1,128}$"), file: UploadFile = File(...)
) -> dict[str, Any]:
    await pictures.save_icon(package, await file.read())
    return {"ok": True}


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    rooms: list[str] = ["all"]
    hours: float = 24


@router.get("/notes")
async def list_notes() -> list[dict[str, Any]]:
    return notes.listing()


@router.post("/notes")
async def add_note(body: Note, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """A family note on every screen in its rooms, walls and TVs (tv/notes.py)."""
    nid = notes.add(body.text, body.rooms, body.hours)
    await notes.changed(ctx)
    return {"id": nid}


@router.delete("/notes/{note_id}")
async def delete_note(note_id: str, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    notes.remove(note_id)
    await notes.changed(ctx)
    return {"ok": True}


@router.get("/img/{kind}/{ref}")
async def admin_image(kind: str, ref: str, size: str = Query("hd")):
    """Previews for the web UI (same files the TVs get)."""
    path = await library.image_path(kind, ref, size)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/icons")
async def list_icons() -> dict[str, Any]:
    return pictures.list_icons()


@router.get("/icon/{package}")
async def admin_icon(package: str):
    path = pictures.icon_file(package)
    if path is None:
        raise HTTPException(404)
    return FileResponse(path)


@router.delete("/icons/{package}")
async def delete_icon(package: str) -> dict[str, Any]:
    await pictures.delete_icon(package)
    return {"ok": True}


@router.get("/immich/status")
async def immich_status() -> dict[str, Any]:
    return pictures.immich_status()


# -- HA pickers ----------------------------------------------------------------------
@router.get("/ha/entities")
async def ha_entities(
    domains: str = "light,switch,cover,scene,script,fan,lock,climate,media_player,"
    "calendar,weather,sensor,binary_sensor,input_boolean",
) -> list[dict[str, Any]]:
    return await tvs.ha_entities(set(domains.split(",")))


# -- health and announcements -------------------------------------------------
@router.get("/health")
async def tv_health(hours: float = 24) -> dict[str, Any]:
    """Per TV over the last `hours`: reconnects, crashes, time offline, screen and morning events;
    plus this morning's check-in."""
    return tvs.health_report(hours)


@router.post("/health/checkin")
async def run_checkin(notify: bool = False) -> dict[str, Any]:
    report = await health.checkin()
    if notify:
        await health.notify(report)
    return report


class Announce(BaseModel):
    text: str
    title: str = ""
    seconds: int = 60
    rooms: list[str] = ["all"]
    chime: bool = True


@router.post("/announce")
async def announce(a: Announce, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """Over whatever is on, on every screen in the rooms — the TVs' card with a
    soft chime and the walls' attention card — clearing itself (tv/notes.py)."""
    text = a.text.strip()[:200]
    if not text:
        raise HTTPException(400, "empty announcement")
    return await notes.announce(
        ctx, text, title=a.title, seconds=a.seconds, rooms=a.rooms, chime=a.chime
    )


# -- remote control from the hub (phone) ---------------------------------------------------
class RemoteKey(BaseModel):
    key: str
    long: bool = False


@router.post("/tvs/{tv_id}/remote/key")
async def remote_key(tv_id: str, k: RemoteKey) -> dict[str, Any]:
    await devices.remote_key(tv_id, k.key, k.long)
    return {"ok": True}


class RemoteText(BaseModel):
    text: str


@router.post("/tvs/{tv_id}/remote/text")
async def remote_text(tv_id: str, t: RemoteText) -> dict[str, Any]:
    await devices.remote_text(tv_id, t.text)
    return {"ok": True}


@router.get("/tvs/{tv_id}/screen")
async def remote_screen(tv_id: str):
    """What's on the TV right now, as a small JPEG (the remote refreshes it every few seconds)."""
    return Response(
        await devices.screen_jpeg(tv_id),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


class TvConnection(BaseModel):
    lan_url: str = Field(min_length=1, max_length=512)
    # Omitted: keep the stored token; "": remove it (the TVs then rely on this server alone).
    ha_token: str | None = Field(default=None, max_length=1024)
    # The same rule: what Home Assistant's bridge calls carry, and the webhook
    # id a TV reports what it is doing to.
    bridge_token: str | None = Field(default=None, max_length=256)
    activity_webhook: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9_-]*$")


@router.get("/connection")
def get_connection(request: Request, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    return ctx.tv_connection.to_public(screen_host(request, ctx))


@router.put("/connection")
def put_connection(
    body: TvConnection, request: Request, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    lan_url = body.lan_url.strip()
    if not lan_url.startswith(("http://", "https://")):
        raise HTTPException(422, "The address starts with http:// (for example http://192.0.2.120:8520)")
    ctx.tv_connection.save(
        lan_url,
        ha_token=body.ha_token,
        bridge_token=body.bridge_token,
        activity_webhook=body.activity_webhook,
    )
    return ctx.tv_connection.to_public(screen_host(request, ctx))


# -- seasons: the holiday movie rows (seasons/) ------------------------------------
class SeasonRegion(BaseModel):
    # Two letters (US, GB, DE), or empty for Home Assistant's country.
    region: str = Field(default="", max_length=2)


@router.put("/seasons/region")
def put_season_region(body: SeasonRegion, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """Where the house is: which country's built-in seasons it is offered."""
    try:
        return {"region": ctx.seasons.store.save_region(body.region)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

def _seasons(ctx: AppContext, day: date | None = None) -> dict[str, Any]:
    rows = ctx.seasons
    day = day or rows.day()
    return {
        "seasons": rows.store.seasons(),
        # Which country's built-in seasons are offered (PUT /seasons/region).
        "region": rows.store.region(),
        "plex": rows.store.plex_public(),
        # Who fills the TVs' other Plex rows: Homeframe from this Plex, or a publisher.
        "plex_rows": ctx.plex_rows.public() if getattr(ctx, "plex_rows", None) is not None
        else None,
        "library": rows.library_public(),
        # The request tiles' Overseerr/Seerr (set up in Connections → Overseerr).
        "requests": rows.requests.public() if rows.requests is not None
        else {"configured": False, "error": "", "checked_at": 0},
        "date": day.isoformat(),
        "preview": rows.preview(day),
    }


@router.get("/seasons")
def get_seasons(
    on: date | None = Query(default=None, alias="date"), ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    """The seasons, the Plex library's state, and what each season's row shows on a day (today)."""
    return _seasons(ctx, on)


class SeasonsEdit(BaseModel):
    seasons: list[dict[str, Any]] = Field(max_length=40)


@router.put("/seasons")
async def put_seasons(body: SeasonsEdit, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    try:
        ctx.seasons.store.save_seasons(body.seasons)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    # A title just suggested is looked up now, so the editor can say where it stands.
    await ctx.seasons.refresh_requests()
    await ctx.seasons.changed(tvs.push_all)
    return _seasons(ctx)


class PlexLink(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    # Omitted: keep the stored token; "": remove it.
    token: str | None = Field(default=None, max_length=512)


@router.put("/seasons/plex")
async def put_seasons_plex(
    body: PlexLink, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    """Save Plex's address and token, prove them, and read the library."""
    base_url = body.base_url.strip()
    if not base_url.startswith(("http://", "https://")):
        raise HTTPException(422, "The address starts with http:// (for example http://plex.example.lan:32400)")
    ctx.seasons.store.save_plex(base_url, token=body.token)
    try:
        server = await ctx.seasons.library.identity()
    except PlexError as exc:
        log.info("plex_link_failed", code=exc.code, error=str(exc))
        return {"ok": False, "error": said(exc.code), **_seasons(ctx)}
    scan = await ctx.seasons.refresh()
    await ctx.seasons.changed(tvs.push_all)
    return {"ok": scan["ok"], "error": scan["error"], "server": server, **_seasons(ctx)}


class PlexRowsChoice(BaseModel):
    source: str = Field(pattern="^(auto|homeframe|publisher)$")


@router.put("/seasons/plex-rows")
async def put_plex_rows_source(
    body: PlexRowsChoice, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    """Who fills the TVs' Plex rows: auto (Homeframe unless a publisher sends them),
    homeframe, or publisher (seasons/rows_source.py). The TVs follow now."""
    ctx.seasons.store.save_rows_source(body.source)
    ctx.plex_rows.kick(tvs.push_all)
    return _seasons(ctx)


@router.post("/seasons/refresh")
async def refresh_seasons(ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """Read the Plex library now instead of tonight (and look the suggested titles up again)."""
    scan = await ctx.seasons.refresh()
    await ctx.seasons.refresh_requests()
    await ctx.seasons.changed(tvs.push_all)
    return {"ok": scan["ok"], "error": scan["error"], **_seasons(ctx)}


@router.post("/seasons/requests")
async def refresh_season_requests(ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """Look the suggested titles and open requests up in Overseerr now (after its
    connection changed), without reading Plex again."""
    await ctx.seasons.refresh_requests()
    await ctx.seasons.changed(tvs.push_all)
    return _seasons(ctx)


@router.get("/seasons/search")
def search_seasons(
    q: str = Query(min_length=1, max_length=100), ctx: AppContext = Depends(get_context)
) -> list[dict[str, Any]]:
    """Titles in the library (as last read) to pin to a season or keep out of it."""
    return ctx.seasons.search(q)

