"""FR-P-2: the backlight is real hardware, not a black div."""

from __future__ import annotations

from pathlib import Path

import pytest

from hadash_agent.backlight import (
    BL_POWER_OFF,
    BL_POWER_ON,
    BacklightController,
    Mechanism,
    discover,
)
from tests.conftest import FakeRunner, make_backlight_sysfs


def test_discovers_a_backlight_device(sysfs: Path) -> None:
    make_backlight_sysfs(sysfs)
    device = discover(sysfs)
    assert device is not None
    assert device.max_brightness == 255
    assert device.has_bl_power is True


def test_no_backlight_directory_is_not_an_error(tmp_path: Path) -> None:
    assert discover(tmp_path / "nope") is None


def test_ignores_a_device_with_no_max_brightness(sysfs: Path) -> None:
    (sysfs / "broken").mkdir()
    assert discover(sysfs) is None


def test_device_choice_is_stable_across_calls(sysfs: Path) -> None:
    """Two devices must not mean a different screen dims on each boot."""
    make_backlight_sysfs(sysfs, "b-second")
    make_backlight_sysfs(sysfs, "a-first")
    assert discover(sysfs).path.name == "a-first"
    assert discover(sysfs).path.name == "a-first"


# --- bl_power path ----------------------------------------------------------


def test_screen_off_writes_bl_power_not_just_brightness(sysfs: Path) -> None:
    """The distinction the requirement is explicitly about."""
    device = make_backlight_sysfs(sysfs)
    controller = BacklightController(discover(sysfs))
    assert controller.mechanism is Mechanism.BL_POWER

    controller.set_power(False)
    assert (device / "bl_power").read_text().strip() == str(BL_POWER_OFF)

    controller.set_power(True)
    assert (device / "bl_power").read_text().strip() == str(BL_POWER_ON)


