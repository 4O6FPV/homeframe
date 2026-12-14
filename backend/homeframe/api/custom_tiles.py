"""Custom tiles (#42, docs/CUSTOM-TILES.md): installing them, and serving one
into its sandboxed frame.

  GET    /api/custom-tiles                       installed tiles, where each is used,
                                                 and what the screens' watchdogs said
  POST   /api/custom-tiles/inspect               a file (raw body): what it is and
                                                 everything it asks for; installs nothing
  POST   /api/custom-tiles                       install that file
  DELETE /api/custom-tiles/{id}                  remove a tile (`?hash=` one version);
                                                 refused while a board uses it
  GET    /api/custom-tiles/export/{id}/{hash}    the package as a file to share
  DELETE /api/custom-tiles/{id}/problems         forget what the watchdogs said
  GET    /api/custom-tiles/frame/{id}/{hash}     the tile's frame document, for a screen
  POST   /api/custom-tiles/report                a screen stopped a tile, and why

A tile only ever arrives as a file an admin chose, and is kept under its
content hash; a board runs exactly the hash it approved (no auto-update). The
whole feature is off until an admin switches it on (Features → Custom tiles).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import caller_of, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.features.gates import feature_on
from homeframe.models.dashboard import MAX_CUSTOM_TILES
from homeframe.tiles import frame
from homeframe.tiles import package as packages
from homeframe.tiles.manifest import API_VERSIONS, DATA, ID_PATTERN
from homeframe.tiles.package import PackageRefused, TilePackage
from homeframe.tiles.store import tiles_of

log = get_logger(__name__)

router = APIRouter(prefix="/api/custom-tiles", tags=["custom-tiles"])

FEATURE = "custom_tiles"
HASH = r"^[0-9a-f]{64}$"
#: Why a screen stops a tile (frontend/src/core/custom-tiles.js `REASONS`).
Reason = Literal["load", "unresponsive", "flood", "protocol", "navigation", "crash"]


def enabled(ctx: Any) -> bool:
    try:
        return feature_on(ctx, FEATURE)
    except Exception:  # noqa: BLE001 - unknown is off: this feature is opt-in
        log.exception("custom_tiles_switch_unreadable")
        return False


def require_on(ctx: AppContext = Depends(get_context)) -> None:
    if not enabled(ctx):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Custom tiles are switched off. Switch them on under Features first.",
        )


def describe(package: TilePackage) -> dict[str, Any]:
    """A package as the admin reviews it: what it is and everything it asks for."""
    return _out(package)


def _out(package: TilePackage) -> dict[str, Any]:
    manifest = package.manifest
    return {
        **manifest.to_json(),
        "hash": package.hash,
        "bytes": len(package.js) + len(package.css),
        # What each action may carry, for the admin's "what it asks for".
        "data": {
            action: sorted(DATA.get(action, {}))
            for slot in manifest.entities
            for action in slot.actions
        },
    }


def _used_by(ctx: AppContext) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Where each installed version is placed: drafts and published boards."""
    used: dict[tuple[str, str], list[dict[str, str]]] = {}
    seen: set[tuple[str, str, str]] = set()
    for board in (*ctx.dashboards.list_published(), *ctx.dashboards.list_drafts()):
        for placement in board.custom_tiles:
            key = (board.id, placement.tile, placement.hash)
            if key in seen:
                continue
            seen.add(key)
            used.setdefault((placement.tile, placement.hash), []).append(
                {"board": board.id, "name": board.name}
            )
    return used


