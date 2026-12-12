"""core/device_checks: Diagnose's checks for one screen (#123).

Each check is facts (`id`, `result`, `reason`, `params`) the admin says in
the house's language with its fix. The verdict is the first failure, else the
first warning, else none: all good.
"""

from __future__ import annotations

from typing import Any

from homeframe.core import device_checks as dc


def item(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "hall",
        "source": "panel",
        "kind": "tablet",
        "name": "Hallway tablet",
        "status": {"state": "working", "tone": "ok"},
        "seen_ago_s": 12,
        "board": {"id": "hallway", "name": "Hallway"},
        "showing": "hallway",
        "render_errors": 0,
        "drawing": True,
        "safe_mode": False,
        "software": {"label": "app", "version": "0.19.0", "latest": "0.19.0", "behind": False,
                     "via_play": False, "update": None},
        "vitals": {"wifi_rssi_dbm": -55, "network": "wifi", "battery": 80, "charging": False,
                   "plugged": True, "battery_health": "good", "temp_c": 30.0,
                   "temp_source": "battery", "storage_free_mb": 9000.0, "uptime_s": 3600},
        "restarts": None,
    }
    base.update(over)
    return base


LIVE = {"ha_configured": True, "ha_connected": True, "agent": True, "browser": True, "board": "ok"}


def by_id(found: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in found["checks"]}


def test_a_healthy_tablet_passes_everything_and_has_no_verdict() -> None:
    found = dc.run(item(), LIVE)
    assert found["verdict"] is None
    results = {c["id"]: c["result"] for c in found["checks"]}
    assert results == {
        "reachable": "ok", "drawing": "ok", "board": "ok", "ha": "ok", "storage": "ok",
        "update": "ok", "battery": "ok", "wifi": "ok", "temperature": "ok",
    }


def test_a_silent_tablet_says_how_long_and_that_it_may_have_lost_wifi() -> None:
    silent = item(status={"state": "offline", "tone": "alert"}, seen_ago_s=18 * 60)
    found = dc.run(silent, {**LIVE, "agent": False, "browser": False})
    assert found["verdict"]["id"] == "reachable"
    assert found["verdict"]["reason"] == "silent_tablet"
    assert found["verdict"]["params"] == {"minutes": 18}
    # Nothing is said about its glass while it cannot be reached.
    assert by_id(found)["drawing"]["result"] == "unknown"


def test_a_silent_tablet_that_answers_on_the_network_has_a_stopped_app() -> None:
    silent = item(status={"state": "offline", "tone": "alert"}, seen_ago_s=600)
    found = dc.run(silent, {**LIVE, "adb": True})
    assert found["verdict"]["reason"] == "app_stopped"


def test_a_screen_still_being_set_up_says_so_rather_than_checking_out() -> None:
    found = dc.run(item(status={"state": "setup", "tone": "idle"}, seen_ago_s=None), LIVE)
    assert (found["verdict"]["id"], found["verdict"]["reason"]) == ("reachable", "setup")


def test_a_screen_never_seen_says_so() -> None:
    found = dc.run(item(status={"state": "offline", "tone": "alert"}, seen_ago_s=None), LIVE)
    assert found["verdict"]["reason"] == "never"


def test_a_frozen_page_fails_drawing() -> None:
    found = dc.run(item(status={"state": "attention", "tone": "alert"}, drawing=False), LIVE)
    assert found["verdict"]["id"] == "drawing"
    assert found["verdict"]["reason"] == "frozen"


def test_a_board_that_does_not_load_fails_with_its_name() -> None:
    found = dc.run(item(), {**LIVE, "board": "unpublished"})
    assert found["verdict"] == {"id": "board", "result": "fail", "reason": "unpublished",
                                "params": {"board": "Hallway"}}


def test_no_board_at_all_fails() -> None:
    found = dc.run(item(board=None), LIVE)
    assert by_id(found)["board"]["reason"] == "none"


def test_home_assistant_down_on_the_server_fails() -> None:
    found = dc.run(item(), {**LIVE, "ha_connected": False})
    assert found["verdict"]["id"] == "ha"
    assert found["verdict"]["reason"] == "server"


def test_storage_full_fails_and_tight_warns() -> None:
    full = item(vitals={**item()["vitals"], "storage_free_mb": 150.0})
    tight = item(vitals={**item()["vitals"], "storage_free_mb": 700.0})
    assert by_id(dc.run(full, LIVE))["storage"]["result"] == "fail"
    assert by_id(dc.run(tight, LIVE))["storage"] == {
        "id": "storage", "result": "warn", "reason": "tight", "params": {"mb": 700}}


