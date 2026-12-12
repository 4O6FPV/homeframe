"""Arrange mode (#121): a board's own arrangement, kept on top of its generated tiles.

A room's window board is generated (api/window.py `compose_board`, the starter
boards of core/starter.py): which tiles it has comes from Home Assistant and the
room's pick. How they sit is the household's: their order, which lead (pinned),
which are hidden, each one's size (small, medium, large) and when it shows
("only show when..."). That is a layer, `Dashboard.arrange`, stored beside the
generated tiles and never inside them, so regenerating the tiles (a new light in
the room, a starter board brought up to date) keeps it, and a board without one
is drawn exactly as before.

A layer names tiles by key (`tile_key`), not by position: the key survives a
regeneration that reorders, relabels or adds tiles. A key the board no longer
has is kept, dormant, and applies again if the tile comes back.

A tile can be shown twice (#149): the same camera small in the row all day and
large after dark. The second one is a copy, `arrange.copies` (its own key -> the
generated tile's key). It has its own place, size, pin and rule under its own
key and no content of its own: it is the generated tile again, so it is always
up to date with it, goes dormant when that tile leaves the board and comes back
with it. Hiding the original does not hide its copies.

One screen shape can have an arrangement of its own (#149): `arrange.shapes`
(`phone`, `tablet`, `tv`) holds a whole layer that a screen of that shape draws in place
of the board's (`resolve`). A shape without one draws the board's, exactly as
before. The server picks the layer for the screen asking (`shape_of`, the
panel socket's hello), so a screen only ever gets the one it draws.

The same rules run on the screens (frontend/src/core/arrange.js) and here, for
the e-ink pictures the server draws (eink/data.py). Both are tested against the
same cases (backend/tests/fixtures/arrange_cases.json), so a wall and an e-ink
display in one room never disagree about which tiles a rule shows.

Undecided is its own answer: a rule whose entity is missing or unavailable
neither shows nor hides its tile. A screen keeps what it showed (no flicker
while Home Assistant restarts); with nothing shown yet, and here, the tile
shows: a tile you did not expect is easier to notice than one that never comes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

SIZES = ("s", "m", "l")
#: The screen shapes that can have their own arrangement (`arrange.shapes`).
SHAPES = ("phone", "tablet", "tv")
_LAYER_KEYS = ("order", "tiles", "copies")
UNSURE = ("unavailable", "unknown", "")
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


# --- keys ---------------------------------------------------------------------


def _base_key(tile: Mapping[str, Any]) -> str:
    kind = str(tile.get("kind") or "entity")
    if kind == "light":
        # One lights tile per room, whichever light leads it (api/window.py `_matches`).
        return "light"
    if kind == "camera":
        return f"camera:{tile.get('camera') or tile.get('label') or ''}"
    entities = [e for e in (tile.get("entities") or []) if isinstance(e, str)]
    if kind == "cover" and len(entities) > 1:
        # The room's blinds together: their members may grow, the tile is the same.
        return "cover:group"
    ref = (
        tile.get("entity")
        or (entities[0] if entities else None)
        # A custom tile (#42) is its placement on the board, whatever its label.
        or tile.get("custom")
        or tile.get("page")
        or tile.get("tv_room")
        or tile.get("label")
        or ""
    )
    return f"{kind}:{ref}"


def tile_keys(tiles: Iterable[Mapping[str, Any]]) -> list[str]:
    """Each tile's key, in order; a second tile with the same key gets `#2`."""
    seen: dict[str, int] = {}
    out = []
    for tile in tiles:
        base = _base_key(tile)
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{base}#{seen[base]}")
    return out


def expand(
    tiles: list[dict[str, Any]], arrange: Mapping[str, Any] | None
) -> list[tuple[str, dict[str, Any], str | None]]:
    """The board's tiles with the layer's copies (#149), as (key, tile, the key
    it copies or None). A copy (`arrange.copies`: its own key -> a generated
    tile's key) is that tile again under its own key, right after it; several
    copies of one tile follow in the order of their keys. A copy whose tile the
    board does not have is dormant, and one whose key a generated tile already
    has is not drawn (the generated tile is that key)."""
    keys = tile_keys(tiles)
    taken = set(keys)
    by_source: dict[str, list[str]] = {}
    copies = (arrange or {}).get("copies") or {}
    for copy in sorted(k for k in copies if isinstance(k, str)):
        source = copies[copy]
        if isinstance(source, str) and copy not in taken:
            by_source.setdefault(source, []).append(copy)
    out: list[tuple[str, dict[str, Any], str | None]] = []
    for key, tile in zip(keys, tiles, strict=True):
        out.append((key, tile, None))
        out.extend((copy, tile, key) for copy in by_source.get(key, ()))
    return out


