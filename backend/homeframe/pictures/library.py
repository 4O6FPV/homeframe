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
        assets = [a for a in r.json().get("assets") or [] if a.get("type") == "IMAGE"]
        if assets:
            _note_shapes(assets)
            return [a["id"] for a in assets]
        return await _search_pages(c, headers, {"albumIds": [album_id]})


#: The most photos one search brings back: a Frame or a screensaver walks a
#: few thousand at most, and a library of fifty thousand favorites is a lot of
#: ids to hold for every screen's poll.
SEARCH_MOST = 5000


async def _search_pages(
    c: httpx.AsyncClient, headers: dict[str, str], filters: dict[str, Any]
) -> list[str]:
    """Photo ids from Immich's metadata search, a page at a time."""
    try:
        items = await _search_items(c, headers, {**filters, "type": "IMAGE"})
    except ImmichRefused:
        return []
    _note_shapes(items)
    return [a["id"] for a in items]


#: Immich 3.2.0 added a structured `filter` to its searches and marked the flat
#: fields beside it (`albumIds`, `personIds`, `type`, `isFavorite`, `takenAfter`,
#: `page`...) deprecated, to be removed in a later release (#115). A server is
#: asked the new way only when it says it is 3.2.0 or newer: an older one does
#: not refuse a field it does not know, it ignores it, and would answer with
#: the whole library.
FILTER_SINCE = (3, 2, 0)
VERSION_FRESH_SECONDS = 3600
#: How soon a server that did not say its version is asked again.
VERSION_RETRY_SECONDS = 60
# (server address, read at, version or None when it did not say)
_immich_version: tuple[str, float, tuple[int, int, int] | None] = ("", 0.0, None)


async def _filter_search(c: httpx.AsyncClient, headers: dict[str, str]) -> bool:
    """Whether this Immich takes the structured search filter (3.2.0 and newer).
    A server that does not say its version is asked the older way, which every
    release so far accepts."""
    global _immich_version
    url = immich_url()
    at, read, version = _immich_version
    fresh = VERSION_FRESH_SECONDS if version else VERSION_RETRY_SECONDS
    if at != url or time.time() - read >= fresh:
        version = None
        # A server that cannot be reached raises here, as the search would.
        r = await c.get(f"{url}/api/server/version", headers=headers)
        try:
            said = r.json() if r.status_code == 200 else None
        except ValueError:
            said = None
        parts = [said.get(k) for k in ("major", "minor", "patch")] if isinstance(said, dict) else []
        if parts and all(isinstance(n, int) and not isinstance(n, bool) for n in parts):
            version = (parts[0], parts[1], parts[2])
        _immich_version = (url, time.time(), version)
    return version is not None and version >= FILTER_SINCE


def search_filter(flat: dict[str, Any]) -> dict[str, Any]:
    """Homeframe's searches as Immich's structured filter (its `SearchFilter`):
    ids as `{"any": [...]}`, a type or a favorite as `{"eq": ...}`, dates as a
    range on `takenAt`. The older search left photos in the trash out by
    itself; the filter does not, so it is asked to (`trashedAt` is null)."""
    out: dict[str, Any] = {"trashedAt": {"eq": None}}
    taken: dict[str, Any] = {}
    for key, value in flat.items():
        if key in ("albumIds", "personIds"):
            out[key] = {"any": list(value)}
        elif key in ("type", "isFavorite"):
            out[key] = {"eq": value}
        elif key == "takenAfter":
            taken["gte"] = value
        elif key == "takenBefore":
            taken["lte"] = value
        else:  # a search this does not know how to say: never sent half-said
            raise NotImplementedError(f"no Immich search filter for {key}")
    if taken:
        out["takenAt"] = taken
    return out


