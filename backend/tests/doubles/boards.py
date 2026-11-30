"""Boards for tests.

The API takes window boards only (models/dashboard.py: grid boards are
retired), so a test that saves a board through it builds one here. A test about
how the server still treats a retired grid board ON DISK — production keeps
them until somebody deletes them — writes it straight into the store with
`seed_legacy`, the way the records got there.
"""

from __future__ import annotations

from typing import Any

from homeframe.core.context import AppContext
from homeframe.models.dashboard import Dashboard


def window_pages(
    tiles: list[dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
    *,
    page_id: str = "home",
    actions: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """A window board's pages: one, the window widget alone on it.

    `tiles` are the window's own (`{"kind": "light", "entity": ...}`); `config`
    is merged over them for anything else the face reads.
    """
    widget: dict[str, Any] = {
        "id": "window",
        "type": "window",
        "x": 0,
        "y": 0,
        "w": 1,
        "h": 1,
        "config": {"tiles": tiles or [], **(config or {})},
    }
    if actions:
        widget["actions"] = actions
    return [
        {
            "id": page_id,
            "name": page_id.title(),
            "layout": "grid",
            "grid_columns": 1,
            "grid_rows": 1,
            "widgets": [widget],
        }
    ]


def lights(*entity_ids: str) -> list[dict[str, Any]]:
    """One light tile per entity, the shape the window reads."""
    return [{"kind": "light", "entity": entity_id} for entity_id in entity_ids]


def window_board(
    dashboard_id: str = "kitchen",
    *,
    name: str | None = None,
    profile_id: str = "pi-15in-1080p",
    tiles: list[dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """A window board record: one page, the window widget alone on it."""
    return {
        "id": dashboard_id,
        "name": name or dashboard_id.title(),
        "profile_id": profile_id,
        "pages": window_pages(tiles, config),
        **extra,
    }


def seed_legacy(ctx: AppContext, record: dict[str, Any], *, publish: bool = True) -> Dashboard:
    """Put a board on disk without the API's window-only guard."""
    saved = ctx.dashboards.save_draft(Dashboard.model_validate(record))
    return ctx.dashboards.publish(saved.id) if publish else saved