def test_storage_not_reported_is_unknown_not_a_fault() -> None:
    unsaid = item(vitals={**item()["vitals"], "storage_free_mb": None})
    assert by_id(dc.run(unsaid, LIVE))["storage"]["result"] == "unknown"


def test_an_update_waiting_warns_and_google_play_is_fine() -> None:
    behind = item(software={**item()["software"], "behind": True, "latest": "0.20.0"})
    check = by_id(dc.run(behind, LIVE))["update"]
    assert (check["result"], check["reason"]) == ("warn", "waiting")
    assert check["params"] == {"version": "0.19.0", "latest": "0.20.0"}
    play = item(software={**item()["software"], "behind": True, "via_play": True})
    assert by_id(dc.run(play, LIVE))["update"]["reason"] == "play"
    # The Amazon Appstore keeps its installs up to date the same way (#91).
    amazon = item(
        software={**item()["software"], "behind": True, "via_play": True, "store": "amazon"}
    )
    check = by_id(dc.run(amazon, LIVE))["update"]
    assert (check["result"], check["reason"]) == ("ok", "amazon")


def test_a_tv_that_cannot_draw_over_other_apps_says_so_without_a_warning() -> None:
    """#91: alerts show only inside the app; a Fire TV has no setting for it."""
    tv = item(source="tv", kind="tv", alerts_over_apps=False, fire_os=False)
    found = dc.run(tv, LIVE)
    assert (by_id(found)["alerts"]["result"], by_id(found)["alerts"]["reason"]) == ("ok", "in_app")
    # Never the verdict: nothing is broken.
    assert all(c["id"] != "alerts" for c in found["checks"] if c["result"] in dc.ORDER)
    fire = dc.run(item(source="tv", kind="tv", alerts_over_apps=False, fire_os=True), LIVE)
    assert by_id(fire)["alerts"]["reason"] == "in_app_fire_tv"
    # Allowed, an older app that does not say, and a tablet: nothing is said.
    assert "alerts" not in by_id(dc.run(item(source="tv", kind="tv", alerts_over_apps=True), LIVE))
    assert "alerts" not in by_id(dc.run(item(source="tv", kind="tv", alerts_over_apps=None), LIVE))
    assert "alerts" not in by_id(dc.run(item(alerts_over_apps=False), LIVE))


def test_a_low_battery_off_its_charger_fails() -> None:
    low = item(vitals={**item()["vitals"], "battery": 9, "plugged": False, "charging": False})
    assert by_id(dc.run(low, LIVE))["battery"]["reason"] == "low"


def test_weak_wifi_warns_and_a_wired_screen_is_fine() -> None:
    weak = item(vitals={**item()["vitals"], "wifi_rssi_dbm": -79})
    assert by_id(dc.run(weak, LIVE))["wifi"]["reason"] == "weak"
    wired = item(vitals={**item()["vitals"], "network": "ethernet", "wifi_rssi_dbm": None})
    assert by_id(dc.run(wired, LIVE))["wifi"]["reason"] == "wired"


def test_a_hot_pi_fails_and_a_warm_battery_warns() -> None:
    hot = item(kind="wall", vitals={**item()["vitals"], "temp_c": 84.0, "temp_source": "cpu",
                                    "battery": None})
    assert by_id(dc.run(hot, LIVE))["temperature"]["reason"] == "hot_cpu"
    warm = item(vitals={**item()["vitals"], "temp_c": 44.0})
    assert by_id(dc.run(warm, LIVE))["temperature"]["reason"] == "warm_battery"


def test_the_verdict_is_the_first_failure_before_any_warning() -> None:
    found = dc.run(
        item(vitals={**item()["vitals"], "wifi_rssi_dbm": -79, "storage_free_mb": 100.0}), LIVE
    )
    assert found["verdict"]["id"] == "storage"


def test_a_tv_that_is_off_fails_reachable() -> None:
    tv = item(source="tv", kind="tv", status={"state": "offline", "tone": "alert"},
              seen_ago_s=3600, board=None, vitals={**item()["vitals"], "battery": None})
    found = dc.run(tv, {**LIVE, "connected": False})
    assert found["verdict"]["reason"] == "tv_off"
    assert by_id(found)["board"]["result"] == "unknown"


def test_three_restarts_in_a_week_warn() -> None:
    found = dc.run(item(restarts={"week": 3, "total": None, "last": None}), LIVE)
    assert by_id(found)["restarts"]["result"] == "warn"
