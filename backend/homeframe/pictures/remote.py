"""Albums read from a link: an iCloud shared album, or a list of picture links.

For a household without Immich (or without anything but a phone), the two
easiest ways to get its photos onto the screens:

- **iCloud shared album** (`kind = "icloud"`, `source` = the album's public
  link): read through Apple's public web endpoints (standalone/icloud_album.py,
  which explains how and how fragile that is). The list is read again every
  `ALBUM_REFRESH` seconds.
- **Picture links** (`kind = "links"`, `source` = one https link per line):
  any pictures already on the web: a public folder, a blog, a NAS share.
- **A Nextcloud folder** (`kind = "nextcloud"`, `source` =
  `<account>:<folder>`, and a second line `subfolders` to read the folders
  inside it too, a few levels and folders at most, #239): the pictures in one
  folder of a Nextcloud account already connected for calendars (Connections,
  standalone/caldav.py), read over WebDAV with its app password. Listed with
  PROPFIND (`caldav.list_pictures`), each picture downloaded with the same
  guard as every DAV request (the home network allowed, the password never sent
  to another host). The index keeps only `nextcloud:<account>:<address>`; the
  password is looked up when a picture is fetched, so changing it in
  Connections needs nothing here. A picture that changes in Nextcloud has a new
  ETag, so a new key, and is fetched again.

Each picture is downloaded once, checked to be a picture this server can read
(pictures/library.py `open_picture`), resized to at most `MAX_SIDE` and kept in
the cache as WebP. Its ref is `r/<key>` (key: a hash of where it came from), so
the screens and TVs ask for it like any other picture, through
/api/wallpapers/img. When the album's link stops answering, what was already
downloaded keeps showing.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import time
import uuid
from typing import Any

import httpx
from PIL import Image

from homeframe.core.logging import get_logger
from homeframe.core.safepath import PathEscape, inside

log = get_logger(__name__)

ALBUM_REFRESH = 30 * 60.0
MAX_DOWNLOAD = 30 * 1024 * 1024
MAX_SIDE = 2560
MAX_LINKS = 500
TIMEOUT = 30.0
USER_AGENT = "Homeframe photo frame"
#: The album kinds read from somewhere else, listed and fetched here.
REMOTE_KINDS = ("icloud", "links", "nextcloud")
NEXTCLOUD = "nextcloud:"

#: The standalone hub (standalone/hub.py), bound at startup: a Nextcloud
#: album's account, app password and transport come from it.
hub: Any = None

# key -> where to download it; refreshed with each album read (iCloud's links expire).
_index: dict[str, str] = {}
# album id -> (read at, keys, error)
_albums: dict[str, tuple[float, list[str], str]] = {}
_locks: dict[str, asyncio.Lock] = {}


def cache_dir() -> str:
    from homeframe.pictures import library

    return library.cache_dir()


def key_for(where: str) -> str:
    return hashlib.sha256(where.encode()).hexdigest()[:20]


#: A nextcloud album's `source` with this as its second line reads the
#: folders inside its folder too (caldav.SUBFOLDER_LEVELS, MAX_FOLDERS).
SUBFOLDERS = "subfolders"


def nextcloud_source(source: str) -> tuple[str, str]:
    """(account id, folder) from a nextcloud album's `source`."""
    first = (source or "").strip().split("\n", 1)[0]
    account, _, folder = first.partition(":")
    return account.strip(), folder.strip().strip("/")


def nextcloud_subfolders(source: str) -> bool:
    """Whether a nextcloud album reads the folders inside its folder too."""
    return SUBFOLDERS in [line.strip() for line in (source or "").splitlines()[1:]]


def _nextcloud_account(account_id: str) -> tuple[Any, str] | None:
    """(the DavAccount, its app password), or None when it is not connected."""
    if hub is None:
        return None
    account = hub.config().dav_account(account_id)
    if account is None or account.provider != "nextcloud":
        return None
    return account, hub.store.dav_password(account.id)


async def _nextcloud_found(source: str) -> list[tuple[str, str]]:
    from homeframe.standalone import caldav

    account_id, folder = nextcloud_source(source)
    found = _nextcloud_account(account_id)
    if found is None:
        raise ValueError("That Nextcloud account is not connected any more.")
    account, password = found
    files = await caldav.list_pictures(account.server, account.username, password, folder,
                                       limit=MAX_LINKS, subfolders=nextcloud_subfolders(source),
                                       transport=hub._transport)
    return [(key_for(f"nextcloud:{account_id}:{f.url}:{f.etag}"),
             f"{NEXTCLOUD}{account_id}:{f.url}") for f in files]


def parse_links(text: str) -> list[str]:
    """The http(s) links in `text`, one per line, in order, without repeats."""
    out: list[str] = []
    for line in (text or "").splitlines():
        link = line.strip()
        if link.lower().startswith(("http://", "https://")) and " " not in link and link not in out:
            out.append(link[:2048])
        if len(out) >= MAX_LINKS:
            break
    return out


def _index_path() -> str:
    return os.path.join(cache_dir(), "remote-index.json")


