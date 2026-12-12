"""Device health (#123): every screen's health on one page, Diagnose, Restart.

  GET  /api/device-health                          every screen, trouble first,
                                                   and the house's totals
  POST /api/device-health/{source}/{id}/diagnose   the checks for one screen,
                                                   and the verdict
  POST /api/device-health/{source}/{id}/restart    restart its browser or app

`source` is the house status's: `panel`, `tv` or `eink`. The records are
core/device_health.py's and the checks core/device_checks.py's; this module
only reads what they need (the listings, each screen's recent events, its last
crash, the version it could be on) and, for Diagnose, what is true right now:
whether its sockets are open, whether its board loads, whether Home Assistant
answers, and whether a silent tablet still answers on the network.

Refresh and Update use the endpoints that already do them (a panel's reload,
a TV's command, the screen software and tablet app updates). Admin only.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.api.status import screens as status_screens
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import asked_restarts, device_checks
from homeframe.core import device_health as dh
from homeframe.core import screen_status as ss
from homeframe.core.context import AppContext
from homeframe.core.errors import Conflict
from homeframe.panels import registry

router = APIRouter(prefix="/api/device-health", tags=["device-health"])
log = logging.getLogger(__name__)

Source = Literal["panel", "tv", "eink", "esp"]
#: The crash kinds (system/crashes.py) that belong to a panel; a TV's is `tv`.
PANEL_CRASHES = ("tablet", "screen")
#: A TV's history is read this far back: a week of restarts, the last update.
TV_HISTORY_S = 14 * 86400
#: The built-in board every Frame shows (core/frames.py).
FRAME_BOARD = "frame"


def _last_crashes(ctx: AppContext) -> dict[tuple[str, str], dict[str, Any]]:
    """Each device's newest crash, by (panel|tv, id)."""
    from homeframe.system import crashes

    out: dict[tuple[str, str], dict[str, Any]] = {}
    try:
        for entry in crashes.recent(ctx, 300):  # newest first
            source = "tv" if entry.get("kind") == "tv" else "panel"
            out.setdefault((source, str(entry.get("device"))), entry)
    except Exception:  # noqa: BLE001 - a crash log unreadable is no crash
        log.exception("device_health: could not read the crash log")
    return out


def _board_names(ctx: AppContext) -> dict[str, str]:
    try:
        return {board.id: board.name for board in ctx.dashboards.list_drafts()}
    except Exception:  # noqa: BLE001
        log.exception("device_health: could not read the boards")
        return {}


def _pi_software(ctx: AppContext) -> tuple[str | None, dict[str, dict[str, Any]]]:
    from homeframe.api.agent import shipped_agent_version
    from homeframe.provision.updates import software_of

    try:
        return shipped_agent_version(), software_of(ctx).all()
    except Exception:  # noqa: BLE001
        log.exception("device_health: could not read the screen software")
        return None, {}


def _app_latest() -> str | None:
    from homeframe.system import server_update as su

    return su.running_version()


def _newer(latest: str | None, version: str | None) -> bool | None:
    from homeframe.system import server_update as su

    if not latest or not version:
        return None
    return su.newer(latest, version)


def _tv_events(tv_id: str, now: float) -> list[dict[str, Any]]:
    """A TV's history (tv/health.py), newest first, in the panels' shape."""
    from homeframe.tv import health

    rows = health.events(tv_id, now - TV_HISTORY_S)
    return [
        {
            "at": datetime.fromtimestamp(row["ts"], UTC).isoformat(timespec="seconds"),
            "kind": row["kind"],
            "detail": row.get("detail") or "",
        }
        for row in reversed(rows)
    ]