def test_waking_restores_the_previous_brightness(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    controller = BacklightController(discover(sysfs))
    controller.set_brightness(40)
    controller.set_power(False)
    controller.set_power(True)
    # 40% of 255.
    assert (device / "brightness").read_text().strip() == "102"
    assert controller.brightness_percent == 40


# --- brightness-only path ---------------------------------------------------


def test_panel_without_bl_power_falls_back_to_brightness_zero(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs, bl_power=False)
    controller = BacklightController(discover(sysfs))
    assert controller.mechanism is Mechanism.BRIGHTNESS
    controller.set_power(False)
    assert (device / "brightness").read_text().strip() == "0"


# --- DPMS path --------------------------------------------------------------


def test_hdmi_panel_with_no_backlight_uses_dpms(tmp_path: Path) -> None:
    runner = FakeRunner()
    display = FakeDisplay()
    display.responds_to("--off", "Off")
    display.responds_to("--on", "On")
    runner.display = display
    controller = BacklightController(
        None,
        dpms_command=["wlopm", "--{state}", "HDMI-A-1"],
        runner=runner,
        state_reader=display.read,
    )
    assert controller.mechanism is Mechanism.DPMS
    assert controller.set_power(False) is True
    assert runner.calls == [["wlopm", "--off", "HDMI-A-1"]]
    controller.set_power(True)
    assert runner.calls[-1] == ["wlopm", "--on", "HDMI-A-1"]


def test_a_failing_dpms_command_reports_failure_rather_than_lying(tmp_path: Path) -> None:
    runner = FakeRunner(returncode=1)
    controller = BacklightController(
        None, dpms_command=["wlopm", "--{state}"], runner=runner, state_reader=lambda: "On"
    )
    assert controller.set_power(False) is False


def test_a_missing_dpms_binary_does_not_crash_the_agent() -> None:
    runner = FakeRunner(raises=FileNotFoundError("wlopm"))
    controller = BacklightController(
        None, dpms_command=["wlopm"], runner=runner, state_reader=lambda: "On"
    )
    assert controller.set_power(False) is False


# --- brightness policy ------------------------------------------------------


def test_brightness_is_clamped_to_one_not_zero(sysfs: Path) -> None:
    """A 0 would leave a screen that is on but invisible, and the only control
    back is the slider you cannot see."""
    device = make_backlight_sysfs(sysfs)
    controller = BacklightController(discover(sysfs))
    controller.set_brightness(0)
    assert controller.brightness_percent == 1
    assert (device / "brightness").read_text().strip() != "0"
    controller.set_brightness(500)
    assert controller.brightness_percent == 100


def test_brightness_while_off_is_remembered_not_applied(sysfs: Path) -> None:
    """Changing brightness must not be a back door to turning the screen on."""
    device = make_backlight_sysfs(sysfs)
    controller = BacklightController(discover(sysfs))
    controller.set_power(False)
    written_before = (device / "brightness").read_text()
    controller.set_brightness(75)
    assert (device / "brightness").read_text() == written_before
    assert controller.is_on is False
    controller.set_power(True)
    assert (device / "brightness").read_text().strip() == "191"


@pytest.mark.adversarial
def test_a_read_only_sysfs_reports_failure_instead_of_claiming_success(sysfs: Path) -> None:
    """The common Pi failure: the udev rule is missing, so every write is EACCES."""
    device = make_backlight_sysfs(sysfs)
    (device / "bl_power").chmod(0o444)
    controller = BacklightController(discover(sysfs))
    assert controller.set_power(False) is False
    # But the agent's own idea of state still moves, so HA is not left showing
    # a switch that never responds at all.
    assert controller.is_on is False


@pytest.mark.adversarial
def test_a_panel_with_no_dpms_tool_installed_says_so_at_startup(monkeypatch) -> None:
    """Knowable on day one rather than discovered the first night."""
    import hadash_agent.backlight as backlight_module

    monkeypatch.setattr(backlight_module.shutil, "which", lambda _binary: None)
    controller = BacklightController(None)
    assert controller.mechanism is Mechanism.NONE
    assert controller.set_power(False) is False


# --- DPMS: the HDMI path, verified against the kernel ----------------------
#
# Every fixture below is taken from a real Raspberry Pi 5 running X11 under
# lightdm with an ILITEK USB touchscreen on HDMI — the panel this was written
# for. A fixture invented at a desk would have had `vcgencmd` working.


class FakeDisplay:
    """A display that only changes when a command it recognizes is run.

    Modeling it this way rather than as a canned sequence of readings is what
    makes the "exits 0 but does nothing" case expressible at all — which is the
    real Pi 5 behavior these tests exist for.
    """

    def __init__(self) -> None:
        self.state = "On"
        self._effects: dict[str, str] = {}

    def responds_to(self, token: str, becomes: str) -> None:
        self._effects[token] = becomes

    def stop_responding_to(self, token: str) -> None:
        self._effects.pop(token, None)

    def apply(self, command) -> None:
        for part in command:
            if part in self._effects:
                self.state = self._effects[part]

    def read(self) -> str:
        return self.state


def test_candidates_are_ordered_by_display_stack_not_by_what_is_installed() -> None:
    from hadash_agent.backlight import default_candidates

    names = [pair.name for pair in default_candidates({"DISPLAY": ":0"})]
    # vcgencmd is present on every Pi and functional on fewer, so it is last.
    assert names == ["xset", "wlopm", "vcgencmd"]


def test_xset_carries_the_display_environment() -> None:
    """The agent may not share the kiosk's session, so DISPLAY and XAUTHORITY
    travel with the command rather than being inherited."""
    from hadash_agent.backlight import default_candidates

    xset = default_candidates({"DISPLAY": ":0", "XAUTHORITY": "/home/pi/.Xauthority"})[0]
    assert xset.env == {"DISPLAY": ":0", "XAUTHORITY": "/home/pi/.Xauthority"}


def test_a_command_that_exits_zero_but_changes_nothing_is_rejected() -> None:
    """The Pi 5 case, exactly: `vcgencmd display_power 0` returns 0 with
    "Command not registered" and the screen stays on. Detection by presence
    would have selected it and left a panel that never goes dark."""
    from hadash_agent.backlight import DpmsPair

    runner = FakeRunner()  # returncode 0 for everything
    controller = BacklightController(
        None,
        dpms_command=DpmsPair(on=["true"], off=["true"], name="liar"),
        # The display never actually turns off.
        state_reader=lambda: "On",
        runner=runner,
    )
    assert controller.set_power(False) is False
    assert runner.calls, "the command was still attempted"


def test_it_cascades_past_a_broken_command_to_a_working_one() -> None:
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    # "broken" runs cleanly and changes nothing — the vcgencmd-on-a-Pi-5 case.
    display.responds_to("works-off", "Off")
    display.responds_to("works-on", "On")

    runner.display = display
    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "broken-on"], off=["true", "broken-off"], name="broken"),
        DpmsPair(on=["true", "works-on"], off=["true", "works-off"], name="works"),
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS

    assert controller.set_power(False) is True
    assert [call[1] for call in runner.calls] == ["broken-off", "works-off"]


