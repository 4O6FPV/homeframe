"""Board changes as a proposal a person publishes (#71; docs/AUTOMATION-API.md,
"Board changes are proposals").

A key never changes a board. With the `boards` scope it can read what a
board's tiles could be (`get_tile_catalog`) and leave a proposal: add a tile,
remove one, move or resize one, bind one to something else. The proposal is
kept beside the board (models/board_proposal.py): the screens and the draft a
person is editing are not touched. The admin's board editor shows it, and a
person reviews, publishes or discards it there. No action publishes.

What may be proposed is what the admin itself offers for a room (the planner,
core/window_plan.py, through api/window.py), less anything that opens a door:
a lock, an alarm panel or a garage door is never offered and never accepted
(automation/safety.py's rule, for tiles). A proposal is checked by the board's
own validation (api/dashboards.py) before it is kept.

Kept small on purpose: one open proposal per board, six tiles, a few calls
per key every ten minutes.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.automation.boards import find_board
from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import BOARDS, READ
from homeframe.core import arrange as arrange_core
from homeframe.core import board_proposals as proposals
from homeframe.core.board_proposals import ProposalError, Working
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.board_proposal import (
    MAX_REASONS,
    MAX_TILES,
    REASON_LENGTH,
    BoardProposal,
    Content,
    ProposedBy,
)
from homeframe.models.dashboard import is_window_board, utcnow_iso
from homeframe.models.frame import FRAME_BOARD_ID
from homeframe.packages.schema import WIDGETS

#: Proposals per key: a conversation's worth, not a loop's.
PROPOSALS_PER_WINDOW = 30
PROPOSAL_WINDOW_SECONDS = 600.0
_limiter = RateLimiter(max_events=PROPOSALS_PER_WINDOW, window_seconds=PROPOSAL_WINDOW_SECONDS)

#: Never a tile an assistant proposes: what it is bound to opens a door.
_GUARDED_DOMAINS = ("lock", "alarm_control_panel")
_GUARDED_ROLES = ("garage",)

#: The kinds of tile: the role (a catalog key's part before the colon), the
#: tile's kind on the board, and what it is bound to.
_BINDS: dict[str, tuple[str, str]] = {
    "lights": ("light", "the room's light entities, together"),
    "blinds": ("cover", "the room's blinds, together"),
    "speaker": ("media", "a media_player entity"),
    "tv": ("media", "a media_player entity"),
    "player": ("media", "a media_player entity"),
    "climate": ("climate", "a climate entity"),
    "fan": ("fan", "a fan entity"),
    "timer": ("timer", "a timer entity"),
    "camera": ("camera", "one of the house's cameras, by its name"),
}
_WHAT = {**WIDGETS, "player": "Another speaker in the room"}

Size = Literal["s", "m", "l"]
Shape = Literal["phone", "tablet", "tv"]


def _shape() -> Any:
    return Field(
        default=None,
        description="A screen shape (phone, tablet or tv): change that shape's own layout of "
        "the board only, which starts as the board's own. Left out: the board's layout, which "
        "every shape without one of its own draws.",
    )


def _role(key: str) -> str:
    return key.split(":", 1)[0]


def _guarded(entity: Any) -> bool:
    """A lock, an alarm panel, or a cover that is a garage door by its name
    (one the planner knows for a garage door has the `garage` role)."""
    if not isinstance(entity, str):
        return False
    domain = entity.split(".", 1)[0]
    return domain in _GUARDED_DOMAINS or (domain == "cover" and "garage" in entity.lower())


def _proposable(candidate: dict[str, Any]) -> bool:
    key = str(candidate.get("key") or "")
    if _role(key) in _GUARDED_ROLES or _role(key) not in _BINDS:
        return False
    return not any(
        _guarded(entity) for entity in (candidate.get("entity"), *(candidate.get("entities") or []))
    )


def _board(ctx: Any, wanted: str) -> Any:
    """The board's draft: what a proposal is made against."""
    board = find_board(ctx, wanted)
    if board.id == FRAME_BOARD_ID or not is_window_board(board):
        raise ActionError(f"The board {board.name!r} has no tiles to arrange.", status=409)
    return board


def _board_rooms(ctx: Any, board_id: str) -> list[str]:
    """The rooms whose screens show it: the room's own board, or a screen in it."""
    rooms = [room.id for room in ctx.panels.list_rooms() if room.board_id == board_id]
    for panel in ctx.panels.list():
        if panel.room_id and panel.dashboard_id == board_id and panel.room_id not in rooms:
            rooms.append(panel.room_id)
    return rooms


