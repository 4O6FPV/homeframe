"""The community gallery in the admin (Design → Gallery). Admin only, and only
while the `community_gallery` feature is on.

  GET  /api/gallery                  the published entries, read from the gallery's
                                     index (one static JSON file on the docs site)
  GET  /api/gallery/{id}/preview     an entry's picture, re-encoded here
  POST /api/gallery/{id}/stage       download the entry's file, check it against the
                                     index's checksum and with the importer's reader,
                                     and hold it for the usual review and install
                                     (api/packages.py, /api/packages/staged/...)

The server asks, not the browser: the requests leave from the server with no
cookie, no query string, no referrer and a generic user agent, so nothing
identifies the house or its admin, and nothing the gallery serves reaches the
admin page without passing the same checks as a file chosen from disk. The
index is kept 10 minutes; pictures until the index changes. Every address is
the gallery's own base plus a path the index gives, checked against a
pattern, so the index cannot point the server anywhere else.

The base is the docs site's /gallery/ (`DEFAULT_URL`, filled at publish time
by scripts/set-owner.sh); `HOMEFRAME_GALLERY_URL` replaces it (a fork's own
gallery, the admin crawl's local copy).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status

from homeframe.api.features import gates_of
from homeframe.api.packages import read_checked, stage_package
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.features import registry
from homeframe.packages.gallery import ID, IndexEntry, parse_index
from homeframe.packages.reader import MAX_PACKAGE, PackageRefused, ThemePackage, reencode
from homeframe.packages.store import installed_of

log = get_logger(__name__)

router = APIRouter(prefix="/api/gallery", tags=["gallery"])

FEATURE = "community_gallery"
#: The published gallery: the docs site's /gallery/ folder.
DEFAULT_URL = "https://homeframe.github.io/homeframe/gallery/"
# Spelled in two pieces so scripts/set-owner.sh, which fills the line above,
# leaves this one alone.
_UNSET = "replace" + "_owner"
USER_AGENT = "Homeframe-gallery"
INDEX_TTL_S = 600
MAX_INDEX = 512 * 1024
MAX_PREVIEW = 1024 * 1024
TIMEOUT_S = 15

OFF = "The community gallery is off. Turn it on under Features to browse it."
UNREACHABLE = "Couldn't reach the gallery. Check this server's internet connection and try again."


class GalleryUnavailable(Exception):
    """The gallery could not be read; the message is for people."""


def base_url() -> str | None:
    """The gallery's address (ending in /), or None when this copy has none."""
    url = (getenv("GALLERY_URL") or DEFAULT_URL).strip()
    parts = urlsplit(url)
    if _UNSET in url.lower() or parts.scheme not in ("https", "http") or not parts.netloc:
        return None
    if parts.query or parts.fragment or parts.username or parts.password:
        return None
    return url if url.endswith("/") else f"{url}/"


class Gallery:
    """The gallery as this server last read it."""

    def __init__(self, base: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base = base
        self._transport = transport
        self._index: tuple[float, list[IndexEntry], int] | None = None
        self._previews: dict[str, tuple[str, bytes]] = {}
        self._lock = asyncio.Lock()

    def url(self, path: str) -> str:
        url = urljoin(self.base, path)
        # The index's paths are checked against a pattern already; this is the
        # second lock on the same door.
        if not url.startswith(self.base):
            raise GalleryUnavailable(UNREACHABLE)
        return url

    async def _get(self, path: str, limit: int) -> bytes:
        try:
            async with httpx.AsyncClient(
                timeout=TIMEOUT_S,
                transport=self._transport,
                follow_redirects=False,
                headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
            ) as client:
                async with client.stream("GET", self.url(path)) as response:
                    if response.status_code != 200:
                        raise GalleryUnavailable(UNREACHABLE)
                    declared = response.headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > limit:
                        raise GalleryUnavailable("The gallery sent more than it should have.")
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > limit:
                            raise GalleryUnavailable("The gallery sent more than it should have.")
                        chunks.append(chunk)
                    return b"".join(chunks)
        except httpx.HTTPError as error:
            log.info("gallery_unreachable", error=type(error).__name__)
            raise GalleryUnavailable(UNREACHABLE) from error

    async def entries(self, *, fresh: bool = False) -> tuple[list[IndexEntry], int]:
        async with self._lock:
            now = time.monotonic()
            if self._index and not fresh and now - self._index[0] < INDEX_TTL_S:
                return self._index[1], self._index[2]
            blob = await self._get("index.json", MAX_INDEX)
            try:
                raw = json.loads(blob.decode("utf-8"))
                entries, skipped = parse_index(raw)
            except (UnicodeDecodeError, ValueError, RecursionError) as error:
                log.info("gallery_index_refused", error=str(error)[:120])
                raise GalleryUnavailable(
                    "The gallery's list isn't one this Homeframe can read. "
                    "An update to Homeframe may be needed."
                ) from error
            if skipped:
                log.info("gallery_entries_skipped", count=skipped)
            self._index = (now, entries, skipped)
            return entries, skipped

    async def entry(self, entry_id: str) -> IndexEntry:
        entries, _skipped = await self.entries()
        for entry in entries:
            if entry.id == entry_id:
                return entry
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That entry isn't in the gallery any more.")

    async def preview(self, entry: IndexEntry) -> bytes:
        # Kept while the list it came from is: a new list may bring a new picture.
        key = f"{self._index[0] if self._index else 0}:{entry.preview.path}"
        held = self._previews.get(entry.id)
        if held and held[0] == key:
            return held[1]
        blob = await self._get(entry.preview.path, MAX_PREVIEW)
        try:
            picture = await asyncio.to_thread(reencode, blob, entry.preview.path)
        except PackageRefused as refusal:
            raise GalleryUnavailable(str(refusal)) from refusal
        if len(self._previews) > 200:
            self._previews.clear()
        self._previews[entry.id] = (key, picture)
        return picture

    async def package(self, entry: IndexEntry) -> bytes:
        blob = await self._get(entry.package.path, min(MAX_PACKAGE, entry.package.size))
        if (
            len(blob) != entry.package.size
            or hashlib.sha256(blob).hexdigest() != entry.package.sha256
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This file doesn't match the gallery's list, so nothing was installed. "
                "The gallery may be updating; try again in a few minutes.",
            )
        return blob


def gallery_of(request: Request) -> Gallery:
    base = base_url()
    if base is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "This copy of Homeframe has no gallery address."
        )
    held: Gallery | None = getattr(request.app.state, "gallery", None)
    if held is None or held.base != base:
        held = Gallery(base, getattr(request.app.state, "gallery_transport", None))
        request.app.state.gallery = held
    return held


