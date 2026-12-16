"""The household report (#239; system/household_report.py).

Pinned:

- off is off: while the switch is off nothing is counted, nothing is held in
  memory and no file is written, whatever the hooks are told;
- a day is one bounded record: online checks, recoveries as the growth of the
  totals a screen already reports (asked-for restarts apart), update results,
  and a feature count that stops at the daily cap;
- at most `KEEP_DAYS` days are kept; "delete" removes every one;
- the 7 and 30 day summaries, the coarse words for "how much", and a download
  that names no screen;
- feature use is counted in one place, from a table whose every route and
  feature exists.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from homeframe.features import registry
from homeframe.storage.json_store import JsonStore
from homeframe.system import household_report as hr
from homeframe.system.household_report import HouseholdReport, Screen

DAY = date(2026, 12, 11)
FEATURES = [
    {"id": "music_mode", "name": "Whole-home music", "enabled": True, "help_article": "music-mode"},
    {"id": "intercom", "name": "Intercom", "enabled": True, "help_article": "intercom"},
    {"id": "weather", "name": "Weather", "enabled": True, "help_article": "weather"},
]


class House:
    """A report over a real collection in tmp, with a switch and a date to set."""

    def __init__(self, tmp_path: Path, *, on: bool = True) -> None:
        self.on = on
        self.day = DAY
        self.root = tmp_path / "store"
        self.col = JsonStore(self.root).collection(hr.COLLECTION, revisions=False)
        self.report = HouseholdReport(self.col, is_on=lambda: self.on, today=lambda: self.day)

    def files(self) -> list[str]:
        return sorted(p.name for p in self.root.rglob("*.json"))


@pytest.fixture
def house(tmp_path: Path) -> House:
    return House(tmp_path)


@pytest.fixture(autouse=True)
def _unbound():
    yield
    hr.bind(None)


def wall(online: bool = True, **totals: int) -> Screen:
    asked = {k[6:]: v for k, v in totals.items() if k.startswith("asked_")}
    own = {k: v for k, v in totals.items() if not k.startswith("asked_")}
    return Screen("panel", "kitchen", "Kitchen wall", online, own or None, asked or None)


# --- off is off --------------------------------------------------------------------


def test_off_records_nothing_at_all(tmp_path: Path) -> None:
    house = House(tmp_path, on=False)
    hr.bind(house.report)
    house.report.sample([wall(app=3)])
    house.report.sample([wall(app=5)])
    house.report.used("music_mode")
    house.report.update_result("panel", "kitchen", ok=True)
    hr.used("music_mode")
    hr.used_service("light")
    hr.update_result("tv", "1", ok=False)
    house.report.flush()
    assert house.files() == []
    assert house.report._day is None  # noqa: SLF001
    assert house.report._last == {}  # noqa: SLF001
    assert house.report.days_kept() == []


def test_turning_it_off_stops_the_counting_and_forgets_the_baseline(house: House) -> None:
    house.report.sample([wall(app=1)])
    house.on = False
    house.report.sample([wall(app=4)])
    house.report.used("music_mode")
    assert house.report._last == {}  # noqa: SLF001
    house.on = True
    # The restarts made while it was off are nobody's business: a new baseline.
    house.report.sample([wall(app=4)])
    (day,) = house.report.days(1)
    assert day["samples"] == 2
    assert day["screens"]["panel:kitchen"]["self_restart"] == 0
    assert day["features"] == {}


def test_a_switch_that_cannot_be_read_is_off(tmp_path: Path) -> None:
    house = House(tmp_path)

    def broken() -> bool:
        raise RuntimeError("no store")

    report = HouseholdReport(house.col, is_on=broken, today=lambda: DAY)
    report.sample([wall()])
    assert house.files() == []


# --- a day ---------------------------------------------------------------------------


def test_a_day_counts_online_checks_and_recoveries_by_kind(house: House) -> None:
    report = house.report
    report.sample([wall(app=2, reboot=0, wifi=1, kiosk=5, asked_kiosk=5)])
    # Its browser crashed once, the watchdog rebooted it once, and an update
    # restarted its kiosk (asked for: not a recovery).
    report.sample([wall(app=3, reboot=1, wifi=1, kiosk=6, asked_kiosk=6)])
    report.sample([wall(online=False, app=3, reboot=1, wifi=1, kiosk=6, asked_kiosk=6)])
    report.sample([wall(app=3, reboot=1, wifi=2, kiosk=6, asked_kiosk=6)])
    (day,) = report.days(1)
    assert day["id"] == "2026-12-11"
    assert day["samples"] == 4
    assert day["screens"]["panel:kitchen"] == {
        "online": 3, "self_restart": 1, "watchdog": 2, "reconnect": 1, "asked": 1,
        "updates": 0, "updates_ok": 0,
    }


def test_the_first_look_is_a_baseline_and_a_reset_total_is_not_a_restart(house: House) -> None:
    house.report.sample([wall(app=40)])
    house.report.sample([wall(app=0)])  # reinstalled: its totals start again
    (day,) = house.report.days(1)
    assert day["screens"]["panel:kitchen"]["self_restart"] == 0


def test_a_day_holds_no_names_and_nothing_but_counts(house: House) -> None:
    house.report.sample([wall(app=1)])
    house.report.used("music_mode")
    text = (house.root / hr.COLLECTION / "2026-12-11.json").read_text()
    assert "Kitchen wall" not in text
    record = json.loads(text)
    assert set(record) == {"id", "schema_version", "samples", "screens", "features", "moments"}
    assert record["moments"] == {}
    assert all(isinstance(v, int) for s in record["screens"].values() for v in s.values())


def test_feature_use_is_a_count_that_stops_at_the_daily_cap(house: House) -> None:
    for _ in range(hr.DAILY_CAP + 30):
        house.report.used("music_mode")
    house.report.used("not_a_feature")
    house.report.used("weather")  # not a counted feature
    house.report.flush()
    (day,) = house.report.days(1)
    assert day["features"] == {"music_mode": hr.DAILY_CAP}


def test_update_results_are_counted_per_screen(house: House) -> None:
    house.report.update_result("panel", "kitchen", ok=True)
    house.report.update_result("panel", "kitchen", ok=False)
    house.report.update_result("tv", "2", ok=True)
    (day,) = house.report.days(1)
    assert day["screens"]["panel:kitchen"]["updates"] == 2
    assert day["screens"]["panel:kitchen"]["updates_ok"] == 1
    assert day["screens"]["tv:2"]["updates_ok"] == 1


def test_a_day_is_bounded(house: House) -> None:
    many = [Screen("panel", f"s{i}", "x", True) for i in range(hr.SCREENS_MAX + 20)]
    house.report.sample(many)
    (day,) = house.report.days(1)
    assert len(day["screens"]) == hr.SCREENS_MAX


def test_counting_goes_on_in_the_same_day_after_a_restart(house: House) -> None:
    house.report.sample([wall()])
    house.report.used("intercom")
    house.report.flush()
    again = HouseholdReport(house.col, is_on=lambda: True, today=lambda: DAY)
    again.sample([wall()])
    again.used("intercom")
    (day,) = again.days(1)
    assert day["samples"] == 2
    assert day["screens"]["panel:kitchen"]["online"] == 2
    assert day["features"] == {"intercom": 2}


# --- retention and delete ------------------------------------------------------------


def test_only_the_last_ninety_days_are_kept(house: House) -> None:
    assert hr.KEEP_DAYS == 90
    for back in range(hr.KEEP_DAYS + 15, -1, -1):
        house.day = DAY - timedelta(days=back)
        house.report.sample([wall()])
    kept = house.report.days_kept()
    assert len(kept) == hr.KEEP_DAYS
    assert kept[0] == (DAY - timedelta(days=hr.KEEP_DAYS - 1)).isoformat()
    assert kept[-1] == DAY.isoformat()
    assert len(house.files()) == hr.KEEP_DAYS


def test_delete_removes_every_day_and_the_report_starts_again(house: House) -> None:
    for back in (3, 2, 1, 0):
        house.day = DAY - timedelta(days=back)
        house.report.sample([wall(app=back)])
    house.report.used("music_mode")
    assert house.report.delete_all() == 4
    assert house.files() == []
    assert house.report.days_kept() == []
    # Still on: it starts again from empty, with a new baseline.
    house.report.sample([wall(app=9)])
    (day,) = house.report.days(1)
    assert day["samples"] == 1 and day["features"] == {}
    assert day["screens"]["panel:kitchen"]["self_restart"] == 0


# --- the summary ---------------------------------------------------------------------


def _month(house: House) -> None:
    for back in range(29, -1, -1):
        house.report.put_day({
            "id": (DAY - timedelta(days=back)).isoformat(),
            "samples": 100,
            "screens": {
                "panel:kitchen": {"online": 100, "self_restart": 0, "watchdog": 0, "reconnect": 0,
                                  "asked": 0, "updates": 1 if back == 10 else 0,
                                  "updates_ok": 1 if back == 10 else 0},
                "panel:hall": {"online": 50 if back < 7 else 0, "self_restart": 1, "watchdog": 0,
                               "reconnect": 2, "asked": 1, "updates": 1 if back == 3 else 0,
                               "updates_ok": 0},
                "tv:9": {"online": 0, "self_restart": 0, "watchdog": 0, "reconnect": 0,
                         "asked": 0, "updates": 0, "updates_ok": 0},
            },
            "features": {"music_mode": 2} if back in (1, 4, 20) else {},
        })


def test_summary_of_7_and_30_days(house: House) -> None:
    _month(house)
    screens = [
        Screen("panel", "kitchen", "Kitchen wall", True),
        Screen("panel", "hall", "Hall tablet", True),
    ]
    found = hr.summary(house.report, screens, FEATURES)
    assert found["enabled"] is True and found["stays_local"] is True
    assert found["keep_days"] == 90 and found["days_kept"] == 30
    week, month = found["periods"]["7"], found["periods"]["30"]
    assert week["days_recorded"] == 7 and month["days_recorded"] == 30
    assert (week["screens_active"], week["screens_total"]) == (2, 3)
    by = {row["key"]: row for row in week["screens"]}
    assert by["panel:kitchen"]["uptime_percent"] == 100.0
    assert by["panel:kitchen"]["active_days"] == 7
    assert by["panel:hall"]["uptime_percent"] == 50.0
    assert by["panel:hall"]["online_minutes"] == 7 * 50 * 5
    assert by["panel:hall"]["self_restarts"] == 7 and by["panel:hall"]["reconnects"] == 14
    assert by["panel:hall"]["asked_restarts"] == 7
    assert by["panel:hall"]["updates"] == {"tried": 1, "ok": 0}
    # A screen that has since been removed has no name, and was never on.
    assert by["tv:9"]["name"] is None and by["tv:9"]["active_days"] == 0
    assert week["screens"][-1]["key"] == "tv:9"
    assert week["updates"] == {"tried": 1, "ok": 0}
    assert month["updates"] == {"tried": 2, "ok": 1}
    month_by = {row["key"]: row for row in month["screens"]}
    assert month_by["panel:hall"]["active_days"] == 7
    assert month_by["panel:hall"]["uptime_percent"] == round(100 * 350 / 3000, 1)

    features = {f["id"]: f for f in week["features"]}
    assert features["music_mode"]["uses"] == "few" and features["music_mode"]["used_days"] == 2
    assert features["music_mode"]["last_used"] == (DAY - timedelta(days=1)).isoformat()
    assert features["intercom"]["uses"] == "none" and features["intercom"]["counted"] is True
    # The weather shows without anyone doing anything: "not counted", never "never used".
    assert features["weather"]["counted"] is False and features["weather"]["uses"] is None
    assert {f["id"]: f for f in month["features"]}["music_mode"]["uses"] == "some"


def test_how_much_is_a_coarse_word() -> None:
    assert [hr.bucket(n) for n in (0, 1, 5, 6, 20, 21, 500)] == [
        "none", "few", "few", "some", "some", "many", "many",
    ]


def test_an_empty_report_reads_as_empty(house: House) -> None:
    found = hr.summary(house.report, [Screen("panel", "kitchen", "Kitchen wall", True)], FEATURES)
    assert found["days_kept"] == 0 and found["since"] is None
    week = found["periods"]["7"]
    assert week["days_recorded"] == 0
    assert week["screens"][0]["uptime_percent"] is None
    assert house.files() == []  # reading writes nothing


def test_the_download_names_no_screen(house: House) -> None:
    _month(house)
    screens = [Screen("panel", "kitchen", "Kitchen wall", True)]
    found = hr.summary(house.report, screens, FEATURES)
    as_json, as_csv = hr.as_json(found), hr.as_csv(found)
    for text in (as_json, as_csv):
        assert "Kitchen" not in text and "kitchen" not in text and "hall" not in text
        assert "screen-1" in text
    rows = list(csv.DictReader(io.StringIO(as_csv)))
    assert tuple(rows[0]) == hr.CSV_COLUMNS
    assert {r["section"] for r in rows} == {"screen", "feature", "moment"}
    assert {r["period_days"] for r in rows} == {"7", "30"}
    music = next(r for r in rows if r["name"] == "music_mode" and r["period_days"] == "30")
    assert (music["feature_on"], music["counted"], music["used_days"], music["uses"]) == (
        "yes", "yes", "3", "some",
    )
    data = json.loads(as_json)
    assert {row["name"] for row in data["periods"]["7"]["screens"]} == {
        "screen-1", "screen-2", "screen-3",
    }
    assert all("id" not in row and "key" not in row for row in data["periods"]["7"]["screens"])


def test_the_demo_sample_is_a_month_that_never_moves() -> None:
    days = hr.sample_days(DAY, ["panel:a", "panel:b", "tv:1"])
    assert days == hr.sample_days(DAY, ["panel:a", "panel:b", "tv:1"])
    assert len(days) == 30 and days[-1]["id"] == DAY.isoformat()
    for day in days:
        assert all(0 <= s["online"] <= day["samples"] for s in day["screens"].values())
        assert all(0 < n <= hr.DAILY_CAP for n in day["features"].values())
        assert set(day["features"]) <= hr.COUNTED
        assert set(day["moments"]) <= set(hr.MOMENTS)
        assert all(0 < n <= hr.MOMENT_CAP for n in day["moments"].values())


# --- what the house did (#239) ------------------------------------------------------


def test_moments_are_counted_per_day_and_summed_per_period(house: House) -> None:
    hr.bind(house.report)
    hr.happened("doorbell_answered")
    hr.happened("doorbell_answered")
    hr.happened("announcements")
    hr.happened("camera_popups")
    # A brief is one a day per screen or phone, however often it is read.
    for _ in range(5):
        hr.happened("morning_briefs", once="panel:kitchen")
    hr.happened("morning_briefs", once="user:alex")
    hr.happened("not_a_moment")
    house.report.flush()
    day = house.col.get(DAY.isoformat())
    assert day["moments"] == {"doorbell_answered": 2, "announcements": 1, "camera_popups": 1,
                              "morning_briefs": 2}
    # The ones that are a feature are a use of it too; the doorbell is not a feature.
    assert day["features"] == {"announcements": 1, "camera_popups": 1, "morning_brief": 2}
    # Nothing but counts: no key it was told, no screen, no person.
    assert "kitchen" not in json.dumps(day) and "alex" not in json.dumps(day)

    house.day = DAY + timedelta(days=1)
    hr.happened("morning_briefs", once="panel:kitchen")  # a new day: counted again
    hr.happened("doorbell_answered")
    found = hr.summary(house.report, [], FEATURES)
    week = {m["id"]: m for m in found["periods"]["7"]["moments"]}
    assert [m["id"] for m in found["periods"]["7"]["moments"]] == list(hr.MOMENTS)
    assert week["doorbell_answered"] == {"id": "doorbell_answered", "count": 3, "days": 2}
    assert week["morning_briefs"] == {"id": "morning_briefs", "count": 3, "days": 2}
    assert week["announcements"]["days"] == 1


def test_moments_stop_at_the_cap_and_nothing_while_off(tmp_path: Path) -> None:
    house = House(tmp_path)
    for _ in range(hr.MOMENT_CAP + 5):
        house.report.happened("camera_popups")
    house.report.flush()
    assert house.col.get(DAY.isoformat())["moments"]["camera_popups"] == hr.MOMENT_CAP

    off = House(tmp_path / "off", on=False)
    hr.bind(off.report)
    hr.happened("doorbell_answered")
    hr.happened("morning_briefs", once="panel:kitchen")
    assert off.files() == [] and off.report._once == set()  # noqa: SLF001


def test_the_download_counts_moments_and_names_nobody(house: House) -> None:
    house.report.happened("doorbell_answered")
    found = hr.summary(house.report, [], FEATURES)
    rows = [r for r in csv.DictReader(io.StringIO(hr.as_csv(found))) if r["section"] == "moment"]
    door = next(r for r in rows if r["name"] == "doorbell_answered" and r["period_days"] == "7")
    assert (door["count"], door["used_days"]) == ("1", "1")
    data = json.loads(hr.as_json(found))
    assert data["periods"]["7"]["moments"][0] == {"id": "doorbell_answered", "count": 1, "days": 1}


def test_a_day_kept_before_moments_reads_as_none(house: House) -> None:
    house.report.put_day({"id": DAY.isoformat(), "samples": 1, "screens": {}, "features": {}})
    found = hr.summary(house.report, [], FEATURES)
    assert all(m["count"] == 0 for m in found["periods"]["7"]["moments"])


# --- feature use, counted in one place -----------------------------------------------


def test_every_counted_feature_is_in_the_registry() -> None:
    known = set(registry.load().features)
    assert hr.COUNTED <= known
    assert hr.FEATURE_ID in known
    assert hr.FEATURE_ID not in hr.COUNTED


def test_the_report_itself_is_opt_in() -> None:
    feature = registry.load().feature(hr.FEATURE_ID)
    assert feature.opt_in and feature.tier == "optional"


def _flat(routes, prefix: str = ""):
    """Each route with its full path: FastAPI keeps an included router as one
    entry, not its routes (tests/unit/test_api_routers.py)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is None:
            yield prefix + route.path, route
        else:
            yield from _flat(inner.routes, prefix + route.include_context.prefix)


