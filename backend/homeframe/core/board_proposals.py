"""Board changes an assistant proposes (#71): the board as it reads it, the four
changes it may ask for, and what a proposal would change, in words a person
checks before publishing (models/board_proposal.py; the actions are
automation/board_drafts.py, the admin's side api/board_proposals.py).

A window board is two things here: the window's tiles (which lights, which
camera: generated per room, api/window.py) and the board's arrangement of them
(core/arrange.py: order, size, pin, hide). A proposal is both, whole, as the
assistant would like them. Nothing in this module saves a board.

The arrangement changed is the board's own, unless a change names a screen
shape (#239): then it is that phone's, tablet's or TV's own arrangement
(`arrange.shapes`), started from the board's when the shape had none of its
own. A shape a change does not name is carried along untouched: a tile added
shows there after the ones it has placed, as any new tile does. A tile shown
a second time (a copy, #149) is proposed the same way, on the board's own
arrangement or a shape's.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import ValidationError

from homeframe.core import arrange as arrange_core
from homeframe.models.board_proposal import MAX_TILES, BoardProposal, Content
from homeframe.models.dashboard import MAX_TILE_COPIES, Arrange, Dashboard

#: A tile's members told to a reader, at most.
MAX_MEMBERS = 8
_FACTS = ("entity", "camera", "tv_room", "page")


class ProposalError(ValueError):
    """A change that cannot be proposed, in words for the assistant."""


def _said(error: ValidationError) -> str:
    return str(error.errors()[0].get("msg", "not valid")).removeprefix("Value error, ")


# --- a board's content ----------------------------------------------------------


def window_config(board: Dashboard) -> dict[str, Any] | None:
    for page in board.pages:
        for widget in page.widgets:
            if widget.type == "window":
                return widget.config
    return None


def content(board: Dashboard) -> Content:
    """The board's tiles and arrangement: what a proposal may differ by."""
    config = window_config(board) or {}
    tiles = [copy.deepcopy(t) for t in config.get("tiles") or [] if isinstance(t, dict)]
    return Content.model_construct(tiles=tiles, arrange=board.arrange)


def same(a: Content, b: Content) -> bool:
    return a.tiles == b.tiles and _layer(a.arrange) == _layer(b.arrange)


def with_content(board: Dashboard, wanted: Content) -> Dashboard:
    """`board` with the proposal's tiles and arrangement, checked as any saved
    board is (the model's own validation)."""
    record = board.model_dump(mode="json")
    placed = False
    for page in record["pages"]:
        for widget in page["widgets"]:
            if widget["type"] == "window" and not placed:
                widget["config"] = {**widget["config"], "tiles": copy.deepcopy(wanted.tiles)}
                placed = True
    if not placed:
        raise ProposalError("This board has no tiles to change.")
    record["arrange"] = wanted.arrange.model_dump(mode="json") if wanted.arrange else None
    try:
        return Dashboard.model_validate(record)
    except ValidationError as exc:
        raise ProposalError(_said(exc)) from exc


def outdated(proposal: BoardProposal, draft: Dashboard) -> bool:
    """The draft has changed since the proposal was made, and not into it."""
    now = content(draft)
    return not same(now, proposal.base) and not same(now, proposal)


# --- the board as an assistant reads it -------------------------------------------


def _layer(arrange: Arrange | None) -> dict[str, Any] | None:
    """The arrangement as a plain record; one that says nothing is None."""
    if arrange is None:
        return None
    record = arrange.model_dump(mode="json")
    if not (record["order"] or record["tiles"] or record["copies"] or record["shapes"]):
        return None
    return record


def layer_of(arrange: Arrange | None, shape: str | None = None) -> dict[str, Any]:
    """The layer a screen of `shape` draws (the board's own for None)."""
    record = _layer(arrange) or {}
    if shape is None:
        return record
    return dict(arrange_core.resolve(record, shape) or {})