def _panel_item(
    ctx: AppContext,
    entry: dict[str, Any],
    panel: dict[str, Any],
    now: datetime,
    *,
    crashes: dict[tuple[str, str], dict[str, Any]],
    boards: dict[str, str],
    pi: tuple[str | None, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    events = ctx.events.recent(panel["id"], 200)
    shipped, records = pi
    version = (panel.get("health") or {}).get("agent_version")
    if panel.get("platform") == "android":
        latest = _app_latest()
        behind = _newer(latest, version)
        update_state = None
    elif panel.get("kind") == "agent" and entry.get("kind") == "wall":
        latest = shipped
        behind = (version != shipped) if shipped and version else None
        update_state = (records.get(panel["id"]) or {}).get("state")
        if update_state == "done":
            update_state = None
    else:
        latest, behind, update_state = None, None, None
    software = dh.panel_software(
        panel,
        latest=latest,
        behind=behind,
        update_state=update_state,
        updated_at=dh.last_update(events),
    )
    board_id = ((panel.get("board") or {}).get("board_id")) or panel.get("dashboard_id")
    item = dh.panel_entry(
        entry,
        panel,
        now=now,
        events=events,
        crash=crashes.get(("panel", panel["id"])),
        software=software,
        board_name=boards.get(board_id or ""),
    )
    from homeframe.panels import support

    if support.is_on(ctx, panel["id"]):
        # Said only while it is on: remote access (SSH) to this screen.
        item["remote_access"] = True
    return item


def items(request: Any, ctx: AppContext, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every screen's health record, trouble first."""
    now = now or datetime.now(UTC)
    entries = status_screens(request, ctx, now)
    crashes = _last_crashes(ctx)
    boards = _board_names(ctx)
    pi = _pi_software(ctx)
    out: list[dict[str, Any]] = []
    panels: dict[str, dict[str, Any]] = {}
    tvs: dict[str, dict[str, Any]] = {}
    einks: dict[str, dict[str, Any]] = {}
    try:
        panels = {p["id"]: p for p in registry.listing(ctx)}
    except Exception:  # noqa: BLE001 - one source down must not blank the others
        log.exception("device_health: could not read the panels")
    if any(e["source"] == "tv" for e in entries):
        try:
            from homeframe.tv import tvs as tv_store

            tvs = {str(t["id"]): t for t in tv_store.listing()}
        except Exception:  # noqa: BLE001
            log.exception("device_health: could not read the TVs")
    eink = getattr(request.app.state, "eink", None)
    if eink is not None:
        try:
            einks = {d.id: d.public() for d in eink.store.list()}
        except Exception:  # noqa: BLE001
            log.exception("device_health: could not read the e-ink displays")
    esps: dict[str, dict[str, Any]] = {}
    if any(e["source"] == "esp" for e in entries):
        try:
            from homeframe.esp.store import EspStore

            esps = {s.id: s.public() for s in EspStore(ctx.store).list()}
        except Exception:  # noqa: BLE001
            log.exception("device_health: could not read the small touchscreens")
    latest_app = _app_latest()
    for entry in entries:
        try:
            if entry["source"] == "panel" and entry["id"] in panels:
                out.append(
                    _panel_item(
                        ctx, entry, panels[entry["id"]], now,
                        crashes=crashes, boards=boards, pi=pi,
                    )
                )
            elif entry["source"] == "tv" and str(entry["id"]) in tvs:
                tv = tvs[str(entry["id"])]
                out.append(
                    dh.tv_entry(
                        entry,
                        tv,
                        now=now,
                        events=_tv_events(str(tv["id"]), now.timestamp()),
                        crash=crashes.get(("tv", str(tv["id"]))),
                        latest=latest_app,
                        behind=_newer(latest_app, tv.get("app_version")),
                    )
                )
            elif entry["source"] == "eink" and entry["id"] in einks:
                item = dh.eink_entry(entry, einks[entry["id"]], now=now)
                if item["board"]:
                    item["board"]["name"] = boards.get(item["board"]["id"])
                out.append(item)
            elif entry["source"] == "esp" and entry["id"] in esps:
                # A small touchscreen says what an e-ink display does, less the battery.
                item = dh.eink_entry(entry, esps[entry["id"]], now=now)
                if item["board"]:
                    item["board"]["name"] = boards.get(item["board"]["id"])
                out.append(item)
        except Exception:  # noqa: BLE001 - one screen unreadable must not blank the page
            log.exception("device_health: could not read %s %s", entry["source"], entry["id"])
    return dh.ordered(out)


@router.get("")
def fleet(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    listed = items(request, ctx)
    return {
        "screens": listed,
        "counts": ss.counts(s["status"]["state"] for s in listed),
        "ha": {"configured": ctx.ha_config.is_configured, "connected": ctx.ha.is_connected},
    }


def _one(request: Any, ctx: AppContext, source: str, screen_id: str) -> dict[str, Any]:
    for item in items(request, ctx):
        if item["source"] == source and str(item["id"]) == screen_id:
            return item
    raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no such screen.")


def _board_loads(ctx: AppContext, board_id: str | None) -> str | None:
    """Whether the screen's board can be served: `ok`, `missing`,
    `unpublished` or `broken` (its saved file no longer reads)."""
    if not board_id or board_id == FRAME_BOARD:
        return "ok" if board_id else None
    try:
        if ctx.dashboards.get_published(board_id) is not None:
            return "ok"
        return "unpublished" if ctx.dashboards.exists(board_id) else "missing"
    except Exception:  # noqa: BLE001 - a board that will not load is the finding
        log.exception("device_health: board %s did not load", board_id)
        return "broken"


async def _live(ctx: AppContext, item: dict[str, Any]) -> dict[str, Any]:
    live: dict[str, Any] = {
        "ha_configured": ctx.ha_config.is_configured,
        "ha_connected": ctx.ha.is_connected,
    }
    if item["source"] == "tv":
        from homeframe.tv.pubsub import hub

        live["connected"] = hub.online(str(item["id"]))
        return live
    live["board"] = _board_loads(ctx, (item.get("board") or {}).get("id"))
    if item["source"] != "panel":
        return live
    panel_id = item["id"]
    live["agent"] = ctx.directives.has_agent(panel_id)
    live["browser"] = ctx.directives.has_browser(panel_id)
    # Remote access (SSH) is on for this screen (panels/support.py): said, never a fault.
    from homeframe.panels import support

    live["remote_access"] = support.health(ctx, panel_id)
    panel = ctx.panels.get(panel_id)
    if (
        panel is not None
        and panel.platform == "android"
        and panel.adb_address
        and item["status"].get("state") == "offline"
    ):
        # Only for a silent tablet: whether it answers on the network says
        # whether the app stopped or the tablet lost its Wi-Fi.
        from homeframe.panels import android

        try:
            live["adb"] = await android.check_adb(ctx, panel_id)
        except Exception:  # noqa: BLE001 - unknown is an answer
            live["adb"] = None
    return live


@router.post("/{source}/{screen_id}/diagnose")
async def diagnose(
    source: Source,
    screen_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    item = _one(request, ctx, source, screen_id)
    live = await _live(ctx, item)
    found = device_checks.run(item, live)
    return {"screen": item, **found, "at": datetime.now(UTC).isoformat(timespec="seconds")}


@router.post("/{source}/{screen_id}/restart")
async def restart(
    source: Source,
    screen_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """A Pi restarts its browser; the tablet app is restarted over ADB; a TV
    restarts its Homeframe app. `how` says which, for the admin's words."""
    item = _one(request, ctx, source, screen_id)
    if not item["actions"].get("restart"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This screen can't be restarted from here.")
    if item["actions"].get("restart_needs_update"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Update this screen first: its agent is too old to restart its browser on request.",
        )
    how: str
    if source == "tv":
        from homeframe.tv import tvs as tv_store

        sent = await tv_store.command(screen_id, "restart_app", {})
        if not sent:
            raise HTTPException(status.HTTP_409_CONFLICT, "The TV is not connected right now.")
        how = "tv_app"
    else:
        panel = ctx.panels.get(screen_id)
        if panel is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no such screen.")
        if panel.platform == "android":
            from homeframe.panels import android

            try:
                await android.restart_app(ctx, screen_id)
            except Conflict as exc:
                raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
            how = "tablet_app"
        else:
            if not ctx.directives.has_agent(screen_id):
                raise HTTPException(
                    status.HTTP_409_CONFLICT, "The screen is not connected right now."
                )
            # The agent (0.6.0 on, checked above) restarts the kiosk browser;
            # the page comes back on its board.
            ctx.directives.send(screen_id, {"type": "restart_browser"})
            ctx.events.record(screen_id, "directive", directive="restart_browser")
            how = "browser"
    # Asked for: what comes back is not the screen restarting itself (#213).
    asked_restarts.ask("tv" if source == "tv" else "panel", screen_id, "restart")
    ctx.audit.record(
        actor=admin.id,
        action="device.restart",
        target=f"{source}:{screen_id}",
        detail={"how": how},
        request=request,
    )
    return {"ok": True, "how": how, "at": time.time()}
