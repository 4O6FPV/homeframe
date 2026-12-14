"""The community gallery in the admin (Design → Gallery). Admin only, and only
while the `community_gallery` feature is on.

  GET  /api/gallery                  the published entries, read from the gallery's
                                     index (one static JSON file on the docs site)
  GET  /api/gallery/{id}/preview     an entry's picture, re-encoded here
  POST /api/gallery/{id}/stage       download the entry's file, check it against the
                                     index's checksum and with the importer's reader,
                                     and hold it for the usual review and install
                                     (api/packages.py, /api/packages/staged/...)
  POST /api/gallery/{id}/tile        a custom tile: download it, check it against the
                                     list, its fingerprint and the maintainers'
                                     signature, and say what it asks for; installs nothing
  POST /api/gallery/{id}/tile/install   the same checks again, then install exactly
                                     the fingerprint the admin reviewed

Custom tiles are code (docs/CUSTOM-TILES.md). The list is read only when an
admin opens the gallery, and a tile entry is listed only when the project's
signature on its claim (id, version, fingerprint) verifies against the keys in
this release (tiles/signing.py); entries that fail are counted (`unsigned`)
and never shown. The file is downloaded, its fingerprint computed here and
held to the claim before anyone sees what it asks for, and the admin installs
it with the fingerprint they saw: the gallery changing in between refuses the
install. The list's withdrawn tiles are kept for good at each read
(tiles/store.py `revoke`): such a tile is never served again, whatever its
origin.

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
from pydantic import BaseModel, Field

from homeframe.api.features import gates_of
from homeframe.api.packages import read_checked, stage_package
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.features import registry
from homeframe.packages.gallery import ID, IndexEntry, parse_index, parse_revoked
from homeframe.packages.reader import MAX_PACKAGE, PackageRefused, ThemePackage, reencode
from homeframe.packages.store import installed_of
from homeframe.tiles import package as tile_packages
from homeframe.tiles import signing
from homeframe.tiles.store import tiles_of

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
        #: The withdrawn tiles of the list last read (fingerprint -> why).
        self.revoked: dict[str, str] = {}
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
                self.revoked = parse_revoked(raw)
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


def signed(entry: IndexEntry) -> bool:
    """Whether a tile entry's claim carries the project's signature."""
    tile = entry.tile
    return tile is not None and signing.verify(
        entry.id, tile.version, tile.fingerprint, tile.key, tile.signature
    )


def _installed(ctx: AppContext, entry: IndexEntry) -> bool:
    """Whether something from this entry is installed here already."""
    if entry.kind == "tile":
        return bool(entry.tile) and any(
            p.hash == entry.tile.fingerprint for p in tiles_of(ctx).versions(entry.id)
        )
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
    store = tiles_of(ctx)
    newly = store.revoke(gallery.revoked) if gallery.revoked else []
    held = store.revocations()
    # A tile entry is shown only with the project's signature on what it
    # claims, and never once withdrawn.
    unsigned = sum(1 for e in found if e.kind == "tile" and not signed(e))
    found = [
        e for e in found
        if e.kind != "tile" or (signed(e) and e.tile is not None and e.tile.fingerprint not in held)
    ]
    deps = registry.load().dependencies
    return {
        "source": urlsplit(gallery.base).netloc,
        "page": urljoin(gallery.base, "./"),
        # The contributor guide beside the gallery's page (docs/SUBMIT-TO-GALLERY.md).
        "contribute": urljoin(gallery.base, "../SUBMIT-TO-GALLERY/"),
        "skipped": skipped,
        "unsigned": unsigned,
        "withdrawn": len(newly),
        "tiles_on": custom_tiles_on(ctx),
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
                "tile": _tile_facts(ctx, entry),
            }
            for entry in found
        ],
    }


def _tile_facts(ctx: AppContext, entry: IndexEntry) -> dict[str, Any] | None:
    """A tile entry's version and fingerprint, and the newest version of it
    installed here (so the gallery can say a newer reviewed one exists)."""
    if entry.kind != "tile" or entry.tile is None:
        return None
    versions = tiles_of(ctx).versions(entry.id)
    newest = versions[0].manifest.version if versions else None
    return {
        "version": entry.tile.version,
        "fingerprint": entry.tile.fingerprint,
        "installed_version": newest,
        "update": newest is not None
        and _version_key(entry.tile.version) > _version_key(newest),
    }


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def custom_tiles_on(ctx: AppContext) -> bool:
    from homeframe.api.custom_tiles import enabled  # noqa: PLC0415 - one way only

    return enabled(ctx)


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
    if entry.kind == "tile":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This is a custom tile. Open it from the gallery's list to review it.",
        )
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


# --- custom tiles ------------------------------------------------------------------

REFUSED = (
    "This tile doesn't match what the gallery's maintainers signed, so it wasn't opened "
    "and nothing was installed."
)


async def _checked_tile(request: Request, ctx: AppContext, entry_id: str) -> tuple[
    IndexEntry, tile_packages.TilePackage
]:
    """The entry's tile, downloaded and held to everything: the list's size
    and checksum, the importer's own reader, the signed id, version and
    fingerprint, and the list of withdrawn tiles. Any miss is a refusal."""
    from homeframe.api.custom_tiles import enabled  # noqa: PLC0415

    if not enabled(ctx):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Custom tiles are switched off. Switch them on under Features first.",
        )
    gallery = gallery_of(request)
    try:
        entry = await gallery.entry(entry_id)
        if entry.kind != "tile" or entry.tile is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That entry isn't a custom tile.")
        # Before anything is downloaded: the claim must carry the signature.
        if not signed(entry):
            log.warning("gallery_tile_unsigned", entry=entry.id)
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, REFUSED)
        blob = await gallery.package(entry)
    except GalleryUnavailable as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    try:
        package = tile_packages.read(blob)
    except tile_packages.PackageRefused as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    claim = entry.tile
    if (
        package.hash != claim.fingerprint
        or package.manifest.id != entry.id
        or package.manifest.version != claim.version
        # Once more on the file itself, not on what the list said about it.
        or not signing.verify(
            package.manifest.id, package.manifest.version, package.hash, claim.key,
            claim.signature,
        )
    ):
        log.warning("gallery_tile_mismatch", entry=entry.id)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, REFUSED)
    store = tiles_of(ctx)
    if gallery.revoked:
        store.revoke(gallery.revoked)
    if store.revoked(package.hash) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The community gallery withdrew this tile, so it can't be added.",
        )
    return entry, package


def _gallery_facts(entry: IndexEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "title": entry.title,
        "author": entry.author,
        "license": entry.license,
        "preview": f"/api/gallery/{entry.id}/preview",
        "preview_alt": entry.preview.alt,
        "reviewed": True,
    }


@router.post("/{entry_id}/tile")
async def review_tile(
    request: Request,
    entry_id: str = Path(pattern=ID),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    from homeframe.api.custom_tiles import describe  # noqa: PLC0415

    entry, package = await _checked_tile(request, ctx, entry_id)
    store = tiles_of(ctx)
    log.info("gallery_tile_reviewed", entry=entry.id, hash=package.hash)
    return {
        "tile": describe(package),
        "installed": store.get(package.manifest.id, package.hash) is not None,
        "other_versions": [
            {"version": other.manifest.version, "hash": other.hash}
            for other in store.versions(package.manifest.id)
            if other.hash != package.hash
        ],
        "gallery": _gallery_facts(entry),
    }


class TileInstall(BaseModel):
    #: The fingerprint the admin reviewed: anything else is refused.
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/{entry_id}/tile/install", status_code=status.HTTP_201_CREATED)
async def install_tile(
    body: TileInstall,
    request: Request,
    entry_id: str = Path(pattern=ID),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    from homeframe.api.custom_tiles import describe  # noqa: PLC0415

    entry, package = await _checked_tile(request, ctx, entry_id)
    if package.hash != body.fingerprint:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The gallery has changed this tile since you reviewed it. Review it again.",
        )
    store = tiles_of(ctx)
    try:
        new = store.install(package)
    except tile_packages.PackageRefused as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    assert entry.tile is not None
    store.keep_signature(package, {"key": entry.tile.key, "signature": entry.tile.signature})
    log.info("gallery_tile_installed", entry=entry.id, hash=package.hash, by=admin.id, new=new)
    return {"tile": describe(package), "new": new}