def test_the_winning_command_is_remembered() -> None:
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    display.responds_to("works-off", "Off")
    display.responds_to("works-on", "On")

    runner.display = display
    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "broken-on"], off=["true", "broken-off"], name="broken"),
        DpmsPair(on=["true", "works-on"], off=["true", "works-off"], name="works"),
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS
    controller.set_power(False)
    runner.calls.clear()
    controller.set_power(True)
    # Straight to the winner: the broken one is not retried on every change.
    # Waking also asserts that X is not managing the display itself, so the
    # `xset` calls are filtered out rather than folded into this assertion —
    # they are a different guarantee and have their own tests.
    dpms = [call[1] for call in runner.calls if call[0] != "xset"]
    assert dpms == ["works-on"]


def test_a_command_that_stops_working_triggers_a_re_cascade() -> None:
    """X restarts, or the session is replaced, and the remembered command is
    now talking to a display that no longer exists."""
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    display.responds_to("a-off", "Off")
    display.responds_to("a-on", "On")
    display.responds_to("b-off", "Off")
    display.responds_to("b-on", "On")

    runner.display = display
    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "a-on"], off=["true", "a-off"], name="a"),
        DpmsPair(on=["true", "b-on"], off=["true", "b-off"], name="b"),
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS
    controller.set_power(False)
    assert controller._dpms.name == "a"

    # "a" goes deaf; "b" still works.
    display.stop_responding_to("a-on")
    runner.calls.clear()
    assert controller.set_power(True) is True
    assert controller._dpms.name == "b"


@pytest.mark.adversarial
def test_no_readable_drm_node_falls_back_to_the_exit_code() -> None:
    """Weaker, and logged as such, but better than refusing to work at all on a
    system whose DRM attributes are not exposed."""
    from hadash_agent.backlight import DpmsPair

    controller = BacklightController(
        None,
        dpms_command=DpmsPair(on=["true"], off=["true"], name="x"),
        state_reader=lambda: None,
        runner=FakeRunner(),
    )
    assert controller.set_power(False) is True


def test_the_config_template_form_is_used_alone() -> None:
    """An explicit setting is a setting, not a suggestion — nothing else is
    tried behind the operator's back."""
    runner = FakeRunner()
    controller = BacklightController(
        None,
        dpms_command=["wlopm", "--{state}", "HDMI-A-1"],
        state_reader=lambda: "Off",
        runner=runner,
    )
    assert len(controller._candidates) == 1
    controller.set_power(False)
    assert runner.calls == [["wlopm", "--off", "HDMI-A-1"]]


# --- display_state ----------------------------------------------------------


def test_display_state_ignores_disconnected_outputs(tmp_path) -> None:
    """The Pi 5 has HDMI-A-2 permanently disconnected reading "Off"; counting it
    would report the panel dark while it is showing a dashboard."""
    from hadash_agent.backlight import display_state

    for name, status, dpms in (
        ("card1-HDMI-A-1", "connected", "On"),
        ("card1-HDMI-A-2", "disconnected", "Off"),
    ):
        node = tmp_path / name
        node.mkdir()
        (node / "status").write_text(f"{status}\n")
        (node / "dpms").write_text(f"{dpms}\n")

    assert display_state(str(tmp_path / "*" / "dpms")) == "On"


def test_display_state_reports_off_when_the_connected_output_is_off(tmp_path) -> None:
    from hadash_agent.backlight import display_state

    node = tmp_path / "card1-HDMI-A-1"
    node.mkdir()
    (node / "status").write_text("connected\n")
    (node / "dpms").write_text("Off\n")
    assert display_state(str(tmp_path / "*" / "dpms")) == "Off"


def test_display_state_is_none_when_nothing_is_readable(tmp_path) -> None:
    from hadash_agent.backlight import display_state

    assert display_state(str(tmp_path / "*" / "dpms")) is None


# --- X must not manage the display -----------------------------------------


