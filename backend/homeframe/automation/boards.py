"""Boards: read them, send a screen to one, delete one (to the trash).

Sending a screen to a board is the rules engine's own `switch_dashboard`
directive (core/directives.py): it lasts until the screen's rules move it, it
reconnects, or the `seconds` asked for pass, when it goes back to the board
its own rules give it. Nothing about the screen's assignment changes.

Deleting is the admin's delete (api/dashboards.py): refused while anything
still uses the board, and kept in the trash for 30 days, so it is put back
from Settings → Activity. It needs the `delete` scope.
"""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, Field

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import DELETE, READ, SCREENS
from homeframe.automation.screens import rooms_field, screens_field
from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: A tile's settings worth telling a reader: what it is about, not how it looks.
_TILE_FACTS = ("title", "name", "label", "entity", "entity_id", "entities", "camera", "list")

# panel id -> the pending "go back" for a switch with `seconds`.
_returns: dict[str, asyncio.TimerHandle] = {}


def find_board(ctx: Any, wanted: str) -> Any:
    """A board by id or by name; its published copy (what screens show)."""
    key = wanted.strip()
    boards = ctx.dashboards.list_drafts()
    match = next((b for b in boards if b.id == key), None) or next(
        (b for b in boards if b.name.strip().lower() == key.lower()), None
    )
    if match is None:
        names = ", ".join(b.name for b in boards) or "none"
        raise ActionError(f"There is no board called {wanted!r}. The boards: {names}.", status=404)
    return match


def summary(ctx: Any, board: Any) -> dict[str, Any]:
    published = ctx.dashboards.get_published(board.id)
    return {
        "id": board.id,
        "name": board.name,
        "type": board.type,
        "published": published is not None,
        "pages": [{"id": page.id, "name": page.name} for page in board.pages],
        "screens": [p.id for p in ctx.panels.list() if p.dashboard_id == board.id],
        "rooms": [r.id for r in ctx.panels.list_rooms() if r.board_id == board.id],
    }


def _tile(widget: Any) -> dict[str, Any]:
    facts = {
        key: widget.config[key]
        for key in _TILE_FACTS
        if key in widget.config and isinstance(widget.config[key], str | list)
    }
    return {"id": widget.id, "type": widget.type, **facts}


def detail(ctx: Any, board: Any) -> dict[str, Any]:
    """A board's pages and tiles, as published (the draft when never published)."""
    shown = ctx.dashboards.get_published(board.id) or board
    out = summary(ctx, board)
    out["pages"] = [
        {"id": page.id, "name": page.name, "tiles": [_tile(w) for w in page.widgets]}
        for page in shown.pages
    ]
    return out


class BoardsBody(BaseModel):
    pass


@action(
    "get_boards", scope=READ, model=BoardsBody, title="List the boards",
    description="Every board: its id, name, pages, and the screens and rooms that show it.",
    write=False,
)
async def boards(ctx: Any, body: BoardsBody, caller: Caller) -> dict[str, Any]:
    return {"boards": [summary(ctx, b) for b in ctx.dashboards.list_drafts()]}


class BoardRef(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")


@action(
    "get_board", scope=READ, model=BoardRef, title="Read a board",
    description="One board's pages and the tiles on each (their type and what they show).",
    write=False,
)
async def board(ctx: Any, body: BoardRef, caller: Caller) -> dict[str, Any]:
    return detail(ctx, find_board(ctx, body.board))


class ShowBoardBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    page: str = Field(default="", max_length=64, description="One of its pages; empty: its first.")
    screens: list[str] = screens_field()
    rooms: list[str] = rooms_field()
    seconds: int = Field(default=0, ge=0, le=24 * 3600,
                         description="Go back to the screen's own board after this; 0: stay.")


def _go_back(ctx: Any, panel_id: str) -> None:
    _returns.pop(panel_id, None)
    panel = ctx.panels.get(panel_id)
    if panel is None:
        return
    resolved = ctx.presence.resolve_for_panel(panel)
    if resolved:
        ctx.presence.note_shown(panel_id, resolved)
        ctx.directives.reassign(panel_id, resolved)


@action(
    "show_board", scope=SCREENS, model=ShowBoardBody, title="Send screens to a board",
    description="""Switch wall screens and tablets (not TVs) to a board, now: named screens,
    or every screen in some rooms (rooms ["all"] for every screen). It stays until the
    screen's own rules move it, or for `seconds` when given. The screen's own board
    assignment does not change.""",
    said="sent screens to a board", target=lambda b: b.board,
)
async def show_board(ctx: Any, body: ShowBoardBody, caller: Caller) -> dict[str, Any]:
    board_record = find_board(ctx, body.board)
    published = ctx.dashboards.get_published(board_record.id)
    if published is None:
        raise ActionError(
            f"The board {board_record.name!r} has not been published yet.", status=409
        )
    page_id = None
    if body.page:
        page = next((p for p in published.pages if body.page in (p.id, p.name)), None)
        if page is None:
            raise ActionError(f"The board {board_record.name!r} has no page {body.page!r}.")
        page_id = page.id
    rooms = {r.strip().lower() for r in body.rooms if r.strip()}
    named = {s.strip() for s in body.screens if s.strip()}
    if not rooms and not named:
        raise ActionError('Name the screens or the rooms (rooms ["all"] for every screen).')
    panels = [
        p for p in ctx.panels.list()
        if p.id in named or "all" in rooms or (p.room_id or "").lower() in rooms
    ]
    unknown = named - {p.id for p in ctx.panels.list()}
    if unknown and not panels:
        raise ActionError(f"No wall screen or tablet is called {', '.join(sorted(unknown))}.",
                          status=404)
    loop = asyncio.get_running_loop()
    sent = []
    for panel in panels:
        ctx.presence.note_shown(panel.id, board_record.id)
        if ctx.directives.switch_dashboard(panel.id, board_record.id, page_id):
            sent.append(panel.id)
        pending = _returns.pop(panel.id, None)
        if pending is not None:
            pending.cancel()
        if body.seconds:
            _returns[panel.id] = loop.call_later(body.seconds, _go_back, ctx, panel.id)
    return {
        "ok": True, "board": board_record.id, "screens": [p.id for p in panels], "reached": sent,
    }


class DeleteBoardBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")


@action(
    "delete_board", scope=DELETE, model=DeleteBoardBody, title="Delete a board",
    description="""Delete a board. Refused while a screen, room, person or rule uses it. It
    is kept in Settings → Activity for 30 days, where a person can put it back. Only when
    the household has asked for exactly this board to go.""",
    destructive=True, said="deleted a board", target=lambda b: b.board,
)
async def delete_board(ctx: Any, body: DeleteBoardBody, caller: Caller) -> dict[str, Any]:
    from homeframe.api.dashboards import board_users
    from homeframe.storage.trash import trash_of

    board_record = find_board(ctx, body.board)
    using = board_users(ctx, board_record.id)
    if using:
        raise ActionError(f"Still used by {', '.join(using)}. Move those first.", status=409)
    kept = trash_of(ctx).keep("board", board_record.id, board_record.name, by=caller.actor)
    ctx.dashboards.delete(board_record.id)
    return {"ok": True, "board": board_record.id, "undo": kept["id"] if kept else None}
