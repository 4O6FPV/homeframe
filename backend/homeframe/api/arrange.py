"""Arrange mode's helpers (#121): what the admin's rules can name, and a copy of a board.

  GET  /api/dashboards/{id}/arrange     the people and the rooms a tile's "only show
                                        when..." can name for this board: the house's
                                        people, the rooms whose screens show it and
                                        their occupancy sensors (Rooms → each room's
                                        "Someone is here"), and each person's room
                                        sensor (Where is everyone)
  POST /api/dashboards/{id}/duplicate   a copy of the board's draft, arrangement and
                                        all, as a new unpublished board

The arrangement itself is part of the board (`Dashboard.arrange`): it is saved,
published, versioned and rolled back through the same routes as everything else
about a board (api/dashboards.py), so nothing here writes it.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.dashboard import ENTITY_ID_RE, Dashboard

log = get_logger(__name__)

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])

_ROOM_SENSOR = re.compile(r"^sensor\.homeframe_[a-z0-9_]+_room$")


def _draft(ctx: AppContext, dashboard_id: str) -> Dashboard:
    board = ctx.dashboards.get_draft(dashboard_id)
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    return board


def _window(board: Dashboard) -> dict[str, Any]:
    for page in board.pages:
        for widget in page.widgets:
            if widget.type == "window":
                return widget.config or {}
    return {}


def _name(ctx: AppContext, entity_id: str) -> str:
    info = ctx.registry.get_entity(entity_id)
    if info is not None and info.name:
        return info.name
    return entity_id.split(".", 1)[-1].replace("_", " ").capitalize()


@router.get("/{dashboard_id}/arrange")
def arrange_context(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    board = _draft(ctx, dashboard_id)
    config = _window(board)
    people = [
        e for e in ((config.get("people") or {}).get("entities") or []) if isinstance(e, str)
    ]
    known = set(ctx.registry.snapshot.entities)
    for entity_id in sorted(known):
        if entity_id.startswith("person.") and entity_id not in people:
            people.append(entity_id)
    room_sensors = sorted(e for e in known if _ROOM_SENSOR.match(e))
    # The rooms whose screens show it: the room's own board, or a screen in it
    # pointed here.
    room_ids: list[str] = []
    for room in ctx.panels.list_rooms():
        if room.board_id == dashboard_id:
            room_ids.append(room.id)
    for panel in ctx.panels.list():
        if panel.room_id and panel.dashboard_id == dashboard_id and panel.room_id not in room_ids:
            room_ids.append(panel.room_id)
    rooms = []
    for room_id in room_ids:
        room = ctx.panels.get_room(room_id)
        if room is None:
            continue
        sensors = [e for e in room.occupancy_sources if ENTITY_ID_RE.match(e)]
        rooms.append(
            {
                "id": room.id,
                "name": room.name,
                "sensors": sensors + [e for e in room_sensors if e not in sensors],
            }
        )
    return {
        "people": [{"entity_id": e, "name": _name(ctx, e)} for e in people],
        "rooms": rooms,
    }


class DuplicateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)


def _free_id(ctx: AppContext, base: str) -> str:
    stem = re.sub(r"-copy(-\d+)?$", "", base)[:52]
    for n in range(1, 100):
        candidate = f"{stem}-copy" if n == 1 else f"{stem}-copy-{n}"
        if not ctx.dashboards.exists(candidate):
            return candidate
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail="Too many copies of this board"
    )


@router.post("/{dashboard_id}/duplicate")
def duplicate_board(
    dashboard_id: str,
    request: Request,
    body: DuplicateRequest | None = None,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """A copy of the board's draft — its settings, its tiles as they are now and
    its arrangement — under a new id, unpublished: a variant to try, or to give
    another screen, without touching what the room's screens show."""
    board = _draft(ctx, dashboard_id)
    saved = copy_board(ctx, board, body.name if body else None)
    ctx.audit.record(
        actor=admin.id,
        action="dashboard.duplicate",
        target=saved.id,
        detail={"from": dashboard_id},
        request=request,
    )
    return saved.to_record()


def copy_board(ctx: AppContext, board: Dashboard, name: str | None = None) -> Dashboard:
    """A copy of `board`'s draft under a new id, unpublished (also what an
    approved assistant's proposal makes, automation/access.py)."""
    new_id = _free_id(ctx, board.id)
    named = (name or f"{board.name} (copy)")[:128]
    copy = board.model_copy(
        update={"id": new_id, "name": named, "version": 1, "revision": 0, "presence_rules": []},
        deep=True,
    )
    saved = ctx.dashboards.save_draft(copy, preserve_version=False)
    log.info("dashboard_duplicated", source=board.id, board=new_id)
    return saved
