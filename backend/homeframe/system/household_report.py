"""The household report (#239): how the house's screens and features are doing.

Local and opt-in. Nothing here makes a network call, and nothing is ever
sent anywhere: the report is read in the admin (Settings → System), or
downloaded by the owner as a file, by their own choice.

**Off is off.** The switch is the `household_report` feature (opt-in: never
switched on by an upgrade or the setup guide). While it is off, `sample`,
`used` and `update_result` return before touching anything: no record is
made, nothing is kept in memory, no file is written.

**What is kept**, while it is on: one small record per day (the house's local
date), at most `KEEP_DAYS` of them, older ones deleted as a new day starts:

    {"id": "2026-12-11", "samples": 288,
     "screens": {"panel:kitchen": {"online": 280, "self_restart": 1,
                 "watchdog": 0, "reconnect": 2, "asked": 1,
                 "updates": 1, "updates_ok": 1}},
     "features": {"music_mode": 3},
     "moments": {"doorbell_answered": 2, "announcements": 1}}

- `samples`: how many times that day the screens were looked at (every
  `SAMPLE_S`); a screen's `online` is in how many of those it was online, so
  uptime is `online / samples` and never a log of when.
- recoveries are the growth of the running totals a screen already reports
  (models/panel.py `restarts`, less `restarts_asked`, core/asked_restarts.py):
  nothing is counted twice, and the screens are not asked for anything new.
  `self_restart` is its app, browser or agent coming back on its own;
  `watchdog` is the agent's watchdog acting (a reboot, a Wi-Fi reset);
  `reconnect` is the screen seen online again after being seen offline.
- `updates`/`updates_ok`: updates of the screen's software that ended that
  day, and how many of them worked. A Pi's and a TV's are counted where the
  server ran them (provision/updates.py, tv/deploy.py). The tablet and phone
  app updates itself (an app store, the admin's install): one is counted when
  the app comes back on another version (api/agent.py), and always worked,
  since it is that new version that said so. An e-ink display's likewise, when
  it checks in with another firmware (eink/store.py `touch`).
- e-ink displays sleep between refreshes: one is online at a sample when it
  checked in on time (`eink_online`). They have no restart totals.
- `features`: for a feature of the registry, how many times it was used that
  day, counted where `USES` and `SERVICE_USES` say and nowhere else, and
  never past `DAILY_CAP`. A count of the feature: not who, not where, not
  when in the day, not what was played, said or shown.
- `moments`: how many times that day the house did one of `MOMENTS`, counted
  where the server already acts on it (`happened`): a doorbell ring answered
  on a screen (intercom/calls.py), an announcement made (tv/notes.py), a
  camera popped up by the camera rule (rules/camera.py), a person's morning
  brief shown on a screen or phone in the morning (api/brief.py, once per
  screen or phone a day). Never past `MOMENT_CAP`, and never who rang, what
  was said, which camera or whose brief. The ones that are a feature of the
  registry (`MOMENT_FEATURES`) count as a use of it too.

No names, no people, no addresses: a screen is its id, and its name is looked
up only when the report is read. A phone that is one person's own
(`use: personal`) is left out altogether. The download names no screen at all
("screen-1").
"""

from __future__ import annotations

import csv
import io
import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.panel import RESTART_KINDS
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

FEATURE_ID = "household_report"
COLLECTION = "household_report_days"
SCHEMA_VERSION = 1
#: How many days are kept. A day older than this is deleted when a new one starts.
KEEP_DAYS = 90
#: How often the screens are looked at.
SAMPLE_S = 300
#: The periods the report sums up.
PERIODS = (7, 30)
#: A feature's uses in one day are not counted past this.
DAILY_CAP = 20
#: A day holds at most this many screens, and no count goes past `COUNT_MAX`.
SCREENS_MAX = 200
COUNT_MAX = 9999

#: The restart kinds (models/panel.py) that are the agent's watchdog acting.
WATCHDOG_KINDS = frozenset({"reboot", "wifi"})