def require_on(request: Request, ctx: AppContext = Depends(get_context)) -> None:
    feature = registry.load().features[FEATURE]
    if not gates_of(request, ctx).enabled(feature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, OFF)


def _demo_url(gallery: Gallery, entry: IndexEntry) -> str | None:
    query = entry.demo_query()
    if query is None:
        return None
    return f"{urljoin(gallery.base, '../demo/')}?{urlencode(query)}"


def _installed(ctx: AppContext, entry: IndexEntry) -> bool:
    """Whether something from this entry is installed here already."""
    if entry.kind == "theme":
        return any(origin.get("entry") == entry.id for origin in ctx.themes.origins().values())
    return any(
        (record.get("origin") or {}).get("entry") == entry.id
        for record in installed_of(ctx).records()
    )


@router.get("")
async def entries(
    request: Request,
    fresh: bool = False,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    gallery = gallery_of(request)
    try:
        found, skipped = await gallery.entries(fresh=fresh)
    except GalleryUnavailable as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    deps = registry.load().dependencies
    return {
        "source": urlsplit(gallery.base).netloc,
        "page": urljoin(gallery.base, "./"),
        # The contributor guide beside the gallery's page (docs/SUBMIT-TO-GALLERY.md).
        "contribute": urljoin(gallery.base, "../SUBMIT-TO-GALLERY/"),
        "skipped": skipped,
        "entries": [
            {
                "id": entry.id,
                "kind": entry.kind,
                "title": entry.title,
                "author": entry.author,
                "description": entry.description,
                "devices": list(entry.devices),
                "requires": [
                    {"id": need, "name": deps[need].name if need in deps else need}
                    for need in entry.requires
                ],
                "license": entry.license,
                "preview": f"/api/gallery/{entry.id}/preview",
                "preview_alt": entry.preview.alt,
                "preview_size": [entry.preview.width, entry.preview.height],
                "demo": _demo_url(gallery, entry),
                "based_on": entry.based_on,
                "based_on_name": _theme_name(ctx, entry.based_on),
                "download": gallery.url(entry.package.path),
                "sha256": entry.package.sha256,
                "installed": _installed(ctx, entry),
            }
            for entry in found
        ],
    }


def _theme_name(ctx: AppContext, theme_id: str | None) -> str | None:
    if not theme_id:
        return None
    theme = ctx.themes.get(theme_id)
    return theme.name if theme and ctx.themes.is_shipped(theme_id) else None


@router.get("/{entry_id}/preview")
async def preview(
    request: Request,
    entry_id: str = Path(pattern=ID),
    _admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> Response:
    gallery = gallery_of(request)
    try:
        entry = await gallery.entry(entry_id)
        picture = await gallery.preview(entry)
    except GalleryUnavailable as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    return Response(
        picture,
        media_type="image/webp",
        headers={
            "Cache-Control": "private, max-age=600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.post("/{entry_id}/stage")
async def stage(
    request: Request,
    entry_id: str = Path(pattern=ID),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    gallery = gallery_of(request)
    try:
        entry = await gallery.entry(entry_id)
        blob = await gallery.package(entry)
    except GalleryUnavailable as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    package = await read_checked(blob)
    if isinstance(package, ThemePackage) != (entry.kind == "theme"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This file isn't what the gallery says it is, so it wasn't opened.",
        )
    log.info("gallery_staged", entry=entry.id, kind=entry.kind)
    out = stage_package(
        ctx, package, f"{entry.id}.homeframe", admin, source="gallery", entry=entry.id
    )
    out["summary"]["gallery"] = {
        "id": entry.id,
        "title": entry.title,
        "author": entry.author,
        "license": entry.license,
        "preview": f"/api/gallery/{entry.id}/preview",
        "preview_alt": entry.preview.alt,
    }
    return out