@router.get("")
def list_tiles(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    store = tiles_of(ctx)
    used = _used_by(ctx)
    tiles = []
    for versions in store.list():
        newest = versions[0]
        tiles.append(
            {
                "id": newest.manifest.id,
                "name": newest.manifest.name,
                "versions": [
                    {
                        **_out(package),
                        "used_by": used.get((package.manifest.id, package.hash), []),
                        # Reviewed only while the gallery's signature on exactly
                        # this version verifies; anything else is "from a file".
                        "reviewed": store.reviewed(package),
                        "revoked": store.revoked(package.hash),
                    }
                    for package in versions
                ],
            }
        )
    return {
        "enabled": enabled(ctx),
        "api_versions": list(API_VERSIONS),
        "limits": {
            "js_bytes": packages.MAX_JS_BYTES,
            "css_bytes": packages.MAX_CSS_BYTES,
            "file_bytes": packages.MAX_ZIP_BYTES,
            "per_board": MAX_CUSTOM_TILES,
        },
        "tiles": tiles,
        "problems": store.problems(),
    }


async def _body(request: Request) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > packages.MAX_ZIP_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"This file is bigger than {packages.MAX_ZIP_BYTES // 1024} KB, "
                "the most a tile can be.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def _read(request: Request) -> TilePackage:
    try:
        return packages.read(await _body(request))
    except PackageRefused as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error


@router.post("/inspect")
async def inspect(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    package = await _read(request)
    store = tiles_of(ctx)
    others = store.versions(package.manifest.id)
    return {
        "tile": _out(package),
        "installed": store.get(package.manifest.id, package.hash) is not None,
        # A tile the gallery withdrew is not added again from a file either.
        "revoked": store.revoked(package.hash),
        # Other versions already here: an update is a new version beside them.
        "other_versions": [
            {"version": other.manifest.version, "hash": other.hash}
            for other in others
            if other.hash != package.hash
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def install(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
    _on: None = Depends(require_on),
) -> dict[str, Any]:
    package = await _read(request)
    try:
        new = tiles_of(ctx).install(package)
    except PackageRefused as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    log.info("custom_tile_install", tile=package.manifest.id, hash=package.hash, by=admin.id,
             new=new)
    return {"tile": _out(package), "new": new}


@router.delete("/{tile_id}")
def remove(
    tile_id: str = Path(pattern=ID_PATTERN, max_length=40),
    hash: str | None = None,  # noqa: A002 - the query's own word
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if hash is not None and not packages.re_hash(hash):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    boards = sorted(
        {
            row["name"]
            for (used_id, used_hash), rows in _used_by(ctx).items()
            if used_id == tile_id and (hash is None or used_hash == hash)
            for row in rows
        }
    )
    if boards:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This tile is on {', '.join(boards)}. Take it off the board first.",
        )
    if not tiles_of(ctx).remove(tile_id, hash):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    tiles_of(ctx).clear_problems(tile_id)
    return {"ok": True}


@router.delete("/{tile_id}/problems")
def clear_problems(
    tile_id: str = Path(pattern=ID_PATTERN, max_length=40),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    tiles_of(ctx).clear_problems(tile_id)
    return {"ok": True}


def _package(ctx: AppContext, tile_id: str, digest: str) -> TilePackage:
    package = tiles_of(ctx).get(tile_id, digest)
    if package is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    return package


@router.get("/export/{tile_id}/{digest}")
def export(
    tile_id: str = Path(pattern=ID_PATTERN, max_length=40),
    digest: str = Path(pattern=HASH),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> Response:
    package = _package(ctx, tile_id, digest)
    name = f"{tile_id}-{package.manifest.version}{packages.EXTENSION}"
    return Response(
        package.to_zip(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Homeframe-Tile-Hash": package.hash,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/frame/{tile_id}/{digest}")
def frame_document(
    tile_id: str = Path(pattern=ID_PATTERN, max_length=40),
    digest: str = Path(pattern=HASH),
    ctx: AppContext = Depends(get_context),
    _viewer: object = Depends(require_viewer),
) -> Response:
    """The tile, as the page of its sandboxed frame. The policy this response
    carries is the sandbox (tiles/frame.py): an opaque origin and no network,
    also when someone opens this address by hand."""
    if not enabled(ctx):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    document, policy = frame.document(_package(ctx, tile_id, digest))
    return Response(
        document, media_type="text/html; charset=utf-8", headers=frame.headers(policy)
    )


class Report(BaseModel):
    tile: str = Field(pattern=ID_PATTERN, max_length=40)
    hash: str = Field(pattern=HASH)
    board: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    reason: Reason


@router.post("/report")
def report(
    body: Report,
    ctx: AppContext = Depends(get_context),
    viewer: object = Depends(require_viewer),
) -> dict[str, Any]:
    """A screen's watchdog stopped a tile: kept for the admin's Custom tiles
    page. Only for a tile that is installed, on a board that has it, so this
    cannot be made to hold anything a screen makes up (nor, with made-up
    boards, to push the real reports off the end of the list)."""
    if not enabled(ctx) or tiles_of(ctx).get(body.tile, body.hash) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    if not any(row["board"] == body.board for row in _used_by(ctx).get((body.tile, body.hash), [])):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tile.")
    caller = caller_of(viewer)
    screen = caller
    if caller.startswith("panel:"):
        panel = ctx.panels.get(caller.partition(":")[2])
        screen = panel.name if panel is not None else caller
    elif isinstance(viewer, User):
        screen = f"{viewer.name}'s browser"
    tiles_of(ctx).report(
        tile_id=body.tile, digest=body.hash, reason=body.reason, board=body.board, screen=screen
    )
    log.warning("custom_tile_stopped", tile=body.tile, reason=body.reason, board=body.board,
                caller=caller)
    return {"ok": True}