def _load_index() -> None:
    if _index:
        return
    try:
        with open(_index_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            _index.update({str(k): str(v) for k, v in data.items()})
    except (OSError, ValueError):
        pass


def _save_index() -> None:
    os.makedirs(cache_dir(), exist_ok=True)
    tmp = f"{_index_path()}.{uuid.uuid4().hex[:6]}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(_index, handle)
    os.replace(tmp, _index_path())


async def album_keys(album: dict[str, Any], *, reader: Any = None) -> list[str]:
    """The picture keys of an icloud or links album (read again when stale)."""
    album_id = str(album["id"])
    cached = _albums.get(album_id)
    if cached and time.time() - cached[0] < ALBUM_REFRESH:
        return cached[1]
    lock = _locks.setdefault(album_id, asyncio.Lock())
    async with lock:
        cached = _albums.get(album_id)
        if cached and time.time() - cached[0] < ALBUM_REFRESH:
            return cached[1]
        _load_index()
        source = str(album.get("source") or "")
        try:
            if album.get("kind") == "icloud":
                from homeframe.standalone import icloud_album

                read = await (reader or icloud_album.read_album)(source)
                found = [(key_for(f"icloud:{p['guid']}:{p['checksum']}"), p["url"])
                         for p in read["photos"]]
            elif album.get("kind") == "nextcloud":
                found = await _nextcloud_found(source)
            else:
                found = [(key_for(link), link) for link in parse_links(source)]
        except Exception as exc:  # noqa: BLE001 - the album keeps what it had
            why = str(exc) or exc.__class__.__name__
            log.info("remote_album_unread", album=album_id, kind=album.get("kind"), why=why)
            keys = cached[1] if cached else []
            _albums[album_id] = (time.time() - ALBUM_REFRESH + 120, keys, why)
            return keys
        for key, url in found:
            _index[key] = url
        _save_index()
        keys = [key for key, _ in found]
        _albums[album_id] = (time.time(), keys, "")
        return keys


async def read_now(album: dict[str, Any], *, reader: Any = None) -> str:
    """Read the album again now, however fresh the last read is (the
    Integrations page's Test). Returns why it failed, or "". The pictures it
    had are kept either way."""
    album_id = str(album["id"])
    cached = _albums.get(album_id)
    if cached:
        _albums[album_id] = (0.0, cached[1], cached[2])
    await album_keys(album, reader=reader)
    return album_error(album_id)


async def link_answers(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Whether a picture link still answers: "" or why not. Asks for the
    picture and reads only the status, not the picture."""
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT},
            transport=transport,
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return f"answered {response.status_code}"
    except httpx.TimeoutException:
        return "timed out"
    except (httpx.HTTPError, ValueError) as exc:
        return f"could not reach: {exc.__class__.__name__}"
    return ""


def cached_keys(album_id: str) -> list[str]:
    cached = _albums.get(album_id)
    return list(cached[1]) if cached else []


def album_error(album_id: str) -> str:
    cached = _albums.get(album_id)
    return cached[2] if cached else ""


def forget(album_id: str) -> None:
    _albums.pop(album_id, None)


def _cached_file(key: str) -> str | None:
    try:
        return inside(cache_dir(), f"r-{os.path.basename(key)}.webp")
    except PathEscape:
        return None


def _shrink(data: bytes, out: str) -> None:
    from homeframe.pictures.library import open_picture

    with open_picture(data) as im:
        im = im.convert("RGB")
        if max(im.size) > MAX_SIDE:
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        tmp = f"{out}.{uuid.uuid4().hex[:6]}.tmp"
        im.save(tmp, "WEBP", quality=85, method=4)
    os.replace(tmp, out)


async def image_path(key: str, *, transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    """The cached file for picture `key`, downloading it the first time."""
    out = _cached_file(key)
    if out is None:
        return None
    if os.path.exists(out):
        return out
    _load_index()
    url = _index.get(key)
    if not url:
        return None
    if url.startswith(NEXTCLOUD):
        data = await _nextcloud_picture(url, transport)
        if data is None:
            return None
        return await _keep(data, out)
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT},
            transport=transport,
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    log.info("remote_picture_failed", status=response.status_code)
                    return None
                buffer = io.BytesIO()
                async for chunk in response.aiter_bytes():
                    buffer.write(chunk)
                    if buffer.tell() > MAX_DOWNLOAD:
                        log.info("remote_picture_too_large")
                        return None
    except httpx.HTTPError as exc:
        log.info("remote_picture_unreachable", error=exc.__class__.__name__)
        return None
    return await _keep(buffer.getvalue(), out)


async def _keep(data: bytes, out: str) -> str | None:
    os.makedirs(cache_dir(), exist_ok=True)
    try:
        await asyncio.to_thread(_shrink, data, out)
    except Exception:  # noqa: BLE001 - not a picture this server can read
        log.info("remote_picture_unreadable")
        return None
    return out


async def _nextcloud_picture(where: str, transport: httpx.AsyncBaseTransport | None
                             ) -> bytes | None:
    """A Nextcloud picture's bytes (at most MAX_DOWNLOAD), or None."""
    from homeframe.standalone import caldav, ics

    account_id, _, url = where.removeprefix(NEXTCLOUD).partition(":")
    found = _nextcloud_account(account_id)
    if found is None:
        log.info("remote_picture_failed", why="nextcloud account gone")
        return None
    account, password = found
    if not caldav.same_service(httpx.URL(account.server), httpx.URL(url)):
        # Never: the list holds every picture to the account's host.
        log.warning("remote_picture_failed", why="not the account's host")
        return None
    buffer = io.BytesIO()
    try:
        await caldav.fetch_file(url, account.username, password, buffer, limit=MAX_DOWNLOAD,
                                transport=transport or hub._transport)
    except ics.FeedError as exc:
        log.info("remote_picture_failed", why=exc.code)
        return None
    return buffer.getvalue()
