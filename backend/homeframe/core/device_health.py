"""Device health: one record per screen, for the Device health page (#123).

The house status (core/screen_status.py) says each screen's verdict in one
word and one sentence. This gathers what a person managing screens wants
beside it, the way an appliance's settings page shows it: when it was last
seen, the board it shows and whether it is actually drawing, its app and
agent versions and when it last updated, its Wi-Fi, battery, temperature,
storage and uptime where it reports them, and the last thing that went wrong.

Facts, not sentences: every value is a number, a flag or a short code, and
the admin says them in the house's language (frontend i18n catalogs). A
reading the device did not send is `None`, which the page leaves out: a
screen too old to say is not a fault (screen_status's first rule).

Inputs are the shapes the listings already serve (`registry.listing`,
`tvs.listing`, `EinkDisplay.public`) plus what the API layer reads for it
(the screen's recent events, its last crash, the version it could be on), so
this module stays pure and tests/unit/test_device_health.py is its contract.
Diagnose's checks are core/device_checks.py.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from homeframe.core import app_stores
from homeframe.core.asked_restarts import own_totals
from homeframe.core.screen_status import _age, _get, _parse

#: How the fleet view orders trouble: the worst first, then setup to-dos,
#: then everything that is fine. The tone breaks ties inside a state.
TROUBLE_RANK = {"offline": 4, "attention": 3, "setup": 1, "asleep": 0, "working": 0}
TONE_RANK = {"alert": 2, "warn": 1, "idle": 0, "ok": 0}

#: Events that count as "something went wrong" for the last error, newest
#: wins. `detail` names the event's field the admin shows beside it.
ERROR_EVENTS = {
    "disk_full",
    "safe_mode",
    "page_painting",
    "page_disconnected",
    "app_update_failed",
    "update_failed",
    "crash",
    "restart",
}
#: The first Pi agent that knows the `restart_browser` directive (agent
#: service.py): an older one would ignore Restart, so the page asks for an
#: update first rather than offer a button that does nothing.
RESTART_BROWSER_SINCE = (0, 6, 0)

#: Restarts counted for "recent restarts": the last week of them.
RESTART_WINDOW = timedelta(days=7)


def trouble(status: dict[str, Any]) -> int:
    """A sort key: higher is worse. Offline beats needs-attention beats setup."""
    return TROUBLE_RANK.get(status.get("state", ""), 0) * 3 + TONE_RANK.get(
        status.get("tone", ""), 0
    )


def _iso(at: datetime | None) -> str | None:
    return at.isoformat(timespec="seconds") if at else None


def _error_from_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """An event that is a fault, as the last error; `None` for a good one."""
    kind = event.get("kind")
    if kind not in ERROR_EVENTS:
        return None
    if kind == "page_painting" and event.get("ok") is not False:
        return None
    if kind == "safe_mode" and event.get("on") is not True:
        return None
    detail = event.get("reason") or event.get("message") or event.get("detail") or ""
    out: dict[str, Any] = {"at": event.get("at"), "kind": kind, "text": str(detail)[:200]}
    if kind == "disk_full" and isinstance(event.get("free_mb"), (int, float)):
        out["free_mb"] = event["free_mb"]
    if kind == "restart" and event.get("restart"):
        out["restart"] = str(event["restart"])[:16]
    return out


def last_error(
    events: list[dict[str, Any]], crash: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The newest fault: an error event from the screen's history, or its last
    crash (system/crashes.py), whichever came later."""
    found: list[dict[str, Any]] = []
    for event in events:
        error = _error_from_event(event)
        if error is not None:
            found.append(error)
            break  # newest first: the first fault is the last one
    if crash:
        text = str(crash.get("detail") or "").strip().splitlines()
        first = (text[0] if text else "")[:200]
        found.append({"at": crash.get("at"), "kind": "crash", "text": first})
    found = [f for f in found if _parse(f.get("at")) is not None]
    if not found:
        return None
    return max(found, key=lambda f: _parse(f["at"]))  # type: ignore[arg-type,return-value]