def test_every_counted_route_exists(app: FastAPI) -> None:
    from homeframe.api import music_mode, voice
    from homeframe.tv import tv_api

    routes = [*app.router.routes, *tv_api.router.routes, *music_mode.tv_router.routes,
              *voice.tv_router.routes]
    real = {
        (method, path)
        for path, route in _flat(routes)
        for method in (getattr(route, "methods", None) or ())
    }
    missing = sorted(set(hr.USES) - real)
    assert not missing, f"household report counts routes that do not exist: {missing}"
    assert all(method == "POST" for method, _ in hr.USES)


def _counting_app() -> FastAPI:
    app = FastAPI()

    @app.post("/api/intercom/calls")
    def call(fail: bool = False) -> dict:
        if fail:
            raise HTTPException(409, "busy")
        return {"ok": True}

    @app.post("/api/chores/{chore_id}/done")
    def done(chore_id: str) -> dict:
        return {"ok": chore_id}

    @app.post("/api/chores/setup/options")
    def not_counted() -> dict:
        return {}

    @app.get("/api/intercom/calls")
    def read() -> dict:
        return {}

    app.add_middleware(hr.FeatureUseMiddleware)
    return app


def test_a_successful_request_on_a_counted_route_is_one_use(house: House) -> None:
    hr.bind(house.report)
    client = TestClient(_counting_app())
    assert client.post("/api/intercom/calls").status_code == 200
    assert client.post("/api/intercom/calls?fail=true").status_code == 409  # not a use
    assert client.get("/api/intercom/calls").status_code == 200  # looking is not a use
    assert client.post("/api/chores/dishes/done").status_code == 200
    assert client.post("/api/chores/laundry/done").status_code == 200
    assert client.post("/api/chores/setup/options").status_code == 200  # a setting
    house.report.flush()
    (day,) = house.report.days(1)
    assert day["features"] == {"intercom": 1, "chores": 2}
    # Which chore, and whose: nowhere.
    assert "dishes" not in json.dumps(day)