def _room(ctx: Any, board_id: str, wanted: str) -> str:
    """The room whose tiles are meant: the one named (id or name), else the board's own."""
    name = wanted.strip()
    if not name:
        rooms = _board_rooms(ctx, board_id)
        if not rooms:
            raise ActionError(
                "This board is no room's own: name the room whose tiles you mean (get_rooms)."
            )
        return rooms[0]
    areas = ctx.registry.list_areas()
    for area in areas:
        if name in (area.area_id, area.name) or area.name.strip().lower() == name.lower():
            return area.area_id
    known = ", ".join(a.area_id for a in areas) or "none"
    raise ActionError(f"There is no room called {wanted!r}. The rooms: {known}.", status=404)


async def _candidates(ctx: Any, room_id: str) -> tuple[str, dict[str, Any]]:
    """The room's name and what the admin offers for it (api/window.py), by key."""
    from fastapi import HTTPException

    from homeframe.api.window import _inputs

    try:
        inputs = await _inputs(ctx, room_id)
    except HTTPException as exc:
        raise ActionError(str(exc.detail), status=exc.status_code) from exc
    return inputs["name"], {c.key: c for c in inputs["plan"]["_objects"]}


def _shown(ctx: Any, board: Any) -> Content:
    """What the screens show now: the published board, or the draft of one never published."""
    return proposals.content(ctx.dashboards.get_published(board.id) or board)


def _open(ctx: Any, board: Any) -> BoardProposal | None:
    """The proposal waiting on this board, unless the draft has moved on since."""
    found = ctx.dashboards.get_proposal(board.id)
    if found is None or proposals.outdated(found, board):
        return None
    return found


def _proposal_view(ctx: Any, board: Any, found: BoardProposal) -> dict[str, Any]:
    return {
        "status": "waiting for a person to review and publish it in the Homeframe admin",
        "reasons": found.reasons,
        "proposed_at": found.updated_at,
        "changes": proposals.diff(_shown(ctx, board), found),
        "tiles": proposals.layout(found),
    }


# --- reads ----------------------------------------------------------------------------


class LayoutBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")


@action(
    "get_board_layout", scope=READ, model=LayoutBody, title="Read a board's tiles and layout",
    description="""One board's tiles in the order its screens show them: each tile's key
    (`tile`, what the propose tools name it by), kind, label, what it is bound to, its size
    (s, m, l or auto), and whether it is pinned first or hidden; `shapes`, a phone's, tablet's
    or TV's own layout where the board has one. Also the proposal waiting on
    it, if an assistant has left one. Read this before proposing a change.""",
    write=False,
)
async def board_layout(ctx: Any, body: LayoutBody, caller: Caller) -> dict[str, Any]:
    board = _board(ctx, body.board)
    published = ctx.dashboards.get_published(board.id)
    draft = proposals.content(board)
    out: dict[str, Any] = {
        "board": board.id,
        "name": board.name,
        "rooms": _board_rooms(ctx, board.id),
        "published": published is not None,
        # A person's own edits not yet on the screens: a proposal builds on them.
        "unpublished_changes": published is not None
        and not proposals.same(draft, proposals.content(published)),
        "tiles": proposals.layout(draft),
        # A phone's, tablet's or TV's own layout, where the board has one: those
        # screens draw it in place of `tiles`' order and sizes.
        "shapes": {
            shape: proposals.layout(draft, shape)
            for shape in (draft.arrange.shapes if draft.arrange else {})
        },
        "limits": {"tiles": MAX_TILES, "sizes": ["s", "m", "l", "auto"]},
        "proposal": None,
    }
    found = _open(ctx, board)
    if found is not None:
        out["proposal"] = _proposal_view(ctx, board, found)
    return out


class CatalogBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    room: str = Field(default="", max_length=128,
                      description="A room's id or name; empty: the board's own room.")


