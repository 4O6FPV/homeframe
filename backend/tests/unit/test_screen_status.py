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
    # The iPad app (ios-app/) says "ios" where the Android one says "android".
    assert ss.device_kind(panel(agent_last_seen=iso(5), android={"platform": "ios"})) == "tablet"


def test_a_phone_used_as_a_room_s_screen_is_judged_as_the_app_not_as_a_pi() -> None:
    # An old phone on a nightstand in kiosk mode (Android or iOS): the app's own
    # rungs, and the words say "phone". It was read as a Pi before.
    phone = panel(
        agent_last_seen=iso(5), browser_last_seen=iso(5), screen_connected=True, form="phone",
        android={"platform": "ios"}, health={"power_ok": False, "cdp_ok": False},
    )
    assert ss.device_kind(phone) == "phone"
    said = ss.panel_status(phone, NOW)
    assert "phone’s screen timeout" in said.detail
    assert "Pi" not in said.detail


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


def test_a_mini_pc_gone_quiet_is_called_a_mini_pc() -> None:
    quiet = {"agent_last_seen": iso(600), "last_seen": iso(600), "screen_connected": False}
    assert "this Pi" in ss.panel_status(panel(**quiet), NOW).detail
    s = ss.panel_status(panel(platform="pc", **quiet), NOW)
    assert (s.state, s.tone) == ("offline", "alert")
    assert "this mini PC" in s.detail and "Pi" not in s.detail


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


def test_a_backlight_that_cannot_be_controlled_is_said_in_those_words() -> None:
    """#189: the agent reports power_ok false for a display whose own
    backlight keeps refusing writes, and leaves it lit. The list says that,
    not the line for a screen that only goes black at night."""
    for mechanism in ("bl_power", "brightness"):
        s = ss.panel_status(
            panel(
                agent_last_seen=iso(5),
                last_seen=iso(5),
                screen_connected=True,
                health={"power_ok": False, "backlight": mechanism},
            ),
            NOW,
        )
        assert s.state == "attention"
        assert "brightness can’t be controlled" in s.detail
    dpms = ss.panel_status(
        panel(
            agent_last_seen=iso(5),
            last_seen=iso(5),
            screen_connected=True,
            health={"power_ok": False, "backlight": "dpms"},
        ),
        NOW,
    )
    assert "only goes black" in dpms.detail


def test_a_board_that_is_not_reaching_the_display_says_why_and_what_to_do() -> None:
    """#217: the Pi's agent reports why its picture is not on the glass (#189);
    the verdict says it, with the fix, instead of "Working"."""

    def said(why: str | None, shown: bool | None = False, **more):
        return ss.panel_status(
            panel(agent_last_seen=iso(5), last_seen=iso(5), screen_connected=True, **more,
                  health={"screen_shown": shown, "screen_why_not": why, "page_painting": False}),
            NOW,
        )

    desktop = said("desktop-session:user")
    assert (desktop.state, desktop.tone) == ("attention", "alert")
    assert "A desktop (or its login screen) has this Pi’s display" in desktop.detail
    assert "On the Pi, paste the install line from Add a screen again" in desktop.detail
    seatd = said("seatd-not-running", platform="pc")
    assert "(seatd) isn’t running" in seatd.detail
    assert "On the mini PC, run: sudo systemctl enable --now seatd" in seatd.detail
    at_boot = said("desktop-at-boot")
    assert (at_boot.state, at_boot.tone) == ("attention", "warn")
    assert "set to start a desktop" in at_boot.detail
    assert "keeps crashing as it starts (SIGSEGV)" in said("kiosk-crashing:SIGSEGV").detail
    # A reason this server does not know still says where to look.
    assert "sudo hadash-doctor" in said("something-new").detail
    # The backlight has its own sentence; shown, or not said, is not a fault here.
    for quiet in (said("backlight-write-failed"), said(None, True), said(None, None)):
        assert "frozen on its last picture" in quiet.detail


def test_a_kiosk_that_keeps_crashing_is_said_with_its_signal() -> None:
    """#189: the compositor was killed by SIGSEGV at every start. The agent's
    last restart says how; "restart the screen" is not the advice."""
    crashed = {"kind": "app", "at": int(NOW.timestamp()) - 120,
               "reason": "the kiosk was killed by SIGSEGV and systemd started it again"}
    s = ss.panel_status(
        panel(agent_last_seen=iso(5), last_seen=iso(5), screen_connected=False,
              health={"last_restart": crashed}),
        NOW,
    )
    assert s.state == "attention"
    assert "keeps crashing as it starts (SIGSEGV)" in s.detail
    # An old crash, or a restart of another kind, is not why it is dark now.
    for last in ({**crashed, "at": int(NOW.timestamp()) - 3600},
                 {**crashed, "kind": "kiosk"},
                 {**crashed, "reason": "the browser exited on its own"}):
        s = ss.panel_status(
            panel(agent_last_seen=iso(5), last_seen=iso(5), screen_connected=False,
                  health={"last_restart": last}),
            NOW,
        )
        assert "isn’t showing its board. Restart the screen" in s.detail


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