async def _search_items(
    c: httpx.AsyncClient, headers: dict[str, str], filters: dict[str, Any], *,
    most: int = SEARCH_MOST, details: bool = True, size: int = 1000,
) -> list[dict[str, Any]]:
    """Assets from Immich's metadata search, a page at a time: with the
    structured filter and a cursor on Immich 3.2.0 and newer, with the flat
    fields and a page number before (the two cannot be mixed: Immich answers
    400). Raises `ImmichRefused` when Immich answers but not with a page."""
    out: list[dict[str, Any]] = []
    structured = await _filter_search(c, headers)
    # With each photo's EXIF and people: its shape for "Fit to this screen"
    # (pictures/shape.py), in the same answer (a fifth more bytes, no more calls).
    body: dict[str, Any] = {"size": size, "withExif": details, "withPeople": details}
    if structured:
        body["filter"] = search_filter(filters)
    else:
        body.update(filters, page=1)
    while len(out) < most:
        r = await c.post(f"{immich_url()}/api/search/metadata", headers=headers, json=body)
        if r.status_code != 200:
            if not out:
                raise ImmichRefused(r.status_code)
            break
        assets = r.json().get("assets") or {}
        out += [a for a in assets.get("items") or [] if isinstance(a, dict) and a.get("id")]
        if structured:
            cursor = assets.get("nextCursor")
            if not cursor:
                break
            body["cursor"] = str(cursor)
        else:
            page = assets.get("nextPage")
            if not page:
                break
            body["page"] = int(page)
    return out[:most]


class ImmichRefused(Exception):
    """Immich answered a search with something other than a page of results."""

    def __init__(self, status: int) -> None:
        super().__init__(f"it answered {status}")
        self.status = status


def _note_shapes(assets: list[dict[str, Any]], kind: str = "i") -> None:
    """Keep each Immich photo's shape (pictures/shape.py), read from the answer in hand."""
    from homeframe.pictures import focus, shape, tone

    try:
        cache = cache_dir()
        found = [(f"{kind}/{a['id']}", shape.from_immich(a)) for a in assets]
        # Edited in Immich since it was last read (cropped, turned: #122): its
        # crop point and tone were worked out from the picture as it was.
        edited = [ref for ref, new in found
                  if new and (old := shape.known(cache, ref)) is not None
                  and old.get("edit") != new.get("edit")]
        shape.remember(cache, found)
        if edited:
            focus.forget(cache, edited)
            tone.forget(cache, edited)
    except Exception:  # noqa: BLE001 - the photos still show; only their shape is unknown
        log.info("immich_shapes_not_kept")


# --- video clips (#83) ---------------------------------------------------------------

#: The longest clip a Frame or a screensaver plays: a photo frame shows a
#: moment, not a film. Longer clips are left out; the page stops any clip
#: here too (pages/frame-clips.js CLIP_MOST_SECONDS).
CLIP_MOST_SECONDS = 30
#: The largest transcoded clip fetched from Immich, and the most the clips
#: kept in the picture cache take together (the oldest go first).
CLIP_MOST_BYTES = 200 * 1024 * 1024
CLIP_CACHE_BYTES = 1024 * 1024 * 1024


def clip_ids(items: list[dict[str, Any]]) -> list[str]:
    """The ids of the clips short enough to play (`CLIP_MOST_SECONDS`)."""
    from homeframe.pictures import shape

    out = []
    for item in items:
        if item.get("type") != "VIDEO":
            continue
        seconds = shape.clip_seconds(item.get("duration"))
        if seconds and seconds <= CLIP_MOST_SECONDS:
            out.append(item["id"])
    return out


async def immich_clips(filters: dict[str, Any]) -> list[str]:
    """The short video clips Immich finds for `filters` (an album, the
    favorites, a person): `v/<id>` refs' ids. Empty when Immich is off or down."""
    if not (immich_url() and _immich_key()):
        return []
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            items = await _search_items(c, {"x-api-key": _immich_key()},
                                        {**filters, "type": "VIDEO"})
    except ImmichRefused as exc:
        log.info("immich_clips_refused", status=exc.status)
        return []
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _immich_down(_why(exc))
        return []
    _note_shapes(items, "v")
    return clip_ids(items)


