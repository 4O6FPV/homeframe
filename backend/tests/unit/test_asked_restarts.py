"""Restarts somebody asked for are told apart from a screen's own (#213).

core/asked_restarts.py: the server's marker and its window, a version that
changed, and the Android apps' own reason. Only an unexpected restart is left
for Device health to count.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from homeframe.core import asked_restarts as asked
from homeframe.core import device_checks
from homeframe.core import device_health as dh

T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _nothing_asked():
    asked.reset()
    yield
    asked.reset()


def judge(**over):
    args = {"before": {"app": 2}, "totals": {"app": 3}, "now": T0}
    args.update(over)
    return asked.judge("panel", "hall", **args)


def test_a_restart_nobody_asked_for_is_the_screens_own() -> None:
    found = judge(last_kind="app", last_reason="after crash: boom")
    assert found.own == {"app": 1} and found.asked == {}
    assert found.tally is None and found.last_asked is False


def test_a_restart_inside_the_window_of_a_request_was_asked_for() -> None:
    asked.ask("panel", "hall", "restart", now=T0 - 60)
    found = judge(last_kind="app", last_reason="after signaled")
    assert found.own == {} and found.asked == {"app": 1}
    assert found.why == "restart"
    assert found.tally == {"app": 1} and found.last_asked is True


def test_the_window_closes() -> None:
    asked.ask("panel", "hall", "restart", now=T0 - asked.WINDOW_S - 1)
    assert judge().own == {"app": 1}
    assert asked.pending("panel", "hall", now=T0) is None


def test_a_request_for_one_screen_does_not_excuse_another() -> None:
    asked.ask("panel", "kitchen", "restart", now=T0)
    asked.ask("tv", "hall", "restart", now=T0)
    assert judge().own == {"app": 1}


def test_a_version_that_changed_is_an_update_and_covers_what_follows() -> None:
    found = judge(version_changed=True)
    assert found.asked == {"app": 1} and found.why == "update"
    # A Pi reads its browser's restarts minutes after the agent came back.
    later = judge(before={"app": 3}, totals={"app": 4}, tally=found.tally, now=T0 + 300)
    assert later.asked == {"app": 1} and later.tally == {"app": 2}


@pytest.mark.parametrize("reason", [
    "after updated",
    "after stopped by the user: from pid 1234",
    "After package state changed",
    "first start",
])
def test_the_apps_own_reason_can_say_it_was_asked_for(reason: str) -> None:
    found = judge(last_kind="app", last_reason=reason)
    assert found.asked == {"app": 1} and found.why == "app"


@pytest.mark.parametrize("reason", ["after crash", "after low memory", "after not responding", ""])
def test_other_reasons_are_the_screens_own(reason: str) -> None:
    assert judge(last_kind="app", last_reason=reason).own == {"app": 1}


def test_a_hang_inside_the_window_is_still_the_screens_own() -> None:
    asked.ask("panel", "hall", "update", now=T0)
    found = judge(before={"hang": 0, "wifi": 1}, totals={"hang": 1, "wifi": 2, "app": 1},
                  last_kind="hang", last_reason="page unresponsive for 20 s")
    assert found.own == {"hang": 1, "wifi": 1}
    assert found.asked == {"app": 1}
    assert found.last_asked is False, "the last one is the hang"


def test_the_tally_and_the_last_are_kept_when_nothing_grew() -> None:
    found = judge(before={"app": 3}, totals={"app": 3}, tally={"app": 2}, last_asked=True)
    assert found.own == {} and found.asked == {}
    assert found.tally == {"app": 2} and found.last_asked is True


def test_a_device_counting_from_zero_again_resets_the_tally() -> None:
    found = judge(before={"app": 9}, totals={"app": 1}, tally={"app": 5})
    assert found.own == {} and found.asked == {}
    assert found.tally == {"app": 1}


def test_own_totals_take_the_asked_for_ones_out() -> None:
    assert asked.own_totals({"app": 5, "kiosk": 2}, {"app": 4}) == {"app": 1, "kiosk": 2}
    assert asked.own_totals({"app": 1}, {"app": 4}) == {"app": 0}
    assert asked.own_totals({"app": 1}, None) == {"app": 1}
    assert asked.own_totals(None, {"app": 1}) is None


# --- what Device health and Diagnose make of it -------------------------------

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_device_health_leaves_asked_for_restarts_out() -> None:
    at = NOW.isoformat(timespec="seconds")
    events = [{"at": at, "kind": "asked_restart", "restart": "app", "why": "update"}] * 4
    counted = dh.restarts(events, NOW, asked.own_totals({"app": 4}, {"app": 4}), None)
    assert counted is None, "four updates in a week: nothing to say"
    assert dh.last_error(events, None) is None
    assert device_checks.restarts({"restarts": counted}) is None


def test_a_tv_updated_four_times_did_not_restart_itself() -> None:
    state = {
        "restarts": {"app": 6},
        "restarts_asked": {"app": 4},
        "last_restart": {"kind": "app", "reason": "after updated", "at": int(NOW.timestamp())},
        "last_restart_asked": True,
    }
    at = NOW.isoformat(timespec="seconds")
    events = [{"at": at, "kind": "asked_restart"}] * 4
    counted = dh._tv_restarts(events, NOW, state)
    assert counted == {"week": 0, "total": 2, "last": None}


def test_a_pi_agents_own_reason_for_a_browser_it_stopped_on_request_is_forgiven() -> None:
    assert asked.said_asked("after asked: the browser was restarted on request")
    found = judge(last_kind="app", last_reason="after asked: the browser was restarted on request")
    assert found.own == {} and found.asked == {"app": 1}