# --- someone's own app (#90): a phone, not a wall --------------------------------

PHONE_UA = (
    "Mozilla/5.0 (Linux; Android 14; moto g play - 2024; wv) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Version/4.0 Chrome/157.0.8103.50 Mobile Safari/537.36"
)
TABLET_UA = (
    "Mozilla/5.0 (Linux; Android 16; SM-X210; wv) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Version/4.0 Chrome/157.0.8103.50 Safari/537.36"
)


def personal(**over) -> dict:
    return panel(
        **{
            "id": "sams-phone",
            "name": "Sam's phone",
            "room_id": None,
            "dashboard_id": None,
            "board": {"board_id": "sam"},
            "use": "personal",
            "user_id": "sam",
            "owner_name": "Sam",
            "android": {"platform": "android"},
            "form": "phone",
            **over,
        }
    )


def test_the_app_on_a_phone_is_a_phone_and_on_a_tablet_a_tablet() -> None:
    assert ss.device_kind(personal()) == "phone"
    assert ss.device_kind(personal(form="tablet")) == "tablet"
    # A room's screen on a phone is still a phone.
    assert ss.device_kind(personal(use="room")) == "phone"
    # Paired before the app's word was kept: its WebView says "Mobile" on a phone.
    assert ss.device_kind(personal(form=None, browser_ua=PHONE_UA)) == "phone"
    assert ss.device_kind(personal(form=None, browser_ua=TABLET_UA)) == "tablet"
    assert ss.device_kind(personal(form=None)) == "tablet"


def test_a_personal_phone_that_checked_in_lately_is_working() -> None:
    s = ss.panel_status(personal(personal_last_seen=iso(20 * 60)), NOW)
    assert (s.state, s.tone) == ("working", "ok")
    assert s.detail == "Checks in from Sam’s phone."
    assert s.seen == iso(20 * 60)


def test_a_personal_phone_with_its_board_open_is_working() -> None:
    s = ss.panel_status(personal(browser_last_seen=iso(10), screen_connected=True), NOW)
    assert s.state == "working"


def test_a_personal_phone_quiet_for_hours_is_resting_not_a_fault() -> None:
    s = ss.panel_status(
        personal(personal_last_seen=iso(3 * 3600), browser_last_seen=iso(9 * 3600)), NOW
    )
    assert (s.state, s.tone) == ("asleep", "idle")
    assert s.seen == iso(3 * 3600)
    assert s.seen_label == "Last checked in"
    assert "phone" in s.detail


def test_a_personal_app_is_never_told_to_restart_its_service() -> None:
    """A personal phone: its board drew minutes ago and it has no
    room service, which the wall rules read as "the service on the tablet has
    stopped. Restart the device." """
    cases = [
        personal(browser_last_seen=iso(60), agent_last_seen=None),
        personal(browser_last_seen=iso(60), agent_last_seen=iso(3 * 3600)),
        personal(screen_connected=True),
        personal(screen_connected=False, agent_last_seen=iso(5)),
        personal(health={"page_painting": False}, agent_last_seen=iso(5)),
        personal(android={"platform": "android", "battery": 4, "plugged": False}),
        personal(personal_last_seen=iso(9 * 86400)),
        personal(form="tablet", browser_last_seen=iso(60)),
    ]
    for case in cases:
        s = ss.panel_status(case, NOW)
        assert s.state not in ("attention", "offline"), (case, s)
        assert "restart" not in s.detail.lower() and "stopped" not in s.detail.lower()
    assert ss.counts(ss.panel_status(c, NOW).state for c in cases)["attention"] == 0


def test_a_personal_app_never_heard_from_is_setting_up() -> None:
    s = ss.panel_status(personal(), NOW)
    assert (s.state, s.tone) == ("setup", "idle")


def test_a_personal_tablet_says_tablet() -> None:
    s = ss.panel_status(personal(form="tablet", personal_last_seen=iso(60)), NOW)
    assert s.detail == "Checks in from Sam’s tablet."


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