def test_waking_stops_x_blanking_the_screen_itself() -> None:
    """The failure this exists for.

    X's DPMS was set to blank at 600 seconds and the screen scheduler goes to
    ambient at 600 seconds, so on a real kitchen panel they fired together: the
    output was genuinely powered down while the agent believed it was showing
    the ambient screen, and a tap did not bring it back. A panel recoverable
    only by pulling its power is the one failure this product cannot have.
    """
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    display.responds_to("works-on", "On")
    display.responds_to("works-off", "Off")
    runner.display = display

    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "works-on"], off=["true", "works-off"], name="works")
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS

    controller.set_power(True)

    xset = [call for call in runner.calls if call[0] == "xset"]
    assert ["xset", "-dpms"] in xset
    assert ["xset", "s", "off"] in xset
    assert ["xset", "s", "noblank"] in xset


def test_it_is_asserted_on_the_way_up_not_on_the_way_down() -> None:
    # On the way up is the moment before it could bite: anything that
    # re-enabled X's blanking while the screen was off is undone before the
    # screen is handed back to somebody standing in front of it.
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    display.responds_to("works-off", "Off")
    runner.display = display

    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "works-on"], off=["true", "works-off"], name="works")
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS

    controller.set_power(False)
    assert [call for call in runner.calls if call[0] == "xset"] == []


def test_a_panel_with_no_xset_still_runs() -> None:
    # A Wayland panel has no `xset` and does not need one. Failing to find it is
    # not a reason to refuse to wake the screen.
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    display.responds_to("works-on", "On")
    runner = FakeRunner()
    runner.display = display
    runner.raises = FileNotFoundError("xset")

    controller = BacklightController(None, runner=runner, state_reader=display.read)
    controller._candidates = [
        DpmsPair(on=["true", "works-on"], off=["true", "works-off"], name="works")
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS

    # Does not raise, and the caller still gets an answer.
    assert controller.set_power(True) in (True, False)


# --- power_ok: the honest answer, said once (#137) ---------------------------


def test_a_structural_dpms_failure_is_an_error_once_then_quiet(caplog) -> None:
    """The bedroom logged the same ERROR on every wake for weeks: cage has no
    power protocol, so the failure was permanent — and a permanent condition
    repeated at ERROR teaches the reader to ignore the log."""
    import logging

    runner = FakeRunner(returncode=1)
    controller = BacklightController(
        None, dpms_command=["wlopm", "--{state}"], runner=runner, state_reader=lambda: "On"
    )
    assert controller.power_ok is None

    with caplog.at_level(logging.DEBUG, logger="hadash_agent.backlight"):
        controller.set_power(False)
        controller.set_power(False)
        controller.set_power(True)

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert "dpms_all_candidates_failed" in errors[0].getMessage()
    assert controller.power_ok is False


def test_a_success_restores_power_ok(caplog) -> None:
    runner = FakeRunner(returncode=1)
    state = {"value": "On"}
    controller = BacklightController(
        None,
        dpms_command=["wlopm", "--{state}"],
        runner=runner,
        state_reader=lambda: state["value"],
    )
    controller.set_power(False)
    assert controller.power_ok is False

    # The session was replaced by a compositor that can do it: the command
    # starts working, and the fact must flip back without a restart.
    runner.returncode = 0
    state["value"] = "Off"
    assert controller.set_power(False) is True
    assert controller.power_ok is True


def test_a_wayland_panel_never_spawns_an_x_server_to_configure() -> None:
    """The old assumption — "a Wayland panel has no xset" — was half right and
    the wrong half was expensive: xset IS installed on the cage panels, and
    cage offers Xwayland on demand, so each tick's xset spawned a complete
    throwaway X server (kitchen: one every ~11 seconds for three days, ~10k
    junk journal lines a day). Under a compositor there is no persistent X
    screensaver to disown, so the calls are skipped, not merely tolerated."""
    runner = FakeRunner()
    controller = BacklightController(
        None, runner=runner, compositor_probe=lambda: "cage"
    )
    controller.disown_x_blanking()
    assert [call for call in runner.calls if call[0] == "xset"] == []


def test_an_x_panel_still_disowns_blanking_on_every_tick() -> None:
    runner = FakeRunner()
    controller = BacklightController(
        None, runner=runner, compositor_probe=lambda: None
    )
    controller.disown_x_blanking()
    xset = [call for call in runner.calls if call[0] == "xset"]
    assert ["xset", "s", "off"] in xset
    assert ["xset", "s", "noblank"] in xset
    assert ["xset", "-dpms"] in xset


@pytest.mark.real_compositor_probe
def test_wayland_compositor_is_read_from_proc_not_the_environment(tmp_path) -> None:
    # The service units ship DISPLAY=:0 even on cage panels, so the
    # environment describes the installer's guess; /proc describes the stack
    # that is actually up.
    from hadash_agent.backlight import wayland_compositor

    (tmp_path / "614").mkdir()
    (tmp_path / "614" / "comm").write_text("cage\n")
    (tmp_path / "processes").mkdir()  # a non-pid entry is skipped, not parsed
    assert wayland_compositor(tmp_path) == "cage"

    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "999").mkdir()
    (bare / "999" / "comm").write_text("Xwayland\n")  # X on demand is not a compositor
    assert wayland_compositor(bare) is None


