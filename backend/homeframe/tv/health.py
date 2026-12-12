"""TV health: a small event log, the Health view, and a morning check-in.

Events come from the TV socket (connect / disconnect / crash) and from the TVs themselves
({"type": "event", "kind": ...}: screen_on, screen_off, morning_shown). Kept 14 days.

Every morning at 07:45 the server looks back over the night and, only if something went
wrong (a crash, a TV that stayed disconnected, a morning screen that was expected and never
showed, a panel that is offline or unwell), posts one Home Assistant notification. Through
the day it also checks that a TV set to go off after its morning screen did (each TV's
`morning_check`, config.py: nothing names a room or an entity of any house).

Ported from the Homeframe hub. Home Assistant is reached through whatever `bind()`
was given — Homeframe's own connection in the server — instead of a token file, and
the panels' half of the report comes straight from the panel registry rather than
being read back out of Home Assistant.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.core.timezone import start_of_day
from homeframe.tv import platform as tv_platform
from homeframe.tv import screen_watch
from homeframe.tv import store as db
from homeframe.tv.pubsub import hub

log = get_logger(__name__)
KEEP_DAYS = 14
# How long a morning screen stays up when it does not say (the TV app's own default for
# show_morning), how long after that a TV set to go off may take, and how often that is checked.
MORNING_MINUTES = 120
OFF_GRACE_S = 15 * 60
OFF_CHECK_MINUTES = 15

StateReader = Callable[[str], Awaitable[str | None]]
Notifier = Callable[[str, str, str], Awaitable[None]]
PanelReport = Callable[[], list[str]]


async def _no_state(_entity: str) -> str | None:
    return None


async def _no_notify(_title: str, _message: str, _notification_id: str) -> None:
    log.warning("tv_checkin_not_sent", reason="no Home Assistant bound")


_state: StateReader = _no_state
_notify: Notifier = _no_notify
_panels: PanelReport = list


def bind(*, state: StateReader, notify: Notifier, panels: PanelReport) -> None:
    """Point the check-in at Home Assistant and the panel registry."""
    global _state, _notify, _panels
    _state, _notify, _panels = state, notify, panels


async def _ha_state(entity: str) -> str | None:
    try:
        return await _state(entity)
    except Exception:  # noqa: BLE001 - a missing reading is not a failed check-in
        return None


def log_event(tv: str, kind: str, detail: str = "") -> None:
    db.x(
        "insert into events (tv, ts, kind, detail) values (?, ?, ?, ?)",
        tv,
        time.time(),
        kind,
        detail[:500],
    )


def prune() -> None:
    db.x("delete from events where ts < ?", time.time() - KEEP_DAYS * 86400)


def events(tv: str, since: float) -> list[dict[str, Any]]:
    return db.q(
        "select ts, kind, detail from events where tv = ? and ts >= ? order by ts", tv, since
    )


def _offline_spans(
    evs: list[dict[str, Any]], since: float, until: float, connected_at_start: bool
) -> list[tuple[float, float]]:
    """Disconnected periods inside [since, until] from connect/disconnect events."""
    spans, down = [], None if connected_at_start else since
    for e in evs:
        if e["kind"] == "disconnect" and down is None:
            down = e["ts"]
        elif e["kind"] == "connect" and down is not None:
            spans.append((down, e["ts"]))
            down = None
    if down is not None:
        spans.append((down, until))
    return spans


def summary(tv: dict[str, Any], since: float, until: float | None = None) -> dict[str, Any]:
    """What one TV did since `since`: reconnects, crashes, time offline, screen and morning."""
    until = until or time.time()
    evs = [e for e in events(tv["id"], since) if e["ts"] <= until]
    before = db.q(
        "select kind from events where tv = ? and ts < ? and kind in ('connect','disconnect') "
        "order by ts desc limit 1",
        tv["id"],
        since,
    )
    # nothing logged before the window (the log is new, or was pruned): assume it was connected
    # rather than count the whole stretch as an outage
    connected_at_start = not before or before[0]["kind"] == "connect"
    spans = _offline_spans(evs, since, until, connected_at_start)
    # short blips (Wi-Fi roam, app update) aren't worth reporting
    long_spans = [s for s in spans if s[1] - s[0] > 15 * 60]
    kinds = [e["kind"] for e in evs]
    return {
        "id": tv["id"],
        "name": tv["name"],
        "room": tv["room"],
        "reconnects": kinds.count("connect"),
        "crashes": kinds.count("crash"),
        "offline_minutes": round(sum(b - a for a, b in spans) / 60),
        "long_offline": [{"from": a, "to": b} for a, b in long_spans],
        "morning_shown": next((e["ts"] for e in evs if e["kind"] == "morning_shown"), None),
        "screen_off": [e["ts"] for e in evs if e["kind"] == "screen_off"][-3:],
        "screen_on": [e["ts"] for e in evs if e["kind"] == "screen_on"][-3:],
        "last_events": [
            {"ts": e["ts"], "kind": e["kind"], "detail": e["detail"]} for e in evs[-12:]
        ],
    }


async def panel_problems() -> list[str]:
    """The touch panels' half of the morning report, from the panel registry."""
    try:
        return list(_panels())
    except Exception:  # noqa: BLE001
        log.exception("tv_checkin_panels_failed")
        return []


