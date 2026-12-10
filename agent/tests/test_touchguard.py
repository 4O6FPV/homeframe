"""The agent's side of the kiosk's guard (touchguard.py, #189).

Root decides, before each start of the kiosk, which touchscreens the window
system never sees (systemd/hadash-helper `kiosk-guard`, test_kiosk_guard.py).
The agent reads that for its report, leaves the admin's "Ignore touch" where
the guard finds it, and restarts the browser when the guard has to look
again: once for a change of the switch, and once a boot to give back touch
that has been quiet for ten minutes. Made-up devices throughout.
"""

from __future__ import annotations

import json
from pathlib import Path

from hadash_agent.touchguard import QUIET_SECONDS, TouchGuard
from hadash_agent.touchhealth import TouchHealth
from tests.test_service import KITCHEN_CONFIG, FakeKiosk, build

BOOT = "0f0e0d0c-0b0a-4908-8706-050403020100"
PANEL = "a touch panel"


def guard_at(tmp_path: Path, state: dict | None = None, *, boot: str = BOOT) -> TouchGuard:
    path = tmp_path / "run" / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if state is not None:
        path.write_text(json.dumps({"boot": BOOT, "rechecks": 0, **state}))
    return TouchGuard(tmp_path / "agent", state=path, boot=lambda: boot)


def blocked(why: str, **more) -> dict:
    return {"reasons": [why], "asked": why == "asked",
            "blocked": [{"name": PANEL, "why": why, "applied": True}], **more}


def asked(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "agent" / "touch-ask.json").read_text())


# --- reading -----------------------------------------------------------------


def test_no_guard_means_nothing_is_said(tmp_path: Path) -> None:
    guard = guard_at(tmp_path)
    assert guard.read() is None
    assert guard.report_fields(None) == {}


def test_a_guard_that_let_touch_through_says_so(tmp_path: Path) -> None:
    guard = guard_at(tmp_path, {"reasons": [], "blocked": [], "asked": False})
    assert guard.report_fields(guard.read()) == {"touch_blocked": []}


def test_the_report_names_the_device_and_why(tmp_path: Path) -> None:
    guard = guard_at(tmp_path, blocked("stream", downs_per_s=28.0))
    assert guard.report_fields(guard.read()) == {
        "touch_blocked": ["stream"], "touch_blocked_device": PANEL,
    }
    # Every touchscreen kept away for a crash loop: the first is named, and a
    # device kept away for what it did itself is named before it.
    state = {"reasons": ["crash_loop", "off_screen", "haunted"], "blocked": [
        {"name": "one", "why": "crash_loop"}, {"name": "x" * 200, "why": "off_screen"}, "junk"]}
    fields = guard.report_fields(state)
    assert fields == {"touch_blocked": ["off_screen", "crash_loop"], "touch_blocked_device": "x" * 80}


def test_a_state_file_from_another_boot_or_broken_is_not_read(tmp_path: Path) -> None:
    assert guard_at(tmp_path, blocked("stream"), boot="another-boot").read() is None
    guard = guard_at(tmp_path)
    (tmp_path / "run" / "state.json").write_text("{not json")
    assert guard.read() is None
    (tmp_path / "run" / "state.json").write_text("[]")
    assert guard.read() is None


# --- asking ------------------------------------------------------------------


def test_ignore_touch_is_left_where_the_guard_reads_it(tmp_path: Path) -> None:
    guard = guard_at(tmp_path)
    guard.ask(False)
    assert not (tmp_path / "agent" / "touch-ask.json").exists(), "no file for a no nobody asked"
    guard.ask(True)
    assert asked(tmp_path) == {"ignore": True}
    guard.ask(False)
    assert asked(tmp_path) == {"ignore": False}


def test_the_browser_restarts_once_for_a_change_of_the_switch(tmp_path: Path) -> None:
    guard = guard_at(tmp_path)
    state = {"asked": False, "reasons": [], "blocked": []}
    assert guard.wants_restart(False, state) is False, "the guard already agrees"
    assert guard.wants_restart(True, state) is True
    assert guard.wants_restart(True, state) is False, "a guard that never agrees: not again"
    # The guard ran and agrees; switched off later, the browser restarts once more.
    assert guard.wants_restart(True, {**state, "asked": True}) is False
    assert guard.wants_restart(False, {**state, "asked": True}) is True
    # No guard on this screen: nothing to restart for.
    assert guard_at(tmp_path / "other").wants_restart(True, None) is False


def test_quiet_touch_gets_one_more_try_a_boot(tmp_path: Path) -> None:
    guard = guard_at(tmp_path)
    storm = {**blocked("stream"), "rechecks": 0}
    assert guard.give_back_due(storm, QUIET_SECONDS - 1) is False
    assert guard.give_back_due(storm, None) is False, "no watcher to vouch for it"
    assert guard.give_back_due(storm, QUIET_SECONDS) is True
    assert guard.give_back_due({**blocked("crash_loop"), "rechecks": 0}, QUIET_SECONDS) is True
    assert guard.give_back_due({**storm, "rechecks": 1}, 10 * QUIET_SECONDS) is False
    # "Ignore touch" is the admin's word, not the guard's own: never given back.
    assert guard.give_back_due({**blocked("asked"), "rechecks": 0}, QUIET_SECONDS) is False
    assert guard.give_back_due({"reasons": [], "blocked": [], "rechecks": 0}, QUIET_SECONDS) is False


def test_the_token_is_this_boots_and_new_each_time(tmp_path: Path) -> None:
    guard = guard_at(tmp_path)
    guard.ask(True)
    assert guard.request_recheck() is True
    first = asked(tmp_path)
    assert first["ignore"] is True and first["recheck"].startswith(BOOT + ":")
    assert len(first["recheck"]) <= 80, "the guard reads no longer one"
    guard.request_recheck()
    assert asked(tmp_path)["recheck"] != first["recheck"]
    assert guard_at(tmp_path / "other", boot="").request_recheck() is False


