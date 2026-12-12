"""core/device_health: one record per screen for the Device health page (#123).

The fixtures are the listing shapes (`registry.listing`, `tvs.listing`,
`EinkDisplay.public`) with a house status entry beside them, as
api/device_health.py hands them over. A reading the device did not send is
`None`, never a fault.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.core import device_health as dh
from homeframe.core import screen_status as ss
from homeframe.models.panel import sane_vital

NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


def iso(seconds_ago: float) -> str:
    return (NOW - timedelta(seconds=seconds_ago)).isoformat()


def entry(panel: dict, source: str = "panel") -> dict:
    status = ss.panel_status(panel, NOW).public()
    return {
        "id": panel["id"],
        "source": source,
        "kind": ss.device_kind(panel),
        "name": panel["name"],
        "room_id": panel.get("room_id"),
        "href": f"#/screens/panel/{panel['id']}",
        "status": status,
    }


def pi(**over) -> dict:
    base = {
        "id": "hall",
        "name": "Hall screen",
        "kind": "agent",
        "platform": "pi",
        "has_token": True,
        "dashboard_id": "hallway",
        "board": {"board_id": "hallway"},
        "agent_last_seen": iso(10),
        "screen_connected": True,
        "health": {
            "agent_version": "0.5.0",
            "page_painting": True,
            "disk_free_mb": 20_000.0,
            "wifi_rssi_dbm": -58,
            "network": "wifi",
            "temp_c": 51.2,
            "uptime_s": 86_400,
        },
        "browser_report": {"dashboard_id": "hallway", "render_errors": 0},
    }
    base.update(over)
    return base


def software(**over) -> dict:
    base = {"latest": "0.5.0", "behind": False, "update_state": None, "updated_at": None}
    base.update(over)
    return base


def build(panel: dict, *, events=(), crash=None, **soft) -> dict:
    return dh.panel_entry(
        entry(panel),
        panel,
        now=NOW,
        events=list(events),
        crash=crash,
        software=dh.panel_software(panel, **software(**soft)),
        board_name="Hallway",
    )


# --- what a Pi says --------------------------------------------------------------


def test_a_working_pi_shows_its_board_drawing_and_its_vitals() -> None:
    item = build(pi())
    assert item["status"]["state"] == "working"
    assert item["trouble"] == 0
    assert item["board"] == {"id": "hallway", "name": "Hallway"}
    assert item["drawing"] is True
    assert item["software"]["label"] == "agent"
    assert item["software"]["version"] == "0.5.0"
    assert item["vitals"]["wifi_rssi_dbm"] == -58
    assert item["vitals"]["temp_c"] == 51.2
    assert item["vitals"]["temp_source"] == "cpu"
    assert item["vitals"]["storage_free_mb"] == 20_000.0
    assert item["vitals"]["uptime_s"] == 86_400
    # Its agent (0.5.0) predates Restart: the page asks for an update first.
    assert item["actions"] == {
        "refresh": True, "restart": True, "update": False, "restart_needs_update": True,
    }


def test_a_pi_agent_that_knows_restart_is_offered_it() -> None:
    panel = pi()
    panel["health"]["agent_version"] = "0.6.0"
    assert build(panel)["actions"]["restart_needs_update"] is False
    assert dh.agent_knows_restart("0.6.1")
    assert dh.agent_knows_restart("1.0.0")
    assert not dh.agent_knows_restart("0.5.9")
    assert not dh.agent_knows_restart("dev")
    assert not dh.agent_knows_restart(None)


def test_a_reading_the_agent_did_not_send_is_none_not_a_fault() -> None:
    item = build(pi(health={"agent_version": "0.4.3", "page_painting": True}))
    vitals = item["vitals"]
    assert vitals["wifi_rssi_dbm"] is None
    assert vitals["temp_c"] is None
    assert vitals["temp_source"] is None
    assert vitals["uptime_s"] is None
    assert item["status"]["state"] == "working"


def test_a_frozen_page_is_not_drawing() -> None:
    panel = pi(health={"agent_version": "0.5.0", "page_painting": False})
    item = build(panel)
    assert item["drawing"] is False
    assert item["status"]["state"] == "attention"
    assert item["trouble"] > 0


def test_an_agent_behind_the_shipped_version_offers_its_update() -> None:
    item = build(pi(), latest="0.6.0", behind=True)
    assert item["software"]["behind"] is True
    assert item["actions"]["update"] is True


def test_a_tablet_from_google_play_never_offers_an_update() -> None:
    tablet = pi(
        id="tab",
        name="Tablet",
        platform="android",
        android={"platform": "android", "battery": 80, "plugged": True, "charging": False,
                 "battery_temp_c": 30.5, "distribution": "play"},
        adb_address="192.0.2.5:5555",
    )
    tablet["health"] = {"agent_version": "0.18.0", "page_painting": True, "disk_free_mb": 9000.0}
    item = build(tablet, latest="0.19.0", behind=True)
    assert item["software"]["label"] == "app"
    assert item["software"]["via_play"] is True
    assert item["actions"]["update"] is False
    # A tablet's temperature is its battery's when it has no processor reading.
    assert item["vitals"]["temp_c"] == 30.5
    assert item["vitals"]["temp_source"] == "battery"
    assert item["vitals"]["battery"] == 80
    assert item["actions"]["restart"] is True


def test_a_tablet_without_adb_cannot_be_restarted_from_here() -> None:
    tablet = pi(platform="android", android={"platform": "android"}, adb_address=None)
    assert build(tablet)["actions"]["restart"] is False


# --- the last error and restarts --------------------------------------------------


def test_the_last_error_is_the_newest_fault_in_its_history() -> None:
    events = [
        {"at": iso(60), "kind": "page_painting", "ok": True},
        {"at": iso(120), "kind": "disk_full", "free_mb": 150},
        {"at": iso(600), "kind": "safe_mode", "on": True},
    ]
    error = build(pi(), events=events)["last_error"]
    assert error["kind"] == "disk_full"
    assert error["free_mb"] == 150


def test_a_later_crash_wins_over_an_older_event() -> None:
    events = [{"at": iso(3600), "kind": "disk_full", "free_mb": 150}]
    crash = {"at": iso(30), "detail": "java.lang.IllegalStateException: boom\n\tat x.y"}
    error = build(pi(), events=events, crash=crash)["last_error"]
    assert error == {
        "at": iso(30), "kind": "crash", "text": "java.lang.IllegalStateException: boom"
    }


def test_good_news_is_not_an_error() -> None:
    events = [{"at": iso(60), "kind": "page_painting", "ok": True},
              {"at": iso(90), "kind": "safe_mode", "on": False}]
    assert build(pi(), events=events)["last_error"] is None


def test_restarts_count_the_last_week_and_say_the_last() -> None:
    events = [
        {"at": iso(60), "kind": "restart", "restart": "kiosk", "reason": "page stopped"},
        {"at": iso(3 * 86400), "kind": "restart", "restart": "reboot"},
        {"at": iso(9 * 86400), "kind": "restart", "restart": "kiosk"},
    ]
    counted = build(pi(), events=events)["restarts"]
    assert counted["week"] == 2
    assert counted["last"]["kind"] == "kiosk"
    assert counted["last"]["reason"] == "page stopped"


def test_restart_totals_from_the_device_are_kept_when_it_sends_them() -> None:
    panel = pi()
    panel["health"]["restarts"] = {"kiosk": 3, "agent": 1}
    at = int(NOW.timestamp()) - 60
    panel["health"]["last_restart"] = {"kind": "kiosk", "reason": "hung", "at": at}
    counted = build(panel)["restarts"]
    assert counted["total"] == 4
    assert counted["last"]["kind"] == "kiosk"


def test_no_restarts_say_nothing() -> None:
    assert build(pi())["restarts"] is None


def test_the_last_update_is_when_it_came_back_on_a_new_version() -> None:
    events = [{"at": iso(120), "kind": "version", "before": "0.4.3", "after": "0.5.0"}]
    assert dh.last_update(events) == iso(120)
    assert dh.last_update([]) is None


# --- TVs and e-ink --------------------------------------------------------------------


def test_a_tv_reports_its_vitals_and_app() -> None:
    tv = {
        "id": "office",
        "name": "Office TV",
        "app_version": "0.18.0",
        "last_seen": NOW.timestamp() - 5,
        "connected": True,
        "state": {"awake": True, "wifi_rssi_dbm": -81, "network": "wifi", "storage_free_mb": 1500.0,
                  "uptime_s": 7200, "temp_c": 60.0, "ha_connected": True},
    }
    status = ss.tv_status(tv, NOW).public()
    tv_entry = {"id": "office", "source": "tv", "kind": "tv", "name": "Office TV",
                "room_id": "office", "href": "#/screens/tv/office", "status": status}
    events = [{"at": iso(30), "kind": "crash", "detail": "boom"},
              {"at": iso(600), "kind": "version", "detail": "0.17.0 → 0.18.0"}]
    item = dh.tv_entry(tv_entry, tv, now=NOW, events=events, crash=None,
                       latest="0.19.0", behind=True)
    assert item["vitals"]["wifi_rssi_dbm"] == -81
    assert item["vitals"]["storage_free_mb"] == 1500.0
    assert item["software"]["updated_at"] == iso(600)
    assert item["restarts"]["week"] == 1
    assert item["actions"] == {
        "refresh": True, "restart": True, "update": True, "restart_needs_update": False,
    }


def test_a_fire_tv_from_the_amazon_appstore_says_its_store_and_what_it_leaves_out() -> None:
    """#91: the Appstore updates it, and it may not draw over other apps."""
    tv = {
        "id": "den", "name": "Den TV", "app_version": "0.18.0",
        "last_seen": NOW.timestamp() - 5, "connected": True,
        "state": {"awake": True, "distribution": "amazon", "fire_os": True, "overlay": False},
    }
    status = ss.tv_status(tv, NOW).public()
    entry = {"id": "den", "source": "tv", "kind": "tv", "name": "Den TV",
             "room_id": "den", "href": "#/screens/tv/den", "status": status}
    item = dh.tv_entry(entry, tv, now=NOW, events=[], crash=None, latest="0.19.0", behind=True)
    assert item["software"]["via_play"] is True and item["software"]["store"] == "amazon"
    assert item["actions"]["update"] is False
    assert item["alerts_over_apps"] is False and item["fire_os"] is True
    # An app too old to say either: unknown, never "cannot".
    tv["state"] = {"awake": True}
    old = dh.tv_entry(entry, tv, now=NOW, events=[], crash=None, latest="0.19.0", behind=True)
    assert old["alerts_over_apps"] is None and old["fire_os"] is False
    assert old["software"]["store"] is None