def test_requests_count_nothing_while_off(tmp_path: Path) -> None:
    house = House(tmp_path, on=False)
    hr.bind(house.report)
    client = TestClient(_counting_app())
    assert client.post("/api/intercom/calls").status_code == 200
    assert house.files() == []


def test_a_tap_on_a_board_is_a_use_of_boards_or_of_its_kind(house: House) -> None:
    hr.bind(house.report)
    hr.used_service("light")
    hr.used_service("cover")
    hr.used_service("climate")
    hr.used_service("vacuum")
    hr.used_service("switch")
    house.report.flush()
    (day,) = house.report.days(1)
    assert day["features"] == {"boards": 2, "blinds": 1, "thermostat": 1, "vacuum": 1}


def test_a_hook_never_raises(house: House) -> None:
    class Broken(HouseholdReport):
        def used(self, feature_id: str) -> None:
            raise RuntimeError("disk")

        def update_result(self, source: str, screen_id: str, *, ok: bool) -> None:
            raise RuntimeError("disk")

    hr.bind(Broken(house.col, is_on=lambda: True))
    hr.used("music_mode")
    hr.update_result("tv", "1", ok=True)


def test_an_eink_display_is_online_while_it_checks_in_on_time() -> None:
    from datetime import UTC, datetime

    from homeframe.eink.models import EinkDisplay

    now = datetime(2026, 12, 11, 12, tzinfo=UTC)

    def display(seen_minutes_ago: float | None, interval: int | None) -> EinkDisplay:
        seen = None if seen_minutes_ago is None else (
            now - timedelta(minutes=seen_minutes_ago)).isoformat()
        return EinkDisplay(id="hall", name="Hall", protocol="esphome", model="x",
                           width=800, height=480, last_seen=seen,
                           last_refresh_seconds=interval)

    assert hr.eink_online(display(None, 900), now) is False  # never seen
    # Told 15 minutes: late after twice that plus five.
    assert hr.eink_online(display(30, 900), now) is True
    assert hr.eink_online(display(36, 900), now) is False
    # Never told an interval: `EINK_UNTIMED` after it was seen.
    assert hr.eink_online(display(29, None), now) is True
    assert hr.eink_online(display(31, None), now) is False
