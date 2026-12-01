"""The house's picture library: albums of uploads (resized once), Immich albums, bundled defaults.

One library for every screen: the walls' backgrounds and rest, the TVs'
wallpapers and screensavers. (Moved from homeframe/tv/images.py, where it began as
the TV hub's album store.)


Uploads are stored as two WebP renditions: 3840 px ("4k") and 1920 px ("hd").
The TV asks for the size it needs; a small wall asks for "sd" (1280 px, made
from hd on first ask and cached). Immich assets are proxied (the TV never
sees the Immich key) and cached on disk. Ported from the Homeframe hub; the
directories resolve at call time (store.data_dir).
"""

from __future__ import annotations

import asyncio
import datetime
import io
import os
import shutil
import time
import uuid
from typing import Any

import httpx
from PIL import Image, ImageOps

from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.core.safepath import PathEscape, inside
from homeframe.tv import store as db

log = get_logger(__name__)

SIZES = {"4k": 3840, "hd": 1920}

#: A screen of 1280 px or less (the desk's Pi 3 at 1280x720) asks for "sd": the
#: hd rendition at this width, made on first ask and kept in the cache. A Pi 3
#: composites in software and decoded and scaled a 1920x1440 photo at every
#: wake from a dark rest: most of its 600 ms tap-to-first-frame (2026-11-27).
SD_WIDTH = 1280


def img_dir() -> str:
    return db.path("images")


def cache_dir() -> str:
    return db.path("cache")


def bundled_dir() -> str:
    return getenv("TV_BUNDLED") or db.path("bundled")


#: The sample scenes a new install starts with (scripts/make_sample_photos.py):
#: the built-in album shows them until the house puts its own pictures in the
#: bundled folder, so a resting screen is never plain dark on day one.
SAMPLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples")

_PICTURE_EXT = (".jpg", ".jpeg", ".webp", ".png")


def _pictures_in(folder: str) -> list[str]:
    try:
        return sorted(f for f in os.listdir(folder) if f.lower().endswith(_PICTURE_EXT))
    except OSError:
        return []


def bundled_source() -> str:
    """Where the built-in album's pictures come from: the house's own bundled
    folder when it has any, else the samples shipped with Homeframe."""
    own = bundled_dir()
    return own if _pictures_in(own) else SAMPLES_DIR


# The Immich connection (pictures/immich.py), bound at startup; tests and a
# bare TV app read nothing and get no Immich.
immich_config: Any = None


# Where the library says what Immich is doing (core/dependency_status.py),
# bound at startup; None in a bare TV app or a unit test.
status_board: Any = None
STATUS_KEY = "immich"


def _immich_down(why: str) -> None:
    """Immich is configured and did not answer: say so once, and carry on without it.

    An Immich that is off or moved used to raise httpx's ConnectError out of
    every caller: /api/photos/manifest and the wallpaper routes answered 500
    and a TV's whole config failed to build, taking its wallpapers with it."""
    log.info("immich_unavailable", why=why)
    if status_board is not None:
        status_board.report(
            STATUS_KEY, "degraded", f"Immich is not answering ({why}). Screens show "
            "the bundled pictures and uploads until it is back.",
            fix="Check that Immich is running and that its address and API key in "
            "Connections are right.", help="immich",
        )


def _immich_up() -> None:
    if status_board is not None:
        status_board.ok(STATUS_KEY, "Immich is answering.")


def note_probe(board: Any, result: dict[str, Any]) -> None:
    """A Connections test's answer ({"ok": ..., "error": ...}) as Immich's status."""
    if result.get("ok"):
        board.ok(STATUS_KEY, "Immich is answering.")
    else:
        board.report(STATUS_KEY, "degraded", str(result.get("error") or "Immich is not answering"),
                     fix="Check Immich's address and API key in Connections.", help="immich")


def _why(exc: Exception) -> str:
    return exc.__class__.__name__


def immich_url() -> str:
    return immich_config.url() if immich_config is not None else ""


def _immich_key() -> str:
    return immich_config.api_key() if immich_config is not None else ""


class NotAPicture(ValueError):
    """Bytes no image decoder recognizes (a video, a PDF, a HEIC without its codec)."""


def open_picture(data: bytes) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise NotAPicture(str(exc)) from exc
    return im