#: Feature use, counted in one place (FeatureUseMiddleware): a request that
#: succeeded on one of these routes is one use of the feature. Only what a
#: person in the house does with a feature, never its settings pages.
#: tests/unit/test_household_report.py holds every route and feature to exist.
USES: dict[tuple[str, str], str] = {
    ("POST", "/api/music/mode/start"): "music_mode",
    ("POST", "/api/music/play"): "music",
    ("POST", "/api/intercom/calls"): "intercom",
    ("POST", "/api/alarms"): "alarms",
    ("POST", "/api/alarms/{alarm_id}/{action}"): "alarms",
    ("POST", "/api/chores/{chore_id}/done"): "chores",
    ("POST", "/api/chores/routines/{routine_id}/steps/{index}"): "chores",
    ("POST", "/api/chores/pets/{pet_id}/fed"): "chores",
    ("POST", "/api/chores/rewards/{reward_id}/redeem"): "chores",
    ("POST", "/api/cook/progress/{slug}/step"): "recipes",
    ("POST", "/api/cook/timers"): "recipes",
    ("POST", "/api/mealie/mealplan"): "meal_plan",
    ("POST", "/api/voice/listen"): "voice_search",
    ("POST", "/api/photos/send"): "send_photo",
    ("POST", "/api/messages"): "notes",
    ("POST", "/api/rooms/{room}/tv/key"): "tv_remote",
    ("POST", "/api/rooms/{room}/tv/launch"): "tv_remote",
    ("POST", "/api/media/request"): "requests",
    ("POST", "/api/tv/request"): "requests",
    ("POST", "/api/media/watch"): "watch_on_tv",
    ("POST", "/api/ha/calendar/event"): "calendar_editing",
    ("POST", "/api/ha/calendar/event/update"): "calendar_editing",
    ("POST", "/api/ha/todo/add"): "todo_lists",
    ("POST", "/api/ha/todo/update"): "todo_lists",
    ("POST", "/api/frigate/webrtc"): "cameras",
    ("POST", "/api/gallery/{entry_id}/stage"): "community_gallery",
}

#: A tap on a board reaches Home Assistant as a service call over the screen's
#: socket (api/panel_ws/services.py): one use of boards, or of the feature the
#: kind of device belongs to.
SERVICE_USES: dict[str, str] = {
    "cover": "blinds",
    "climate": "thermostat",
    "vacuum": "vacuum",
}
SERVICE_DEFAULT = "boards"

#: What the house did, counted per day (#239): where each is counted is in
#: the module docstring. In this order on the page.
MOMENTS = ("doorbell_answered", "announcements", "camera_popups", "morning_briefs")
#: A moment that is also one use of a registry feature.
MOMENT_FEATURES: dict[str, str] = {
    "announcements": "announcements",
    "camera_popups": "camera_popups",
    "morning_briefs": "morning_brief",
}
#: A moment is not counted past this in one day.
MOMENT_CAP = 200

#: An e-ink display that was never told how long it sleeps counts as online
#: for this long after it last checked in (`eink_online`).
EINK_UNTIMED = timedelta(minutes=30)

#: The features whose use is counted at all. The rest (the weather, a photo
#: frame, night mode) show without anyone doing anything: the report says
#: "not counted" for those, never "never used".
COUNTED = (frozenset(USES.values()) | frozenset(SERVICE_USES.values()) | {SERVICE_DEFAULT}
           | frozenset(MOMENT_FEATURES.values()))

_SCREEN_COUNTS = (
    "online", "self_restart", "watchdog", "reconnect", "asked", "updates", "updates_ok",
)
_TOTALS = (*_SCREEN_COUNTS, "samples", "active_days")


@dataclass(frozen=True)
class Screen:
    """One screen as the sampler sees it now: what the server already knows."""

    source: str  # "panel", "tv" or "eink"
    id: str
    name: str
    online: bool
    restarts: dict[str, int] | None = None
    restarts_asked: dict[str, int] | None = None

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"


def _today() -> date:
    return datetime.now().astimezone().date()


def bucket(count: int) -> str:
    """A coarse word for how much: none, a few (1-5), some (6-20), many."""
    if count <= 0:
        return "none"
    if count <= 5:
        return "few"
    if count <= 20:
        return "some"
    return "many"


