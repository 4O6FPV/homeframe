"""Diagnose: the checks the Device health page runs for one screen (#123).

Each check answers one question a person would ask about a screen that looks
wrong, in order: can Homeframe reach it, is it drawing, does its board load,
is Home Assistant connected, is there room on it, is an update waiting, and
then what its battery, Wi-Fi, temperature and restarts say.

A check is facts, not sentences:

    {"id": "reachable", "result": "fail", "reason": "silent",
     "params": {"minutes": 18}}

`result` is `ok`, `warn`, `fail` or `unknown` (the device did not say, which
is never a fault). The admin says each `id`/`reason` pair in the house's
language, with the fix (frontend i18n `admin.health.check.*`). The verdict is
the first failing check, else the first warning, else "all good".

Input is a core/device_health.py entry and `live`, what the API layer looked
up just now: whether the screen's sockets are open, whether its board loads,
whether Home Assistant answers, and (for a tablet the server set up over
ADB) whether the tablet answers on the network.
"""

from __future__ import annotations

from typing import Any

#: Free space below this is a failure: the agent's state and the browser's
#: profile cannot be written (models/panel.py DISK_LOW_MB).
STORAGE_LOW_MB = 200
#: Below this it is a warning: a few weeks of logs and caches from full.
STORAGE_TIGHT_MB = 1024
#: A battery under this, off its charger, is a screen about to go dark
#: (screen_status LOW_BATTERY).
BATTERY_LOW = 15
#: Wi-Fi in dBm: under WEAK a page loads slowly and the socket drops; under
#: VERY_WEAK it barely holds on.
WIFI_WEAK_DBM = -75
WIFI_VERY_WEAK_DBM = -85
#: A Pi throttles itself at 80 °C and hard at 85; a warning comes first.
CPU_WARM_C = 75.0
CPU_HOT_C = 82.0
#: A tablet's battery past these ages fast, and Android stops charging at ~50.
BATTERY_WARM_C = 42.0
BATTERY_HOT_C = 48.0

Check = dict[str, Any]


def _check(check_id: str, result: str, reason: str, **params: Any) -> Check:
    return {
        "id": check_id,
        "result": result,
        "reason": reason,
        "params": {k: v for k, v in params.items() if v is not None},
    }


def _minutes(seconds: float | None) -> int | None:
    return None if seconds is None else max(1, round(seconds / 60))


def reachable(item: dict[str, Any], live: dict[str, Any]) -> Check:
    state = item["status"].get("state")
    kind = item.get("kind")
    minutes = _minutes(item.get("seen_ago_s"))
    if state == "setup":
        # A to-do, not a fault, but the one thing to say about it.
        return _check("reachable", "warn", "setup")
    if item.get("source") == "eink":
        if state == "offline":
            return _check("reachable", "fail", "eink_missed", minutes=minutes)
        return _check("reachable", "ok", "eink", minutes=minutes)
    if item.get("source") == "tv":
        if live.get("connected"):
            return _check("reachable", "ok", "connected")
        return _check("reachable", "fail", "tv_off", minutes=minutes)
    if state != "offline":
        if state == "attention" and kind in ("wall", "tablet") and live.get("agent") is False:
            # The page draws, but the service behind it is silent.
            return _check("reachable", "warn", "service_stopped", minutes=minutes)
        return _check("reachable", "ok", "checking_in", minutes=minutes)
    if minutes is None:
        return _check("reachable", "fail", "never")
    if kind == "browser":
        return _check("reachable", "fail", "page_closed", minutes=minutes)
    if live.get("adb") is True:
        # The tablet answers on the network: it is on and on Wi-Fi, so it is
        # the app that stopped, not the network.
        return _check("reachable", "fail", "app_stopped", minutes=minutes)
    return _check(
        "reachable", "fail", "silent_tablet" if kind == "tablet" else "silent", minutes=minutes
    )


def drawing(item: dict[str, Any], live: dict[str, Any]) -> Check:
    state = item["status"].get("state")
    if item.get("source") != "panel":
        return _check("drawing", "unknown", "not_measured")
    if state == "offline":
        return _check("drawing", "unknown", "offline")
    if state == "asleep":
        return _check("drawing", "ok", "asleep")
    if item.get("safe_mode"):
        return _check("drawing", "warn", "safe_mode")
    painting = item.get("drawing")
    if painting is True:
        return _check("drawing", "ok", "painting")
    if painting is False:
        frozen = live.get("browser") is not False
        return _check("drawing", "fail", "frozen" if frozen else "no_page")
    if live.get("browser") is False and item.get("kind") != "browser":
        return _check("drawing", "fail", "no_page")
    return _check("drawing", "unknown", "not_measured")


def board(item: dict[str, Any], live: dict[str, Any]) -> Check:
    if item.get("source") == "tv":
        return _check("board", "unknown", "tv")
    chosen = item.get("board") or {}
    if not chosen.get("id"):
        return _check("board", "fail", "none")
    name = chosen.get("name") or chosen.get("id")
    loads = live.get("board")
    if loads == "missing":
        return _check("board", "fail", "missing", board=name)
    if loads == "unpublished":
        return _check("board", "fail", "unpublished", board=name)
    if loads == "broken":
        return _check("board", "fail", "broken", board=name)
    errors = item.get("render_errors")
    if isinstance(errors, int) and errors > 0:
        return _check("board", "warn", "render_errors", board=name, count=errors)
    showing = item.get("showing")
    if showing and showing != chosen.get("id") and item["status"].get("state") == "working":
        # Not a fault on its own (a person may have opened another board on
        # it), but worth saying: it is not where its settings put it.
        return _check("board", "warn", "other_board", board=name)
    return _check("board", "ok", "loads", board=name)