# --- the watcher's quiet -----------------------------------------------------


def test_a_touchscreen_is_quiet_since_its_last_faulty_window() -> None:
    from tests.test_touchhealth import RANGES, tap

    now = [0.0]
    health = TouchHealth(clock=lambda: now[0], read_ranges=lambda _path: RANGES)
    health.attach("/dev/input/event-test")
    for second in range(1, 11):  # ten seconds of touches far above the panel
        now[0] = float(second)
        for index in range(20):
            for event in tap(index, 798, -275):
                health.feed(*event)
    assert health.quiet_seconds < 6
    last = now[0]
    for second in range(1, 700):
        now[0] = last + second
        health.feed(-1, 0, 0)  # the watcher's tick: nothing was read
    assert health.faults == [] and health.quiet_seconds >= QUIET_SECONDS


# --- in the agent ------------------------------------------------------------


class Kiosk(FakeKiosk):
    def restart_browser_only(self):
        self.browser_restarts = getattr(self, "browser_restarts", 0) + 1
        return True


def agent_with(tmp_path, sysfs, state: dict | None, *, ignore: bool = False):
    config = {**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"], "ignore_touch": ignore}}
    agent, server, clock = build(tmp_path, sysfs, server_config=config)
    agent.kiosk = Kiosk()
    agent.touch_guard = guard_at(tmp_path, state)
    agent.sync()
    server.reply = {"ok": True}
    return agent, server, clock


def test_the_report_says_touch_is_kept_from_the_kiosk(tmp_path, sysfs) -> None:
    agent, server, _clock = agent_with(tmp_path, sysfs, blocked("stream"))
    agent.report()
    said = server.reports[-1]
    assert said["touch_blocked"] == ["stream"] and said["touch_blocked_device"] == PANEL
    assert getattr(agent.kiosk, "browser_restarts", 0) == 0


def test_the_report_lists_the_touchscreens_with_the_guards_word(tmp_path, sysfs, monkeypatch) -> None:
    from hadash_agent import service as service_module

    seen = {}

    def listing(watched, why):
        seen["why"] = why
        return [{"name": PANEL, "link": "usb", "watched": False, "blocked": "stream"}]

    monkeypatch.setattr(service_module, "list_touchscreens", listing)
    agent, server, _clock = agent_with(tmp_path, sysfs, blocked("stream"))
    agent.report()
    assert seen["why"] == {PANEL: "stream"}
    assert server.reports[-1]["touchscreens"][0]["blocked"] == "stream"


def test_a_screen_without_the_guard_says_nothing_and_restarts_nothing(tmp_path, sysfs) -> None:
    agent, server, _clock = agent_with(tmp_path, sysfs, None, ignore=True)
    agent.report()
    assert "touch_blocked" not in server.reports[-1]
    assert getattr(agent.kiosk, "browser_restarts", 0) == 0
    assert asked(tmp_path) == {"ignore": True}, "left for a guard that arrives with an update"


def test_blocked_touch_does_not_wake_the_screen_or_keep_it_awake(tmp_path, sysfs) -> None:
    """The panel still sends its twenty touches a second to the agent's
    watcher: they must not hold the screen awake or tell the server somebody
    is there."""
    agent, server, _clock = agent_with(tmp_path, sysfs, blocked("stream"))
    agent.report()
    agent.on_directive({"type": "screen_power", "on": False})
    agent.on_touch()
    assert agent.backlight.is_on is False
    agent.report()
    assert server.reports[-1]["touched"] is False


def test_ignore_touch_restarts_the_browser_once_so_the_guard_applies_it(tmp_path, sysfs) -> None:
    agent, _server, _clock = agent_with(
        tmp_path, sysfs, {"reasons": [], "blocked": [], "asked": False}, ignore=True
    )
    agent.report()
    assert asked(tmp_path) == {"ignore": True}
    assert agent.kiosk.browser_restarts == 1
    agent.report()
    assert agent.kiosk.browser_restarts == 1


def test_a_quiet_touchscreen_is_given_one_more_try(tmp_path, sysfs) -> None:
    agent, _server, _clock = agent_with(tmp_path, sysfs, blocked("off_screen"))
    now = [0.0]

    class Watcher:
        connected = True
        observer = TouchHealth(clock=lambda: now[0])

    agent._watchers = [Watcher()]
    agent.report()
    assert getattr(agent.kiosk, "browser_restarts", 0) == 0, "not yet ten quiet minutes"
    now[0] = QUIET_SECONDS + 1
    agent.report()
    assert agent.kiosk.browser_restarts == 1
    assert asked(tmp_path)["recheck"].startswith(BOOT + ":")


def test_touch_given_back_to_the_running_kiosk_restarts_nothing(tmp_path, sysfs) -> None:
    """Root gave the touchscreen back to the running kiosk (the helper's
    `kiosk-guard-relisten`): the report says touch is let through, and the
    browser is left alone, resting or not. The compositor took the device
    (labwc and cage, in the Pi lab); a restart here would be for nothing,
    and where the unit refuses one it becomes a restart of the computer."""
    state = {"reasons": [], "blocked": [], "asked": False,
             "relisten": {"tries": 0, "due": None, "given_back": 1, "live": 1}}
    agent, server, _clock = agent_with(tmp_path, sysfs, state)
    agent.tick()
    agent.report()
    assert server.reports[-1]["touch_blocked"] == []
    agent.on_directive({"type": "screen_power", "on": False})
    agent.report()
    assert getattr(agent.kiosk, "browser_restarts", 0) == 0
