"""GET /api/status: every screen and its verdict, and the house's totals.

The one status source the admin reads (ADMIN-UX-PLAN P0-1): the band, the
Screens badge, Home and the Screens list used to compute their own numbers
from three separate polls and disagreed for half a minute after each change.
The verdicts themselves are core/screen_status.py; this only gathers the
kinds of record (panels, TVs, e-ink displays, small touchscreens) into one list.

Each source is read on its own: a broken TV store must not hide the walls.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import screen_status as ss
from homeframe.core.context import AppContext
from homeframe.panels import registry

router = APIRouter(prefix="/api", tags=["status"])
log = logging.getLogger(__name__)


def _entry(
    source: str,
    kind: str,
    record: dict[str, Any],
    room: str | None,
    href: str,
    status: ss.ScreenStatus,
) -> dict[str, Any]:
    return {
        "id": record["id"],
        "source": source,
        "kind": kind,
        "name": record.get("name") or record["id"],
        "room_id": room,
        "href": href,
        "status": status.public(),
    }


def screens(request: Any, ctx: AppContext, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    out: list[dict[str, Any]] = []
    try:
        for panel in registry.listing(ctx):
            out.append(
                _entry(
                    "panel",
                    ss.device_kind(panel),
                    panel,
                    panel.get("room_id"),
                    f"#/screens/panel/{panel['id']}",
                    ss.panel_status(panel, now),
                )
            )
    except Exception:  # noqa: BLE001 - one source down must not blank the others
        log.exception("status: could not read the panels")
    try:
        from homeframe.tv import tvs

        for tv in tvs.listing():
            out.append(
                _entry(
                    "tv",
                    "tv",
                    tv,
                    tv.get("room"),
                    f"#/screens/tv/{tv['id']}",
                    ss.tv_status(tv, now),
                )
            )
    except Exception:  # noqa: BLE001
        log.exception("status: could not read the TVs")
    eink = getattr(request.app.state, "eink", None)
    if eink is not None:
        try:
            for display in eink.store.list():
                record = display.public()
                out.append(
                    _entry(
                        "eink",
                        "eink",
                        record,
                        record.get("room_id"),
                        f"#/screens/eink/{record['id']}",
                        ss.eink_status(record, now),
                    )
                )
        except Exception:  # noqa: BLE001
            log.exception("status: could not read the e-ink displays")
    try:
        from homeframe.esp.store import EspStore

        for screen in EspStore(ctx.store).list():
            record = screen.public()
            out.append(
                _entry(
                    "esp",
                    "touch",
                    record,
                    record.get("room_id"),
                    f"#/screens/esp/{record['id']}",
                    ss.esp_status(record, now),
                )
            )
    except Exception:  # noqa: BLE001
        log.exception("status: could not read the small touchscreens")
    return out


@router.get("/status")
def house_status(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return document(request, ctx)


def document(request: Any, ctx: AppContext) -> dict[str, Any]:
    """The house's status: this endpoint's answer and the admin stream's
    (api/admin_events.py). `request` is anything with `.app` (a WebSocket too)."""
    listed = screens(request, ctx)
    return {
        "screens": listed,
        "counts": ss.counts(s["status"]["state"] for s in listed),
        "ha": {"configured": ctx.ha_config.is_configured, "connected": ctx.ha.is_connected},
    }