# --- xset under a compositor is one-way, and one-way sleep strands panels ----


def test_xset_is_not_trusted_for_power_under_a_compositor() -> None:
    """The kitchen stranding of 2026-08-19: cage's Xwayland is spawned on
    demand and terminates ten seconds later, so xset's DPMS-off outlives the
    server that issued it and the wake talks to a different X server. Under a
    compositor the xset rung is excluded from the power path entirely — a
    panel that cannot prove its wake must not be allowed to sleep."""
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    # xset "works" — exits 0 and even flips the DRM state, which is exactly
    # what made it look trustworthy on the real kitchen.
    display.responds_to("xset-off", "Off")
    display.responds_to("xset-on", "On")
    runner.display = display
    controller = BacklightController(
        None, runner=runner, state_reader=display.read,
        compositor_probe=lambda: "cage",
    )
    controller._candidates = [
        DpmsPair(on=["true", "xset-on"], off=["true", "xset-off"], name="xset"),
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS

    assert controller.set_power(False) is False
    # It was never even tried: the display stays On, and stays wakeable.
    assert display.state == "On"
    assert controller.power_ok is False


def test_a_remembered_xset_winner_is_forgotten_when_a_compositor_appears() -> None:
    """The compositor starts after the agent on some boots — a winner chosen
    on bare X must not survive into the session that cannot wake it."""
    from hadash_agent.backlight import DpmsPair

    display = FakeDisplay()
    runner = FakeRunner()
    display.responds_to("xset-off", "Off")
    display.responds_to("xset-on", "On")
    runner.display = display
    stack = {"compositor": None}
    controller = BacklightController(
        None, runner=runner, state_reader=display.read,
        compositor_probe=lambda: stack["compositor"],
    )
    controller._candidates = [
        DpmsPair(on=["true", "xset-on"], off=["true", "xset-off"], name="xset"),
    ]
    # Injected candidates mean DPMS, whatever this machine has installed:
    # the mechanism is otherwise chosen from tools found on PATH at construction.
    controller.mechanism = Mechanism.DPMS
    # On bare X the rung wins and is remembered.
    assert controller.set_power(False) is True
    assert controller._dpms is not None
    display.state = "On"
    # Then cage comes up: the remembered winner is dropped, not reused.
    stack["compositor"] = "cage"
    assert controller.set_power(False) is False
    assert display.state == "On"


def test_an_operator_configured_command_is_never_filtered() -> None:
    """A setting is a setting: the operator said what works on this panel,
    and the compositor heuristic must not overrule them."""
    runner = FakeRunner()
    display = FakeDisplay()
    display.responds_to("off", "Off")
    runner.display = display
    controller = BacklightController(
        None, dpms_command=["true", "{state}"], runner=runner,
        state_reader=display.read, compositor_probe=lambda: "cage",
    )
    assert controller.set_power(False) is True



# --- writes that are slow, or fail (#189) -------------------------------------


def _until(condition, seconds: float = 5.0) -> bool:
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


def test_one_percent_of_a_short_scale_is_not_zero(sysfs: Path) -> None:
    """Some drivers count to 31: 1% of that rounds to 0, which is the
    backlight off under a screen that was only meant to be dim."""
    from hadash_agent.backlight import raw_brightness

    assert raw_brightness(31, 1) == 1
    assert raw_brightness(255, 1) == 3
    assert raw_brightness(31, 100) == 31
    assert raw_brightness(31, 0) == 0
    device = make_backlight_sysfs(sysfs, max_brightness=31)
    controller = BacklightController(discover(sysfs))
    assert controller.set_brightness(1) is True
    assert (device / "brightness").read_text().strip() == "1"


def test_a_write_the_driver_sits_on_does_not_hold_the_caller(sysfs: Path) -> None:
    """One display answered every brightness write after 35-40 s. The caller
    (the agent's main loop) waits a moment and carries on; the write is
    finished behind it, and a second caller does not queue up behind it."""
    import threading
    import time

    device = make_backlight_sysfs(sysfs)
    # Off as the test begins, so "on" has something to write (a backlight that
    # already reads on at the level is not written to).
    (device / "bl_power").write_text("4\n")
    entered, release = threading.Event(), threading.Event()

    def slow(path: Path, text: str) -> None:
        if path.name == "brightness":
            entered.set()
            release.wait(10)
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=slow, write_deadline=0.05)
    try:
        started = time.monotonic()
        assert controller.set_power(True) is False
        assert entered.wait(5)
        assert controller.set_brightness(40) is False
        assert time.monotonic() - started < 5, "the callers must not wait for the driver"
        release.set()
        # The writer went on to the newest wanted state.
        assert _until(lambda: (device / "brightness").read_text().strip() == "102")
        assert controller.is_on is True
    finally:
        release.set()
        controller.close()


