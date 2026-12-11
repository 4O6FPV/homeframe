"""FR-P-5: the watchdog.

The distinction under test is the one that makes watchdogs either useful or a
boot-loop generator: a *crashed* browser belongs to systemd, a *hung* one
belongs here.
"""

from __future__ import annotations

import json
import types

import pytest

from hadash_agent.kiosk import KioskController
from tests.conftest import FakeRunner


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def controller(*, targets=None, fail=False, runner=None, clock=None, **kwargs):
    clock = clock or Clock()
    runner = runner or FakeRunner()

    def opener(_url, _timeout, method='GET'):
        if fail:
            raise OSError("connection refused")
        return json.dumps(targets if targets is not None else []).encode()

    return (
        KioskController(runner=runner, opener=opener, clock=clock, **kwargs),
        runner,
        clock,
    )


PAGE = {"type": "page", "id": "1", "url": "https://panel.lan/dashboards/kitchen"}
# What a real /json/list target carries; without the debugger URL the paint
# probe honestly reports "cannot probe" rather than a verdict.
PROBE_PAGE = {
    **PAGE,
    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/1",
}


def test_the_kiosk_is_restarted_as_a_user_unit() -> None:
    """Their kiosk runs as a --user unit under the desktop session, which is
    where a browser belongs — it needs the session's display and dbus. A system
    unit would have no session to restart it into."""
    kiosk, runner, clock = controller(fail=True)
    kiosk.check()
    clock.now = 200.0
    kiosk.check()
    assert runner.calls == [["systemctl", "--user", "restart", "kiosk.service"]]


def test_a_system_unit_is_restarted_without_the_user_flag() -> None:
    from hadash_agent.kiosk import KioskController

    runner = FakeRunner()
    kiosk = KioskController(
        runner=runner, opener=lambda *_a, **_k: (_ for _ in ()).throw(OSError("down")),
        clock=Clock(), service="hadash-kiosk.service", user_service=False,
    )
    kiosk.check()
    kiosk._clock.now = 200.0
    kiosk.check()
    assert runner.calls == [["systemctl", "restart", "hadash-kiosk.service"]]


def test_a_responsive_browser_is_alive() -> None:
    kiosk, runner, _clock = controller(targets=[PAGE])
    assert kiosk.check() == "alive"
    assert runner.calls == []


def test_one_missed_probe_is_not_a_hang() -> None:
    """A page load can block DevTools briefly; restarting on that would make
    the panel restart every time it navigates."""
    kiosk, runner, _clock = controller(fail=True)
    assert kiosk.check() == "waiting"
    assert runner.calls == []


def test_a_sustained_hang_restarts_the_unit() -> None:
    kiosk, runner, clock = controller(fail=True)
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restarted"
    assert runner.calls == [["systemctl", "--user", "restart", "kiosk.service"]]


def test_a_heartbeat_from_the_panel_counts_as_liveness() -> None:
    """The page reporting in proves it is running even if DevTools is slow."""
    kiosk, runner, clock = controller(fail=True)
    kiosk.check()
    clock.now = 200.0
    kiosk.note_alive()
    assert kiosk.check() == "waiting"
    assert runner.calls == []


def test_current_url_reports_the_page() -> None:
    kiosk, _runner, _clock = controller(targets=[{"type": "other"}, PAGE])
    assert kiosk.current_url() == PAGE["url"]


@pytest.mark.adversarial
def test_navigate_refuses_a_non_http_url() -> None:
    """An MQTT foothold must not become code running in the panel's session."""
    kiosk, _runner, _clock = controller(targets=[PAGE])
    assert kiosk.navigate("javascript:alert(1)") is False
    assert kiosk.navigate("file:///etc/shadow") is False
    assert kiosk.navigate("https://panel.lan/x") is True


@pytest.mark.adversarial
def test_garbage_from_devtools_is_not_treated_as_alive() -> None:
    def opener(_url, _timeout, method='GET'):
        return b"<html>not json</html>"

    kiosk = KioskController(runner=FakeRunner(), opener=opener, clock=Clock())
    assert kiosk.is_alive() is False


@pytest.mark.adversarial
def test_a_failed_restart_is_reported_rather_than_swallowed() -> None:
    runner = FakeRunner(returncode=1)
    kiosk, _runner, clock = controller(fail=True, runner=runner)
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restart-failed"


@pytest.mark.adversarial
def test_missing_systemctl_does_not_crash_the_watchdog() -> None:
    runner = FakeRunner(raises=FileNotFoundError("systemctl"))
    kiosk, _runner, clock = controller(fail=True, runner=runner)
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restart-failed"


def test_reload_falls_back_to_a_restart_when_there_is_no_page() -> None:
    kiosk, runner, _clock = controller(targets=[])
    assert kiosk.reload() is True
    assert runner.calls == [["systemctl", "--user", "restart", "kiosk.service"]]


# --- the paint probe: CDP answering is not the page painting ------------------
#
# The desk showed the near-black night face all day and the bedroom froze for
# five days, both with /json/list answering the whole time — the DevTools HTTP
# endpoint lives in the browser process, which outlives a frozen page by days.
# The probe asks the page itself over Runtime.evaluate. The evaluate ANSWERING
# is the verdict: it runs on the page's main thread, and a wedged renderer
# hangs it (the bedroom's freeze hung every evaluate for days). The rAF frame
# delta must not decide — an intentionally static resting face produces no
# frames, and judging by delta rebooted the kitchen from a healthy black face
# twice on the probe's first live day.


def test_an_answering_devtools_port_is_no_longer_proof_of_life() -> None:
    """The pinned bug: `is_alive()` refreshed the staleness clock, so a frozen
    page behind a live DevTools port was undetectable by construction — the
    module's own design note promised the opposite."""
    kiosk, runner, clock = controller(
        targets=[PROBE_PAGE],
        # A frozen renderer cannot answer a one-line evaluate; that IS the answer.
        evaluator=lambda _ws, _expr: None,
    )
    assert kiosk.check() == "waiting"
    clock.now = 200.0
    assert kiosk.check() == "restarted"
    assert runner.calls == [["systemctl", "--user", "restart", "kiosk.service"]]


def test_an_answering_evaluate_is_what_alive_means() -> None:
    """A static face is not a hang.

    The kitchen rebooted twice from a healthy black resting face the day the
    frame-delta verdict went live: a face that deliberately paints nothing
    starves rAF, so its counter never moves. Runtime.evaluate runs on the
    main thread — answering it well-formed IS the proof of life, stalled
    counter or not; a genuinely wedged renderer hangs the evaluate and lands
    in the timeout branch instead."""
    def evaluator(_ws, _expr):
        return json.dumps({"ok": True, "screensaver": None, "animating": 0})

    kiosk, runner, clock = controller(targets=[PROBE_PAGE], evaluator=evaluator)
    assert kiosk.check() == "alive"
    assert kiosk.check() == "alive"
    clock.now = 200.0
    assert kiosk.check() == "alive", (
        "a static face answers the probe with a stalled counter; that is "
        "rest, not a hang"
    )
    assert runner.calls == []


def test_the_probe_reports_the_face_the_runtime_says_it_is_showing() -> None:
    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE],
        evaluator=lambda _ws, _expr: json.dumps(
            {"ok": True, "screensaver": "night"}
        ),
    )
    probe = kiosk.probe_page()
    assert probe["screensaver"] == "night"
    assert kiosk.last_probe is probe, "the report reads the cached verdict"