def has_layer(arrange: Mapping[str, Any] | None) -> bool:
    return bool(arrange) and bool(
        arrange.get("order") or arrange.get("tiles") or arrange.get("copies")
    )


# --- a shape's own layer --------------------------------------------------------


def shape_of(
    *, form: str | None = None, device_class: str | None = None, glass: str | None = None
) -> str | None:
    """Which shape a screen is, for `resolve`: `phone` (the Homeframe app on a
    phone, a board made for a phone-sized screen, or any board on a phone-sized
    glass: a wall's board opened in a phone's browser, #240), `tv` (a board
    made for a TV), `tablet` (the Homeframe app on a tablet, or a board made
    for a tablet, #240), or None for every other screen (a wall, an e-ink
    display). `form` is what the app said it runs on, `device_class` the
    board's screen size's, `glass` what the page said of its own glass
    (`phone` when it is phone-sized, frontend/src/pages/window-pocket.js)."""
    if form == "phone" or device_class == "phone" or glass == "phone":
        return "phone"
    if device_class == "tv":
        return "tv"
    if form == "tablet" or device_class == "tablet":
        return "tablet"
    return None


def resolve(arrange: Mapping[str, Any] | None, shape: str | None) -> Mapping[str, Any] | None:
    """The one layer a screen of this shape draws: the shape's own where the
    board has one (whole, in place of the board's: nothing is merged), else the
    board's. Never carries `shapes`. An arrangement without shapes comes back
    as it is, the very same object."""
    if not arrange:
        return arrange
    shapes = arrange.get("shapes")
    if not shapes:
        return arrange
    own = shapes.get(shape) if isinstance(shapes, Mapping) and shape in SHAPES else None
    source = own if isinstance(own, Mapping) else arrange
    return {key: source[key] for key in _LAYER_KEYS if key in source}


# --- the layer ----------------------------------------------------------------