def test_a_wake_that_fails_is_tried_again_until_the_panel_is_lit(sysfs: Path) -> None:
    """Off was written; the write back on fails once. Nothing else would ask
    again (the agent's target has not changed), so the writer does."""
    device = make_backlight_sysfs(sysfs)
    refuse = {"left": 0}

    def flaky(path: Path, text: str) -> None:
        if refuse["left"] > 0:
            refuse["left"] -= 1
            raise TimeoutError(110, "Connection timed out")
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=flaky, retry_delays=(0.01,))
    try:
        assert controller.set_power(False) is True
        assert (device / "bl_power").read_text().strip() == str(BL_POWER_OFF)
        refuse["left"] = 1  # the bl_power write of the wake
        assert controller.set_power(True) is False
        assert _until(lambda: (device / "bl_power").read_text().strip() == str(BL_POWER_ON))
        assert controller.unreliable is False
        assert any("timed out" in line for line in controller.write_errors)
    finally:
        controller.close()


def test_the_level_is_written_even_when_the_power_write_fails(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    (device / "brightness").write_text("0\n")

    def no_power(path: Path, text: str) -> None:
        if path.name == "bl_power":
            raise PermissionError(13, "Permission denied")
        path.write_text(text)

    controller = BacklightController(
        discover(sysfs), sysfs_write=no_power, retry_delays=(60.0,)
    )
    try:
        assert controller.set_power(True) is False
        assert (device / "brightness").read_text().strip() == "255"
    finally:
        controller.close()


def test_a_backlight_that_reads_back_dark_was_not_lit(sysfs: Path) -> None:
    """The write was accepted and the driver's own reading says 0."""
    device = make_backlight_sysfs(sysfs)
    (device / "actual_brightness").write_text("0\n")
    controller = BacklightController(discover(sysfs), retry_delays=(60.0,))
    try:
        assert controller.set_power(True) is False
        assert controller.power_ok is False and controller.state_unknown is True
        (device / "actual_brightness").write_text("255\n")
        assert controller.set_power(True) is True
        assert controller.power_ok is True and controller.state_unknown is False
    finally:
        controller.close()


def test_a_backlight_that_keeps_failing_is_left_lit_and_says_so(sysfs: Path) -> None:
    """The reporter's display: every brightness write times out. After three
    in a row the backlight is no longer dimmed or switched off through sysfs:
    "off" is not written, the screen counts as on, and power_ok is false."""
    device = make_backlight_sysfs(sysfs)
    # Off as the test begins, so "on" has something to write (a backlight that
    # already reads on at the level is not written to).
    (device / "bl_power").write_text("4\n")
    written: list[tuple[str, str]] = []
    broken = {"now": True}

    def write(path: Path, text: str) -> None:
        if path.name == "brightness" and broken["now"]:
            raise TimeoutError(110, "Connection timed out")
        written.append((path.name, text.strip()))
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=write, retry_delays=(0.01,))
    try:
        assert controller.set_power(True) is False
        assert _until(lambda: controller.unreliable)
        assert controller.power_ok is False

        written.clear()
        assert controller.set_power(False) is False
        assert controller.is_on is True
        assert controller.set_brightness(5) is False
        # The display answers again: lit at full brightness, then left alone.
        broken["now"] = False
        assert _until(lambda: ("brightness", "255") in written)
        assert _until(lambda: controller._held_lit)
        written.clear()
        controller.set_power(False)
        controller.set_brightness(5)
        assert ("bl_power", str(BL_POWER_OFF)) not in written
        assert (device / "bl_power").read_text().strip() == str(BL_POWER_ON)
        assert (device / "brightness").read_text().strip() == "255"
        assert controller.unreliable is True and controller.power_ok is False
    finally:
        controller.close()