@action(
    "get_tile_catalog", scope=BOARDS, model=CatalogBody, title="Read the tile catalog",
    description="""What a board's tiles can be: the kinds of tile and what each is bound to,
    the sizes, how many tiles a board holds, and the tiles available to add from a room (the
    board's own, or another room named), each with the key the propose tools take. Locks,
    alarms and garage doors are never offered.""",
    write=False,
)
async def tile_catalog(ctx: Any, body: CatalogBody, caller: Caller) -> dict[str, Any]:
    board = _board(ctx, body.board)
    room_id = _room(ctx, board.id, body.room)
    room_name, candidates = await _candidates(ctx, room_id)
    on_board = {row["tile"] for row in proposals.layout(proposals.content(board))}
    available = []
    for key, candidate in candidates.items():
        offered = candidate.to_dict()
        if not _proposable(offered):
            continue
        tile = candidate.tile()
        entry: dict[str, Any] = {"tile": key, "kind": candidate.kind, "label": candidate.label}
        for fact in ("entity", "camera"):
            if offered.get(fact):
                entry[fact] = offered[fact]
        members = offered.get("entities") or []
        if members:
            entry["entities"] = members[: proposals.MAX_MEMBERS]
            if len(members) > proposals.MAX_MEMBERS:
                entry["more_entities"] = len(members) - proposals.MAX_MEMBERS
        entry["on_board"] = arrange_core.tile_keys([tile])[0] in on_board
        available.append(entry)
    return {
        "board": board.id,
        "room": {"id": room_id, "name": room_name},
        "rooms": [{"id": a.area_id, "name": a.name} for a in ctx.registry.list_areas()],
        "kinds": [
            {"role": role, "kind": kind, "what": _WHAT.get(role, role), "bound_to": bound}
            for role, (kind, bound) in _BINDS.items()
        ],
        "options": {
            "label": "up to 64 characters",
            "size": ["s", "m", "l", "auto"],
            "position": "1 is first; pinned tiles always come before the others",
            "pinned": "true or false",
            "hidden": "true or false",
        },
        "limits": {"tiles": MAX_TILES},
        "available": available,
    }


# --- proposing --------------------------------------------------------------------------


def _reason() -> Any:
    return Field(
        min_length=3, max_length=REASON_LENGTH,
        description="One short sentence a person reads before publishing: why this change.",
    )


def _tile_ref(text: str) -> Any:
    return Field(min_length=1, max_length=200, description=text)


class AddTileBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    tile: str = _tile_ref("The tile to add: a `tile` from get_tile_catalog's `available`.")
    room: str = Field(default="", max_length=128,
                      description="The room whose catalog it is from; empty: the board's own.")
    label: str = Field(default="", max_length=64, description="Its name on the tile; empty: "
                       "the catalog's.")
    position: int | None = Field(default=None, ge=1, le=64,
                                 description="Where it goes, 1 first; left out: after the rest.")
    size: Size | None = Field(default=None, description="s, m or l; left out: the screen's fit.")
    reason: str = _reason()


class RemoveTileBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    tile: str = _tile_ref("The tile's key (`tile` in get_board_layout), or its label.")
    shape: Shape | None = Field(default=None, description="Only to remove a second showing "
                                "(a copy) from one shape's layout: phone, tablet or tv.")
    reason: str = _reason()


class MoveTileBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    tile: str = _tile_ref("The tile's key (`tile` in get_board_layout), or its label.")
    position: int | None = Field(default=None, ge=1, le=64,
                                 description="Its new place, 1 first; left out: where it is.")
    size: Literal["s", "m", "l", "auto"] | None = Field(
        default=None, description="s, m, l, or auto for the screen's own fit; left out: as it is.")
    pinned: bool | None = Field(default=None, description="Lead the board, before the others.")
    hidden: bool | None = Field(default=None, description="Keep it on the board but not shown.")
    shape: Shape | None = _shape()
    reason: str = _reason()


class CopyTileBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    tile: str = _tile_ref("The tile to show a second time: its key (`tile` in "
                          "get_board_layout) or its label.")
    position: int | None = Field(default=None, ge=1, le=64,
                                 description="Where the second one goes, 1 first; left out: "
                                 "right after the first.")
    size: Size | None = Field(default=None, description="s, m or l; left out: the screen's fit.")
    shape: Shape | None = _shape()
    reason: str = _reason()


class RebindTileBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    tile: str = _tile_ref("The tile to re-bind: its key (`tile` in get_board_layout) or label.")
    to: str = _tile_ref("What it should show instead: a `tile` of the same kind from "
                        "get_tile_catalog's `available`.")
    room: str = Field(default="", max_length=128,
                      description="The room whose catalog `to` is from; empty: the board's own.")
    label: str = Field(default="", max_length=64,
                       description="Its name on the tile; empty: the catalog's.")
    reason: str = _reason()


class WithdrawBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")