def save_upload(album_id: str, data: bytes) -> dict[str, Any]:
    """Store an uploaded photo as 4k and hd WebP, upright (EXIF), landscape-friendly.

    Seconds of CPU per photo: callers run it on a worker thread."""
    im = ImageOps.exif_transpose(open_picture(data)).convert("RGB")
    # Upright first, then nothing of the original's metadata goes on: a phone's
    # EXIF carries where the photo was taken (GPS), its XMP the same, and a
    # picture on a wall has no use for either. The WebP below is written from
    # pixels alone.
    im.info.clear()
    image_id = uuid.uuid4().hex[:16]
    os.makedirs(img_dir(), exist_ok=True)
    for name, width in SIZES.items():
        copy = im.copy()
        if copy.width > width:
            copy.thumbnail((width, width * 2), Image.LANCZOS)
        copy.save(os.path.join(img_dir(), f"{image_id}-{name}.webp"), "WEBP", quality=88, method=5)
    db.x(
        "insert into images (id, album_id, filename, width, height, created) values (?,?,?,?,?,?)",
        image_id,
        album_id,
        image_id,
        im.width,
        im.height,
        time.time(),
    )
    return {"id": image_id, "width": im.width, "height": im.height}


def copy_image(image_id: str, album_id: str) -> str:
    """The same picture again in another album (its own files, so either can be
    deleted alone); the new id."""
    row = (db.q("select * from images where id = ?", image_id) or [None])[0]
    if row is None:
        raise KeyError(image_id)
    copy_id = uuid.uuid4().hex[:16]
    for name in SIZES:
        shutil.copyfile(
            os.path.join(img_dir(), f"{image_id}-{name}.webp"),
            os.path.join(img_dir(), f"{copy_id}-{name}.webp"),
        )
    db.x(
        "insert into images (id, album_id, filename, width, height, created) values (?,?,?,?,?,?)",
        copy_id,
        album_id,
        copy_id,
        row["width"],
        row["height"],
        time.time(),
    )
    return copy_id


def delete_image(image_id: str) -> None:
    for name in SIZES:
        try:
            os.remove(inside(img_dir(), f"{image_id}-{name}.webp"))
        except (OSError, PathEscape):  # gone already, or not a picture's name
            pass
    db.x("delete from images where id = ?", image_id)


def bundled() -> list[str]:
    return _pictures_in(bundled_source())


