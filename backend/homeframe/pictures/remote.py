"""Albums read from a link: an iCloud shared album, or a list of picture links.

For a household without Immich (or without anything but a phone), the two
easiest ways to get its photos onto the screens:

- **iCloud shared album** (`kind = "icloud"`, `source` = the album's public
  link): read through Apple's public web endpoints (standalone/icloud_album.py,
  which explains how and how fragile that is). The list is read again every
  `ALBUM_REFRESH` seconds.
- **Picture links** (`kind = "links"`, `source` = one https link per line):
  any pictures already on the web: a public folder, a blog, a NAS share.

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
    os.makedirs(cache_dir(), exist_ok=True)
    try:
        await asyncio.to_thread(_shrink, buffer.getvalue(), out)
    except Exception:  # noqa: BLE001 - not a picture this server can read
        log.info("remote_picture_unreadable")
        return None
    return out