async def _offered(ctx: Any, board: Any, room: str, key: str, label: str) -> dict[str, Any]:
    """A catalog entry as the tile it would be."""
    room_id = _room(ctx, board.id, room)
    _name, candidates = await _candidates(ctx, room_id)
    candidate = candidates.get(key.strip())
    if candidate is None or not _proposable(candidate.to_dict()):
        raise ActionError(
            f"{key!r} is not a tile this room offers. Read get_tile_catalog for the ones it does."
        )
    return candidate.tile(label.strip() or None)


async def _new_errors(ctx: Any, board: Any, candidate: Any) -> list[str]:
    """What the board's own validation (api/dashboards.py) finds wrong with the
    changed board that was not already wrong with it: what was is the
    household's to fix, and a proposal may not add to it."""
    from homeframe.api.dashboards import _live_entity_ids, _validate

    live = await _live_entity_ids(ctx)

    def errors(of: Any) -> set[str]:
        found = _validate(ctx, board.id, of, live)
        return {issue.message for issue in found.issues if issue.severity == "error"}

    return sorted(errors(candidate) - errors(board))


async def _propose(
    ctx: Any, caller: Caller, board: Any, reason: str, work: Working
) -> dict[str, Any]:
    """Check the changed board as the admin's own save and publish would, and
    keep it as the board's one open proposal."""
    try:
        wanted = work.content()
        candidate = proposals.with_content(board, wanted)
    except ProposalError as exc:
        raise ActionError(str(exc)) from exc
    new = await _new_errors(ctx, board, candidate)
    if new:
        raise ActionError("Not proposed: " + "; ".join(new[:5]) + ".")
    draft = proposals.content(board)
    if wanted.tiles == draft.tiles and not proposals.diff(draft, wanted)["count"]:
        # Back to the board as it is: there is nothing left to review.
        ctx.dashboards.delete_proposal(board.id)
        return {"ok": True, "board": board.id, "proposal": None,
                "status": "Nothing to propose: the board is already like that."}
    existing = _open(ctx, board)
    request = caller.request
    client = str(request.headers.get("user-agent") or "") if request is not None else ""
    said = " ".join(reason.split())
    reasons = [r for r in (existing.reasons if existing else []) if r != said] + [said]
    saved = ctx.dashboards.save_proposal(
        BoardProposal(
            id=board.id,
            tiles=wanted.tiles,
            arrange=wanted.arrange,
            base=existing.base if existing else draft,
            reasons=reasons[-MAX_REASONS:],
            calls=(existing.calls + 1) if existing else 1,
            by=ProposedBy(key_id=caller.token.id, key=caller.token.name[:128], via=caller.via,
                          client=client[:80]),
            created_at=existing.created_at if existing else utcnow_iso(),
        )
    )
    return {"ok": True, "board": board.id, "proposal": _proposal_view(ctx, board, saved)}


def _start(
    ctx: Any, caller: Caller, wanted: str, shape: str | None = None
) -> tuple[Any, Working]:
    if not _limiter.check(caller.token.id):
        raise ActionError(
            "Too many board proposals from this key; wait a few minutes.", status=429
        )
    board = _board(ctx, wanted)
    existing = _open(ctx, board)
    try:
        return board, Working(existing or proposals.content(board), shape)
    except ProposalError as exc:
        raise ActionError(str(exc)) from exc


def _tile(work: Working, wanted: str) -> str:
    try:
        return proposals.find_tile(work.rows(), wanted)["tile"]
    except ProposalError as exc:
        raise ActionError(str(exc), status=404) from exc


_PROPOSAL = """It is a proposal: nothing changes on any screen until a person reviews and
publishes it in the Homeframe admin, and they may discard it. A board has one open proposal;
this adds to it. Say so to the person you are helping."""


@action(
    "propose_tile_add", scope=BOARDS, model=AddTileBody, title="Propose adding a tile",
    description=f"""Propose adding a tile to a board: one of get_tile_catalog's `available`
    tiles, with an optional label, place and size. A board holds six tiles. {_PROPOSAL}""",
    said="proposed adding a tile to a board", target=lambda b: b.board,
)
async def propose_add(ctx: Any, body: AddTileBody, caller: Caller) -> dict[str, Any]:
    board, work = _start(ctx, caller, body.board)
    tile = await _offered(ctx, board, body.room, body.tile, body.label)
    try:
        work.add(tile, position=body.position, size=body.size)
    except ProposalError as exc:
        raise ActionError(str(exc), status=409) from exc
    return await _propose(ctx, caller, board, body.reason, work)