def test_sysfs_reading_on_is_not_believed_after_a_failed_write(sysfs: Path) -> None:
    """The reporter's display was black while sysfs read brightness=255,
    actual_brightness=255, bl_power=0: a write had timed out half way and the
    kernel kept the value it was asked for. So after a failed write the state
    is unknown whatever reads back, and "on" is written again (and again)
    until a write goes through."""
    device = make_backlight_sysfs(sysfs)
    # Off as the test begins, so "on" has something to write (a backlight that
    # already reads on at the level is not written to).
    (device / "bl_power").write_text("4\n")
    (device / "actual_brightness").write_text("255\n")
    attempts: list[str] = []
    broken = {"now": True}

    def write(path: Path, text: str) -> None:
        if path.name == "brightness":
            attempts.append(text.strip())
            if broken["now"]:
                # The kernel keeps what it was asked for; the light is off.
                path.write_text(text)
                raise TimeoutError(110, "Connection timed out")
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=write, retry_delays=(0.01,))
    try:
        assert controller.set_power(True) is False
        assert (device / "brightness").read_text().strip() == "255"
        assert (device / "bl_power").read_text().strip() == str(BL_POWER_ON)
        assert controller.state_unknown is True
        assert controller.power_ok is False
        # Written again without anybody asking, past the "unreliable" count.
        assert _until(lambda: len(attempts) >= 5)
        assert controller.state_unknown is True
        broken["now"] = False
        assert _until(lambda: not controller.state_unknown)
        assert controller.is_on is True
    finally:
        controller.close()


def test_a_backlight_that_timed_out_once_is_remembered_and_left_alone(
    sysfs: Path, tmp_path: Path, monkeypatch
) -> None:
    """#189: on one display a write that times out leaves its touchscreen
    sending touches nobody made until the power is cut. So the first timeout
    is kept on disk, and from the next start the backlight is not opened."""
    from hadash_agent import backlight as module
    from hadash_agent.config import AgentConfig
    from hadash_agent.service import ScreenAgent

    device = make_backlight_sysfs(sysfs)
    memory = tmp_path / module.UNANSWERED_FILE
    assert module.unanswered(memory) == set()

    def refused(path: Path, text: str) -> None:
        raise PermissionError(13, "Permission denied")

    # A write refused for another reason is not this: nothing is kept.
    controller = BacklightController(
        discover(sysfs), sysfs_write=refused, retry_delays=(60.0,), memory=memory)
    try:
        assert controller.set_power(False) is False
        assert controller.unanswered is False
    finally:
        controller.close()
    assert not memory.exists()

    def silent(path: Path, text: str) -> None:
        raise TimeoutError(110, "Connection timed out")

    controller = BacklightController(
        discover(sysfs), sysfs_write=silent, retry_delays=(60.0,), memory=memory)
    try:
        assert controller.set_power(False) is False
        assert _until(lambda: module.unanswered(memory) == {device.name})
        # Said at once, for the report: the person is told on this start too.
        assert controller.unanswered is True
    finally:
        controller.close()

    # The next start: not opened, nothing that switches the screen off.
    monkeypatch.setattr("hadash_agent.service.discover", lambda: discover(sysfs))
    config = AgentConfig(server_url="http://192.0.2.1", device_token="t", cache_dir=tmp_path)
    left = ScreenAgent._backlight(config)
    assert left.mechanism is module.Mechanism.NONE
    assert left.unanswered is True
    before = (device / "bl_power").read_text()
    left.set_power(False)
    left.set_brightness(5)
    left.close()
    assert (device / "bl_power").read_text() == before
    # A file that cannot be read is no memory, not a crash.
    memory.write_text("{not json")
    assert module.unanswered(memory) == set()
    assert ScreenAgent._backlight(config).mechanism is not module.Mechanism.NONE


# --- the admin's setting, and no write that is not needed (#189) -------------