def test_no_resting_face_reads_as_awake() -> None:
    # screensaver.js deletes data-saver when the dashboard is up; the absence
    # is itself the runtime's declaration.
    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE],
        evaluator=lambda _ws, _expr: json.dumps(
            {"ok": True, "screensaver": None}
        ),
    )
    assert kiosk.probe_page()["screensaver"] == "awake"


def test_a_page_that_cannot_be_probed_keeps_the_old_meaning() -> None:
    """No webSocketDebuggerUrl (or no websocket-client): "cannot probe" must
    degrade to CDP-answers-means-alive, never to restart-looping a panel the
    agent cannot see into."""
    kiosk, runner, clock = controller(targets=[PAGE])
    assert kiosk.check() == "alive"
    clock.now = 200.0
    assert kiosk.check() == "alive"
    assert runner.calls == []
    assert kiosk.last_probe["available"] is False
    assert kiosk.last_probe["painting"] is None


def test_a_dead_browser_clears_the_stale_probe_verdict() -> None:
    # Otherwise the next report ships "painting" about a page that no longer
    # exists, beside a cdp_ok=False that says the opposite.
    state = {"fail": False}

    def opener(_url, _timeout, method='GET'):
        if state["fail"]:
            raise OSError("down")
        return json.dumps([PROBE_PAGE]).encode()

    def evaluator(_ws, _expr):
        return json.dumps({"ok": True, "screensaver": None})

    kiosk = KioskController(
        runner=FakeRunner(), opener=opener, clock=Clock(), evaluator=evaluator,
    )
    kiosk.probe_page()
    kiosk.check()  # second sample: painting True
    assert kiosk.last_probe["painting"] is True

    state["fail"] = True
    kiosk.check()
    assert kiosk.last_probe == {
        "available": False, "painting": None, "screensaver": None,
    }


@pytest.mark.adversarial
def test_garbage_from_the_page_reads_as_not_painting() -> None:
    # An evaluate that answers with something unparseable is a page that could
    # not run the probe — the frozen-renderer signature, not a probe outage.
    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE], evaluator=lambda _ws, _expr: "<html>not json</html>"
    )
    probe = kiosk.probe_page()
    assert probe["available"] is True
    assert probe["painting"] is False


@pytest.mark.adversarial
def test_an_answer_without_ok_reads_as_not_painting() -> None:
    # Well-formed JSON that is not the probe's answer — the old rAF shape, or
    # a page that ran something else — is not proof the probe ran.
    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE],
        evaluator=lambda _ws, _expr: json.dumps({"frames": 5, "screensaver": None}),
    )
    probe = kiosk.probe_page()
    assert probe["available"] is True
    assert probe["painting"] is False


def test_the_probe_installs_no_animation_frame_loop() -> None:
    """agent-8: the old probe installed a perpetual requestAnimationFrame
    counter whose delta no longer decided anything, so every probed panel's
    main thread woke at 60 Hz forever for a number nothing read. The probe
    is now a pure read — and it reads the rest sentinel."""
    from hadash_agent.kiosk import _PROBE_EXPRESSION

    assert "requestAnimationFrame" not in _PROBE_EXPRESSION
    assert "__hadashPaintProbe" not in _PROBE_EXPRESSION
    assert "getAnimations" in _PROBE_EXPRESSION
    assert ".hd-screensaver" in _PROBE_EXPRESSION


def test_the_probe_counts_animations_running_outside_the_saver() -> None:
    """The kitchen's weather SVG kept the swapchain at 60 fps under an opaque
    ambient face; only the page can see that, and the agent is the one party
    that asks the page. A count it could not take is None, never zero."""
    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE],
        evaluator=lambda _ws, _expr: json.dumps(
            {"ok": True, "screensaver": "ambient", "animating": 4}
        ),
    )
    assert kiosk.probe_page()["animating"] == 4

    kiosk, _runner, _clock = controller(
        targets=[PROBE_PAGE],
        evaluator=lambda _ws, _expr: json.dumps(
            {"ok": True, "screensaver": "ambient", "animating": None}
        ),
    )
    assert kiosk.probe_page()["animating"] is None


# --- the recovery ladder: kiosk restart, then the host's reboot ---------------
#
# The fleet's cure for every GPU wedge has always been a full reboot — the
# hand-edited hadash-kiosk-restart.service says so — and the request file is
# how a sandboxed agent reaches it. The ladder caps it: two kiosk restarts
# first, and no reboot request at all inside the first ten minutes of uptime,
# so a structurally broken kiosk cannot reboot-loop the wall.


def test_restarts_that_change_nothing_escalate_to_the_reboot_ladder(
    tmp_path, caplog
) -> None:
    kiosk, runner, clock = controller(fail=True, uptime=lambda: 3600.0)
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()

    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restarted"
    clock.now = 400.0
    assert kiosk.check() == "restarted"
    clock.now = 600.0
    with caplog.at_level("WARNING"):
        assert kiosk.check() == "restarted"

    assert len(runner.calls) == 2, "the third rung is not another kiosk restart"
    assert (tmp_path / "hadash" / "kiosk-restart").exists()
    assert "kiosk_reboot_requested" in caplog.text


def test_a_page_that_comes_back_resets_the_ladder() -> None:
    state = {"fail": True}

    def opener(_url, _timeout, method='GET'):
        if state["fail"]:
            raise OSError("down")
        return json.dumps([PAGE]).encode()

    clock = Clock()
    kiosk = KioskController(runner=FakeRunner(), opener=opener, clock=clock)
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restarted"

    state["fail"] = False
    assert kiosk.check() == "alive"
    assert kiosk._failed_recoveries == 0, (
        "a recovered page must buy the next incident a fresh ladder"
    )