@action(
    "propose_tile_remove", scope=BOARDS, model=RemoveTileBody, title="Propose removing a tile",
    description=f"""Propose taking a tile off a board. To keep it on the board but out of
    sight, propose hiding it instead (propose_tile_move with hidden). {_PROPOSAL}""",
    said="proposed removing a tile from a board", target=lambda b: b.board,
)
async def propose_remove(ctx: Any, body: RemoveTileBody, caller: Caller) -> dict[str, Any]:
    board, work = _start(ctx, caller, body.board, body.shape)
    key = _tile(work, body.tile)
    if body.shape is not None and key not in work.layer["copies"]:
        raise ActionError(
            "A tile comes off every screen shape at once. To keep it off one shape only, "
            "propose hiding it there (propose_tile_move with shape and hidden)."
        )
    try:
        work.remove(key)
    except ProposalError as exc:
        raise ActionError(str(exc), status=409) from exc
    return await _propose(ctx, caller, board, body.reason, work)


@action(
    "propose_tile_move", scope=BOARDS, model=MoveTileBody,
    title="Propose moving or resizing a tile",
    description=f"""Propose a tile's new place, size (s, m, l, or auto), or that it is pinned
    first or hidden. Give only what should change. With `shape` (phone, tablet or tv) it is
    that shape's own layout of the board that changes: a phone's or a TV's arrangement.
    {_PROPOSAL}""",
    said="proposed moving or resizing a tile on a board", target=lambda b: b.board,
)
async def propose_move(ctx: Any, body: MoveTileBody, caller: Caller) -> dict[str, Any]:
    if body.position is None and body.size is None and body.pinned is None \
            and body.hidden is None:
        raise ActionError("Say what should change: position, size, pinned or hidden.")
    board, work = _start(ctx, caller, body.board, body.shape)
    try:
        work.move(_tile(work, body.tile), position=body.position, size=body.size,
                  pinned=body.pinned, hidden=body.hidden)
    except ProposalError as exc:
        raise ActionError(str(exc), status=409) from exc
    return await _propose(ctx, caller, board, body.reason, work)


@action(
    "propose_tile_copy", scope=BOARDS, model=CopyTileBody,
    title="Propose showing a tile twice",
    description=f"""Propose that a tile shows a second time on a board (a copy: the same
    lights or camera in a second place or size), on the board's layout or one screen shape's.
    A board shows at most eight copies. {_PROPOSAL}""",
    said="proposed showing a tile twice on a board", target=lambda b: b.board,
)
async def propose_copy(ctx: Any, body: CopyTileBody, caller: Caller) -> dict[str, Any]:
    board, work = _start(ctx, caller, body.board, body.shape)
    try:
        work.copy(_tile(work, body.tile), position=body.position, size=body.size)
    except ProposalError as exc:
        raise ActionError(str(exc), status=409) from exc
    return await _propose(ctx, caller, board, body.reason, work)


@action(
    "propose_tile_rebind", scope=BOARDS, model=RebindTileBody,
    title="Propose re-binding a tile",
    description=f"""Propose that a tile shows something else of its own kind: another camera
    for a camera tile, another speaker for a media tile. `to` is one of get_tile_catalog's
    `available` tiles. It keeps its place and size. {_PROPOSAL}""",
    said="proposed re-binding a tile on a board", target=lambda b: b.board,
)
async def propose_rebind(ctx: Any, body: RebindTileBody, caller: Caller) -> dict[str, Any]:
    board, work = _start(ctx, caller, body.board)
    key = _tile(work, body.tile)
    tile = await _offered(ctx, board, body.room, body.to, body.label)
    try:
        work.rebind(key, tile)
    except ProposalError as exc:
        raise ActionError(str(exc), status=409) from exc
    return await _propose(ctx, caller, board, body.reason, work)


@action(
    "withdraw_board_proposal", scope=BOARDS, model=WithdrawBody,
    title="Withdraw a board proposal",
    description="""Take back the proposal waiting on a board, before a person has published
    it: the board stays exactly as it is. Use it to start over, or when the household changed
    its mind.""",
    said="withdrew a proposed board change", target=lambda b: b.board, idempotent=True,
)
async def withdraw(ctx: Any, body: WithdrawBody, caller: Caller) -> dict[str, Any]:
    board = _board(ctx, body.board)
    return {"ok": True, "board": board.id, "withdrawn": ctx.dashboards.delete_proposal(board.id)}
