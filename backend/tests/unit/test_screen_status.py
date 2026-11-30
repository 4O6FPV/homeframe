"""core/screen_status: one verdict per screen, judged by what kind of device it is.

The fixtures are the shapes the admin listings serve (`registry.listing`,
`tvs.listing`, `EinkDisplay.public`), one per kind and state, so a change to
the verdict is a change to a row here (ADMIN-UX-PLAN §14.1, check 8).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from homeframe.core import screen_status as ss

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def iso(seconds_ago: float) -> str:
    return (NOW - timedelta(seconds=seconds_ago)).isoformat()


def panel(**over) -> dict:
    base = {
        "id": "hall",
        "name": "Hall screen",
        "room_id": "hallway",
        "kind": "agent",
        "has_token": True,
        "dashboard_id": "hallway",
        "board": {"board_id": "hallway"},
        "last_seen": None,
        "agent_last_seen": None,
        "browser_last_seen": None,
        "screen_connected": None,
        "screen_state": None,
        "health": {},
        "android": None,
        "fully_health": None,
    }
    base.update(over)
    return base


# --- what kind of device it is ------------------------------------------------


def test_a_screen_paired_by_code_with_no_agent_is_a_browser() -> None:
    assert ss.device_kind(panel(browser_last_seen=iso(11), screen_connected=True)) == "browser"


def test_a_screen_whose_agent_has_reported_is_a_wall_screen() -> None:
    assert ss.device_kind(panel(agent_last_seen=iso(5))) == "wall"


def test_a_screen_whose_agent_reported_before_the_stamps_split_is_still_a_wall() -> None:
    # A merged `last_seen` with no browser stamp, or an agent version, is a Pi's
    # agent talking: a token-holding browser must not turn it into "Working".
    assert ss.device_kind(panel(last_seen=iso(5))) == "wall"
    assert (
        ss.device_kind(panel(health={"agent_version": "0.3.2"}, browser_last_seen=iso(5))) == "wall"
    )


def test_the_tablet_app_and_fully_are_tablets() -> None:
    assert (
        ss.device_kind(panel(agent_last_seen=iso(5), android={"platform": "android"})) == "tablet"
    )
    assert ss.device_kind(panel(kind="fully")) == "tablet"


# --- the browser screen (the P0-1 bug) -----------------------------------------


def test_a_browser_screen_that_checked_in_is_working_without_an_agent() -> None:
    s = ss.panel_status(
        panel(last_seen=iso(11), browser_last_seen=iso(11), screen_connected=True), NOW
    )
    assert (s.state, s.word, s.tone) == ("working", "Working", "ok")
    assert "agent" not in s.detail.lower()


def test_a_browser_screen_not_yet_opened_is_setting_up_not_broken() -> None:
    s = ss.panel_status(panel(), NOW)
    assert (s.state, s.word) == ("setup", "Setting up")
    assert s.tone == "idle"


def test_a_browser_screen_gone_quiet_is_offline() -> None:
    s = ss.panel_status(
        panel(browser_last_seen=iso(3600), last_seen=iso(3600), screen_connected=False), NOW
    )
    assert (s.state, s.word, s.tone) == ("offline", "Offline", "alert")
    assert s.seen == iso(3600)


# --- the wall screen (Pi) --------------------------------------------------------


def test_a_wall_screen_with_agent_and_browser_is_working() -> None:
    s = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            browser_last_seen=iso(3),
            screen_connected=True,
        ),
        NOW,
    )
    assert s.state == "working"


def test_a_wall_screen_with_its_screen_off_is_asleep() -> None:
    s = ss.panel_status(
        panel(agent_last_seen=iso(5), last_seen=iso(5), screen_connected=True, screen_state="off"),
        NOW,
    )
    assert (s.state, s.word, s.tone) == ("asleep", "Asleep", "idle")


def test_a_wall_screen_whose_pi_went_quiet_is_offline() -> None:
    s = ss.panel_status(
        panel(agent_last_seen=iso(600), last_seen=iso(600), screen_connected=False), NOW
    )
    assert (s.state, s.tone) == ("offline", "alert")


def test_a_wall_screen_with_no_page_on_its_glass_needs_attention() -> None:
    s = ss.panel_status(
        panel(agent_last_seen=iso(5), last_seen=iso(5), screen_connected=False), NOW
    )
    assert (s.state, s.word, s.tone) == ("attention", "Needs attention", "alert")


def test_a_frozen_page_needs_attention() -> None:
    s = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            screen_connected=True,
            health={"page_painting": False},
        ),
        NOW,
    )
    assert s.state == "attention"


def test_unknown_readings_are_never_faults() -> None:
    s = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            screen_connected=None,
            health={"page_painting": None, "cdp_ok": None, "power_ok": None},
        ),
        NOW,
    )
    assert s.state == "working"


# --- tablets -------------------------------------------------------------------


def test_a_fully_tablet_that_answers_is_working() -> None:
    s = ss.panel_status(
        panel(
            kind="fully",
            last_seen=iso(20),
            agent_last_seen=iso(20),
            fully_health={"screen_on": True, "page_ok": None},
        ),
        NOW,
    )
    assert s.state == "working"


def test_a_fully_tablet_off_its_charger_and_low_needs_attention_gently() -> None:
    s = ss.panel_status(
        panel(
            kind="fully",
            last_seen=iso(20),
            agent_last_seen=iso(20),
            fully_health={"battery_level": 9, "plugged_in": False},
        ),
        NOW,
    )
    assert (s.state, s.tone) == ("attention", "warn")
    assert "9%" in s.detail


def test_a_fully_tablet_never_reached_is_offline_with_the_reason() -> None:
    s = ss.panel_status(panel(kind="fully", fully_health={"unreachable": "Please login"}), NOW)
    assert s.state == "offline"
    assert "Please login" in s.detail


def test_the_tablet_app_is_judged_without_the_pi_only_rungs() -> None:
    s = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            screen_connected=True,
            android={"platform": "android"},
            health={"cdp_ok": False},
        ),
        NOW,
    )
    assert s.state == "working"


# --- before anything else ---------------------------------------------------------


def test_a_screen_with_no_board_needs_attention_with_the_fix() -> None:
    s = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            screen_connected=True,
            dashboard_id=None,
            board={"board_id": None},
        ),
        NOW,
    )
    assert s.state == "attention"
    assert "board" in s.detail.lower()


def test_a_screen_without_a_key_is_setting_up() -> None:
    assert ss.panel_status(panel(has_token=False), NOW).state == "setup"


# --- TVs and e-ink -------------------------------------------------------------------


def tv(**over) -> dict:
    base = {
        "id": "living",
        "name": "Living room TV",
        "room": "living_room",
        "app_version": "3.2.0",
        "connected": True,
        "last_seen": NOW.timestamp() - 20,
    }
    base.update(over)
    return base


def test_tv_states() -> None:
    assert ss.tv_status(tv(), NOW).state == "working"
    assert ss.tv_status(tv(app_version=None, connected=False, last_seen=None), NOW).state == "setup"
    off = ss.tv_status(tv(connected=False, last_seen=NOW.timestamp() - 3600), NOW)
    assert (off.state, off.tone) == ("offline", "alert")
    assert off.seen == iso(3600)


def test_a_tv_with_its_display_off_is_asleep() -> None:
    assert ss.tv_status(tv(state={"awake": False}), NOW).state == "asleep"


def test_a_working_tv_says_what_it_is_doing() -> None:
    assert ss.tv_status(tv(state={"foreground": "Plex"}), NOW).detail == "Watching Plex."
    assert ss.tv_status(tv(state={"home_visible": True}), NOW).detail == "On its home screen."
    saver = ss.tv_status(tv(state={"screensaver_active": True}), NOW)
    assert saver.detail == "Showing its screensaver."


def eink(**over) -> dict:
    base = {
        "id": "entry",
        "name": "Entryway display",
        "room_id": "hallway",
        "status": "active",
        "last_seen": iso(600),
        "battery_percent": 80,
        "charging": False,
        "refresh": {"day_seconds": 900, "active_seconds": 300, "away_seconds": 3600},
    }
    base.update(over)
    return base


def test_eink_states() -> None:
    assert ss.eink_status(eink(), NOW).state == "working"
    assert ss.eink_status(eink(status="pending", last_seen=None), NOW).state == "setup"
    # Asleep between refreshes is normal; three missed long refreshes is not.
    assert ss.eink_status(eink(last_seen=iso(3 * 3600 + 60)), NOW).state == "offline"
    # Asleep through its night window (told to sleep 7 h) is not offline.
    assert (
        ss.eink_status(eink(last_seen=iso(7 * 3600), last_refresh_seconds=7 * 3600), NOW).state
        == "working"
    )
    # Low means below the display's own threshold, not a fixed one.
    assert (
        ss.eink_status(
            eink(battery_percent=18, refresh={"day_seconds": 900, "low_battery": 20}), NOW
        ).state
        == "attention"
    )
    low = ss.eink_status(eink(battery_percent=14), NOW)
    assert (low.state, low.tone) == ("attention", "warn")
    assert ss.eink_status(eink(battery_percent=14, charging=True), NOW).state == "working"


# --- counts -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "states, expected",
    [
        (
            ["working", "asleep", "offline", "attention", "setup"],
            {"total": 4, "working": 2, "attention": 2, "setup": 1},
        ),
        ([], {"total": 0, "working": 0, "attention": 0, "setup": 0}),
    ],
)
def test_counts_leave_setting_up_out_of_the_total(states, expected) -> None:
    assert ss.counts(states) == expected
