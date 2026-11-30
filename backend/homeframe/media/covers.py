"""Album and playlist covers, shrunk to the size a screen draws them.

Music providers hand out 600-640 px covers. Find music shows forty of them at
55-160 px, and the kitchen wall spent up to 90 ms of GPU time in one frame
decoding them all as the sheet filled (traced on the wall, 2026-10-29). The
screens ask for a cover at a width; this fetches it once, shrinks it, keeps it
on disk and serves the small copy from then on.

Only public addresses are fetched: the URL comes from whatever a provider
indexed, and a viewer must not be able to point the server at the house's own
network.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps

from homeframe.core.logging import get_logger

log = get_logger(__name__)

WIDTHS = (128, 256, 384, 512)
MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 6.0
_fetching: dict[str, asyncio.Lock] = {}


class CoverError(Exception):
    """The cover cannot be served (bad URL, private address, not an image)."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


def nearest_width(width: int) -> int:
    """The smallest stored width at least as wide as asked (bounded), so a few sizes
    cover every screen."""
    return next((w for w in WIDTHS if w >= width), WIDTHS[-1])


def _public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return bool(infos)


def _shrink(data: bytes, width: int) -> bytes:
    with Image.open(io.BytesIO(data)) as source:
        im = ImageOps.exif_transpose(source).convert("RGB")
        im.thumbnail((width, width), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=82, optimize=True)
        return out.getvalue()


async def _fetch(url: str) -> httpx.Response:
    """GET with redirects followed by hand, so every hop's host is checked as public."""
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
        for _ in range(4):
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise CoverError("not an http(s) image URL")
            if not await asyncio.to_thread(_public, parts.hostname):
                raise CoverError("not a public address")
            try:
                response = await client.get(url)
            except httpx.HTTPError as exc:
                raise CoverError(f"fetch failed: {exc.__class__.__name__}", 502) from exc
            if response.is_redirect and response.headers.get("location"):
                url = (
                    str(response.next_request.url)
                    if response.next_request
                    else response.headers["location"]
                )
                continue
            return response
    raise CoverError("too many redirects", 502)


async def cover(url: str, width: int, cache_dir: Path) -> bytes:
    """JPEG bytes of the cover at `url`, no wider or taller than `width` (rounded up
    to a stored size)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise CoverError("not an http(s) image URL")

    async def load() -> bytes:
        response = await _fetch(url)
        if response.status_code != 200:
            raise CoverError(f"upstream answered {response.status_code}", 502)
        if (
            not response.headers.get("content-type", "").startswith("image/")
            or len(response.content) > MAX_BYTES
        ):
            raise CoverError("not an image", 502)
        return response.content

    return await shrunk(url, width, cache_dir, load)


async def shrunk(
    key: str,
    width: int,
    cache_dir: Path,
    load: Callable[[], Awaitable[bytes]],
    widths: tuple[int, ...] = WIDTHS,
) -> bytes:
    """JPEG bytes of the picture `load()` returns, shrunk to fit `width` (rounded up
    to one of `widths`) and kept on disk under `key`: fetched and shrunk once, then
    served from the cache. Covers use it, and so do recipe pictures (api/mealie.py)."""
    width = next((w for w in widths if w >= width), widths[-1])
    digest = hashlib.sha256(key.encode()).hexdigest()
    path = cache_dir / f"{digest[:2]}/{digest}-{width}.jpg"
    if path.exists():
        return path.read_bytes()
    lock = _fetching.setdefault(f"{digest}-{width}", asyncio.Lock())
    async with lock:
        if path.exists():
            return path.read_bytes()
        try:
            small = await asyncio.to_thread(_shrink, await load(), width)
        except CoverError:
            raise
        except Exception as exc:  # noqa: BLE001 - any undecodable body is "not an image"
            raise CoverError("not a readable image", 502) from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_bytes(small)
        partial.replace(path)
    _fetching.pop(f"{digest}-{width}", None)
    return small
