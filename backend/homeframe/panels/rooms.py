"""Rooms, and the board each one shows its screens."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import ValidationError

from homeframe.api.dashboards import require_window_board
from homeframe.core.errors import Conflict, Invalid, NotFound
from homeframe.models.panel import Room
from homeframe.pictures.rules import RoomPhotos
from homeframe.storage.json_store import Edit
from homeframe.tv import store as tv_db

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

# What `save` is told when the board was not sent: keep the room's own.
KEEP = object()


def save(
    ctx: AppContext,
    room_id: str,
    name: str,
    occupancy_sources: list[str],
    board_id: str | None | object = KEEP,
    *,
    floor: str | int | None | object = KEEP,
    cameras: list[str] | object = KEEP,
    photos: RoomPhotos | None | object = KEEP,
    main_screen: str | None | object = KEEP,
    edit: Edit | None = None,
) -> Room:
    """Create or rename a room. Left out (`KEEP`), the room keeps the board,
    floor and cameras it has — a rename must not drop them; None clears the
    board or the floor."""
    existing = ctx.panels.get_room(room_id)
    if board_id is KEEP:
        board_id = existing.board_id if existing else None
    if floor is KEEP:
        floor = existing.floor if existing else None
    if cameras is KEEP:
        cameras = list(existing.cameras) if existing else []
    if photos is KEEP:
        photos = existing.photos if existing else None
    elif isinstance(photos, RoomPhotos):
        if photos.same_as and (photos.same_as == room_id
                               or ctx.panels.get_room(photos.same_as) is None):
            raise Invalid("Choose another room to show the same photos as")
        if not photos.set:
            # Nothing chosen is no room photos: each screen shows its own.
            photos = None
    if main_screen is KEEP:
        main_screen = existing.main_screen if existing else None
    elif main_screen and main_screen not in {s["id"] for s in screens_in(ctx, room_id)}:
        raise Invalid("Choose one of this room's screens")
    if board_id and board_id != (existing.board_id if existing else None):
        # The same guard a screen's own pick has: a draft or a grid board on
        # a room would blank every screen that follows it.
        if ctx.dashboards.get_published(board_id) is None:
            raise Invalid(f"Board {board_id!r} has never been published. Publish it first.")
        require_window_board(ctx, board_id)
    try:
        room = Room(id=room_id, name=name, occupancy_sources=occupancy_sources,
                    board_id=board_id, floor=floor, cameras=cameras, photos=photos,
                    main_screen=main_screen or None)
    except ValidationError as exc:
        raise Invalid(exc.errors()[0].get("msg", "Invalid room")) from exc
    saved = ctx.panels.save_room(room, edit=edit)
    # The room's screens that follow it move now, not at their next reboot.
    ctx.presence.push()
    if (existing.photos if existing else None) != saved.photos:
        # Every Frame may follow this room, itself or through another (#122):
        # they fetch their photos again; the resting walls ask on their own.
        for panel in ctx.panels.list():
            if getattr(panel, "frame", None) is not None:
                ctx.directives.send(panel.id, {"type": "frame", "action": "photos"})
    # And where everyone is, which reads the room's sensors, floor and cameras.
    if ctx.where is not None:
        ctx.where.reload()
    return saved


def screens_in(ctx: AppContext, room_id: str) -> list[dict[str, str]]:
    """The room's screens voice can show things on (#241), as the room's main
    screen is picked from: its walls and tablets (a photo frame shows photos
    only), then its TVs as `tv:<id>`."""
    from homeframe.automation import targets

    walls = [{"id": p.id, "name": str(p.name or p.id)} for p in ctx.panels.list()
             if p.room_id == room_id and getattr(p, "frame", None) is None]
    tvs = [{"id": f"{targets.TV_SCREEN}{tv['id']}", "name": str(tv.get("name") or tv["id"])}
           for tv in targets.tv_rows() if tv.get("room") == room_id]
    return walls + tvs


def delete(ctx: AppContext, room_id: str, *, actor: str | None = None) -> str | None:
    if ctx.panels.get_room(room_id) is None:
        raise NotFound("Room not found")
    # A screen in a deleted room would keep a room nobody can pick or see.
    using = [panel.name for panel in ctx.panels.panels_in_room(room_id)]
    using += [row["name"] for row in tv_db.q("select name from tvs where room = ?", room_id)]
    if using:
        raise Conflict(
            f"{', '.join(using)} {'is' if len(using) == 1 else 'are'} in this room. Move "
            f"{'it' if len(using) == 1 else 'them'} first."
        )
    from homeframe.storage.trash import trash_of

    room = ctx.panels.get_room(room_id)
    kept = trash_of(ctx).keep("room", room_id, room.name if room else room_id, by=actor)
    ctx.panels.delete_room(room_id)
    ctx.audit.record(actor=actor or "admin", action="room.delete", target=room_id)
    return kept["id"] if kept else None