def _clip_files() -> list[tuple[float, int, str]]:
    found = []
    try:
        names = os.listdir(cache_dir())
    except OSError:
        return []
    for name in names:
        if name.startswith("clip-") and not name.endswith(".tmp"):
            path = os.path.join(cache_dir(), name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            found.append((stat.st_mtime, stat.st_size, path))
    return sorted(found)


def _trim_clips(keep: str) -> None:
    """The oldest clips out of the cache until they fit `CLIP_CACHE_BYTES`."""
    files = _clip_files()
    total = sum(size for _, size, _ in files)
    for _, size, path in files:
        if total <= CLIP_CACHE_BYTES:
            break
        if path == keep:
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        total -= size


_CLIP_TYPES = {"video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}


def _cached_clip(asset_id: str) -> str | None:
    for ext in _CLIP_TYPES.values():
        try:
            path = inside(cache_dir(), f"clip-{os.path.basename(asset_id)}{ext}")
        except PathEscape:
            return None
        if os.path.exists(path):
            return path
    return None


async def immich_clip(asset_id: str) -> str | None:
    """Path of a cached copy of an Immich video clip as Immich plays it back:
    its transcoded rendition (`/video/playback`, H.264 by Immich's default
    policy), never the original file. Fetched once, kept in the picture cache
    (`CLIP_CACHE_BYTES` in all); None when Immich will not send it."""
    lock = _clip_locks.setdefault(asset_id, asyncio.Lock())
    async with lock:
        # One download however many screens ask for it at once.
        return await _fetch_clip(asset_id)


_clip_locks: dict[str, asyncio.Lock] = {}


async def _fetch_clip(asset_id: str) -> str | None:
    cached = _cached_clip(asset_id)
    if cached:
        try:
            os.utime(cached)  # recently shown: the last to be trimmed
        except OSError:
            pass
        return cached
    if not (immich_url() and _immich_key()):
        return None
    try:
        out_base = inside(cache_dir(), f"clip-{os.path.basename(asset_id)}")
    except PathEscape:
        return None
    os.makedirs(cache_dir(), exist_ok=True)
    tmp = f"{out_base}.{uuid.uuid4().hex[:6]}.tmp"
    out: str | None = None
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            async with c.stream("GET", f"{immich_url()}/api/assets/{asset_id}/video/playback",
                                headers={"x-api-key": _immich_key()}) as r:
                if r.status_code != 200:
                    if r.status_code in (401, 403) or r.status_code >= 500:
                        _immich_down(f"it answered {r.status_code}")
                    return None
                kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if kind not in _CLIP_TYPES:
                    log.info("immich_clip_not_playable", kind=kind)
                    return None
                size = 0
                with open(tmp, "wb") as fh:
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > CLIP_MOST_BYTES:
                            log.info("immich_clip_too_large")
                            return None
                        fh.write(chunk)
        out = out_base + _CLIP_TYPES[kind]
        os.replace(tmp, out)
    except httpx.HTTPError as exc:
        _immich_down(_why(exc))
        return None
    finally:
        if out is None and os.path.exists(tmp):
            os.remove(tmp)
    await asyncio.to_thread(_trim_clips, out)
    return out


# --- people left out (#83) -----------------------------------------------------------

#: How long a person's photos, as Immich found them, are trusted: a photo of
#: them tagged since is left out within this long.
PEOPLE_FRESH_SECONDS = 10 * 60
#: The most of one person's photos read: far more than a rotation walks, so
#: nobody is let through because they are in too many.
PEOPLE_MOST = 50_000
# person id -> (read at, asset ids)
_people_photos: dict[str, tuple[float, frozenset[str]]] = {}


async def _photos_of(c: httpx.AsyncClient, person_id: str) -> frozenset[str] | None:
    """Every asset Immich has of this person (photos and clips): its person
    search filter, read again when stale. None when Immich did not say and
    nothing was read before."""
    cached = _people_photos.get(person_id)
    if cached and time.time() - cached[0] < PEOPLE_FRESH_SECONDS:
        return cached[1]
    try:
        items = await _search_items(c, {"x-api-key": _immich_key()},
                                    {"personIds": [person_id]}, most=PEOPLE_MOST,
                                    details=False)
    except (ImmichRefused, httpx.HTTPError, ValueError, KeyError, TypeError,
            AttributeError) as exc:
        log.info("immich_person_unread", why=str(exc) or _why(exc))
        return cached[1] if cached else None
    found = frozenset(str(a["id"]) for a in items)
    _people_photos[person_id] = (time.time(), found)
    return found


async def leave_out(refs: list[str], person_ids: list[str] | tuple[str, ...]) -> list[str]:
    """`refs` without the Immich photos and clips of these people.

    Kept on the safe side: when Immich cannot say whose photos are whose (it
    is down, or refuses the search) and has never said, every Immich photo
    and clip is left out, not shown unchecked. Uploads, bundled and linked
    pictures are not Immich's to judge and stay."""
    people = [p for p in dict.fromkeys(person_ids) if p]
    if not people or not any(ref[:2] in ("i/", "v/") for ref in refs):
        return list(refs)
    hidden: set[str] = set()
    unknown = not (immich_url() and _immich_key())
    if not unknown:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                for person in people:
                    found = await _photos_of(c, person)
                    if found is None:
                        unknown = True
                        break
                    hidden |= found
        except httpx.HTTPError as exc:
            log.info("immich_people_unread", why=_why(exc))
            unknown = True
    if unknown:
        log.info("people_left_out_unchecked", people=len(people))
        return [ref for ref in refs if ref[:2] not in ("i/", "v/")]
    return [ref for ref in refs if ref[:2] not in ("i/", "v/") or ref[2:] not in hidden]


async def immich_search(filters: dict[str, Any]) -> list[str]:
    """Photos Immich finds for `filters` (favorites, a person): the albums of
    kind `immich_favorites` and `immich_person`. Empty when Immich is off or
    down, as with an album."""
    if not (immich_url() and _immich_key()):
        return []
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            found = await _search_pages(c, {"x-api-key": _immich_key()}, filters)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _immich_down(_why(exc))
        return []
    _immich_up()
    return found


async def immich_people() -> list[dict[str, Any]]:
    """The people Immich has named (not the hidden ones), for the admin's picker."""
    if not (immich_url() and _immich_key()):
        return []
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(f"{immich_url()}/api/people", headers={"x-api-key": _immich_key()},
                            params={"withHidden": "false"})
        if r.status_code != 200:
            _immich_down(f"it answered {r.status_code}")
            return []
        body = r.json()
        people = body.get("people", []) if isinstance(body, dict) else body
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _immich_down(_why(exc))
        return []
    _immich_up()
    return [
        {"id": p["id"], "name": p["name"]}
        for p in people
        if isinstance(p, dict) and p.get("id") and p.get("name") and not p.get("isHidden")
    ]


#: How long Immich's birthdays are trusted (they change about never).
BIRTHDAYS_FRESH_SECONDS = 3600
_birthdays: tuple[float, str, dict[str, str]] = (0.0, "", {})


async def immich_birthdays(today: datetime.date, leave_out_people: tuple[str, ...] = ()
                           ) -> dict[str, str]:
    """Asset id -> whose birthday it is today, for the people Immich has a
    birth date for and whose birthday is today (#122, pictures/rules.py).
    Empty on any other day, without Immich, or when it does not say."""
    from homeframe.pictures import rules

    global _birthdays
    if not (immich_url() and _immich_key()):
        return {}
    stamp = today.isoformat()
    if _birthdays[1] == stamp and time.time() - _birthdays[0] < BIRTHDAYS_FRESH_SECONDS:
        found = _birthdays[2]
    else:
        found = {}
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.get(f"{immich_url()}/api/people",
                                headers={"x-api-key": _immich_key()},
                                params={"withHidden": "false"})
                if r.status_code != 200:
                    return {}
                body = r.json()
                people = body.get("people", []) if isinstance(body, dict) else body
                for person in people:
                    if not (isinstance(person, dict) and person.get("id") and person.get("name")
                            and not person.get("isHidden")
                            and rules.birthday_today(person.get("birthDate"), today)):
                        continue
                    for asset in await _photos_of(c, str(person["id"])) or ():
                        found.setdefault(asset, f"{person['id']}|{person['name']}")
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.info("immich_birthdays_unread", why=_why(exc))
            return {}
        _birthdays = (time.time(), stamp, found)
    hidden = set(leave_out_people)
    return {asset: who.partition("|")[2] for asset, who in found.items()
            if who.partition("|")[0] not in hidden}


async def immich_photo_info(asset_id: str) -> dict[str, Any] | None:
    """When and where an Immich photo was taken, for a Frame's caption:
    `{"taken": "2024-07-04", "place": "Portland, Oregon"}` (either may be
    missing). Cached for the life of the server: a photo's date and place do
    not change. None when Immich cannot say."""
    if asset_id in _info_cache:
        return _info_cache[asset_id]
    if not (immich_url() and _immich_key()):
        return None
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{immich_url()}/api/assets/{asset_id}",
                            headers={"x-api-key": _immich_key()})
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    try:
        asset = r.json()
    except ValueError:
        return None
    exif = asset.get("exifInfo") or {}
    taken = _taken(asset)
    place = ", ".join(
        str(part) for part in (exif.get("city"), exif.get("state") or exif.get("country")) if part
    )
    info = {"taken": taken.date().isoformat() if taken else None, "place": place or None}
    if len(_info_cache) > 20_000:
        _info_cache.clear()
    _info_cache[asset_id] = info
    return info


_info_cache: dict[str, dict[str, Any]] = {}


def edit_mark(asset_id: str) -> str | None:
    """The mark of this photo's edit in Immich (pictures/shape.py `edit_mark`),
    as last read; None for a photo as it was taken."""
    from homeframe.pictures import shape

    for kind in ("i", "v"):
        mark = (shape.known(cache_dir(), f"{kind}/{asset_id}") or {}).get("edit")
        if mark:
            return str(mark)
    return None


async def immich_image(asset_id: str) -> str | None:
    """Path of a cached preview-size rendition of an Immich photo.

    A photo edited in Immich (a crop, a rotation: #122) is asked for as
    edited and kept under its edit's mark, so the screens show the picture as
    the household left it and a later edit is fetched again; one never edited
    is asked for exactly as before."""
    os.makedirs(cache_dir(), exist_ok=True)
    name = os.path.basename(asset_id)
    mark = edit_mark(name)
    try:
        path = inside(cache_dir(), f"immich-{name}.{mark}.jpg" if mark else f"immich-{name}.jpg")
    except PathEscape:
        return None
    if os.path.exists(path):
        return path
    if not (immich_url() and _immich_key()):
        return None
    params = {"size": "preview"}
    if mark:
        params["edited"] = "true"
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.get(
                f"{immich_url()}/api/assets/{asset_id}/thumbnail",
                params=params,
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
    tmp = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(r.content)
    os.replace(tmp, path)
    if mark:
        _drop_older_edits(name, keep=path)
    return path


def _drop_older_edits(name: str, *, keep: str) -> None:
    """The copies kept under this photo's earlier edits."""
    try:
        names = os.listdir(cache_dir())
    except OSError:
        return
    for other in names:
        if other.startswith(f"immich-{name}.") and other.endswith(".jpg"):
            path = os.path.join(cache_dir(), other)
            if path != keep and other != f"immich-{name}.jpg":
                try:
                    os.remove(path)
                except OSError:
                    pass


def picture_url(ref: str, size: str = "hd", shape: dict[str, Any] | None = None) -> str:
    """Where a screen fetches a picture (api/wallpapers.py). A photo edited
    in Immich carries its edit's mark, so the address changes with the edit
    (the answer is cached by the screens as never changing)."""
    url = f"/api/wallpapers/img/{ref}?size={size}"
    mark = (shape or {}).get("edit")
    return f"{url}&e={mark}" if mark else url


async def immich_add_to_album(album_id: str, asset_id: str) -> bool:
    """Put one photo in one Immich album (the admin's "Add to an album" in a
    Frame's suggestions, api/frames.py; never anything else). Adding only:
    nothing in Immich is changed or removed. True when Immich took it or it
    was there already."""
    if not (immich_url() and _immich_key()):
        return False
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.put(f"{immich_url()}/api/albums/{album_id}/assets",
                            headers={"x-api-key": _immich_key()}, json={"ids": [asset_id]})
    except httpx.HTTPError as exc:
        _immich_down(_why(exc))
        return False
    if r.status_code != 200:
        log.info("immich_album_add_refused", status=r.status_code)
        return False
    try:
        answers = r.json()
    except ValueError:
        return False
    return any(isinstance(a, dict) and (a.get("success") or a.get("error") == "duplicate")
               for a in answers if isinstance(answers, list))


async def immich_full_picture(asset_id: str) -> bytes | None:
    """An Immich photo at full size as a JPEG (Immich's own `fullsize`, made
    for a HEIC too; its preview when it has none), to keep in an upload album."""
    if not (immich_url() and _immich_key()):
        return None
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            for size in ("fullsize", "preview"):
                r = await c.get(f"{immich_url()}/api/assets/{asset_id}/thumbnail",
                                params={"size": size}, headers={"x-api-key": _immich_key()})
                if r.status_code == 200 and r.content:
                    return r.content
    except httpx.HTTPError as exc:
        _immich_down(_why(exc))
    return None


_memories: tuple[float, list[tuple[str, dict[str, Any]]]] = (0.0, [])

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
    from homeframe.pictures import captions

    return captions.words(captions.memory(taken, today))


def pick_memories(
    by_year: dict[int, list[dict[str, Any]]], today: datetime.date
) -> list[tuple[str, dict[str, Any]]]:
    """From each past year's photos near today's date: the nearest days first, one
    shot per burst, no screenshots, at most PER_YEAR a year; then the years taken in
    turn (newest first) so the show moves through them rather than one at a time."""
    from homeframe.pictures import captions

    chosen: dict[int, list[tuple[str, dict[str, Any]]]] = {}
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
        chosen[year] = [(f"i/{a['id']}", captions.memory(t, today)) for t, a in moments[:PER_YEAR]]
    out: list[tuple[str, dict[str, Any]]] = []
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
    try:
        return await _search_items(c, {"x-api-key": _immich_key()}, {
            "takenAfter": f"{(mid - datetime.timedelta(days=days)).isoformat()}T00:00:00.000Z",
            "takenBefore": f"{(mid + datetime.timedelta(days=days)).isoformat()}T23:59:59.999Z",
            "type": "IMAGE",
        }, most=250, details=False, size=250)
    except ImmichRefused:
        return []


async def immich_memories() -> list[tuple[str, dict[str, Any]]]:
    """Photos from around this date in past years, as (ref, what its caption
    says: pictures/captions.py) — e.g. ("i/<id>", {"kind": "near", "date":
    "2024-10-26", "years": 2}), "Oct 26, 2024 · 2 years ago" in English.
    Immich's own "On this day" is one calendar day and often a single photo; a
    week either side (three when that is thin) shows far more of the family.
    Cached for an hour; empty without Immich."""
    global _memories
    if time.time() - _memories[0] < 3600:
        return _memories[1]
    out: list[tuple[str, dict[str, Any]]] = []
    if immich_url() and _immich_key():
        today = datetime.date.today()
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                years = range(today.year - 1, OLDEST_YEAR - 1, -1)
                # Its version read once, before the years are asked side by side.
                await _filter_search(c, {"x-api-key": _immich_key()})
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


async def album_items(album_ids: list[str], *, videos: bool = False) -> list[str]:
    """Image refs for a TV: "u/<id>" uploads, "i/<asset>" Immich, "b/<file>" bundled.

    With `videos` (a Frame's or a screensaver's "Include videos", #83), an
    Immich album, the favorites and a person's photos bring their short
    clips too, as "v/<asset>" (pictures/library.py `immich_clip`)."""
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
            if videos:
                out += [f"v/{a}" for a in await immich_clips(
                    {"albumIds": [album["immich_album_id"]]})]
        elif album["kind"] in ("immich_favorites", "immich_person"):
            # Followed live like an album: a new favorite, or a new photo of
            # this person, is on the screens at the next poll.
            filters = ({"isFavorite": True} if album["kind"] == "immich_favorites"
                       else {"personIds": [album["immich_album_id"]]})
            found = await immich_search(filters)
            came_up_empty = came_up_empty or not found
            out += [f"i/{a}" for a in found]
            if videos:
                out += [f"v/{a}" for a in await immich_clips(filters)]
        elif album["kind"] in ("icloud", "links", "nextcloud"):
            # Read from elsewhere (pictures/remote.py): an iCloud shared album,
            # picture links, a Nextcloud folder.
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


#: The blurred fill behind a photo that does not crop to a Frame's shape: tiny
#: and softened here, so the screen only scales it up (a scaled-up 48-pixel
#: picture is already a blur) and never runs a blur filter of its own.
BLUR_WIDTH = 48


def blur_rendition(source: str, key: str) -> str:
    """`source` as a tiny, softened WebP for a blurred fill (made once)."""
    from PIL import ImageFilter

    out = inside(cache_dir(), f"blur-{os.path.basename(key)}.webp")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(source):
        return out
    os.makedirs(cache_dir(), exist_ok=True)
    with Image.open(source) as im:
        im.draft("RGB", (BLUR_WIDTH * 8, BLUR_WIDTH * 8))
        copy = ImageOps.exif_transpose(im).convert("RGB")
    copy.thumbnail((BLUR_WIDTH, BLUR_WIDTH))
    copy = copy.filter(ImageFilter.GaussianBlur(1.5))
    tmp = f"{out}.{uuid.uuid4().hex[:6]}.tmp"
    copy.save(tmp, "WEBP", quality=70)
    os.replace(tmp, out)
    return out


async def image_path(kind: str, ref: str, size: str) -> str | None:
    """The file to serve for a picture ref ("u" upload, "b" bundled, "i" Immich,
    fetched and cached), or None when there is none. One answer for the walls,
    the TVs and the admin. `size` "sd" is the hd picture at SD_WIDTH."""
    if kind in ("i", "v"):
        # A clip's picture is its poster: Immich's preview of the video.
        path = await immich_image(os.path.basename(ref))
    elif kind == "r":
        from homeframe.pictures import remote

        path = await remote.image_path(os.path.basename(ref))
    elif kind in ("u", "b"):
        path = image_path_sync(kind, ref, "hd" if size in ("sd", "blur") else size)
    else:
        return None
    if not (path and os.path.exists(path)):
        return None
    if size == "blur":
        try:
            return await asyncio.to_thread(blur_rendition, path, f"{kind}-{os.path.basename(ref)}")
        except (OSError, ValueError, Image.DecompressionBombError):
            log.warning("picture_blur_failed", kind=kind)
            return None
    if size == "sd":
        try:
            return await asyncio.to_thread(sd_rendition, path, f"{kind}-{os.path.basename(ref)}")
        except (OSError, ValueError, Image.DecompressionBombError):
            # Not a picture PIL can read (a bundled file of another kind): the
            # original still serves.
            log.warning("picture_sd_failed", kind=kind)
    return path
