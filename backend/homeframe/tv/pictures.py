"""Albums, their pictures, and custom app icons, as the admin manages them.

What the admin's TV routes (admin.py) do, without HTTP. The files themselves
are pictures/library.py's and icons.py's; this layer holds the rules around
them — what may be deleted, what a bad upload is called — and pushes every TV
its config again after a change they all show.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from homeframe.core.errors import Conflict, Invalid, NotFound, TooLarge
from homeframe.pictures import library
from homeframe.tv import icons, tvs
from homeframe.tv import store as db

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

# A phone's original HEIC/JPEG is a few MB; a panorama or a RAW export can be
# tens. Anything bigger is not a photo somebody meant to put on a wall.
MAX_PICTURE_BYTES = 60 * 1024 * 1024


def albums() -> list[dict[str, Any]]:
    out = [
        {
            "id": "bundled",
            "name": "Built-in",
            "kind": "bundled",
            "count": len(library.bundled()),
            "images": [f"b/{f}" for f in library.bundled()],
        }
    ]
    from homeframe.pictures import remote

    for a in db.q("select * from albums order by created"):
        if a["kind"] in remote.REMOTE_KINDS:
            # As last read (the admin's listing reads it first: tv/admin.py).
            keys = remote.cached_keys(a["id"])
            out.append({**a, "count": len(keys), "images": [f"r/{k}" for k in keys],
                        "error": remote.album_error(a["id"])})
            continue
        imgs = db.q("select id from images where album_id = ? order by created", a["id"])
        out.append({**a, "count": len(imgs), "images": [f"u/{i['id']}" for i in imgs]})
    return out


def new_album(name: str, kind: str, immich_album_id: str, source: str = "") -> str:
    """A new album. `source` is where an icloud or links album reads from
    (pictures/remote.py), checked here so a typo is said at once."""
    if kind == "icloud":
        from homeframe.standalone.icloud_album import AlbumError, token_from_link

        try:
            token_from_link(source)
        except AlbumError as exc:
            raise Invalid(str(exc)) from exc
    elif kind == "links":
        from homeframe.pictures.remote import parse_links

        if not parse_links(source):
            raise Invalid("Paste at least one picture link (https://…), one per line.")
        source = "\n".join(parse_links(source))
    elif kind == "nextcloud":
        from homeframe.pictures import remote
        from homeframe.standalone.caldav import valid_folder

        account, folder = remote.nextcloud_source(source)
        if remote._nextcloud_account(account) is None:  # noqa: SLF001
            raise Invalid("Pick a connected Nextcloud account.")
        if not valid_folder(folder):
            raise Invalid("Name the Nextcloud folder the photos are in, like Photos/Frame.")
        subfolders = remote.nextcloud_subfolders(source)
        source = f"{account}:{folder}" + (f"\n{remote.SUBFOLDERS}" if subfolders else "")
    aid = uuid.uuid4().hex[:10]
    db.x(
        "insert into albums (id, name, kind, immich_album_id, created, source)"
        " values (?,?,?,?,?,?)",
        aid,
        name,
        kind,
        immich_album_id,
        time.time(),
        source.strip(),
    )
    return aid


async def set_drawings(album_id: str, by: str) -> str:
    """Say whose drawings an album holds (#240, pictures/drawings.py), or
    with an empty name that it holds photos again. The name as kept."""
    from homeframe.pictures import drawings

    if not db.q("select id from albums where id = ?", album_id):
        raise NotFound("No such album")
    name = drawings.clean_name(by)
    db.x("update albums set drawings_by = ? where id = ?", name, album_id)
    await tvs.push_all()
    return name


def album_users(ctx: AppContext, album_id: str) -> list[str]:
    """Everything that shows this album, said the way the admin says it."""
    using = [f"the {s.name} screensaver" for s in ctx.screensavers.list() if album_id in s.albums]
    for row in db.q("select name, config from tvs"):
        cfg = json.loads(row["config"])
        parts = (cfg.get("wallpaper") or {}, cfg.get("screensaver") or {})
        if any(album_id in (part.get("albums") or []) for part in parts):
            using.append(f"the {row['name']} TV")
    for panel in ctx.panels.list():
        if getattr(panel, "frame", None) is not None and album_id in panel.frame.albums:
            using.append(f"the {panel.name} Frame")
    for board in ctx.dashboards.list_drafts():
        backgrounds = (board.background, board.background.night_variant)
        if any(b and b.kind == "album" and album_id in b.value.split(",") for b in backgrounds):
            using.append(f"the {board.name} board")
    return using


def delete_album(ctx: AppContext, album_id: str) -> None:
    if not db.q("select id from albums where id = ?", album_id):
        raise NotFound("No such album")
    using = album_users(ctx, album_id)
    if using:
        raise Conflict(f"Still shown by {', '.join(using)}. Take it off those first.")
    for i in db.q("select id from images where album_id = ?", album_id):
        library.delete_image(i["id"])
    db.x("delete from albums where id = ?", album_id)


async def save_pictures(
    album_id: str, files: list[tuple[str | None, Callable[[], Awaitable[bytes]]]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep each (filename, read) that is a picture this server can read, read one
    at a time; what was saved and what was skipped, and why."""
    if not db.q("select id from albums where id = ? and kind = 'upload'", album_id):
        raise NotFound("no such upload album")
    saved, skipped = [], []
    for filename, read in files:
        data = await read()
        if len(data) > MAX_PICTURE_BYTES:
            skipped.append({"name": filename, "reason": "larger than 60 MB"})
            continue
        try:
            # Decoding and two WebP encodes: seconds of CPU, off the event loop.
            saved.append(await asyncio.to_thread(library.save_upload, album_id, data))
        except library.NotAPicture:
            skipped.append({"name": filename, "reason": "not a picture this server can read"})
    if not saved and skipped:
        raise Invalid("; ".join(f"{s['name']}: {s['reason']}" for s in skipped))
    await tvs.push_all()
    return saved, skipped


def immich_status() -> dict[str, Any]:
    return {
        "configured": bool(library.immich_url() and library._immich_key()),
        "url": library.immich_url(),
    }


# -- icons -----------------------------------------------------------------------


async def save_icon(package: str, data: bytes) -> None:
    if len(data) > MAX_PICTURE_BYTES:
        raise TooLarge("Larger than 60 MB")
    try:
        await asyncio.to_thread(icons.save_icon, package, data)
    except library.NotAPicture as exc:
        raise Invalid("Not a picture this server can read") from exc
    await tvs.push_all()


def list_icons() -> dict[str, Any]:
    apps: dict[str, str] = {}
    for tv in db.q("select apps from tvs"):
        for a in json.loads(tv["apps"] or "[]"):
            apps.setdefault(a.get("package"), a.get("label") or a.get("package"))
    custom = [r["package"] for r in db.q("select package from icons")]
    return {
        "apps": [
            {"package": p, "label": label, "custom": p in custom}
            for p, label in sorted(apps.items(), key=lambda x: x[1].lower())
        ],
        "custom": custom,
    }


def icon_file(package: str) -> str | None:
    path = icons.icon_path(package)
    return path if path and os.path.exists(path) else None


async def delete_icon(package: str) -> None:
    path = icons.icon_path(package)
    try:
        if path:
            os.remove(path)
    except OSError:
        pass
    db.x("delete from icons where package = ?", package)
    await tvs.push_all()