def test_a_tv_that_reports_its_restarts_shows_the_total_and_the_last() -> None:
    """#213: the TV app sends the tablet's `restarts` and `last_restart`."""
    at = int(NOW.timestamp()) - 3600
    tv = {
        "id": "office", "name": "Office TV", "app_version": "0.20.0",
        "last_seen": NOW.timestamp() - 5, "connected": True,
        "state": {"awake": True, "restarts": {"app": 12},
                  "last_restart": {"kind": "app", "reason": "after crash", "at": at}},
    }
    status = ss.tv_status(tv, NOW).public()
    entry = {"id": "office", "source": "tv", "kind": "tv", "name": "Office TV",
             "room_id": "office", "href": "#/screens/tv/office", "status": status}
    # The crash is in the history as its restart too: counted once.
    events = [{"at": iso(3600), "kind": "restart", "detail": "after crash"},
              {"at": iso(3601), "kind": "crash", "detail": "boom"},
              {"at": iso(9 * 86400), "kind": "restart", "detail": "after updated"}]
    counted = dh.tv_entry(entry, tv, now=NOW, events=events, crash=None,
                          latest=None, behind=None)["restarts"]
    assert counted["week"] == 1 and counted["total"] == 12
    assert counted["last"]["kind"] == "app" and counted["last"]["reason"] == "after crash"
    assert counted["last"]["at"].startswith(datetime.fromtimestamp(at, UTC).isoformat()[:19])


