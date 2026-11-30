"""Onto the one rule for which board a screen shows (rules/presence.py), once.

Before: a panel had `dashboard_id` and a `default_dashboard_id` to fall back
to, and a room's board was whatever its panels happened to show (the room
window guessed it from them). After: a panel may pick a board of its own, else
it shows its room's `board_id`.

1. A panel with only a fallback board gets it as its own pick (the fallback
   field is gone from the model, so this reads the raw records).
2. A room whose panels all show the same window board gets that board, and
   those panels stop picking their own: they follow the room. A room whose
   panels disagree keeps no board, and its panels keep their picks.

Idempotent and marked done in the config collection, like the pictures
migration; what changed is logged.
"""

from __future__ import annotations

from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.models.panel import PANEL_COLLECTION, PANEL_SCHEMA_VERSION

log = get_logger(__name__)

MARKER = "boards_migration"


def run(ctx: Any) -> dict[str, Any]:
    config = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
    if config.exists(MARKER):
        stored = config.get(MARKER)
        return {key: stored.get(key) for key in ("folded_fallbacks", "room_boards")}

    raw = ctx.store.collection(PANEL_COLLECTION, current_version=PANEL_SCHEMA_VERSION)
    folded = []
    for record in raw.list_all():
        fallback = record.get("default_dashboard_id")
        if fallback and not record.get("dashboard_id"):
            ctx.panels.update(record["id"], {"dashboard_id": fallback})
            folded.append(record["id"])

    rooms = {}
    for room in ctx.panels.list_rooms():
        panels = ctx.panels.panels_in_room(room.id)
        boards = {panel.dashboard_id for panel in panels}
        if room.board_id or len(boards) != 1 or None in boards:
            continue
        (board_id,) = boards
        board = ctx.dashboards.get_published(board_id)
        if board is None or board.kind != "window":
            continue
        ctx.panels.save_room(room.model_copy(update={"board_id": board_id}))
        for panel in panels:
            ctx.panels.update(panel.id, {"dashboard_id": None})
        rooms[room.id] = board_id

    done = {"folded_fallbacks": folded, "room_boards": rooms}
    config.put(MARKER, done)
    log.info("boards_migrated", **done)
    return done