def test_the_served_reboot_strategy_skips_the_futile_rung(tmp_path, caplog) -> None:
    """#130: for boards whose GPU wedges on a bare kiosk restart the server
    serves restart="reboot", and the agent goes straight to the ladder."""
    kiosk, runner, _clock = controller(
        fail=True, restart_strategy="reboot", uptime=lambda: 3600.0
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()

    with caplog.at_level("WARNING"):
        assert kiosk.restart() is True

    assert runner.calls == [], "no systemctl, no pkill — the rung is known futile"
    assert (tmp_path / "hadash" / "kiosk-restart").exists()
    assert "kiosk_reboot_requested" in caplog.text


def own_mode_controller(tmp_path, *, uptime, **kwargs):
    """The fleet's topology: a system unit an unprivileged agent cannot
    restart, and a request file that is the host's reboot."""
    kiosk, runner, clock = controller(
        runner=FakeRunner(returncode=1),
        service="hadash-kiosk.service",
        user_service=False,
        uptime=uptime,
        **kwargs,
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir(exist_ok=True)
    return kiosk, runner, clock, tmp_path / "hadash" / "kiosk-restart"


def test_a_refused_unit_restart_inside_the_uptime_floor_is_deferred_not_claimed(
    tmp_path, caplog
) -> None:
    """agent-4: on the own-mode fleet systemctl refuses the agent, and the
    old fallback touched the request file and said "restarted" — while
    root's ExecCondition silently refused the request inside the floor. The
    ladder now goes through the reboot rung, whose floor applies, and the
    outcome says what happened."""
    kiosk, _runner, clock, request = own_mode_controller(
        tmp_path, uptime=lambda: 45.0, fail=True
    )
    assert kiosk.check() == "waiting"
    alive_before = kiosk._last_alive
    with caplog.at_level("WARNING"):
        for now in (200.0, 400.0, 600.0):
            clock.now = now
            assert kiosk.check() == "reboot-deferred"
    assert not request.exists(), "nothing touched inside the floor"
    assert kiosk._last_alive == alive_before, "a deferral is not liveness"
    assert caplog.text.count("kiosk_reboot_deferred") == 1, "once per episode"
    assert kiosk.last_outcome == "reboot-deferred"


def test_a_refused_unit_restart_past_the_floor_asks_for_the_reboot(
    tmp_path, caplog
) -> None:
    kiosk, _runner, clock, request = own_mode_controller(
        tmp_path, uptime=lambda: 3600.0, fail=True
    )
    kiosk.check()
    clock.now = 200.0
    with caplog.at_level("WARNING"):
        assert kiosk.check() == "restarted"
    assert request.exists()
    assert "kiosk_reboot_requested" in caplog.text
    assert "unit-refused" in caplog.text
    assert kiosk.last_outcome == "reboot-requested"


def test_a_deferred_reboot_is_retouched_once_past_the_floor(tmp_path) -> None:
    """The critic's case: a served flag change lands while the panel is
    young (the 04:30 reboot starts the kiosk on the old env, then the agent
    syncs and rewrites it). The restart is refused and deferred — the page
    is alive on the old flags — and used to wait for the *next* night. Now
    the request is re-touched on the first tick past the floor, once."""
    uptime = {"seconds": 45.0}
    kiosk, _runner, _clock, request = own_mode_controller(
        tmp_path, uptime=lambda: uptime["seconds"],
        targets=[PROBE_PAGE], evaluator=alive_evaluator,
    )
    # apply_flags' path: kiosk.restart() straight from the served config.
    assert kiosk.restart() is False
    assert kiosk.last_outcome == "reboot-deferred"
    # The page proving alive does not cancel a flag reboot.
    assert kiosk.check() == "alive"
    assert not request.exists()

    uptime["seconds"] = 700.0
    assert kiosk.check() == "alive"
    assert request.exists(), "re-touched on the first tick past the floor"
    assert kiosk.last_outcome == "reboot-requested"

    request.unlink()
    kiosk.check()
    kiosk.check()
    assert not request.exists(), "once per episode"


def test_a_deferred_watchdog_reboot_is_counted_so_the_loop_ends(tmp_path) -> None:
    """#189: a page convicted a few minutes after every boot. The reboot is
    held behind the uptime floor and re-touched when it passes, and that
    re-touch went uncounted: the ledger never heard of it, safe mode never
    came, and the Pi restarted every ten minutes for good. Counted, the
    third one enters safe mode and the next is held for its two hours."""
    from hadash_agent.safemode import RecoveryLedger

    wall = {"now": 1_000_000.0}
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=lambda: wall["now"])
    entered = []
    for boot in range(4):
        uptime = {"seconds": 45.0}
        kiosk, _runner, clock, request = own_mode_controller(
            tmp_path, uptime=lambda uptime=uptime: uptime["seconds"], fail=True,
            ledger=ledger, on_safe_mode=lambda: entered.append(True),
        )
        assert kiosk.check() == "waiting"
        clock.now = 200.0
        assert kiosk.check() == "reboot-deferred"
        uptime["seconds"] = 700.0
        kiosk.check()
        if boot < 3:
            assert request.exists(), f"boot {boot}: re-touched past the floor"
            assert len(ledger.reboots) == boot + 1
            request.unlink()
        else:
            assert not request.exists(), "safe mode spaces the reboots out"
        wall["now"] += 700.0
    assert ledger.safe and entered == [True]


def test_a_watchdog_deferral_is_dropped_when_the_page_comes_back(tmp_path) -> None:
    # The other half: a hang convicted inside the floor (a slow cold start
    # on a Pi 3) that clears on its own must not reboot a healthy panel at
    # 600 s uptime. Only a request the watchdog made is dropped.
    state = {"fail": True}

    def opener(_url, _timeout, method="GET"):
        if state["fail"]:
            raise OSError("down")
        return json.dumps([PAGE]).encode()

    uptime = {"seconds": 45.0}
    clock = Clock()
    kiosk = KioskController(
        runner=FakeRunner(returncode=1), opener=opener, clock=clock,
        service="hadash-kiosk.service", user_service=False,
        uptime=lambda: uptime["seconds"],
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()
    request = tmp_path / "hadash" / "kiosk-restart"

    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "reboot-deferred"

    state["fail"] = False
    assert kiosk.check() == "alive"
    uptime["seconds"] = 700.0
    assert kiosk.check() == "alive"
    assert not request.exists(), "the hang cleared; the reboot was for it"
    assert kiosk.last_outcome is None


@pytest.mark.adversarial
def test_a_failed_navigate_never_logs_the_token(caplog) -> None:
    """security-7: the homing URL carries the panel token, and the failure
    path logged the whole thing."""

    def opener(url, _timeout, method="GET"):
        if url.endswith("/json/list"):
            return b"[]"
        raise OSError("connection refused")

    kiosk = KioskController(runner=FakeRunner(), opener=opener, clock=Clock())
    with caplog.at_level("WARNING"):
        assert kiosk.navigate("https://panel.lan/panel?token=abc-secret") is False
        assert kiosk.navigate("javascript:alert(1)?token=abc-secret") is False
    assert "navigate_failed" in caplog.text
    assert "navigate_rejected" in caplog.text
    assert "token=" not in caplog.text
    assert "abc-secret" not in caplog.text


@pytest.mark.adversarial
def test_a_reboot_request_respects_the_uptime_floor(tmp_path, caplog) -> None:
    """The kitchen rebooted itself 45 seconds into its own recovery when NTP
    jumped the clock across 04:30. The floor holds on both sides — here, and
    as an ExecCondition in the unit for agents that predate it."""
    kiosk, _runner, _clock = controller(
        fail=True, restart_strategy="reboot", uptime=lambda: 45.0
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()

    with caplog.at_level("WARNING"):
        assert kiosk.restart() is False

    assert not (tmp_path / "hadash" / "kiosk-restart").exists()
    assert "kiosk_reboot_deferred" in caplog.text


# --- restart_strategy="signal" ------------------------------------------------
#
# The topology this exists for: the browser IS the X client, so there is no unit
# to restart and killing X to fix a hung page would take the display with it.
# A real desk panel spent a working day dark because the watchdog was pointed at
# a unit that had been disabled — `systemctl restart` on a dead unit fails in a
# way that looks, from the log, almost exactly like success.


class PkillRunner:
    """subprocess.run for pkill, which exits 1 when nothing matched."""

    def __init__(self, matches: str | None) -> None:
        self.matches = matches
        self.calls: list[list[str]] = []

    def __call__(self, command, **_kwargs):
        self.calls.append(list(command))

        class Result:
            def __init__(self, returncode: int) -> None:
                self.returncode = returncode

        return Result(0 if command[-1] == self.matches else 1)


def signal_controller(runner):
    def opener(_url, _timeout, method='GET'):
        raise OSError("connection refused")

    return KioskController(
        runner=runner,
        opener=opener,
        clock=Clock(),
        restart_strategy="signal",
    )


def test_the_signal_strategy_kills_the_browser_instead_of_a_unit() -> None:
    runner = PkillRunner(matches="chromium")
    kiosk = signal_controller(runner)
    assert kiosk.restart() is True
    assert ["systemctl"] not in [c[:1] for c in runner.calls], (
        "signal strategy must never touch systemd — on this topology the unit "
        "it would restart is the one that was disabled to stop it fighting"
    )
    assert runner.calls[-1] == ["pkill", "--oldest", "--exact", "chromium"]


def test_the_signal_strategy_stops_at_the_first_name_that_matches() -> None:
    """chromium-browser is tried before chromium, so the more specific name wins
    on a distribution that ships both."""
    runner = PkillRunner(matches="chromium-browser")
    kiosk = signal_controller(runner)
    assert kiosk.restart() is True
    assert len(runner.calls) == 1
    assert runner.calls[0][-1] == "chromium-browser"


@pytest.mark.adversarial
def test_a_signal_that_matches_nothing_is_a_failure_not_a_success() -> None:
    """pkill exits 1 per name when nothing matched. Treating the last exit code
    as the verdict would report a successful recovery having killed nothing."""
    runner = PkillRunner(matches=None)
    kiosk = signal_controller(runner)
    assert kiosk.restart() is False
    assert len(runner.calls) == 4, "every known browser name should be tried"


@pytest.mark.adversarial
def test_a_missing_pkill_does_not_crash_the_watchdog() -> None:
    class Boom:
        def __call__(self, *_a, **_k):
            raise FileNotFoundError("pkill")

    kiosk = signal_controller(Boom())
    assert kiosk.restart() is False


def test_the_signal_strategy_is_reached_through_the_hang_path() -> None:
    """Not just restart() directly — the watchdog's own decision must route to
    it, which is the wiring that would break silently."""
    runner = PkillRunner(matches="chromium")
    kiosk = signal_controller(runner)
    kiosk.check()
    kiosk._clock.now = 200.0
    assert kiosk.check() == "restarted"
    assert runner.calls[-1][0] == "pkill"


class TestEnsureKioskHome:
    """A browser that is nowhere gets brought onto the panel's own page.

    The three launchers told the story: the installer boots to `about:blank` by
    design (the boot URL is the server's to decide), the desk's was hand-patched
    to `/panel`, and the kitchen's is baked in a systemd drop-in. The design's
    acting half was never written — `kiosk_path` was stored and read nowhere,
    and the server's `navigate` directive has no callers — so a rebooted
    `about:blank` panel stayed blank until somebody intervened. The bedroom was
    one power blip from exactly that.
    """

    def _kiosk(self, url):
        class Fake:
            def __init__(self):
                self.navigated = []
                self.pruned = []

            def current_url(self):
                return url

            def navigate(self, target):
                self.navigated.append(target)
                return True

            def prune_extra_pages(self, keep_url_prefix):
                self.pruned.append(keep_url_prefix)
                return 0

        return Fake()

    def test_a_blank_browser_is_sent_to_the_panels_page(self):
        from hadash_agent.kiosk import ensure_kiosk_home

        kiosk = self._kiosk("about:blank")
        outcome = ensure_kiosk_home(
            kiosk,
            server_url="http://192.0.2.71:8080",
            kiosk_path="/panel",
            token="tok",
        )
        assert outcome == "sent-home"
        assert kiosk.navigated == ["http://192.0.2.71:8080/panel?token=tok"]

    def test_anywhere_on_our_server_is_left_alone(self):
        """Reassignments and reactive switches move the page within
        `server_url`; an agent that corrects them is fighting the house."""
        from hadash_agent.kiosk import ensure_kiosk_home

        for url in (
            "http://192.0.2.71:8080/panel?token=x",
            "http://192.0.2.71:8080/dashboards/guest",
            "http://192.0.2.71:8080/dashboards/kitchen?page=away",
        ):
            kiosk = self._kiosk(url)
            assert ensure_kiosk_home(
                kiosk,
                server_url="http://192.0.2.71:8080",
                kiosk_path="/panel",
                token="tok",
            ) == "home"
            assert kiosk.navigated == []

    def test_the_pairing_code_page_is_not_home_once_adopted(self):
        """#189: the code's page is the server's own, so it passed for home
        and a just-adopted Pi kept showing its code. With a token (after the
        adoption) it is sent to its board, over DevTools."""
        from hadash_agent.kiosk import ensure_kiosk_home

        for url in (
            "http://192.0.2.71:8080/agent/code#AB12-CD34",
            "http://192.0.2.71:8080/agent/code",
        ):
            kiosk = self._kiosk(url)
            assert ensure_kiosk_home(
                kiosk,
                server_url="http://192.0.2.71:8080",
                kiosk_path="/panel",
                token="tok",
            ) == "sent-home"
            assert kiosk.navigated == ["http://192.0.2.71:8080/panel?token=tok"]
        # Not adopted yet (no token): the code stays up.
        waiting = self._kiosk("http://192.0.2.71:8080/agent/code#AB12-CD34")
        assert ensure_kiosk_home(
            waiting, server_url="http://192.0.2.71:8080", kiosk_path="/panel", token=None
        ) == "unconfigured"
        assert waiting.navigated == []
        # A board whose address merely starts the same way is home.
        board = self._kiosk("http://192.0.2.71:8080/agent/codebook")
        assert ensure_kiosk_home(
            board, server_url="http://192.0.2.71:8080", kiosk_path="/panel", token="tok"
        ) == "home"

    def test_a_foreign_page_is_brought_home(self):
        # A crashed renderer's error page, a chrome:// screen, or a page some
        # directive sent it to on a server that has since moved.
        from hadash_agent.kiosk import ensure_kiosk_home

        kiosk = self._kiosk("chrome-error://chromewebdata/")
        assert ensure_kiosk_home(
            kiosk,
            server_url="http://192.0.2.71:8080",
            kiosk_path="/panel",
            token="tok",
        ) == "sent-home"

    def test_a_navigation_listed_home_but_never_committed_is_sent_again(self):
        """The desk after a reboot (resilience drill 2026-11-30): DevTools
        listed /panel, the document stayed about:blank for minutes, and nothing
        sent it home because the listed URL looked right. Given 30 s to commit,
        then sent again; a page whose document is home is left alone."""
        from hadash_agent.kiosk import ensure_kiosk_home

        kiosk = self._kiosk("http://192.0.2.71:8080/panel?token=x")
        now = [100.0]
        kiosk._clock = lambda: now[0]
        kiosk.committed_url = lambda: "about:blank"
        args = {"server_url": "http://192.0.2.71:8080", "kiosk_path": "/panel", "token": "tok"}
        assert ensure_kiosk_home(kiosk, **args) == "home"  # maybe still loading
        now[0] += 10
        assert ensure_kiosk_home(kiosk, **args) == "home"
        now[0] += 25
        assert ensure_kiosk_home(kiosk, **args) == "sent-home"
        assert kiosk.navigated == ["http://192.0.2.71:8080/panel?token=tok"]

        loaded = self._kiosk("http://192.0.2.71:8080/dashboards/desk")
        loaded._clock = lambda: now[0]
        loaded.committed_url = lambda: "http://192.0.2.71:8080/dashboards/desk"
        for _ in range(3):
            now[0] += 60
            assert ensure_kiosk_home(loaded, **args) == "home"
        assert loaded.navigated == []

    def test_says_unconfigured_before_the_first_sync(self):
        # kiosk_path arrives from the server; before it has, there is nowhere to
        # send anybody and pretending otherwise would navigate to "None".
        from hadash_agent.kiosk import ensure_kiosk_home

        kiosk = self._kiosk("about:blank")
        assert ensure_kiosk_home(
            kiosk, server_url="http://x", kiosk_path=None, token="tok"
        ) == "unconfigured"
        assert ensure_kiosk_home(
            kiosk, server_url="http://x", kiosk_path="/panel", token=None
        ) == "unconfigured"
        assert kiosk.navigated == []

    def test_leaves_a_missing_browser_to_the_watchdog(self):
        from hadash_agent.kiosk import ensure_kiosk_home

        kiosk = self._kiosk(None)
        assert ensure_kiosk_home(
            kiosk, server_url="http://x", kiosk_path="/panel", token="tok"
        ) == "no-browser"
        assert kiosk.navigated == []


class TestRestartRequestFile:
    """The sandbox-honest restart: touch a file, root's path unit acts (#109).

    sudo can never work under NoNewPrivileges — setuid is refused at exec — so
    the previous fallback silently failed on every sandboxed agent.
    """

    def _kiosk(self, tmp_path, runner):
        # Past the floor: these tests are about the file, not the deferral.
        kiosk = KioskController(
            cdp_port=9222, service="hadash-kiosk.service",
            user_service=False, restart_strategy="unit",
            uptime=lambda: 3600.0,
        )
        kiosk._runner = runner
        kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
        return kiosk

    def test_a_refused_restart_falls_back_to_the_request_file(self, tmp_path):
        (tmp_path / "hadash").mkdir()
        failing = lambda *a, **k: types.SimpleNamespace(returncode=1)
        kiosk = self._kiosk(tmp_path, failing)
        assert kiosk.restart() is True
        assert (tmp_path / "hadash" / "kiosk-restart").exists()

    def test_no_watcher_directory_means_an_honest_failure(self, tmp_path):
        failing = lambda *a, **k: types.SimpleNamespace(returncode=1)
        kiosk = self._kiosk(tmp_path, failing)
        # /run/hadash absent: nothing would hear the request, so say so.
        assert kiosk.restart() is False

    def test_a_working_systemctl_never_touches_the_file(self, tmp_path):
        (tmp_path / "hadash").mkdir()
        ok = lambda *a, **k: types.SimpleNamespace(returncode=0)
        kiosk = self._kiosk(tmp_path, ok)
        assert kiosk.restart() is True
        assert not (tmp_path / "hadash" / "kiosk-restart").exists()


class TestNavigateRetiresWhatItReplaces:
    """`/json/new` creates a target; it does not re-point one.

    Without the close half, every navigate left the previous dashboard fully
    alive behind the wall — and occluded pages under cage report themselves
    visible, so Chromium never throttles them. The kitchen was found running
    two complete dashboards, the hidden one decoding its own camera stream at
    ~18% of a core, for fifteen hours. Hidden is not stopped; closed is.
    """

    def _kiosk(self, targets, refuse_close=False):
        requests = []

        def opener(url, _timeout, method="GET"):
            requests.append((method, url))
            if url.endswith("/json/list"):
                return json.dumps(targets).encode()
            if "/json/close/" in url and refuse_close:
                raise OSError("target already gone")
            return b""

        return KioskController(runner=FakeRunner(), opener=opener), requests

    def test_navigate_closes_every_page_that_was_already_open(self):
        kiosk, requests = self._kiosk(
            [
                {"type": "page", "id": "old", "url": "http://192.0.2.71:8080/dashboards/kitchen"},
                {"type": "page", "id": "boot", "url": "about:blank"},
                {"type": "other", "id": "worker"},
            ]
        )
        assert kiosk.navigate("https://panel.lan/x") is True
        # Open first, close second: the glass is never blank between the two.
        assert requests.index(("PUT", "http://127.0.0.1:9222/json/new?https://panel.lan/x")) < requests.index(
            ("GET", "http://127.0.0.1:9222/json/close/old")
        )
        closed = [url for _m, url in requests if "/json/close/" in url]
        assert closed == [
            "http://127.0.0.1:9222/json/close/old",
            "http://127.0.0.1:9222/json/close/boot",
        ]

    def test_a_page_that_refuses_to_close_does_not_fail_the_directive(self):
        # The navigation already happened; the refusal is a log line, not a
        # failed directive that would make the server retry a working move.
        kiosk, _requests = self._kiosk(
            [{"type": "page", "id": "old", "url": "about:blank"}], refuse_close=True
        )
        assert kiosk.navigate("https://panel.lan/x") is True


def test_prune_keeps_the_page_the_watchdog_watches_and_closes_the_rest() -> None:
    """current_url() reports the first server page; pruning keeps that same
    one, so the watchdog and the pruner never disagree about which page is
    *the* page — the boot tab and any leaked duplicates go."""
    requests = []

    def opener(url, _timeout, method="GET"):
        requests.append(url)
        if url.endswith("/json/list"):
            return json.dumps(
                [
                    {"type": "page", "id": "boot", "url": "about:blank"},
                    {"type": "page", "id": "keeper", "url": "http://192.0.2.71:8080/dashboards/kitchen"},
                    {"type": "page", "id": "dupe", "url": "http://192.0.2.71:8080/dashboards/kitchen"},
                ]
            ).encode()
        return b""

    kiosk = KioskController(runner=FakeRunner(), opener=opener)
    assert kiosk.prune_extra_pages("http://192.0.2.71:8080") == 2
    closed = [url for url in requests if "/json/close/" in url]
    assert closed == [
        "http://127.0.0.1:9222/json/close/boot",
        "http://127.0.0.1:9222/json/close/dupe",
    ]


# --- the glass rung: evaluate answering is not the same as frames leaving ----


def alive_evaluator(_ws, _expr):
    return json.dumps({"ok": True, "screensaver": None})


def test_a_wedged_compositor_is_convicted_by_two_unanswered_captures() -> None:
    """The kitchen, 2026-08-19: every evaluate under a second, every
    captureScreenshot hung forever, dark glass over a live DOM all afternoon.
    Two consecutive unanswered captures on a page whose evaluate answers is
    the wedge, and the recovery is the ladder (whose Pi 5 strategy is a
    reboot, the only cure the fleet has ever found)."""
    kiosk, runner, _clock = controller(
        targets=[PROBE_PAGE], evaluator=alive_evaluator, capturer=lambda _ws: False,
    )
    # Misses probe again on the very next tick rather than waiting the period.
    kiosk._present_tick = kiosk.PRESENT_PROBE_EVERY
    assert kiosk.check() == "glass-suspect"
    outcome = kiosk.check()
    assert outcome in ("restarted", "restart-failed")
    assert runner.calls != []


def test_a_healthy_capture_keeps_the_panel_alive_and_probes_rarely() -> None:
    captures = []

    def capturer(_ws):
        captures.append(1)
        return True

    kiosk, runner, _clock = controller(
        targets=[PROBE_PAGE], evaluator=alive_evaluator, capturer=capturer,
    )
    for _ in range(kiosk.PRESENT_PROBE_EVERY * 2):
        assert kiosk.check() == "alive"
    assert len(captures) == 2, "one capture per period, not per tick"
    assert runner.calls == []


def test_an_intentionally_dark_panel_is_never_capture_probed() -> None:
    """The bedroom sleeps on purpose. A stack that composites nothing while
    the output is off must not read as a wedge — the rung is gated on the
    agent's own intent, and a dark panel skips it entirely."""
    captures = []

    def capturer(_ws):
        captures.append(1)
        return False

    kiosk, runner, _clock = controller(
        targets=[PROBE_PAGE], evaluator=alive_evaluator, capturer=capturer,
    )
    kiosk._present_tick = kiosk.PRESENT_PROBE_EVERY
    for _ in range(4):
        assert kiosk.check(intent_on=False) == "alive"
    assert captures == []
    assert runner.calls == []


def test_an_unprobeable_capture_never_convicts() -> None:
    kiosk, runner, _clock = controller(
        targets=[PROBE_PAGE], evaluator=alive_evaluator, capturer=lambda _ws: None,
    )
    kiosk._present_tick = kiosk.PRESENT_PROBE_EVERY
    for _ in range(4):
        assert kiosk.check() == "alive"
    assert runner.calls == []



def test_the_watchdogs_third_reboot_in_two_hours_enters_safe_mode(tmp_path, caplog) -> None:
    """The ledger counts only the watchdog's own reboots, writes the safe
    flags before the reboot that applies them, and then spaces reboots out."""
    from hadash_agent.safemode import RecoveryLedger

    wall = {"t": 1_000_000.0}
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=lambda: wall["t"])
    entered: list[bool] = []
    kiosk, _runner, _clock = controller(
        fail=True, restart_strategy="reboot", uptime=lambda: 3600.0,
        ledger=ledger, on_safe_mode=lambda: entered.append(True),
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()

    for _ in range(3):
        assert kiosk._recover() == "restarted"
        wall["t"] += 1200
    assert ledger.safe
    assert entered == [True], "safe flags written once, before the third reboot"

    with caplog.at_level("WARNING"):
        assert kiosk._recover() != "restarted", "the fourth inside two hours is held"
    assert kiosk.last_outcome == "safe-mode-held"


def test_a_flag_change_reboot_is_not_counted_against_the_panel(tmp_path) -> None:
    from hadash_agent.safemode import RecoveryLedger

    ledger = RecoveryLedger(tmp_path / "recovery.json")
    kiosk, _runner, _clock = controller(
        fail=True, restart_strategy="reboot", uptime=lambda: 3600.0, ledger=ledger,
    )
    kiosk.RESTART_REQUEST = str(tmp_path / "hadash" / "kiosk-restart")
    (tmp_path / "hadash").mkdir()
    for _ in range(4):
        assert kiosk.restart() is True  # served flags changed: not the watchdog
    assert ledger.reboots == [] and not ledger.safe


def test_navigate_keeps_the_fragment(monkeypatch) -> None:
    """urllib drops a raw `#fragment` from the request line: the setup page's
    token and the code page's code ride there, so it goes percent-encoded
    (Chromium unescapes /json/new's query)."""
    from hadash_agent.kiosk import KioskController

    opened: list[str] = []
    kiosk = KioskController(cdp_port=9222)
    monkeypatch.setattr(kiosk, "_targets", lambda *a, **k: [])
    monkeypatch.setattr(kiosk, "_opener", lambda url, *_a, **_k: opened.append(url))
    assert kiosk.navigate("http://127.0.0.1:41234/#tok-EN_1")
    assert opened == ["http://127.0.0.1:9222/json/new?http://127.0.0.1:41234/%23tok-EN_1"]


def test_a_kiosk_that_keeps_dying_is_called_a_crash_loop_with_its_signal() -> None:
    """#189: labwc killed by SIGSEGV within a second of every start, 39
    times in two minutes, and nothing said so. Two looks: the restart count
    has to be growing, so a kiosk that crashed earlier and runs now is not
    in a loop."""
    from types import SimpleNamespace

    state = {"restarts": 12, "shown": "Result=signal\nExecMainStatus=11\n"}

    def runner(argv, **_kwargs):
        if "NRestarts" in argv:
            return SimpleNamespace(stdout=f"{state['restarts']}\n", returncode=0)
        return SimpleNamespace(stdout=state["shown"], returncode=0)

    kiosk = KioskController(
        runner=runner, opener=lambda *_a, **_k: b"[]", clock=Clock(),
        service="hadash-kiosk.service", user_service=False,
    )
    assert kiosk.crash_loop() is None, "one look cannot tell a loop from a morning's crashes"
    assert kiosk.crash_loop() is None, "not growing"
    state["restarts"] = 39
    assert kiosk.crash_loop() == "kiosk-crashing:SIGSEGV"
    state["restarts"], state["shown"] = 41, "Result=exit-code\nExecMainStatus=1\n"
    assert kiosk.crash_loop() == "kiosk-crashing:exit-1"
    # Growing, and it ended cleanly each time (somebody restarting it): no.
    state["restarts"], state["shown"] = 43, "Result=success\nExecMainStatus=0\n"
    assert kiosk.crash_loop() is None


class _PkillOkRunner(FakeRunner):
    """systemctl is refused (the fleet's unprivileged agent); pkill works."""

    def __call__(self, command, **kwargs):
        super().__call__(command, **kwargs)

        class Result:
            returncode = 0 if command[0] == "pkill" else 1

        return Result()


def test_new_flags_on_a_young_pi_restart_only_the_browser(tmp_path) -> None:
    """#204: a restart is a reboot on this fleet, held below ten minutes of
    uptime, so a just-set-up Pi kept old flags until the ten-minute mark. The
    browser is signaled instead; the unit starts it again.

    #248: a few times per boot, not once. A Pi just adopted asks up to three
    times in its first minute (its config's flags, the sound server's line,
    the flags for the hardware its first report names); the second request
    used to be held as a reboot, which came at the ten-minute mark."""
    kiosk, runner, _clock, request = own_mode_controller(tmp_path, uptime=lambda: 45.0)
    kiosk._runner = runner = _PkillOkRunner()
    for _ in range(kiosk.FLAGS_SIGNALS_PER_BOOT):
        runner.calls.clear()
        assert kiosk.restart_for_flags() is True
        assert runner.calls == [["pkill", "--oldest", "--exact", "chromium-browser"]]
    assert not request.exists() and kiosk._deferred is None
    # A server that keeps changing its flags takes the ordinary rung, floor and all.
    runner.calls.clear()
    assert kiosk.restart_for_flags() is False
    assert kiosk.last_outcome == "reboot-deferred"
    assert not any(call[0] == "pkill" for call in runner.calls)


def test_the_browser_alone_is_restarted_for_the_kiosks_guard(tmp_path) -> None:
    """#189: the guard runs before each kiosk start, so the agent stops the
    browser and systemd starts the kiosk again. Never a reboot for it: a
    board whose way to restart is a reboot (#130) keeps its browser."""
    kiosk, _runner, _clock, request = own_mode_controller(tmp_path, uptime=lambda: 3600.0)
    kiosk._runner = runner = _PkillOkRunner()
    assert kiosk.restart_browser_only() is True
    assert runner.calls == [["pkill", "--oldest", "--exact", "chromium-browser"]]
    assert not request.exists()
    runner.calls.clear()
    kiosk._restart_strategy = "reboot"
    assert kiosk.restart_browser_only() is False
    assert runner.calls == [] and not request.exists()


def test_new_flags_past_the_floor_use_the_ordinary_restart(tmp_path) -> None:
    kiosk, runner, _clock, request = own_mode_controller(tmp_path, uptime=lambda: 3600.0)
    kiosk.restart_for_flags()
    assert not any(call[0] == "pkill" for call in runner.calls)
    assert request.exists()


def test_the_page_can_be_asked_a_question_of_its_own() -> None:
    """housezone.py asks the page which time zone its clock is on (#231)."""
    seen = []

    def evaluator(ws, expression):
        seen.append((ws, expression))
        return json.dumps({"zone": "America/Los_Angeles"})

    kiosk, _runner, _clock = controller(targets=[PROBE_PAGE], evaluator=evaluator)
    assert kiosk.ask_page("q()") == {"zone": "America/Los_Angeles"}
    assert seen == [(PROBE_PAGE["webSocketDebuggerUrl"], "q()")]


def test_a_page_that_cannot_be_asked_answers_nothing() -> None:
    silent, _r, _c = controller(targets=[PROBE_PAGE], evaluator=lambda _ws, _e: None)
    assert silent.ask_page("q()") is None
    garbled, _r, _c = controller(targets=[PROBE_PAGE], evaluator=lambda _ws, _e: "<html>")
    assert garbled.ask_page("q()") is None
    no_page, _r, _c = controller(targets=[], evaluator=lambda _ws, _e: "{}")
    assert no_page.ask_page("q()") is None
    down, _r, _c = controller(fail=True, evaluator=lambda _ws, _e: "{}")
    assert down.ask_page("q()") is None


# --- navigating the page where it stands (#217) ------------------------------


NAV_OLD = {
    "type": "page",
    "id": "old",
    "url": "http://192.0.2.71:8080/agent/code",
    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/old",
}
NAV_BOOT = {
    "type": "page",
    "id": "boot",
    "url": "about:blank",
    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/boot",
}


class TestNavigateInPlace:
    """A new tab can be a blank page until the server answers. Within one
    server the page that is up is sent to the new URL where it stands, and
    Chromium keeps it drawn until the new one has. From anywhere else, and
    when that cannot be done, it is the new tab."""

    def _kiosk(self, targets, navigator, **kwargs):
        requests = []

        def opener(url, _timeout, method="GET"):
            requests.append((method, url))
            if url.endswith("/json/list"):
                return json.dumps(targets).encode()
            return b""

        kiosk = KioskController(
            runner=FakeRunner(), opener=opener, navigator=navigator, **kwargs
        )
        return kiosk, requests

    def test_the_page_that_is_up_is_sent_there_and_no_tab_is_opened(self):
        sent = []
        kiosk, requests = self._kiosk(
            [NAV_OLD, NAV_BOOT, {"type": "other", "id": "worker"}],
            lambda ws, url: sent.append((ws, url)),
        )
        assert kiosk.navigate("http://192.0.2.71:8080/panel?token=tok#x") is True
        # The first page listed, the one current_url() reports, whole URL.
        assert sent == [(NAV_OLD["webSocketDebuggerUrl"], "http://192.0.2.71:8080/panel?token=tok#x")]
        assert not [url for _m, url in requests if "/json/new" in url]
        # Still one page afterwards: the ones behind it are closed, it is not.
        assert [url for _m, url in requests if "/json/close/" in url] == [
            "http://127.0.0.1:9222/json/close/boot"
        ]

    @pytest.mark.parametrize("why", ["page-silent", "page-dead", "navigate-refused", "devtools:OSError"])
    def test_a_page_that_cannot_be_sent_is_replaced_by_a_new_one(self, why):
        kiosk, requests = self._kiosk([NAV_OLD, NAV_BOOT], lambda _ws, _url: why)
        assert kiosk.navigate("http://192.0.2.71:8080/x") is True
        assert ("PUT", "http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/x") in requests
        # The hung page is retired with the rest, after the new one exists.
        assert [url for _m, url in requests if "/json/close/" in url] == [
            "http://127.0.0.1:9222/json/close/old",
            "http://127.0.0.1:9222/json/close/boot",
        ]

    def test_a_navigator_that_raises_is_a_new_page_not_a_crash(self):
        def navigator(_ws, _url):
            raise RuntimeError("socket fell over")

        kiosk, requests = self._kiosk([NAV_OLD], navigator)
        assert kiosk.navigate("http://192.0.2.71:8080/x") is True
        assert ("PUT", "http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/x") in requests

    def test_no_page_and_no_debugger_url_go_the_new_page_way(self):
        called = []

        def navigator(_ws, url):
            called.append(url)

        empty, requests = self._kiosk([], navigator)
        assert empty.navigate("http://192.0.2.71:8080/x") is True
        assert ("PUT", "http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/x") in requests
        # On the same server, but DevTools gave no socket for it.
        bare, requests = self._kiosk([{"type": "page", "id": "1", "url": "http://192.0.2.71:8080/agent/code"}], navigator)
        assert bare.navigate("http://192.0.2.71:8080/x") is True
        assert ("PUT", "http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/x") in requests
        assert called == []

    def test_the_offline_page_goes_up_in_a_new_page(self):
        """A file is another origin than the server's page."""
        sent = []
        kiosk, requests = self._kiosk([NAV_OLD], lambda _ws, url: sent.append(url))
        kiosk.local_page = "file:///var/lib/hadash/offline.html"
        assert kiosk.show_local() is True
        assert sent == []
        assert ("PUT", "http://127.0.0.1:9222/json/new?file:///var/lib/hadash/offline.html") in requests

    @pytest.mark.parametrize(
        "here",
        [
            "file:///usr/lib/hadash-kiosk/starting.html",  # the boot page
            "file:///var/lib/hadash/offline/index.html",  # the offline page
            "http://127.0.0.1:41234/#tok",  # the agent's own setup page
            "about:blank",
            "chrome-error://chromewebdata/",
            "https://192.0.2.71:8080/agent/code",  # another scheme
            "http://192.0.2.71:8081/agent/code",  # another port
            "http://192.0.2.72:8080/agent/code",  # another host
        ],
    )
    def test_from_anywhere_but_the_same_server_it_is_a_new_page(self, here):
        """Chromium keeps the old page drawn only within one origin: sent in
        place from a file, a board waiting on its style sheet was white
        until it came (the Pi lab), where a new tab was not."""
        sent = []
        page = {**NAV_OLD, "url": here}
        kiosk, requests = self._kiosk([page], lambda _ws, url: sent.append(url))
        assert kiosk.navigate("http://192.0.2.71:8080/panel?token=tok") is True
        assert sent == []
        assert ("PUT", "http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/panel?token=tok") in requests
        assert [url for _m, url in requests if "/json/close/" in url] == ["http://127.0.0.1:9222/json/close/old"]

    @pytest.mark.parametrize(
        "here",
        [
            "http://192.0.2.71:8080/agent/code#K7P-4QX",
            "http://192.0.2.71:8080/dashboards/kitchen?token=tok",
            "http://192.0.2.71:8080/",
        ],
    )
    def test_within_the_server_it_is_in_place(self, here):
        sent = []
        kiosk, requests = self._kiosk([{**NAV_OLD, "url": here}], lambda _ws, url: sent.append(url))
        assert kiosk.navigate("http://192.0.2.71:8080/panel?token=tok") is True
        assert sent == ["http://192.0.2.71:8080/panel?token=tok"]
        assert not [url for _m, url in requests if "/json/new" in url]

    def test_a_reload_loads_the_same_page_again_where_it_stands(self):
        sent = []
        kiosk, requests = self._kiosk([NAV_OLD], lambda _ws, url: sent.append(url))
        assert kiosk.reload() is True
        assert sent == [NAV_OLD["url"]]
        assert not [url for _m, url in requests if "/json/new" in url]

    def test_local_files_are_still_refused_before_any_of_it(self):
        sent = []
        kiosk, _requests = self._kiosk([NAV_OLD], lambda _ws, url: sent.append(url))
        assert kiosk.navigate("file:///etc/shadow") is False
        assert kiosk.navigate("javascript:alert(1)") is False
        assert sent == []

    def test_neither_way_logs_the_token(self, caplog):
        import logging

        for navigator in (lambda _ws, _url: None, lambda _ws, _url: "page-silent"):
            kiosk, _requests = self._kiosk([NAV_OLD], navigator)
            with caplog.at_level(logging.DEBUG):
                assert kiosk.navigate("http://192.0.2.71:8080/panel?token=abc-secret#K7P-4QX")
        assert "kiosk_navigated" in caplog.text
        assert "abc-secret" not in caplog.text and "K7P-4QX" not in caplog.text


class _CdpSocket:
    """A DevTools page socket that answers from a script: each call's method
    maps to a reply's body, to None (never answered: recv times out), to an
    exception to raise, or to a function of the call that gives one of those."""

    def __init__(self, script):
        self.script = script
        self.sent = []
        self.inbox = []
        self.closed = False
        self.timeouts = []

    def settimeout(self, timeout):
        self.timeouts.append(timeout)

    def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        answer = self.script.get(message["method"])
        if callable(answer):
            answer = answer(message)
        if isinstance(answer, Exception):
            raise answer
        # An event nobody asked for first: replies are matched by id.
        self.inbox.append(json.dumps({"method": "Inspector.detached"}))
        if answer is not None:
            self.inbox.append(json.dumps({"id": message["id"], **answer}))

    def recv(self):
        if not self.inbox:
            raise TimeoutError("timed out")
        return self.inbox.pop(0)

    def close(self):
        self.closed = True


@pytest.fixture
def cdp(monkeypatch):
    """`_cdp_navigate` against a scripted socket; returns (run, sockets)."""
    import sys

    from hadash_agent.kiosk import _cdp_navigate

    sockets = []
    module = types.ModuleType("websocket")

    def run(script, url="http://192.0.2.71:8080/panel?token=tok", refuse=False):
        def create_connection(ws_url, **kwargs):
            if refuse:
                raise OSError("connection refused")
            sock = _CdpSocket(script)
            sock.url, sock.kwargs = ws_url, kwargs
            sockets.append(sock)
            return sock

        module.create_connection = create_connection
        monkeypatch.setitem(sys.modules, "websocket", module)
        return _cdp_navigate(
            "ws://127.0.0.1:9222/devtools/page/old", url, origin="http://127.0.0.1:9222"
        )

    return run, sockets


ALIVE = {"result": {"result": {"type": "number", "value": 1}}}


def test_cdp_navigate_asks_the_page_first_then_sends_it(cdp) -> None:
    run, sockets = cdp
    assert run({"Runtime.evaluate": ALIVE, "Page.navigate": {"result": {"frameId": "f", "loaderId": "l"}}}) is None
    (sock,) = sockets
    assert [m["method"] for m in sock.sent] == ["Runtime.evaluate", "Page.navigate"]
    assert sock.sent[1]["params"] == {"url": "http://192.0.2.71:8080/panel?token=tok"}
    # Chromium refuses the socket to any origin but the one the unit allows.
    assert sock.kwargs["origin"] == "http://127.0.0.1:9222"
    assert sock.closed


def test_cdp_navigate_leaves_a_hung_page_to_a_new_tab(cdp) -> None:
    """The browser process takes Page.navigate for a frozen renderer and
    nothing is drawn: a page that cannot answer "1" is never sent anywhere."""
    run, sockets = cdp
    assert run({"Runtime.evaluate": None}) == "page-silent"
    assert [m["method"] for m in sockets[-1].sent] == ["Runtime.evaluate"]
    assert sockets[-1].closed
    # A crashed page answers with an error, not with the value.
    assert run({"Runtime.evaluate": {"error": {"message": "Target crashed"}}}) == "page-dead"
    assert [m["method"] for m in sockets[-1].sent] == ["Runtime.evaluate"]


def test_cdp_navigate_takes_no_answer_from_a_slow_server_as_on_its_way(cdp) -> None:
    """DevTools answers Page.navigate when the server has: on the slow link
    this is for, that is later than anybody should wait. Opening a new tab
    then would be the white page again."""
    run, sockets = cdp
    assert run({"Runtime.evaluate": ALIVE, "Page.navigate": None}) is None
    assert sockets[-1].closed


def test_cdp_navigate_reloads_when_only_the_fragment_changed(cdp) -> None:
    """The code page's next code: Chromium moves within the document (no
    loaderId) and the page would keep drawing the old one. The reload waits
    for the move: sent before it, it loads the old address again (seen in
    the Pi lab: the old code stayed up)."""
    run, sockets = cdp
    url = "http://192.0.2.71:8080/agent/code#K7P-4QX"
    at = iter(["http://192.0.2.71:8080/agent/code#OLD-COD", url])

    def evaluate(message):
        if message["params"]["expression"] == "1":
            return ALIVE
        return {"result": {"result": {"type": "string", "value": next(at)}}}

    script = {"Runtime.evaluate": evaluate, "Page.navigate": {"result": {"frameId": "f"}}, "Page.reload": {"result": {}}}
    assert run(script, url=url) is None
    assert [m["method"] for m in sockets[-1].sent] == [
        "Runtime.evaluate", "Page.navigate", "Runtime.evaluate", "Runtime.evaluate", "Page.reload",
    ]


def test_cdp_navigate_counts_a_page_that_failed_to_load_as_sent(cdp, caplog) -> None:
    """Chromium's error page is up in the same tab; a new tab would only show
    the same one. Said in the log, without the token."""
    import logging

    run, sockets = cdp
    failed = {"result": {"frameId": "f", "loaderId": "l", "errorText": "net::ERR_CONNECTION_REFUSED"}}
    with caplog.at_level(logging.DEBUG):
        assert run({"Runtime.evaluate": ALIVE, "Page.navigate": failed}) is None
    assert [m["method"] for m in sockets[-1].sent] == ["Runtime.evaluate", "Page.navigate"]
    assert "ERR_CONNECTION_REFUSED" in caplog.text and "token" not in caplog.text


def test_cdp_navigate_says_why_not_for_everything_else(cdp) -> None:
    run, sockets = cdp
    refused = {"error": {"code": -32000, "message": "Cannot navigate to invalid URL"}}
    assert run({"Runtime.evaluate": ALIVE, "Page.navigate": refused}) == "navigate-refused"
    assert run({"Runtime.evaluate": OSError("broken pipe")}) == "devtools:OSError"
    assert sockets[-1].closed
    assert run({}, refuse=True) == "devtools:OSError"


def test_a_new_page_keeps_every_parameter_of_its_address(monkeypatch) -> None:
    """Chromium cut /json/new's address at the first bare `&`: a page with
    two parameters lost the second (seen in the Pi lab)."""
    opened: list[str] = []
    kiosk = KioskController(cdp_port=9222)
    monkeypatch.setattr(kiosk, "_targets", lambda *a, **k: [])
    monkeypatch.setattr(kiosk, "_opener", lambda url, *_a, **_k: opened.append(url))
    assert kiosk.navigate("http://192.0.2.71:8080/panel?view=wall&token=tok")
    assert opened == ["http://127.0.0.1:9222/json/new?http://192.0.2.71:8080/panel?view=wall%26token=tok"]