def morning_settings(tv: dict[str, Any]) -> dict[str, Any]:
    """A TV's `morning_check` (config.py BASE): what its morning screen is expected to do."""
    try:
        cfg = json.loads(tv.get("config") or "{}")
    except ValueError:
        cfg = {}
    raw = cfg.get("morning_check") if isinstance(cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    expected = raw.get("expected")
    return {
        "expected": expected.strip() if isinstance(expected, str) else "",
        "off_after": raw.get("off_after") is True,
    }


def _minutes(detail: str) -> int:
    """How long a morning screen said it would stay up (its `morning_shown` detail)."""
    try:
        minutes = int(str(detail).strip())
    except ValueError:
        return MORNING_MINUTES
    return minutes if minutes > 0 else MORNING_MINUTES


def morning_showing(tv: dict[str, Any], now: float | None = None) -> bool:
    """Whether the TV is on its morning screen: its own word (the heartbeat's `morning`), else,
    from an app too old to say, a morning screen shown within the time it said it would stay
    up and no screen-off since."""
    row = db.tv_row(tv)
    said = row["state"].get("morning")
    if isinstance(said, bool):
        return said
    now = now or time.time()
    evs = events(tv["id"], now - 24 * 3600)
    shown = [e for e in evs if e["kind"] == "morning_shown"]
    if not shown:
        return False
    last = shown[-1]
    if now > last["ts"] + _minutes(last["detail"]) * 60:
        return False
    return not any(e["kind"] == "screen_off" and e["ts"] > last["ts"] for e in evs)


def _still_on(tv: dict[str, Any], evs: list[dict[str, Any]], shown: float) -> bool:
    """Still on Homeframe since the morning screen: no screen-off since it showed, the set
    still on (screen_watch, else the app), and Homeframe's home or screensaver up — not
    somebody watching something."""
    if any(e["kind"] == "screen_off" and e["ts"] > shown for e in evs):
        return False
    state = db.tv_row(tv)["state"]
    if not screen_watch.screen_on(tv["id"], state, online=hub.online(tv["id"])):
        return False
    return bool(state.get("home_visible") or state.get("screensaver_active"))


def _today(now: datetime) -> dict[str, Any]:
    rows = db.q("select report from checkins where day = ?", now.strftime("%Y-%m-%d"))
    if rows:
        return json.loads(rows[0]["report"])
    return {"day": now.strftime("%Y-%m-%d"), "at": now.timestamp(), "problems": [], "tvs": []}


def _save(report: dict[str, Any]) -> None:
    db.x(
        "insert or replace into checkins (day, report) values (?, ?)",
        report["day"],
        json.dumps(report),
    )


async def checkin(now: datetime | None = None) -> dict[str, Any]:
    """The overnight report: midnight until now (run at 07:45)."""
    now = now or datetime.now().astimezone()
    since = start_of_day(now).timestamp()
    # A TV that has never connected (added, not installed yet) has nothing to report.
    tvs = [t for t in db.q("select * from tvs order by created") if t["last_seen"]]
    problems, rows = [], []
    for t in tvs:
        s = summary(t, since, now.timestamp())
        # Expected this morning: the TV's `morning_check.expected` entity is on (a workday
        # sensor, say). No entity set, no expectation.
        expected = morning_settings(t)["expected"]
        s["morning_expected"] = (await _ha_state(expected) == "on") if expected else None
        rows.append(s)
        if s["crashes"]:
            problems.append(f"{t['name']}: Homeframe crashed {s['crashes']}x overnight")
        # An Apple TV app is connected only while it is open (docs/APPLE-TV.md):
        # away overnight is how it works, not a problem.
        for span in [] if tv_platform.is_apple(t) else s["long_offline"]:
            a = datetime.fromtimestamp(span["from"]).strftime("%-I:%M %p")
            b = datetime.fromtimestamp(span["to"]).strftime("%-I:%M %p")
            problems.append(f"{t['name']}: not connected to the hub {a}–{b}")
        if s["morning_expected"] and not s["morning_shown"]:
            problems.append(f"{t['name']}: the morning screen didn't show")
    panels = await panel_problems()
    problems += panels
    # What the morning-off check has already judged today stays judged.
    earlier = _today(now)
    report = {
        "day": now.strftime("%Y-%m-%d"),
        "at": now.timestamp(),
        "problems": problems
        + [p for p in earlier.get("off_problems", []) if p not in problems],
        "tvs": rows,
        "panels": panels,
        "off_problems": earlier.get("off_problems", []),
        "morning_judged": earlier.get("morning_judged", []),
    }
    _save(report)
    return report


async def notify(report: dict[str, Any]) -> None:
    # A morning-off problem was sent when it was found; the check-in only keeps it on record.
    problems = [p for p in report["problems"] if p not in report.get("off_problems", [])]
    if not problems:
        return
    try:
        await _notify(
            "Screens overnight",
            "\n".join(f"- {p}" for p in problems)
            + "\n\nDetails: screens admin → TVs → Health, and → Panels.",
            "homeframe_checkin",
        )
    except Exception:  # noqa: BLE001
        log.exception("tv_checkin_notify_failed")


async def morning_off_check(now: datetime | None = None) -> list[str]:
    """A TV set to go off after its morning screen (`morning_check.off_after`) should be off
    once that screen's time is up: as long as it said it would stay (its `morning_shown`
    detail), plus OFF_GRACE. Still on Homeframe then -> a problem, added to today's
    check-in and sent.

    Run every OFF_CHECK_MINUTES, each morning screen judged once, after its own end: a
    brief that started at 08:55 is judged at 11:10, not flagged at a fixed 09:15, and one
    that starts late and never goes off is still caught. A screen shown again before the
    first one's time was up (the brief brought back) is judged by the later one.
    """
    now = now or datetime.now().astimezone()
    since = start_of_day(now).timestamp()
    report = _today(now)
    judged = list(report.get("morning_judged", []))
    problems: list[str] = []
    for t in db.q("select * from tvs order by created"):
        if not morning_settings(t)["off_after"]:
            continue
        evs = events(t["id"], since)
        shows = [e for e in evs if e["kind"] == "morning_shown"]
        for i, shown in enumerate(shows):
            key = f"{t['id']}@{shown['ts']:.0f}"
            if key in judged:
                continue
            due = shown["ts"] + _minutes(shown["detail"]) * 60 + OFF_GRACE_S
            later = shows[i + 1]["ts"] if i + 1 < len(shows) else None
            if later is None and now.timestamp() < due:
                continue
            judged.append(key)
            if later is not None and later < due:
                continue
            if _still_on(t, evs, shown["ts"]):
                at = datetime.fromtimestamp(shown["ts"], now.tzinfo).strftime("%-I:%M %p")
                problems.append(
                    f"{t['name']}: still on at {now.strftime('%-I:%M %p')}, "
                    f"after the morning screen from {at}"
                )
    if judged != report.get("morning_judged", []):
        report["morning_judged"] = judged
        report["off_problems"] = report.get("off_problems", []) + problems
        report["problems"] = [p for p in report["problems"] if p not in problems] + problems
        _save(report)
    if problems:
        await notify({"problems": problems})
    return problems


def key_service_state(dump: str, service: str) -> str:
    """'bound', 'crashed' or 'off' for an accessibility service, from `dumpsys accessibility`.
    Android 11 (the Shields) marks a service "crashed" whenever its process dies (an update,
    or the system reclaiming a sleeping app) and does not bind it again by itself: the
    remote's sleep key and music-mode volume/mute then do nothing (2026-11-27)."""
    def section(name: str) -> str:
        for line in dump.splitlines():
            if name in line:
                return line
        return ""
    if service in section("Crashed services"):
        return "crashed"
    if service in section("Bound services") or "label=Homeframe" in section("Bound services"):
        return "bound"
    return "off"


#: How long Android is given to bind the service after it is re-set.
REBIND_SETTLE_S = 3.0


async def ensure_key_service(target: str, service: str) -> str:
    """Bind the app's key service again if Android left it crashed or unbound, and say
    how it ended: 'bound' (it was), 'rebound' (it is now), or 'crashed'/'off' (still,
    after the re-set). An install kills the app's process, and the Shields then leave
    the service "crashed" with the remote's keys dead (2026-11-27)."""
    from homeframe.tv import adb

    state = key_service_state(await adb.shell(target, "dumpsys accessibility", timeout=20),
                              service)
    if state == "bound":
        return "bound"
    # The same re-set an install does: the list emptied, then given back with the
    # service, and accessibility on.
    await adb.accessibility(target, add=service)
    await asyncio.sleep(REBIND_SETTLE_S)
    after = key_service_state(await adb.shell(target, "dumpsys accessibility", timeout=20),
                              service)
    return "rebound" if after == "bound" else after


async def key_service_watch() -> list[str]:
    """Every TV: if the app's key service is crashed or unbound while enabled, turn it on
    again (the same re-set an install does). The app cannot do this from a dead process."""
    from homeframe.tv import adb, migrate

    fixed: list[str] = []
    for t in db.q(
        "select id, last_ip, adb_port, state from tvs where coalesce(last_ip, '') != ''"
    ):
        if tv_platform.is_apple(t):
            continue  # no ADB, and no key service: the Siri Remote is the app's own
        try:
            target = await adb.connect(t["last_ip"], int(t.get("adb_port") or 5555))
            package = await migrate.app_package(target)
            service = adb.key_service(package)
            enabled = await adb.shell(target, "settings get secure enabled_accessibility_services")
            if service not in enabled:
                continue
            state = await ensure_key_service(target, service)
            if state != "bound":
                log.info("tv_key_service_rebound", tv=t["id"], now=state)
                fixed.append(t["id"])
        except Exception as exc:  # noqa: BLE001 - one TV away must not stop the others
            log.debug("tv_key_service_check_skipped", tv=t["id"], error=str(exc))
    return fixed


async def loop() -> None:
    """Daily: 00:45 a consistent copy of the TV database (before a nightly backup that
    copies the data directory), 07:45 the overnight check-in (+ prune); every
    OFF_CHECK_MINUTES the morning-screen auto-off check."""
    jobs = [((0, 45), "snapshot"), ((7, 45), "checkin")]
    while True:
        now = datetime.now().astimezone()
        upcoming = []
        for (h, m), name in jobs:
            at = now.replace(hour=h, minute=m, second=0, microsecond=0)
            upcoming.append((at if at > now else at + timedelta(days=1), name))
        step = OFF_CHECK_MINUTES * 60
        upcoming.append(
            (datetime.fromtimestamp((now.timestamp() // step + 1) * step).astimezone(), "off")
        )
        at, name = min(upcoming)
        await asyncio.sleep(max(0.0, (at - now).total_seconds()))
        try:
            if name == "snapshot":
                log.info("tv_db_snapshot", path=await asyncio.to_thread(db.snapshot))
            elif name == "checkin":
                await notify(await checkin())
                prune()
            else:
                await morning_off_check()
                await key_service_watch()
        except Exception:  # noqa: BLE001
            log.exception("tv_health_job_failed", job=name)


def latest_checkin() -> dict[str, Any] | None:
    rows = db.q("select report from checkins order by day desc limit 1")
    return json.loads(rows[0]["report"]) if rows else None