def restarts(
    events: list[dict[str, Any]],
    now: datetime,
    totals: dict[str, int] | None = None,
    last: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Restarts the screen made on its own: how many in the last week (its
    history's `restart` events, #134, or a TV's `crash`), the running totals
    the device reports, and the last one. `None` when there is nothing to say.
    One somebody asked for is never among them (core/asked_restarts.py, #213):
    it is not a `restart` event, and the callers take it out of `totals`."""
    since = now - RESTART_WINDOW
    week = [
        e
        for e in events
        if e.get("kind") in ("restart", "crash")
        and (at := _parse(e.get("at"))) is not None
        and at >= since
    ]
    total = sum(v for v in (totals or {}).values() if isinstance(v, int))
    if not week and not total and not last:
        return None
    newest = week[0] if week else None
    out: dict[str, Any] = {"week": len(week), "total": total or None, "last": None}
    if isinstance(last, dict) and isinstance(last.get("at"), (int, float)):
        out["last"] = {
            "at": _iso(datetime.fromtimestamp(last["at"], UTC)),
            "kind": str(last.get("kind") or "")[:16],
            "reason": str(last.get("reason") or "")[:200],
        }
    elif newest is not None:
        out["last"] = {
            "at": newest.get("at"),
            "kind": str(newest.get("restart") or newest.get("kind") or "")[:16],
            "reason": str(newest.get("reason") or newest.get("detail") or "")[:200],
        }
    return out


def last_update(events: list[dict[str, Any]]) -> str | None:
    """When the screen last came back on a new version (its `version` event),
    or a TV's deploy said `updated`."""
    for event in events:
        if event.get("kind") in ("version", "updated"):
            return event.get("at")
    return None


# --- panels: walls, tablets, phones and browsers ------------------------------------


def _drawing(panel: dict[str, Any], status: dict[str, Any]) -> bool | None:
    """Whether the glass is drawing the board: the paint probe's word, else
    whether a page is attached. `None` while asleep or unmeasured."""
    if status.get("state") in ("asleep", "setup"):
        return None
    painting = _get(panel.get("health"), "page_painting")
    if painting is not None:
        return bool(painting)
    fully = panel.get("fully_health") or panel.get("kiosk_health") or {}
    if _get(fully, "page_ok") is not None:
        return bool(_get(fully, "page_ok"))
    # An attached page is evidence it draws; no page attached is not evidence
    # it froze (a browser screen between sockets, a tablet whose WebView
    # sleeps with its screen), so that is left to the verdict and Diagnose.
    return True if panel.get("screen_connected") is True else None


def _panel_vitals(panel: dict[str, Any]) -> dict[str, Any]:
    health = panel.get("health") or {}
    android = panel.get("android") or {}
    device = panel.get("fully_health") or panel.get("kiosk_health") or {}
    battery = _get(android, "battery")
    if battery is None:
        battery = _get(device, "battery_level")
    charging = _get(android, "charging")
    if charging is None:
        charging = _get(device, "charging")
    plugged = _get(android, "plugged")
    if plugged is None:
        plugged = _get(device, "plugged_in")
    cpu = _get(health, "temp_c")
    battery_temp = _get(android, "battery_temp_c")
    return {
        "wifi_rssi_dbm": _get(health, "wifi_rssi_dbm"),
        "network": _get(health, "network"),
        "battery": battery,
        "charging": charging,
        "plugged": plugged,
        "battery_health": _get(android, "battery_health"),
        "temp_c": cpu if cpu is not None else battery_temp,
        "temp_source": (
            "cpu" if cpu is not None else ("battery" if battery_temp is not None else None)
        ),
        "storage_free_mb": _get(health, "disk_free_mb"),
        "uptime_s": _get(health, "uptime_s"),
        "memory_mb": _get(health, "memory_mb"),
    }


def panel_software(
    panel: dict[str, Any],
    *,
    latest: str | None,
    behind: bool | None,
    update_state: str | None,
    updated_at: str | None,
) -> dict[str, Any]:
    """The app or agent the screen runs, the version it could be on, and how
    its update stands. A tablet from Google Play or the Amazon Appstore is
    updated by its store (`store`; `via_play` is true for either)."""
    health = panel.get("health") or {}
    android = panel.get("android") or {}
    is_app = panel.get("platform") == "android"
    version = _get(health, "agent_version")
    if panel.get("kind") == "fully":
        version = _get(panel.get("fully_health"), "app_version")
    elif panel.get("kind") == "kiosk":
        version = _get(panel.get("kiosk_health"), "app_version")
    store = app_stores.store(_get(android, "distribution"))
    return {
        "label": "app" if is_app or panel.get("kind") in ("fully", "kiosk") else (
            "agent" if version else None
        ),
        "version": version,
        "latest": latest,
        "behind": behind if version else None,
        "via_play": store is not None,
        "store": store,
        "update": update_state,
        "updated_at": updated_at,
    }


def panel_entry(
    entry: dict[str, Any],
    panel: dict[str, Any],
    *,
    now: datetime,
    events: list[dict[str, Any]],
    crash: dict[str, Any] | None,
    software: dict[str, Any],
    board_name: str | None,
) -> dict[str, Any]:
    status = entry["status"]
    board = panel.get("board") or {}
    board_id = _get(board, "board_id") or panel.get("dashboard_id")
    health = panel.get("health") or {}
    report = panel.get("browser_report") or {}
    kind = entry.get("kind")
    return {
        **entry,
        "trouble": trouble(status),
        "last_seen": status.get("seen"),
        "seen_ago_s": _age(status.get("seen"), now),
        "board": {"id": board_id, "name": board_name} if board_id else None,
        "showing": report.get("dashboard_id"),
        "render_errors": report.get("render_errors"),
        "drawing": _drawing(panel, status),
        "software": software,
        "vitals": _panel_vitals(panel),
        "safe_mode": bool(_get(health, "safe_mode")),
        "last_error": last_error(events, crash),
        # Its own restarts: the ones somebody asked for (an update, Restart)
        # are taken out of the totals, and are not "the last one" (#213).
        "restarts": restarts(
            events,
            now,
            own_totals(_get(health, "restarts"), _get(health, "restarts_asked")),
            None if _get(health, "last_restart_asked") else _get(health, "last_restart"),
        ),
        "actions": {
            "refresh": panel.get("kind") != "kiosk" and kind != "eink",
            "restart": _can_restart(panel, kind),
            # A Pi whose agent predates Restart: "Update this screen first".
            "restart_needs_update": _can_restart(panel, kind)
            and panel.get("platform") != "android"
            and not agent_knows_restart(_get(health, "agent_version")),
            "update": bool(software.get("behind")) and not software.get("via_play")
            and panel.get("kind") == "agent" and panel.get("use") != "personal",
        },
    }


def _version(version: str | None) -> tuple[int, ...] | None:
    parts = (version or "").strip().split(".")
    if len(parts) < 2 or not all(p.isdigit() for p in parts[:3]):
        return None
    return tuple(int(p) for p in parts[:3])


def agent_knows_restart(version: str | None) -> bool:
    """Whether a Pi agent of this version restarts its browser on request.
    A version it cannot read is "no": better to ask for an update than to
    press a button that does nothing."""
    parsed = _version(version)
    return parsed is not None and parsed >= RESTART_BROWSER_SINCE


def _can_restart(panel: dict[str, Any], kind: str | None) -> bool:
    """A Pi restarts its browser; the tablet app restarts over ADB."""
    if panel.get("kind") != "agent" or kind in ("browser", "phone"):
        return False
    if panel.get("platform") == "android":
        return bool(panel.get("adb_address"))
    return kind == "wall"


# --- TVs ---------------------------------------------------------------------------


def _tv_restarts(
    events: list[dict[str, Any]], now: datetime, state: dict[str, Any]
) -> dict[str, Any] | None:
    """A TV's restarts. An app that reports its totals (#213) has each restart in
    its history, a crash's included; an older one only says its crashes."""
    totals = state.get("restarts") if isinstance(state.get("restarts"), dict) else None
    last = state.get("last_restart") if isinstance(state.get("last_restart"), dict) else None
    kind = "restart" if totals else "crash"
    # An update or Restart is not the TV restarting itself (#213): those are
    # not in its history as `restart`, and come out of the totals here.
    if state.get("last_restart_asked"):
        last = None
    return restarts(
        [e for e in events if e.get("kind") == kind],
        now,
        own_totals(totals, state.get("restarts_asked")),
        last,
    )


def tv_entry(
    entry: dict[str, Any],
    tv: dict[str, Any],
    *,
    now: datetime,
    events: list[dict[str, Any]],
    crash: dict[str, Any] | None,
    latest: str | None,
    behind: bool | None,
) -> dict[str, Any]:
    status = entry["status"]
    state = tv.get("state") or {}
    version = tv.get("app_version") or None
    store = app_stores.store(state.get("distribution"))
    via_play = store is not None
    overlay = state.get("overlay")
    return {
        **entry,
        # Whether it may show alerts over another app, and whether it runs Fire OS,
        # as a newer app says them (#91); `None` from an older one.
        "alerts_over_apps": overlay if isinstance(overlay, bool) else None,
        "fire_os": bool(state.get("fire_os")),
        "trouble": trouble(status),
        "last_seen": status.get("seen"),
        "seen_ago_s": _age(status.get("seen"), now),
        "board": None,
        "showing": None,
        "render_errors": None,
        # A TV draws itself: awake and connected is as far as anyone can tell.
        "drawing": None if status.get("state") != "working" else True,
        "software": {
            "label": "app" if version else None,
            "version": version,
            "latest": latest,
            "behind": behind if version else None,
            "via_play": via_play,
            "store": store,
            "update": None,
            "updated_at": last_update(events),
        },
        "vitals": {
            "wifi_rssi_dbm": state.get("wifi_rssi_dbm"),
            "network": state.get("network"),
            "battery": None,
            "charging": None,
            "plugged": None,
            "battery_health": None,
            "temp_c": state.get("temp_c"),
            "temp_source": "cpu" if state.get("temp_c") is not None else None,
            "storage_free_mb": state.get("storage_free_mb"),
            "uptime_s": state.get("uptime_s"),
            "memory_mb": None,
        },
        "ha_connected": state.get("ha_connected"),
        "safe_mode": bool(state.get("safe_mode")),
        "last_error": last_error(events, crash),
        "restarts": _tv_restarts(events, now, state),
        "actions": {
            "refresh": bool(tv.get("connected")),
            "restart": bool(tv.get("connected")),
            "restart_needs_update": False,
            "update": bool(behind) and not via_play,
        },
    }


# --- e-ink -------------------------------------------------------------------------


def eink_entry(entry: dict[str, Any], display: dict[str, Any], *, now: datetime) -> dict[str, Any]:
    status = entry["status"]
    return {
        **entry,
        "trouble": trouble(status),
        "last_seen": status.get("seen"),
        "seen_ago_s": _age(status.get("seen"), now),
        "board": {"id": display["board_id"], "name": None} if display.get("board_id") else None,
        "showing": None,
        "render_errors": None,
        "drawing": None,
        "software": {
            "label": "app" if display.get("firmware") else None,
            "version": display.get("firmware"),
            "latest": None,
            "behind": None,
            "via_play": False,
            "store": None,
            "update": None,
            "updated_at": None,
        },
        "vitals": {
            "wifi_rssi_dbm": display.get("rssi"),
            "network": "wifi" if display.get("rssi") is not None else None,
            "battery": display.get("battery_percent"),
            "charging": display.get("charging"),
            "plugged": None,
            "battery_health": None,
            "temp_c": None,
            "temp_source": None,
            "storage_free_mb": None,
            "uptime_s": None,
            "memory_mb": None,
        },
        "safe_mode": False,
        "last_error": None,
        "restarts": None,
        "actions": {
            "refresh": False, "restart": False, "update": False, "restart_needs_update": False,
        },
    }


# --- the fleet ------------------------------------------------------------------------


def ordered(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Trouble first, then by name: the screen that needs a person is on top."""
    return sorted(entries, key=lambda e: (-e["trouble"], str(e.get("name") or "").casefold()))