def layout(wanted: Content, shape: str | None = None) -> list[dict[str, Any]]:
    """Every tile in the order the board's own arrangement (or `shape`'s)
    gives it (pinned first), hidden ones included and marked. `tile` is its
    key: what the changes name it by."""
    layer = layer_of(wanted.arrange, shape)
    per = layer.get("tiles") or {}
    rank = {key: index for index, key in enumerate(layer.get("order") or [])}
    rows = []
    for index, (key, tile, copy_of) in enumerate(arrange_core.expand(wanted.tiles, layer)):
        own = per.get(key) or {}
        row: dict[str, Any] = {
            "tile": key,
            "kind": str(tile.get("kind") or "entity"),
            "label": str(tile.get("label") or ""),
        }
        for fact in _FACTS:
            if isinstance(tile.get(fact), str) and tile[fact]:
                row[fact] = tile[fact]
        members = [e for e in tile.get("entities") or [] if isinstance(e, str)]
        if members:
            row["entities"] = members[:MAX_MEMBERS]
            if len(members) > MAX_MEMBERS:
                row["more_entities"] = len(members) - MAX_MEMBERS
        row["size"] = own.get("size") if own.get("size") in arrange_core.SIZES else "auto"
        row["pinned"] = bool(own.get("pinned"))
        row["hidden"] = bool(own.get("hidden"))
        if copy_of is not None:
            row["copy_of"] = copy_of
        if own.get("when"):
            row["only_shows_when"] = True
        rows.append((0 if row["pinned"] else 1, rank.get(key, len(rank) + index), row))
    rows.sort(key=lambda item: (item[0], item[1]))
    out = []
    for position, (_, _, row) in enumerate(rows, start=1):
        out.append({"position": position, **row})
    return out