def ha(item: dict[str, Any], live: dict[str, Any]) -> Check:
    if not live.get("ha_configured"):
        return _check("ha", "unknown", "not_set_up")
    if not live.get("ha_connected"):
        return _check("ha", "fail", "server")
    if item.get("source") == "tv" and item.get("ha_connected") is False:
        return _check("ha", "fail", "tv")
    return _check("ha", "ok", "connected")


def storage(item: dict[str, Any]) -> Check:
    free = item["vitals"].get("storage_free_mb")
    if not isinstance(free, (int, float)):
        return _check("storage", "unknown", "not_reported")
    mb = round(free)
    if free < STORAGE_LOW_MB:
        return _check("storage", "fail", "full", mb=mb)
    if free < STORAGE_TIGHT_MB:
        return _check("storage", "warn", "tight", mb=mb)
    return _check("storage", "ok", "room", mb=mb)


def update(item: dict[str, Any]) -> Check:
    software = item.get("software") or {}
    version = software.get("version")
    if not version:
        return _check("update", "unknown", "no_version")
    if software.get("update") == "failed":
        return _check("update", "fail", "failed", version=version)
    if software.get("update") in ("updating", "queued"):
        return _check("update", "ok", "updating", version=version, latest=software.get("latest"))
    if software.get("via_play"):
        # Kept up to date by its store: Google Play, or the Amazon Appstore (#91).
        return _check("update", "ok", "amazon" if software.get("store") == "amazon" else "play",
                      version=version)
    if software.get("behind"):
        return _check("update", "warn", "waiting", version=version, latest=software.get("latest"))
    if software.get("behind") is None:
        return _check("update", "unknown", "no_latest", version=version)
    return _check("update", "ok", "current", version=version)


def battery(item: dict[str, Any]) -> Check | None:
    vitals = item["vitals"]
    level = vitals.get("battery")
    if not isinstance(level, int):
        return None
    on_power = vitals.get("plugged") is True or vitals.get("charging") is True
    if vitals.get("battery_health") not in (None, "good", "unknown"):
        return _check("battery", "warn", "worn", percent=level, health=vitals["battery_health"])
    if level < BATTERY_LOW and not on_power:
        return _check("battery", "fail", "low", percent=level)
    if item.get("kind") == "tablet" and vitals.get("plugged") is False:
        return _check("battery", "warn", "unplugged", percent=level)
    return _check("battery", "ok", "charging" if vitals.get("charging") else "fine", percent=level)


def wifi(item: dict[str, Any]) -> Check | None:
    vitals = item["vitals"]
    dbm = vitals.get("wifi_rssi_dbm")
    if vitals.get("network") == "ethernet":
        return _check("wifi", "ok", "wired")
    if not isinstance(dbm, int):
        return None
    if dbm < WIFI_VERY_WEAK_DBM:
        return _check("wifi", "fail", "very_weak", dbm=dbm)
    if dbm < WIFI_WEAK_DBM:
        return _check("wifi", "warn", "weak", dbm=dbm)
    return _check("wifi", "ok", "good", dbm=dbm)


def temperature(item: dict[str, Any]) -> Check | None:
    vitals = item["vitals"]
    temp = vitals.get("temp_c")
    if not isinstance(temp, (int, float)):
        return None
    source = vitals.get("temp_source") or "cpu"
    warm, hot = (BATTERY_WARM_C, BATTERY_HOT_C) if source == "battery" else (CPU_WARM_C, CPU_HOT_C)
    celsius = round(temp)
    if temp >= hot:
        return _check("temperature", "fail", f"hot_{source}", celsius=celsius)
    if temp >= warm:
        return _check("temperature", "warn", f"warm_{source}", celsius=celsius)
    return _check("temperature", "ok", "fine", celsius=celsius)


def restarts(item: dict[str, Any]) -> Check | None:
    counted = item.get("restarts") or {}
    week = counted.get("week") or 0
    if not week:
        return None
    return _check("restarts", "warn" if week >= 3 else "ok", "week", count=week)


def alerts(item: dict[str, Any]) -> Check | None:
    """A TV that may not draw over other apps shows the doorbell, cameras and
    messages only while Homeframe is on screen (#91). Said, never a warning:
    nothing is broken, and a Fire TV has no setting that would allow it (only
    ADB can). Silent when it is allowed, and for an app too old to say."""
    if item.get("source") != "tv" or item.get("alerts_over_apps") is not False:
        return None
    return _check("alerts", "ok", "in_app_fire_tv" if item.get("fire_os") else "in_app")


def remote_access(live: dict[str, Any]) -> Check | None:
    """Remote access (SSH) is on for this screen: a line an owner should see
    when looking at its health, and never a fault (they turned it on)."""
    on = live.get("remote_access")
    if not on:
        return None
    if on.get("minutes") is None:
        return _check("remote_access", "ok", "on")
    return _check("remote_access", "ok", "on_timed", minutes=on["minutes"])


ORDER = ("fail", "warn")


def run(item: dict[str, Any], live: dict[str, Any]) -> dict[str, Any]:
    """Every check for this screen, and the verdict: the first that failed,
    else the first warning, else `None` (all good)."""
    checks = [
        reachable(item, live),
        drawing(item, live),
        board(item, live),
        ha(item, live),
        storage(item),
        update(item),
    ]
    checks += [c for c in (battery(item), wifi(item), temperature(item), restarts(item),
                           alerts(item), remote_access(live)) if c]
    verdict = next(
        (c for result in ORDER for c in checks if c["result"] == result),
        None,
    )
    return {"checks": checks, "verdict": verdict}