def test_a_backlight_that_already_reads_on_and_at_the_level_is_not_written(sysfs: Path) -> None:
    """The kernel lights the display at boot, at full: the agent's start
    ("on, day brightness") has nothing to write. A write is not free on every
    display."""
    make_backlight_sysfs(sysfs)
    writes: list[str] = []

    def write(path: Path, text: str) -> None:
        writes.append(f"{path.name}={text.strip()}")
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=write)
    try:
        assert controller.set_power(True) is True
        assert controller.set_brightness(100) is True
        assert writes == []
        assert controller.power_ok is True
        # Anything that differs is written, as before.
        assert controller.set_brightness(40) is True
        assert writes == ["bl_power=0", "brightness=102"]
        assert controller.set_power(False) is True
        assert controller.set_power(True) is True
        assert writes[-2:] == ["bl_power=0", "brightness=102"]
    finally:
        controller.close()


def test_after_a_failed_write_nothing_read_back_saves_a_write(sysfs: Path) -> None:
    """One display read on and full while it was black (a write had timed out
    half way): after a failure the wanted state is written whatever reads."""
    make_backlight_sysfs(sysfs)
    fail = {"now": True}
    writes: list[str] = []

    def write(path: Path, text: str) -> None:
        if fail["now"]:
            raise OSError(5, "Input/output error")
        writes.append(path.name)
        path.write_text(text)

    controller = BacklightController(discover(sysfs), sysfs_write=write, retry_delays=(60.0,))
    try:
        assert controller.set_brightness(40) is False
        fail["now"] = False
        # Reads on and full (the failed write changed nothing), and is written.
        assert controller.set_brightness(100) is True
        assert writes == ["bl_power", "brightness"]
    finally:
        controller.close()


def test_the_setting_is_kept_for_the_next_start(tmp_path: Path) -> None:
    from hadash_agent import backlight as module

    assert module.kept_mode(tmp_path) == "auto"
    module.keep_mode(tmp_path, "leave")
    assert module.kept_mode(tmp_path) == "leave"
    module.keep_mode(tmp_path, "nonsense")
    assert module.kept_mode(tmp_path) == "leave"
    module.keep_mode(tmp_path, "auto")
    assert not (tmp_path / module.MODE_FILE).exists()
    (tmp_path / module.MODE_FILE).write_text("[1]")
    assert module.kept_mode(tmp_path) == "auto"


def test_leave_alone_is_exactly_a_backlight_that_once_did_not_answer(
    sysfs: Path, tmp_path: Path, monkeypatch
) -> None:
    from hadash_agent import backlight as module
    from hadash_agent.config import AgentConfig
    from hadash_agent.service import ScreenAgent

    device = make_backlight_sysfs(sysfs)
    monkeypatch.setattr("hadash_agent.service.discover", lambda: discover(sysfs))
    config = AgentConfig(server_url="http://192.0.2.1", device_token="t", cache_dir=tmp_path)
    left = ScreenAgent._backlight(config, "leave")
    assert left.mechanism is module.Mechanism.NONE
    (device / "bl_power").write_text("4\n")
    left.set_power(True)
    left.set_brightness(5)
    left.close()
    assert (device / "bl_power").read_text() == "4\n", "not even to switch it on"
    assert not (tmp_path / module.UNANSWERED_FILE).exists(), "the setting is not a memory"


def test_control_it_overrides_what_was_remembered_and_clears_it(
    sysfs: Path, tmp_path: Path, monkeypatch
) -> None:
    from hadash_agent import backlight as module
    from hadash_agent.config import AgentConfig
    from hadash_agent.service import ScreenAgent

    device = make_backlight_sysfs(sysfs)
    memory = tmp_path / module.UNANSWERED_FILE
    module.remember_unanswered(memory, device.name)
    monkeypatch.setattr("hadash_agent.service.discover", lambda: discover(sysfs))
    config = AgentConfig(server_url="http://192.0.2.1", device_token="t", cache_dir=tmp_path)
    assert ScreenAgent._backlight(config, "auto").mechanism is module.Mechanism.NONE
    assert memory.exists()
    controlled = ScreenAgent._backlight(config, "control")
    try:
        assert controlled.mechanism is module.Mechanism.BL_POWER
        assert controlled.unanswered is False
        assert not memory.exists()
        assert controlled.set_power(False) is True
        assert (device / "bl_power").read_text().strip() == str(BL_POWER_OFF)
    finally:
        controlled.close()
    # Back on automatic it stays controlled: the memory is gone.
    again = ScreenAgent._backlight(config, "auto")
    assert again.mechanism is module.Mechanism.BL_POWER
    again.close()