def find_tile(rows: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
    """A tile of the layout by its key, or by its label when one tile has it."""
    name = wanted.strip()
    for row in rows:
        if row["tile"] == name:
            return row
    named = [row for row in rows if row["label"].strip().lower() == name.lower() and name]
    if len(named) == 1:
        return named[0]
    listed = ", ".join(f"{row['tile']} ({row['label']})" for row in rows) or "none"
    raise ProposalError(f"This board has no tile {wanted!r}. Its tiles: {listed}.")


# --- the changes --------------------------------------------------------------------


class Working:
    """A proposal being built: the tiles and the arrangement, changed in place."""

    def __init__(self, start: Content, shape: str | None = None) -> None:
        self.tiles: list[dict[str, Any]] = copy.deepcopy(start.tiles)
        layer = _layer(start.arrange) or {}
        self.board: dict[str, Any] = {
            "order": list(layer.get("order") or []),
            "tiles": dict(layer.get("tiles") or {}),
            "copies": dict(layer.get("copies") or {}),
            "shapes": copy.deepcopy(dict(layer.get("shapes") or {})),
        }
        #: The screen shape the changes are for; None: the board's own.
        self.shape = shape
        if shape is not None and shape not in arrange_core.SHAPES:
            raise ProposalError(f"Not a screen shape: {shape!r}. The shapes: phone, tablet, tv.")

    @property
    def layer(self) -> dict[str, Any]:
        """The arrangement the changes go to: the board's, or the shape's own,
        begun as a copy of the board's (what that shape drew until now)."""
        if self.shape is None:
            return self.board
        shapes = self.board["shapes"]
        if self.shape not in shapes:
            shapes[self.shape] = {
                "order": list(self.board["order"]),
                "tiles": copy.deepcopy(self.board["tiles"]),
                "copies": dict(self.board["copies"]),
            }
        own = shapes[self.shape]
        for part in ("order", "tiles", "copies"):
            own.setdefault(part, [] if part == "order" else {})
        return own

    def content(self) -> Content:
        said = any(self.board[part] for part in ("order", "tiles", "copies", "shapes"))
        try:
            return Content(
                tiles=self.tiles, arrange=Arrange.model_validate(self.board) if said else None
            )
        except ValidationError as exc:
            raise ProposalError(_said(exc)) from exc

    def rows(self) -> list[dict[str, Any]]:
        return layout(self.content(), self.shape)

    # -- helpers

    def _own(self, key: str) -> dict[str, Any]:
        return dict(self.layer["tiles"].get(key) or {})

    def _place(self, key: str, position: int) -> None:
        keys = [row["tile"] for row in self.rows() if row["tile"] != key]
        keys.insert(max(0, min(position - 1, len(keys))), key)
        self.layer["order"] = keys

    def _style(
        self, key: str, *, size: str | None = None, pinned: bool | None = None,
        hidden: bool | None = None,
    ) -> None:
        own = self._own(key)
        if size is not None:
            own["size"] = None if size == "auto" else size
        if pinned is not None:
            own["pinned"] = pinned
        if hidden is not None:
            own["hidden"] = hidden
        if size is not None or pinned is not None or hidden is not None:
            self.layer["tiles"][key] = own

    def _forget(self, key: str) -> None:
        self.layer["order"] = [k for k in self.layer["order"] if k != key]
        self.layer["tiles"].pop(key, None)
        self.layer["copies"].pop(key, None)

    def _index(self, key: str) -> int:
        keys = arrange_core.tile_keys(self.tiles)
        if key not in keys:
            raise ProposalError(
                f"{key!r} is a second showing of another tile, not a tile of its own: "
                "it can be moved, resized or removed, not re-bound."
            )
        return keys.index(key)

    # -- the four changes

    def add(
        self, tile: dict[str, Any], *, position: int | None = None, size: str | None = None
    ) -> str:
        if len(self.tiles) >= MAX_TILES:
            raise ProposalError(
                f"A board holds {MAX_TILES} tiles and this one is full: "
                "propose removing one first."
            )
        before = set(arrange_core.tile_keys(self.tiles))
        self.tiles.append(copy.deepcopy(tile))
        key = arrange_core.tile_keys(self.tiles)[-1]
        if "#" in key and key.rsplit("#", 1)[0] in before:
            self.tiles.pop()
            raise ProposalError("That tile is already on the board.")
        if position is not None:
            self._place(key, position)
        self._style(key, size=size)
        return key

    def remove(self, key: str) -> None:
        if key in self.layer["copies"]:
            self._forget(key)
            return
        index = self._index(key)
        self.tiles.pop(index)
        for copy_key, source in list(self.layer["copies"].items()):
            if source == key:
                self._forget(copy_key)
        self._forget(key)

    def move(
        self, key: str, *, position: int | None = None, size: str | None = None,
        pinned: bool | None = None, hidden: bool | None = None,
    ) -> None:
        if position is not None:
            self._place(key, position)
        self._style(key, size=size, pinned=pinned, hidden=hidden)

    def copy(
        self, key: str, *, position: int | None = None, size: str | None = None
    ) -> str:
        """Show tile `key` a second time (#149), on the arrangement being changed."""
        if key in self.layer["copies"]:
            key = self.layer["copies"][key]
        self._index(key)
        if len(self.layer["copies"]) >= MAX_TILE_COPIES:
            raise ProposalError(f"A board shows at most {MAX_TILE_COPIES} tiles a second time.")
        taken = {row["tile"] for row in self.rows()} | set(self.layer["copies"])
        n = 2
        while f"{key}~{n}" in taken:
            n += 1
        made = f"{key}~{n}"
        self.layer["copies"][made] = key
        if position is not None:
            self._place(made, position)
        self._style(made, size=size)
        return made

    def rebind(self, key: str, tile: dict[str, Any]) -> str:
        index = self._index(key)
        old = self.tiles[index]
        if str(old.get("kind") or "entity") != str(tile.get("kind") or "entity"):
            raise ProposalError(
                f"{key!r} is a {old.get('kind')} tile and that is a {tile.get('kind')}: "
                "a tile is re-bound to another of its own kind. Remove it and add the other."
            )
        others = set(arrange_core.tile_keys(self.tiles[:index] + self.tiles[index + 1:]))
        self.tiles[index] = copy.deepcopy(tile)
        new = arrange_core.tile_keys(self.tiles)[index]
        if new != key and (new in others or "#" in new):
            self.tiles[index] = old
            raise ProposalError("That tile is already on the board.")
        if new != key:
            # Its place, size, pin and second showings go with it.
            self.layer["order"] = [new if k == key else k for k in self.layer["order"]]
            if key in self.layer["tiles"]:
                self.layer["tiles"][new] = self.layer["tiles"].pop(key)
            for copy_key, source in self.layer["copies"].items():
                if source == key:
                    self.layer["copies"][copy_key] = new
        return new


# --- what a proposal changes ----------------------------------------------------------


def _kept_order(before: list[str], after: list[str]) -> set[str]:
    """The most tiles that kept their order (a longest common subsequence):
    the rest are the ones that moved. Of two equal answers, the tile that
    jumped ahead is the one that moved."""
    rows, cols = len(before), len(after)
    best = [[0] * (cols + 1) for _ in range(rows + 1)]
    for i in range(rows - 1, -1, -1):
        for j in range(cols - 1, -1, -1):
            best[i][j] = (
                best[i + 1][j + 1] + 1 if before[i] == after[j]
                else max(best[i + 1][j], best[i][j + 1])
            )
    kept, i, j = set(), 0, 0
    while i < rows and j < cols:
        if before[i] == after[j]:
            kept.add(before[i])
            i, j = i + 1, j + 1
        elif best[i + 1][j] > best[i][j + 1]:
            i += 1
        else:
            j += 1
    return kept


def diff(before: Content, after: Content) -> dict[str, Any]:
    """What publishing `after` over `before` changes, by tile label: added,
    copied (shown a second time), removed, moved, resized, hidden, shown,
    pinned, unpinned; and for each screen shape whose own arrangement changes
    (`phone`, `tablet`, `tv`), the tiles that change there."""
    out = _diff(layout(before), layout(after))
    own = set(before.arrange.shapes if before.arrange else {}) | set(
        after.arrange.shapes if after.arrange else {}
    )
    for shape in arrange_core.SHAPES:
        # A shape with no layout of its own draws the board's: said above.
        if shape not in own:
            continue
        if layer_of(before.arrange, shape) == layer_of(after.arrange, shape):
            continue
        there = _diff(layout(before, shape), layout(after, shape))
        names = [
            item["tile"] if isinstance(item, dict) else item
            for kind, items in there.items() if isinstance(items, list) for item in items
            # A tile added to or taken off the board is so on every shape: said once.
            if kind not in ("added", "removed")
        ]
        if names:
            out[shape] = list(dict.fromkeys(names))
    out["count"] = sum(len(value) for value in out.values() if isinstance(value, list))
    return out


def _diff(was_rows: list[dict[str, Any]], now_rows: list[dict[str, Any]]) -> dict[str, Any]:
    was = {row["tile"]: row for row in was_rows}
    now = {row["tile"]: row for row in now_rows}

    def name(row: dict[str, Any]) -> str:
        return row["label"] or row["tile"]

    out: dict[str, Any] = {
        "added": [name(row) for key, row in now.items()
                  if key not in was and "copy_of" not in row],
        "copied": [name(row) for key, row in now.items() if key not in was and "copy_of" in row],
        "removed": [name(row) for key, row in was.items() if key not in now],
        "moved": [], "resized": [], "hidden": [], "shown": [], "pinned": [], "unpinned": [],
    }
    common_before = [key for key in was if key in now]
    common_after = [key for key in now if key in was]
    kept = _kept_order(common_before, common_after)
    out["moved"] = [name(now[key]) for key in common_after if key not in kept]
    for key in common_after:
        old, new = was[key], now[key]
        if old["size"] != new["size"]:
            out["resized"].append({"tile": name(new), "size": new["size"]})
        if old["hidden"] != new["hidden"]:
            out["hidden" if new["hidden"] else "shown"].append(name(new))
        if old["pinned"] != new["pinned"]:
            out["pinned" if new["pinned"] else "unpinned"].append(name(new))
    return out


# --- when a person publishes -----------------------------------------------------------


def close_if_published(ctx: Any, published: Dashboard, *, actor: str | None) -> bool:
    """A publish that carried the open proposal closes it, and the trail says a
    person published an assistant's change. Any other publish leaves it open."""
    proposal = ctx.dashboards.get_proposal(published.id)
    if proposal is None or not same(content(published), proposal):
        return False
    ctx.dashboards.delete_proposal(published.id)
    ctx.audit.record(
        actor=actor or "system", action="dashboard.proposal.publish", target=published.id,
        detail={"name": published.name, "key": proposal.by.key, "key_id": proposal.by.key_id,
                "via": proposal.by.via, "version": published.version},
    )
    return True
