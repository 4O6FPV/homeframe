"""The pictures behind the panels: the same albums the TVs show.

Phase 5's window design puts a photograph behind every panel, and the house
already has one place those live — the TVs' albums (homeframe/tv: uploads, Immich
albums, the bundled set). A board's background of kind `album` names album ids
from there; this lists their photos and serves them, so a photo added for the
TVs is on the walls too.

Panels authenticate with their own token (require_viewer), never the TVs'.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from homeframe.auth.deps import require_viewer
from homeframe.pictures import library

router = APIRouter(prefix="/api/wallpapers", tags=["wallpapers"])

_ALBUM = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_REF = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_ASSET = re.compile(r"^[A-Za-z0-9-]{1,64}$")


@router.get("")
async def list_photos(
    albums: str = Query(..., max_length=1024),
    _who: object = Depends(require_viewer),
) -> dict:
    ids = [a.strip() for a in albums.split(",") if a.strip()]
    if not ids or any(not _ALBUM.match(a) for a in ids):
        raise HTTPException(422, "albums must be album ids, comma-separated")
    return {"photos": await library.album_items(ids)}


@router.get("/img/{kind}/{ref}")
async def photo(
    kind: str,
    ref: str,
    size: str = Query("hd"),
    _who: object = Depends(require_viewer),
):
    if not _REF.match(ref):
        raise HTTPException(404)
    path = await library.image_path(kind, ref, size)
    if not path:
        raise HTTPException(404)
    # Content-addressed by ref: a photo never changes under its id.
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800, immutable"})


@router.get("/video/{asset}")
async def clip(
    asset: str,
    _who: object = Depends(require_viewer),
):
    """A short Immich video clip for a Frame or a screensaver (#83): Immich's
    transcoded playback, kept in the picture cache (pictures/library.py
    `immich_clip`), with byte ranges so a screen's player can seek."""
    if not _ASSET.match(asset):
        raise HTTPException(404)
    path = await library.immich_clip(asset)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "public, max-age=604800, immutable"})