def _ints(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {
        k: int(v) for k, v in value.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


class HouseholdReport:
    def __init__(
        self,
        collection: Any,
        *,
        is_on: Callable[[], bool],
        today: Callable[[], date] = _today,
    ) -> None:
        self._col = collection
        self._is_on = is_on
        self._today = today
        self._lock = threading.RLock()
        #: Today's record while it is being counted, and whether it has
        #: changed since it was last written.
        self._day: dict[str, Any] | None = None
        self._dirty = False
        #: What each screen looked like at the last sample: to see a total
        #: grow. In memory only, and empty while the report is off.
        self._last: dict[str, tuple[bool, dict[str, int], dict[str, int]]] = {}
        #: Moments counted once a day (a brief per screen): today's keys, in
        #: memory only.
        self._once: set[tuple[str, str]] = set()

    # --- the switch ----------------------------------------------------------

    @property
    def on(self) -> bool:
        try:
            return bool(self._is_on())
        except Exception:  # noqa: BLE001 - a switch that cannot be read is off
            return False

    def _off(self) -> bool:
        """True when the report is off: and then nothing is held in memory."""
        if self.on:
            return False
        with self._lock:
            self._day = None
            self._dirty = False
            self._last.clear()
            self._once.clear()
        return True

    # --- today's record ------------------------------------------------------

    def _current(self) -> dict[str, Any]:
        """Today's record, started (and the old days pruned) when the day turns."""
        day_id = self._today().isoformat()
        if self._day is not None and self._day.get("id") == day_id:
            return self._day
        self._write()
        self._once.clear()
        try:
            found = dict(self._col.get(day_id))
        except (RecordNotFound, StorageError):
            found = {}
            self._prune()
        self._day = {
            "id": day_id,
            "schema_version": SCHEMA_VERSION,
            "samples": int(found.get("samples") or 0),
            "screens": {
                str(k): {c: int(v.get(c) or 0) for c in _SCREEN_COUNTS}
                for k, v in (found.get("screens") or {}).items()
                if isinstance(v, dict)
            },
            "features": _ints(found.get("features")),
            "moments": {k: v for k, v in _ints(found.get("moments")).items() if k in MOMENTS},
        }
        return self._day

    def _screen(self, day: dict[str, Any], key: str) -> dict[str, int] | None:
        screens = day["screens"]
        if key not in screens:
            if len(screens) >= SCREENS_MAX:
                return None
            screens[key] = dict.fromkeys(_SCREEN_COUNTS, 0)
        return screens[key]

    @staticmethod
    def _add(record: dict[str, int], what: str, by: int = 1) -> None:
        record[what] = min(COUNT_MAX, record.get(what, 0) + by)

    def _write(self) -> None:
        if self._day is None or not self._dirty:
            return
        try:
            self._col.put(self._day["id"], self._day)
            self._dirty = False
        except (StorageError, OSError) as exc:
            log.warning("household_report_write_failed", error=str(exc))

    def _prune(self) -> None:
        oldest = (self._today() - timedelta(days=KEEP_DAYS - 1)).isoformat()
        for day_id in self._col.list_ids():
            if day_id < oldest:
                try:
                    self._col.delete(day_id)
                except StorageError:
                    pass

    # --- recording (each returns at once while the report is off) ------------

    def used(self, feature_id: str) -> None:
        """A feature was used once. Kept as a count for the day, to `DAILY_CAP`."""
        if feature_id not in COUNTED or self._off():
            return
        with self._lock:
            features = self._current()["features"]
            if features.get(feature_id, 0) < DAILY_CAP:
                features[feature_id] = features.get(feature_id, 0) + 1
                self._dirty = True

    def happened(self, moment: str, once: str = "") -> None:
        """The house did one of `MOMENTS`. With `once`, counted only the first
        time that key says so today (the key is kept in memory, never written)."""
        if moment not in MOMENTS or self._off():
            return
        with self._lock:
            moments = self._current().setdefault("moments", {})
            if once:
                if (moment, once) in self._once:
                    return
                self._once.add((moment, once))
            if moments.get(moment, 0) < MOMENT_CAP:
                moments[moment] = moments.get(moment, 0) + 1
                self._dirty = True
        feature_id = MOMENT_FEATURES.get(moment)
        if feature_id:
            self.used(feature_id)

    def update_result(self, source: str, screen_id: str, *, ok: bool) -> None:
        """An update of a screen's software ended: it worked, or it did not."""
        if self._off():
            return
        with self._lock:
            record = self._screen(self._current(), f"{source}:{screen_id}")
            if record is None:
                return
            self._add(record, "updates")
            if ok:
                self._add(record, "updates_ok")
            self._dirty = True

    def sample(self, screens: Iterable[Screen]) -> None:
        """Look at the screens once (every `SAMPLE_S`), then write the day."""
        if self._off():
            return
        with self._lock:
            day = self._current()
            day["samples"] = min(COUNT_MAX, day["samples"] + 1)
            seen: set[str] = set()
            for screen in screens:
                record = self._screen(day, screen.key)
                if record is None:
                    continue
                seen.add(screen.key)
                totals, asked = _ints(screen.restarts), _ints(screen.restarts_asked)
                before = self._last.get(screen.key)
                if screen.online:
                    self._add(record, "online")
                if before is not None:
                    was_online, had, had_asked = before
                    if screen.online and not was_online:
                        self._add(record, "reconnect")
                    self._grown(record, totals, had, asked, had_asked)
                self._last[screen.key] = (screen.online, totals, asked)
            for gone in set(self._last) - seen:
                del self._last[gone]
            self._dirty = True
            self._write()

    def _grown(
        self,
        record: dict[str, int],
        totals: dict[str, int],
        had: dict[str, int],
        asked: dict[str, int],
        had_asked: dict[str, int],
    ) -> None:
        """Count the restarts since the last look, the asked-for ones apart."""
        for kind in RESTART_KINDS:
            if kind not in totals or kind not in had:
                continue
            grew = max(0, totals[kind] - had[kind])
            if not grew:
                continue
            was_asked = min(grew, max(0, asked.get(kind, 0) - had_asked.get(kind, 0)))
            own = grew - was_asked
            if was_asked:
                self._add(record, "asked", was_asked)
            if own:
                self._add(record, "watchdog" if kind in WATCHDOG_KINDS else "self_restart", own)

    def flush(self) -> None:
        """Write what is counted so far (the server is stopping)."""
        if self._off():
            return
        with self._lock:
            self._write()

    # --- deleting ------------------------------------------------------------

    def delete_all(self) -> int:
        """Delete every day that was kept. The switch stays as it is."""
        with self._lock:
            self._day = None
            self._dirty = False
            self._last.clear()
            self._once.clear()
            removed = 0
            for day_id in self._col.list_ids():
                try:
                    self._col.delete(day_id)
                    removed += 1
                except StorageError:
                    pass
        log.info("household_report_deleted", days=removed)
        return removed

    # --- reading -------------------------------------------------------------

    def days(self, count: int) -> list[dict[str, Any]]:
        """The kept records of the last `count` days, today's included, oldest first."""
        today = self._today()
        first = (today - timedelta(days=count - 1)).isoformat()
        with self._lock:
            self._write()
            out = []
            for day_id in sorted(self._col.list_ids()):
                if not first <= day_id <= today.isoformat():
                    continue
                try:
                    out.append(dict(self._col.get(day_id)))
                except (RecordNotFound, StorageError):
                    continue
        return out

    def days_kept(self) -> list[str]:
        with self._lock:
            self._write()
            return sorted(self._col.list_ids())

    def put_day(self, record: dict[str, Any]) -> None:
        """Write one day as given (the demo's sample, the tests)."""
        with self._lock:
            self._col.put(record["id"], {"schema_version": SCHEMA_VERSION, **record})
            if self._day is not None and self._day.get("id") == record["id"]:
                self._day = None
                self._dirty = False


# --- the screens, as the server already knows them ---------------------------------


def screens_now(ctx: Any) -> list[Screen]:
    """Every shared screen and TV: whether it is online and its restart totals,
    read from the records the server keeps anyway. A person's own phone is
    not a screen of the house and is left out."""
    out: list[Screen] = []
    try:
        for panel in ctx.panels.list():
            if panel.use == "personal":
                continue
            out.append(Screen(
                "panel", panel.id, panel.name, bool(panel.is_online),
                panel.health.restarts, panel.health.restarts_asked,
            ))
    except Exception:  # noqa: BLE001 - one source down must not blank the other
        log.warning("household_report_read_failed", what="panels")
    try:
        from homeframe.tv import tvs as tv_store

        for tv in tv_store.listing():
            state = tv.get("state") if isinstance(tv.get("state"), dict) else {}
            out.append(Screen(
                "tv", str(tv["id"]), str(tv.get("name") or tv.get("room") or tv["id"]),
                bool(tv.get("connected")), state.get("restarts"), state.get("restarts_asked"),
            ))
    except Exception:  # noqa: BLE001 - a house with no TVs has no TV store
        log.debug("household_report_read_failed", what="tvs")
    try:
        from homeframe.eink.store import EinkStore

        now = datetime.now(UTC)
        for display in EinkStore(ctx.store).list():
            if display.status != "active":
                continue
            out.append(Screen("eink", display.id, display.name, eink_online(display, now)))
    except Exception:  # noqa: BLE001 - nor may the e-ink displays
        log.warning("household_report_read_failed", what="eink")
    return out


def eink_online(display: Any, now: datetime) -> bool:
    """An e-ink display sleeps between refreshes, so "online" is "checked in
    on time": seen, and not late by its own interval (eink/models.py
    `overdue`). One never told an interval is online for `EINK_UNTIMED`
    after it was last seen."""
    if not display.last_seen:
        return False
    if display.last_refresh_seconds:
        return not display.overdue(now)
    try:
        seen = datetime.fromisoformat(display.last_seen)
    except ValueError:
        return False
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=UTC)
    return now - seen <= EINK_UNTIMED


def for_context(ctx: Any) -> HouseholdReport:
    """This server's report: switched by the `household_report` feature."""
    from homeframe.features import registry
    from homeframe.features.gates import FeatureGates
    from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

    gates = FeatureGates(
        ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
    )

    def is_on() -> bool:
        feature = registry.load().feature(FEATURE_ID)
        return feature is not None and gates.enabled(feature)

    return HouseholdReport(ctx.store.collection(COLLECTION, revisions=False), is_on=is_on)


async def run(ctx: Any, report: HouseholdReport) -> None:
    """Look at the screens every `SAMPLE_S`, for as long as the server runs.
    While the report is off each turn does nothing at all."""
    import asyncio

    while True:
        await asyncio.sleep(SAMPLE_S)
        try:
            if report.on:
                screens = await asyncio.to_thread(screens_now, ctx)
                await asyncio.to_thread(report.sample, screens)
        except Exception:  # noqa: BLE001 - the report must never stop the server
            log.warning("household_report_sample_failed")


# --- the summary -----------------------------------------------------------------


def _period(
    days: list[dict[str, Any]],
    length: int,
    screens: list[Screen],
    features: list[dict[str, Any]],
) -> dict[str, Any]:
    names = {s.key: s for s in screens}
    per: dict[str, dict[str, int]] = {}
    used: dict[str, dict[str, Any]] = {}
    happened = {moment: {"count": 0, "days": 0} for moment in MOMENTS}
    for day in days:
        for moment, count in _ints(day.get("moments")).items():
            if moment in happened and count > 0:
                happened[moment]["count"] += count
                happened[moment]["days"] += 1
        samples = int(day.get("samples") or 0)
        for key, record in (day.get("screens") or {}).items():
            total = per.setdefault(key, dict.fromkeys(_TOTALS, 0))
            for count in _SCREEN_COUNTS:
                total[count] += int(record.get(count) or 0)
            total["samples"] += samples
            if int(record.get("online") or 0) > 0:
                total["active_days"] += 1
        for feature_id, count in _ints(day.get("features")).items():
            if count <= 0:
                continue
            entry = used.setdefault(feature_id, {"days": 0, "count": 0, "last": None})
            entry["days"] += 1
            entry["count"] += count
            entry["last"] = day.get("id")
    rows = []
    for key in sorted(set(per) | set(names)):
        total = per.get(key) or dict.fromkeys(_TOTALS, 0)
        known = names.get(key)
        source, _, screen_id = key.partition(":")
        rows.append({
            "key": key,
            "source": source,
            "id": screen_id,
            # A screen that has since been removed has no name anymore.
            "name": known.name if known else None,
            "active_days": total["active_days"],
            "uptime_percent": (
                round(100 * min(total["online"], total["samples"]) / total["samples"], 1)
                if total["samples"] else None
            ),
            "online_minutes": total["online"] * SAMPLE_S // 60,
            "self_restarts": total["self_restart"],
            "watchdog_recoveries": total["watchdog"],
            "reconnects": total["reconnect"],
            "asked_restarts": total["asked"],
            "updates": {"tried": total["updates"], "ok": total["updates_ok"]},
        })
    rows.sort(key=lambda r: (r["name"] is None, (r["name"] or r["key"]).lower()))
    listed = []
    for feature in features:
        entry = used.get(feature["id"]) or {"days": 0, "count": 0, "last": None}
        counted = feature["id"] in COUNTED
        listed.append({
            **feature,
            "counted": counted,
            "used_days": entry["days"] if counted else None,
            "uses": bucket(entry["count"]) if counted else None,
            "last_used": entry["last"] if counted else None,
        })
    return {
        "days": length,
        "days_recorded": len(days),
        "from": days[0].get("id") if days else None,
        "to": days[-1].get("id") if days else None,
        "screens_total": len(rows),
        "screens_active": sum(1 for r in rows if r["active_days"] > 0),
        "screens": rows,
        "updates": {
            "tried": sum(r["updates"]["tried"] for r in rows),
            "ok": sum(r["updates"]["ok"] for r in rows),
        },
        "features": listed,
        "moments": [{"id": moment, **happened[moment]} for moment in MOMENTS],
    }


def summary(
    report: HouseholdReport, screens: list[Screen], features: list[dict[str, Any]]
) -> dict[str, Any]:
    """What the admin page shows: the switch, what is kept, and each period.

    `features` is the registry's, as `{id, name, enabled, help_article}`.
    """
    kept = report.days_kept()
    return {
        "enabled": report.on,
        "stays_local": True,
        "keep_days": KEEP_DAYS,
        "sample_minutes": SAMPLE_S // 60,
        "days_kept": len(kept),
        "since": kept[0] if kept else None,
        "periods": {
            str(length): _period(report.days(length), length, screens, features)
            for length in PERIODS
        },
    }


# --- the download ----------------------------------------------------------------


def anonymous(found: dict[str, Any]) -> dict[str, Any]:
    """The summary with no screen named: "screen-1", in a steady order. The
    file may end up attached to a bug report, and a screen's name or id is
    the house's ("Emma's room")."""
    labels: dict[str, str] = {}
    for period in found["periods"].values():
        for row in period["screens"]:
            labels.setdefault(row["key"], f"screen-{len(labels) + 1}")
    out = json.loads(json.dumps(found))
    for period in out["periods"].values():
        for row in period["screens"]:
            row["name"] = labels[row.pop("key")]
            del row["id"]
        for feature in period["features"]:
            feature.pop("help_article", None)
    return out


CSV_COLUMNS = (
    "section", "period_days", "name", "kind", "active_days", "uptime_percent",
    "self_restarts", "watchdog_recoveries", "reconnects", "asked_restarts",
    "updates_tried", "updates_ok", "feature_on", "counted", "used_days", "uses", "count",
)


def as_csv(found: dict[str, Any]) -> str:
    """The anonymous summary as one table: a row per screen and per feature,
    for each period."""
    out = io.StringIO()
    writer = csv.DictWriter(out, CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for length, period in anonymous(found)["periods"].items():
        for row in period["screens"]:
            writer.writerow({
                "section": "screen", "period_days": length, "name": row["name"],
                "kind": row["source"], "active_days": row["active_days"],
                "uptime_percent": "" if row["uptime_percent"] is None else row["uptime_percent"],
                "self_restarts": row["self_restarts"],
                "watchdog_recoveries": row["watchdog_recoveries"],
                "reconnects": row["reconnects"], "asked_restarts": row["asked_restarts"],
                "updates_tried": row["updates"]["tried"], "updates_ok": row["updates"]["ok"],
            })
        for feature in period["features"]:
            writer.writerow({
                "section": "feature", "period_days": length, "name": feature["id"],
                "feature_on": "yes" if feature["enabled"] else "no",
                "counted": "yes" if feature["counted"] else "no",
                "used_days": "" if feature["used_days"] is None else feature["used_days"],
                "uses": feature["uses"] or "",
            })
        for moment in period.get("moments") or []:
            writer.writerow({
                "section": "moment", "period_days": length, "name": moment["id"],
                "used_days": moment["days"], "count": moment["count"],
            })
    return out.getvalue()


def as_json(found: dict[str, Any]) -> str:
    return json.dumps(anonymous(found), indent=2, sort_keys=True) + "\n"


# --- a made-up month, for the demo ------------------------------------------------


def sample_days(today: date, screen_keys: list[str], count: int = 30) -> list[dict[str, Any]]:
    """Thirty made-up days for the demo house (demo/seed.py): steady screens,
    one that restarts now and then, a few features in daily use. The same
    every time, so the demo's capture does not move."""
    every_day = ("boards", "music", "chores", "todo_lists")
    some_days = (("music_mode", 3), ("recipes", 4), ("notes", 2), ("blinds", 2), ("intercom", 6))
    days = []
    for back in range(count - 1, -1, -1):
        samples = 288 if back else 108
        screens = {}
        for index, key in enumerate(screen_keys):
            flaky = index == 1
            record = dict.fromkeys(_SCREEN_COUNTS, 0)
            record["online"] = samples - (12 if flaky and back % 5 == 2 else 0)
            if flaky and back % 5 == 2:
                record["self_restart"] = 1
                record["reconnect"] = 1
            if back == 9:
                record.update(asked=1, updates=1, updates_ok=1)
            if back == 20 and index == 0:
                record.update(asked=1, updates=2, updates_ok=1)
            screens[key] = record
        features = {name: 6 + (back + i) % 9 for i, name in enumerate(every_day)}
        features["boards"] = DAILY_CAP
        for name, every in some_days:
            if back % every == 0:
                features[name] = 1 + back % 3
        moments = {"morning_briefs": 2 + back % 2}
        if back % 3 == 0:
            moments["doorbell_answered"] = 1 + back % 2
        if back % 4 == 1:
            moments["camera_popups"] = 2
        if back % 7 == 3:
            moments["announcements"] = 1
        for moment, feature_id in MOMENT_FEATURES.items():
            if moments.get(moment):
                features[feature_id] = min(DAILY_CAP, moments[moment])
        days.append({
            "id": (today - timedelta(days=back)).isoformat(),
            "samples": samples,
            "screens": screens,
            "features": features,
            "moments": moments,
        })
    return days


# --- the one report of this server -----------------------------------------------

_active: HouseholdReport | None = None


def bind(report: HouseholdReport | None) -> None:
    """The report the hooks below count into (core/context.py binds it)."""
    global _active  # noqa: PLW0603 - one per server process, like asked_restarts
    _active = report


def active() -> HouseholdReport | None:
    return _active


def used(feature_id: str) -> None:
    """Hook: a feature was used once. Never raises; nothing while off."""
    report = _active
    if report is None:
        return
    try:
        report.used(feature_id)
    except Exception:  # noqa: BLE001 - counting must never break what was counted
        log.warning("household_report_hook_failed", hook="used")


def used_service(domain: str) -> None:
    """Hook: a screen sent Home Assistant a service call (a tap on a board)."""
    used(SERVICE_USES.get(domain, SERVICE_DEFAULT))


def happened(moment: str, once: str = "") -> None:
    """Hook: the house did one of `MOMENTS`. Never raises; nothing while off."""
    report = _active
    if report is None:
        return
    try:
        report.happened(moment, once)
    except Exception:  # noqa: BLE001 - counting must never break what was counted
        log.warning("household_report_hook_failed", hook="happened")


def update_result(source: str, screen_id: str, *, ok: bool) -> None:
    """Hook: an update of a screen's software ended."""
    report = _active
    if report is None:
        return
    try:
        report.update_result(source, str(screen_id), ok=ok)
    except Exception:  # noqa: BLE001
        log.warning("household_report_hook_failed", hook="update_result")


class FeatureUseMiddleware:
    """Counts a feature's use where every request passes: a request that
    succeeded on a route in `USES`. The table is the whole of it; no route
    knows it is counted."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or _active is None:
            await self.app(scope, receive, send)
            return
        status_code = 500

        async def send_status(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        await self.app(scope, receive, send_status)
        if status_code < 400:
            feature_id = USES.get((scope["method"], _template(scope)))
            if feature_id:
                used(feature_id)


def _template(scope: dict[str, Any]) -> str:
    """The request's path with each path parameter put back as `{name}`:
    the route's full template, however its router was included."""
    parts = str(scope.get("path") or "").split("/")
    start = 0
    for name, value in (scope.get("path_params") or {}).items():
        for index in range(start, len(parts)):
            if parts[index] == str(value):
                parts[index] = "{" + name + "}"
                start = index + 1
                break
    return "/".join(parts)