def apply(tiles: list[dict[str, Any]], arrange: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The tiles as arranged: pinned first, then the rest, each group in the
    layer's order (tiles the layer has not placed after, in generated order);
    hidden ones out. Each tile carries its `key`, and `size`, `pinned` and
    `when` where the layer sets them; a copy (`expand`) is a tile like any
    other, and carries `copy_of`, its tile's key. No layer: the tiles as they
    are."""
    tiles = [t for t in tiles if isinstance(t, dict)]
    if not has_layer(arrange):
        return tiles
    assert arrange is not None
    per = arrange.get("tiles") or {}
    order = [k for k in arrange.get("order") or [] if isinstance(k, str)]
    rank = {key: index for index, key in enumerate(order)}
    keyed = []
    for index, (key, tile, copy_of) in enumerate(expand(tiles, arrange)):
        own = per.get(key) or {}
        if own.get("hidden"):
            continue
        out = {**tile, "key": key}
        if copy_of is not None:
            out["copy_of"] = copy_of
        if own.get("size") in SIZES:
            out["size"] = own["size"]
        if own.get("pinned"):
            out["pinned"] = True
        if own.get("when"):
            out["when"] = dict(own["when"])
        keyed.append((0 if out.get("pinned") else 1, rank.get(key, len(rank) + index), out))
    keyed.sort(key=lambda item: (item[0], item[1]))
    return [out for _, _, out in keyed]


def rule_entities(arrange: Mapping[str, Any] | None) -> set[str]:
    """Every entity a rule of the arrangement reads, each shape's own layer
    included (the board's subscription needs them)."""
    out: set[str] = set()
    arrange = arrange or {}
    shapes = arrange.get("shapes") or {}
    for shape in shapes.values() if isinstance(shapes, Mapping) else ():
        # A shape's own rules too: one board, one subscription, whichever
        # screen it is on.
        if isinstance(shape, Mapping):
            out |= rule_entities({"tiles": shape.get("tiles")})
    for own in (arrange.get("tiles") or {}).values():
        when = (own or {}).get("when") or {}
        if isinstance(when.get("entity"), str):
            out.add(when["entity"])
        for entity_id in when.get("people") or []:
            if isinstance(entity_id, str):
                out.add(entity_id)
        for entity_id in when.get("sensors") or []:
            if isinstance(entity_id, str):
                out.add(entity_id)
    return out


# --- rules --------------------------------------------------------------------


def _minutes(text: Any) -> int | None:
    match = _TIME.match(text) if isinstance(text, str) else None
    return int(match.group(1)) * 60 + int(match.group(2)) if match else None


def _time_gate(when: Mapping[str, Any], minute: int) -> bool | None:
    after, before = _minutes(when.get("after")), _minutes(when.get("before"))
    if after is None and before is None:
        return None
    if after is not None and before is not None:
        if after == before:
            return True
        # 22:00 to 06:00 runs through midnight.
        return after <= minute < before if after < before else minute >= after or minute < before
    if after is not None:
        return minute >= after
    return minute < before  # type: ignore[operator]


def _state(states: Mapping[str, Any], entity_id: Any) -> str | None:
    found = states.get(entity_id) if isinstance(entity_id, str) else None
    value = (found or {}).get("state") if isinstance(found, Mapping) else None
    value = None if value is None else str(value)
    return None if value is None or value in UNSURE else value


def _norm(text: str) -> str:
    return re.sub(r"[\s_-]+", "", text.lower())


def _presence_gate(when: Mapping[str, Any], states: Mapping[str, Any]) -> bool | None:
    presence = when.get("presence")
    if presence == "home":
        known = [s for s in (_state(states, p) for p in when.get("people") or []) if s is not None]
        if not known:
            return None
        return any(s == "home" for s in known)
    if presence == "room":
        room = _norm(str(when.get("room") or ""))
        known = []
        for entity_id in when.get("sensors") or []:
            value = _state(states, entity_id)
            if value is None:
                continue
            if str(entity_id).startswith("binary_sensor."):
                known.append(value == "on")
            else:
                # A person's room (sensor.homeframe_<person>_room): its state is the
                # room's name, its `room_id` attribute the room's id.
                attrs = (states.get(entity_id) or {}).get("attributes") or {}
                said = {_norm(value), _norm(str(attrs.get("room_id") or ""))}
                known.append(bool(room) and room in said)
        if not known:
            return None
        return any(known)
    return None


def _entity_gate(when: Mapping[str, Any], states: Mapping[str, Any]) -> bool | None:
    entity_id = when.get("entity")
    if not entity_id:
        return None
    value = _state(states, entity_id)
    if value is None:
        return None
    wanted = when.get("state")
    if wanted is None or wanted == "":
        matched = value not in ("off", "closed", "not_home", "idle", "standby", "locked")
    else:
        matched = value.lower() == str(wanted).lower()
    return not matched if when.get("invert") else matched


def decide(when: Mapping[str, Any] | None, states: Mapping[str, Any], now: datetime) -> bool | None:
    """Whether a tile with this rule shows now: True, False, or None (undecided).

    Every gate the rule sets must hold. A gate that cannot say (its entity
    missing or unavailable) makes the answer undecided unless another gate
    already says no."""
    if not when:
        return True
    minute = now.hour * 60 + now.minute
    has_time = _minutes(when.get("after")) is not None or _minutes(when.get("before")) is not None
    gates: list[bool | None] = []
    if has_time:
        gates.append(_time_gate(when, minute))
    if when.get("presence") in ("home", "room"):
        gates.append(_presence_gate(when, states))
    if when.get("entity"):
        gates.append(_entity_gate(when, states))
    if any(gate is False for gate in gates):
        return False
    if any(gate is None for gate in gates):
        return None
    return True


def visible(
    tiles: list[dict[str, Any]], states: Mapping[str, Any], now: datetime
) -> list[dict[str, Any]]:
    """The arranged tiles whose rule shows them now (undecided shows)."""
    return [t for t in tiles if decide(t.get("when"), states, now) is not False]