async def immich_albums() -> list[dict[str, Any]]:
    if not (immich_url() and _immich_key()):
        return []
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"{immich_url()}/api/albums", headers={"x-api-key": _immich_key()})
        if r.status_code != 200:
            _immich_down(f"it answered {r.status_code}")
            return []
        albums = [
            {"id": a["id"], "name": a.get("albumName"), "count": a.get("assetCount", 0)}
            for a in r.json()
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        _immich_down(_why(exc))
        return []
    _immich_up()
    return albums


async def immich_assets(album_id: str) -> list[str]:
    """An album's photos. Immich 3 no longer lists them in GET /api/albums/{id}
    (that came back empty for a 29-photo album, so every Immich wallpaper album
    was blank): they come from metadata search filtered by album, a page at a
    time. The album response is still read first, for servers that include them."""
    if not (immich_url() and _immich_key()):
        return []
    try:
        found = await _album_assets(album_id)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _immich_down(_why(exc))
        return []
    if found is None:
        return []
    _immich_up()
    return found


async def _album_assets(album_id: str) -> list[str] | None:
    """None when Immich answered but not with the album (a 404 for a deleted one)."""
    headers = {"x-api-key": _immich_key()}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{immich_url()}/api/albums/{album_id}", headers=headers)
        if r.status_code in (401, 403) or r.status_code >= 500:
            _immich_down(f"it answered {r.status_code}")
            return None
        if r.status_code != 200:
            log.info("immich_album_missing", status=r.status_code)
            return None
        listed = [a["id"] for a in r.json().get("assets") or [] if a.get("type") == "IMAGE"]
        if listed:
            return listed
        out: list[str] = []
        page: int | str | None = 1
        while page and len(out) < 5000:
            body = {"albumIds": [album_id], "type": "IMAGE", "size": 1000, "page": int(page)}
            r = await c.post(f"{immich_url()}/api/search/metadata", headers=headers, json=body)
            if r.status_code != 200:
                break
            assets = r.json().get("assets") or {}
            out += [a["id"] for a in assets.get("items") or []]
            page = assets.get("nextPage")
        return out


async def immich_image(asset_id: str) -> str | None:
    """Path of a cached preview-size rendition of an Immich photo."""
    os.makedirs(cache_dir(), exist_ok=True)
    try:
        path = inside(cache_dir(), f"immich-{os.path.basename(asset_id)}.jpg")
    except PathEscape:
        return None
    if os.path.exists(path):
        return path
    if not (immich_url() and _immich_key()):
        return None
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.get(
                f"{immich_url()}/api/assets/{asset_id}/thumbnail",
                params={"size": "preview"},
                headers={"x-api-key": _immich_key()},
            )
    except httpx.HTTPError as exc:
        # The picture is skipped (a 404 to the screen), never a 500.
        _immich_down(_why(exc))
        return None
    if r.status_code != 200:
        if r.status_code in (401, 403) or r.status_code >= 500:
            _immich_down(f"it answered {r.status_code}")
        return None
    with open(path + ".tmp", "wb") as fh:
        fh.write(r.content)
    os.replace(path + ".tmp", path)
    return path


_memories: tuple[float, list[tuple[str, str]]] = (0.0, [])

#: How far either side of today's date a past year's photos count, and the wider
#: window used when that finds too few to be worth a slideshow.
NEAR_DAYS, WIDE_DAYS, ENOUGH = 7, 21, 24
#: Per year and in all, so one busy holiday does not fill the whole show.
PER_YEAR, MOST = 12, 72
#: Shots this close together are one moment (a burst); keep the first.
BURST_SECONDS = 10 * 60
OLDEST_YEAR = 2000


def _taken(asset: dict[str, Any]) -> datetime.datetime | None:
    raw = asset.get("localDateTime") or asset.get("fileCreatedAt") or ""
    try:
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def memory_caption(taken: datetime.datetime, today: datetime.date) -> str:
    """"On this day · 2021" for the same date; otherwise "Oct 26, 2024 · 2 years ago"."""
    years = today.year - taken.year
    if (taken.month, taken.day) == (today.month, today.day):
        return f"On this day · {taken.year}"
    ago = "last year" if years == 1 else f"{years} years ago"
    return f"{taken.strftime('%b')} {taken.day}, {taken.year} · {ago}"


def pick_memories(
    by_year: dict[int, list[dict[str, Any]]], today: datetime.date
) -> list[tuple[str, str]]:
    """From each past year's photos near today's date: the nearest days first, one
    shot per burst, no screenshots, at most PER_YEAR a year; then the years taken in
    turn (newest first) so the show moves through them rather than one at a time."""
    chosen: dict[int, list[tuple[str, str]]] = {}
    for year, assets in by_year.items():
        anchor = datetime.datetime(
            year, today.month, min(today.day, 28 if today.month == 2 else today.day)
        )
        dated = [(t, a) for a in assets if (t := _taken(a)) is not None
                 and a.get("type", "IMAGE") == "IMAGE"
                 # An iPhone saves a screenshot as PNG and a photo as HEIC/JPEG.
                 and not str(a.get("originalFileName", "")).lower().endswith(".png")]
        dated.sort(key=lambda pair: pair[0])
        moments: list[tuple[datetime.datetime, dict[str, Any]]] = []
        for taken, asset in dated:
            if moments and (taken - moments[-1][0]).total_seconds() < BURST_SECONDS:
                continue
            moments.append((taken, asset))
        moments.sort(key=lambda pair: abs((pair[0] - anchor).total_seconds()))
        chosen[year] = [(f"i/{a['id']}", memory_caption(t, today)) for t, a in moments[:PER_YEAR]]
    out: list[tuple[str, str]] = []
    years = sorted(chosen, reverse=True)
    for turn in range(PER_YEAR):
        for year in years:
            if turn < len(chosen[year]):
                out.append(chosen[year][turn])
    return out[:MOST]


async def _photos_near(
    c: httpx.AsyncClient, year: int, today: datetime.date, days: int
) -> list[dict[str, Any]]:
    try:
        mid = today.replace(year=year)
    except ValueError:  # 29 February in a year that has none
        mid = today.replace(year=year, day=28)
    body = {
        "takenAfter": f"{(mid - datetime.timedelta(days=days)).isoformat()}T00:00:00.000Z",
        "takenBefore": f"{(mid + datetime.timedelta(days=days)).isoformat()}T23:59:59.999Z",
        "type": "IMAGE",
        "size": 250,
    }
    r = await c.post(
        f"{immich_url()}/api/search/metadata", headers={"x-api-key": _immich_key()}, json=body
    )
    if r.status_code != 200:
        return []
    return list((r.json().get("assets") or {}).get("items") or [])


async def immich_memories() -> list[tuple[str, str]]:
    """Photos from around this date in past years, as (ref, caption) — e.g.
    ("i/<id>", "Oct 26, 2024 · 2 years ago"). Immich's own "On this day" is one
    calendar day and often a single photo; a week either side (three when that is
    thin) shows far more of the family. Cached for an hour; empty without Immich."""
    global _memories
    if time.time() - _memories[0] < 3600:
        return _memories[1]
    out: list[tuple[str, str]] = []
    if immich_url() and _immich_key():
        today = datetime.date.today()
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                years = range(today.year - 1, OLDEST_YEAR - 1, -1)
                for days in (NEAR_DAYS, WIDE_DAYS):
                    found = await asyncio.gather(*(_photos_near(c, y, today, days) for y in years))
                    out = pick_memories(
                        {y: f for y, f in zip(years, found, strict=True) if f}, today
                    )
                    if len(out) >= ENOUGH:
                        break
        except httpx.HTTPError as exc:
            _immich_down(_why(exc))
        except Exception:  # noqa: BLE001 - the screensaver works without memories
            log.debug("tv_immich_memories_failed")
    _memories = (time.time(), out)
    return out


async def album_items(album_ids: list[str]) -> list[str]:
    """Image refs for a TV: "u/<id>" uploads, "i/<asset>" Immich, "b/<file>" bundled."""
    out: list[str] = []
    came_up_empty = False
    for aid in album_ids:
        if aid == "bundled":
            out += [f"b/{f}" for f in bundled()]
            continue
        album = (db.q("select * from albums where id = ?", aid) or [None])[0]
        if not album:
            continue
        if album["kind"] == "immich":
            found = await immich_assets(album["immich_album_id"])
            came_up_empty = came_up_empty or not found
            out += [f"i/{a}" for a in found]
        elif album["kind"] in ("icloud", "links"):
            # Read from a link (pictures/remote.py): an iCloud shared album, picture links.
            from homeframe.pictures import remote

            out += [f"r/{key}" for key in await remote.album_keys(dict(album))]
        else:
            out += [
                f"u/{r['id']}"
                for r in db.q("select id from images where album_id = ? order by created", aid)
            ]
    if not out and came_up_empty and _immich_is_down():
        # Only Immich albums were chosen and Immich is down: the bundled pictures
        # rather than a black wall until it is back.
        out = [f"b/{f}" for f in bundled()]
    return out


def _immich_is_down() -> bool:
    current = status_board.get(STATUS_KEY) if status_board is not None else None
    return current is not None and current.state == "degraded"


def image_path_sync(kind: str, ref: str, size: str) -> str | None:
    """The file behind an upload ("u") or bundled ("b") ref, or None."""
    ref = os.path.basename(ref)
    try:
        if kind == "u":
            return inside(img_dir(), f"{ref}-{'4k' if size == '4k' else 'hd'}.webp")
        if kind == "b":
            return inside(bundled_source(), ref)
    except PathEscape:  # ".." and the like: no such picture
        return None
    return None


def sd_rendition(source: str, key: str) -> str:
    """`source` at most SD_WIDTH wide, as a cached WebP (made once; remade if
    the source is newer). Seconds of CPU at worst, so callers use a thread."""
    out = inside(cache_dir(), f"sd-{os.path.basename(key)}.webp")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(source):
        return out
    os.makedirs(cache_dir(), exist_ok=True)
    with Image.open(source) as im:
        im.load()
        copy = im.convert("RGB")
    if copy.width > SD_WIDTH:
        copy.thumbnail((SD_WIDTH, SD_WIDTH * 2), Image.LANCZOS)
    tmp = f"{out}.{uuid.uuid4().hex[:6]}.tmp"
    copy.save(tmp, "WEBP", quality=85, method=4)
    os.replace(tmp, out)
    return out


async def image_path(kind: str, ref: str, size: str) -> str | None:
    """The file to serve for a picture ref ("u" upload, "b" bundled, "i" Immich,
    fetched and cached), or None when there is none. One answer for the walls,
    the TVs and the admin. `size` "sd" is the hd picture at SD_WIDTH."""
    if kind == "i":
        path = await immich_image(os.path.basename(ref))
    elif kind == "r":
        from homeframe.pictures import remote

        path = await remote.image_path(os.path.basename(ref))
    elif kind in ("u", "b"):
        path = image_path_sync(kind, ref, "hd" if size == "sd" else size)
    else:
        return None
    if not (path and os.path.exists(path)):
        return None
    if size == "sd":
        try:
            return await asyncio.to_thread(sd_rendition, path, f"{kind}-{os.path.basename(ref)}")
        except (OSError, ValueError, Image.DecompressionBombError):
            # Not a picture PIL can read (a bundled file of another kind): the
            # original still serves.
            log.warning("picture_sd_failed", kind=kind)
    return path