def test_an_eink_display_says_its_battery_and_signal() -> None:
    display = {"id": "entry", "name": "Entry", "status": "active", "last_seen": iso(60),
               "board_id": "door", "battery_percent": 40, "rssi": -70, "firmware": "1.2",
               "refresh": {"day_seconds": 900}}
    status = ss.eink_status(display, NOW).public()
    e = {"id": "entry", "source": "eink", "kind": "eink", "name": "Entry", "room_id": None,
         "href": "#/screens/eink/entry", "status": status}
    item = dh.eink_entry(e, display, now=NOW)
    assert item["vitals"]["battery"] == 40
    assert item["vitals"]["wifi_rssi_dbm"] == -70
    assert item["board"] == {"id": "door", "name": None}
    assert item["actions"] == {
        "refresh": False, "restart": False, "update": False, "restart_needs_update": False,
    }


# --- the fleet ----------------------------------------------------------------------


def test_trouble_comes_first_then_names() -> None:
    working = build(pi(id="a", name="Attic"))
    stopped = {"agent_version": "0.5.0", "page_painting": False}
    frozen = build(pi(id="b", name="Bedroom", health=stopped))
    gone = build(pi(id="c", name="Cellar", agent_last_seen=iso(3600), screen_connected=None))
    names = [i["name"] for i in dh.ordered([working, frozen, gone])]
    assert names == ["Cellar", "Bedroom", "Attic"]


# --- the readings a report may carry ------------------------------------------------


def test_a_reading_the_server_cannot_use_is_not_said() -> None:
    assert sane_vital("wifi_rssi_dbm", -127) is None  # Android's "no signal"
    assert sane_vital("wifi_rssi_dbm", 0) is None
    assert sane_vital("wifi_rssi_dbm", -64) == -64
    assert sane_vital("temp_c", 255) is None
    assert sane_vital("temp_c", 48.26) == 48.3
    assert sane_vital("temp_c", float("nan")) is None
    assert sane_vital("uptime_s", -1) is None
    assert sane_vital("uptime_s", 3600.7) == 3600
    assert sane_vital("uptime_s", True) is None
    assert sane_vital("network", "wifi") == "wifi"
    assert sane_vital("network", "cellular") is None
