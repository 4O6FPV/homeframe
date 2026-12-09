"""The kiosk's guard (systemd/hadash-helper `kiosk-guard`, #189), run for real
in a throwaway tree, like test_root_helper.py.

A clone touch panel sent about twenty touches a second with nobody near it,
at positions outside its own range, and labwc died within a second of every
start. Before each start of the kiosk the guard listens to every touchscreen
for a second and keeps one like that from the window system (a udev rule
libinput honors); it keeps all touch away when the kiosk died three times in
a row, and when the screen is set to "Ignore touch".

The event streams are made up, in the shape `libinput debug-events` showed
for the reported panel: two slots taking turns about every 70 ms, positions
far above the panel's 800 x 480. The "devices" are files of packed events
(they end, where a real device would go quiet), and udevadm and systemctl
are scripts that keep what they were asked.
"""

from __future__ import annotations

import importlib.util
import json
import struct
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from tests.test_root_helper import SCRIPT, House

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH = 0x14A
ABS_X, ABS_Y, SLOT, MT_X, MT_Y, MT_ID = 0x00, 0x01, 0x2F, 0x35, 0x36, 0x39
SYN = (EV_SYN, 0, 0)
RANGES = {ABS_X: (0, 799), ABS_Y: (0, 479), MT_X: (0, 799), MT_Y: (0, 479)}
BOOT = "0f0e0d0c-0b0a-4908-8706-050403020100"

# /proc/bus/input/devices, the lines that matter: a 7" DSI touch panel, a USB
# mouse, a keyboard, a laptop-style touchpad and an HDMI-CEC remote.
TOUCH = '''I: Bus=0018 Vendor=0000 Product=0000 Version=0000
N: Name="10-0038 generic ft5x06 (80)"
H: Handlers=mouse0 event5
B: PROP=2
B: EV=b
B: KEY=400 0 0 0 0 0
B: ABS=260800000000003
'''
MOUSE = '''I: Bus=0003 Vendor=0000 Product=0000 Version=0111
N: Name="A USB Optical Mouse"
H: Handlers=mouse1 event4
B: PROP=0
B: EV=17
B: KEY=70000 0 0 0 0
B: REL=903
'''
KEYBOARD = '''I: Bus=0003 Vendor=0000 Product=0000 Version=0111
N: Name="A USB Keyboard"
H: Handlers=sysrq kbd event3
B: PROP=0
B: EV=120013
B: KEY=1000000000007 ff9f207ac14057ff febeffdfffefffff fffffffffffffffe
'''
TOUCHPAD = '''I: Bus=0018 Vendor=0000 Product=0000 Version=0100
N: Name="A Touchpad"
H: Handlers=mouse2 event6
B: PROP=5
B: EV=1b
B: KEY=e520 10000 0 0 0 0
B: ABS=2e0800000000003
'''
CEC = '''I: Bus=001e Vendor=0000 Product=0000 Version=0001
N: Name="vc4-hdmi-0"
H: Handlers=kbd event0
B: PROP=0
B: EV=100003
B: KEY=ffffc000000000 3ff 0 400000320fc200 40830c900000000 0 210300 49d2c040ec00 1e378000000000 8010000000000000
'''
TABLE = f"{MOUSE}\n{TOUCH}\n{CEC}\n{KEYBOARD}\n{TOUCHPAD}"


def down(slot: int, tracking_id: int, x: int, y: int):
    return [(EV_ABS, SLOT, slot), (EV_ABS, MT_ID, tracking_id), (EV_ABS, MT_X, x), (EV_ABS, MT_Y, y),
            (EV_KEY, BTN_TOUCH, 1), (EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y), SYN]


def up(slot: int):
    return [(EV_ABS, SLOT, slot), (EV_ABS, MT_ID, -1), (EV_KEY, BTN_TOUCH, 0), SYN]


def storm(cycles: int = 14):
    """One second of the reported panel: about every 70 ms a touch in slot 3
    far above the screen, then one in slot 0 just above it, then lifts."""
    events, tracking_id = [], 100
    for step in range(cycles):
        events += down(3, tracking_id, 798, -275 - step) + down(0, tracking_id + 1, 749, -34 - step)
        events += up(3) + up(0)
        tracking_id += 2
    return events


def taps(count: int = 2):
    """Somebody touching a healthy panel as it starts."""
    events = []
    for index in range(count):
        events += down(0, 7 + index, 400 + index, 240) + up(0)
    return events


def packed(events) -> bytes:
    return b"".join(struct.pack("llHHi", 0, 0, *event) for event in events)


def load(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]):
    """The helper as a module, with a test's paths: for its pure parts."""
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    loader = SourceFileLoader("hadash_helper_for_guard", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture
def helper(monkeypatch: pytest.MonkeyPatch):
    return load(monkeypatch, {"HADASH_HELPER_OWNER_UID": "0"})


class Pi:
    """A screen's input devices, its udev and its systemd, as the guard sees them."""

    def __init__(self, house: House) -> None:
        self.house = house
        root = house.root
        self.dev = root / "dev-input"
        self.dev.mkdir()
        self.proc = root / "input-devices"
        self.proc.write_text(TABLE)
        self.rules_dir = root / "udev-rules"
        self.rules_dir.mkdir()
        self.rules_dir.chmod(0o755)
        self.rules = self.rules_dir / "90-hadash-touch-guard.rules"
        self.guard_run = root / "run" / "hadash-kiosk-guard"
        self.restarts = root / "nrestarts"
        self.restarts.write_text("0\n")
        (root / "boot-id").write_text(BOOT + "\n")
        self.udev_log = root / "udevadm.log"
        # udev, near enough: a trigger makes the rules file as it is then the
        # one in force; `info` answers from that. A rule that names a device
        # holds for the device asked about only when it names it.
        self.udevadm = house._script(
            root / "bin" / "udevadm",
            f'echo "$@" >> {self.udev_log}\n'
            'case "$1" in\n'
            f'  trigger) cp {self.rules} {root}/in-force 2>/dev/null || rm -f {root}/in-force ;;\n'
            f'  info) f={root}/in-force; [ -s "$f" ] || exit 0\n'
            '    if grep -q "ATTRS{name}" "$f"; then\n'
            '      case "$*" in *event5) echo LIBINPUT_IGNORE_DEVICE=1 ;; esac\n'
            '    else echo LIBINPUT_IGNORE_DEVICE=1; fi ;;\n'
            'esac',
        )
        self.systemctl = house._script(root / "bin" / "systemctl-show", f"cat {self.restarts}")
        # systemd-run: the timers the guard set, one line each.
        self.timers = root / "timers.log"
        self.systemd_run = house._script(root / "bin" / "systemd-run", f'echo "$@" >> {self.timers}')
        for node in ("event0", "event3", "event4", "event5", "event6"):
            (self.dev / node).write_bytes(b"")

    def touch(self, events) -> None:
        (self.dev / "event5").write_bytes(packed(events))

    def _env(self, **extra: str) -> dict[str, str]:
        return {
            "HADASH_HELPER_GUARD_RUN": str(self.guard_run),
            "HADASH_HELPER_UDEV_RULES": str(self.rules_dir),
            "HADASH_HELPER_INPUT_PROC": str(self.proc),
            "HADASH_HELPER_INPUT_DEV": str(self.dev),
            "HADASH_HELPER_UDEVADM": str(self.udevadm),
            "HADASH_HELPER_SYSTEMCTL": str(self.systemctl),
            "HADASH_HELPER_SYSTEMD_RUN": str(self.systemd_run),
            "HADASH_HELPER_BOOT_ID": str(self.house.root / "boot-id"),
            **extra,
        }

    def start(self, restarts: int | None = None, **extra: str):
        """One start of the kiosk: the guard runs, and says what it decided."""
        if restarts is not None:
            self.restarts.write_text(f"{restarts}\n")
        done = self.house.helper("kiosk-guard", **self._env(**extra))
        assert done.returncode == 0, done.stderr
        self.said = done.stdout
        return json.loads((self.guard_run / "state.json").read_text())

    def relisten(self, **extra: str):
        """The guard's timer fires: `kiosk-guard-relisten`. Long enough after
        the kiosk's start, unless a test says otherwise."""
        env = self._env(**{"HADASH_HELPER_GUARD_SETTLE_S": "0", **extra})
        path = self.guard_run / "state.json"
        state = json.loads(path.read_text())
        if isinstance(state.get("relisten"), dict) and state["relisten"].get("due") is not None:
            # The wait is over: this is the timer the guard set.
            state["relisten"]["due"] = time.monotonic()
            path.write_text(json.dumps(state))
        done = self.house.helper("kiosk-guard-relisten", **env)
        assert done.returncode == 0, done.stderr
        self.said = done.stdout
        return json.loads((self.guard_run / "state.json").read_text())

    def timer_calls(self) -> list[str]:
        return self.timers.read_text().splitlines() if self.timers.exists() else []

    def ask(self, **ask) -> None:
        (self.house.agent_state / "touch-ask.json").write_text(json.dumps(ask))

    def udev_calls(self) -> list[str]:
        return self.udev_log.read_text().splitlines() if self.udev_log.exists() else []


@pytest.fixture
def pi(house: House) -> Pi:
    return Pi(house)


@pytest.fixture
def house(tmp_path: Path) -> House:
    return House(tmp_path)


# --- which devices are touchscreens ------------------------------------------------------------


def test_only_a_touchscreen_is_ever_listened_to_or_named(helper) -> None:
    """Never a keyboard, a mouse, a touchpad or the TV's remote."""
    assert helper._guard_touchscreens(TABLE) == [
        {"name": "10-0038 generic ft5x06 (80)", "node": "event5"}
    ]
    assert helper._guard_touchscreens("") == []
    assert helper._guard_touchscreens(MOUSE + "\n" + KEYBOARD) == []


# --- the detection, fed event streams ----------------------------------------------------------


def verdict(helper, events, seconds: float = 1.0, ranges=RANGES):
    counts: dict = {}
    for event in events:
        helper._guard_count(counts, ranges, *event)
    return helper._guard_verdict(counts, seconds)


def test_the_reported_panels_second_is_a_storm(helper) -> None:
    why, rate = verdict(helper, storm())
    assert why == "stream" and rate == 28.0, "two touch-downs every 70 ms, each counted once"


def test_a_few_touches_off_the_panels_own_range_are_enough(helper) -> None:
    """A slower fit of the same fault: under the storm rate, but nobody
    touches a place the panel does not have."""
    why, rate = verdict(helper, storm(cycles=2))
    assert why == "off_screen" and rate == 4.0


def test_somebody_touching_a_healthy_panel_at_boot_is_left_alone(helper) -> None:
    assert verdict(helper, taps(3)) == (None, 3.0)
    # A finger at the very edge, a step past the range, is not "off".
    assert verdict(helper, down(0, 1, 801, 480) + up(0))[0] is None
    assert verdict(helper, [])[0] is None


def test_a_panel_that_will_not_say_its_range_is_never_called_off_screen(helper) -> None:
    assert verdict(helper, storm(cycles=2), ranges={})[0] is None
    assert verdict(helper, storm(), ranges={})[0] == "stream", "the rate needs no range"


def test_a_single_touch_panel_is_judged_by_its_own_events(helper) -> None:
    """No tracking ids: BTN_TOUCH is the touch-down, ABS_X/Y the position."""
    one = [(EV_ABS, ABS_X, 400), (EV_ABS, ABS_Y, -300), (EV_KEY, BTN_TOUCH, 1), SYN,
           (EV_KEY, BTN_TOUCH, 0), SYN]
    assert verdict(helper, one * 9) == ("stream", 9.0)
    assert verdict(helper, one * 3)[0] == "off_screen"
    assert verdict(helper, one[2:] * 3)[0] is None


def test_the_guards_numbers_are_the_agents_where_they_mean_the_same(helper) -> None:
    from hadash_agent import touchhealth

    assert helper.GUARD_OFF_MARGIN == touchhealth.OFF_SCREEN_MARGIN
    assert helper.GUARD_OFF_MIN == touchhealth.OFF_SCREEN_MIN
    assert helper.GUARD_STORM_PER_S <= touchhealth.FAST_DOWNS_PER_SECOND
    assert helper.GUARD_LISTEN_S == 1.0 and helper.GUARD_HARD_STOP_S <= 6


# --- the rule ----------------------------------------------------------------------------------


def test_the_rule_names_the_device_and_only_touchscreens(helper) -> None:
    devices = [{"name": "10-0038 generic ft5x06 (80)", "node": "event5", "why": "stream"},
               {"name": "A fine panel", "node": "event7"}]
    text = helper._guard_rules(devices, False)
    [rule] = [line for line in text.splitlines() if not line.startswith("#")]
    assert rule == (
        'ACTION!="remove", SUBSYSTEM=="input", KERNEL=="event[0-9]*", '
        'ENV{ID_INPUT_TOUCHSCREEN}=="1", ATTRS{name}=="10-0038 generic ft5x06 (80)", '
        'ENV{LIBINPUT_IGNORE_DEVICE}="1"'
    )
    assert helper._guard_rules([{"name": "A fine panel", "node": "event7"}], False) == ""
    everything = helper._guard_rules([], True)
    assert 'ENV{ID_INPUT_TOUCHSCREEN}=="1", ENV{LIBINPUT_IGNORE_DEVICE}="1"' in everything
    assert "ATTRS" not in everything


def test_a_device_cannot_write_its_own_rule(helper) -> None:
    """The name is the device's own (a USB device chooses it): quotes, line
    breaks and udev's own special characters never reach the rules file."""
    hostile = 'x", RUN+="/bin/sh -c id"\nKERNEL=="*", MODE="0666" \\ [a]*|$env{X}%k'
    text = helper._guard_rules([{"name": hostile, "node": "event9", "why": "stream"}], False)
    lines = text.splitlines()
    assert len(lines) == 2, "a comment and one rule"
    name = lines[1].split('ATTRS{name}=="', 1)[1].split('", ENV{LIBINPUT_IGNORE_DEVICE}', 1)[0]
    assert not set(name) & set('"\\[]*|${}%\n'), name
    assert lines[1].count('"') == 12
    # A device with no name at all is named by its node.
    nameless = helper._guard_rules([{"name": "", "node": "event9", "why": "stream"}], False)
    assert 'KERNEL=="event9", ENV{LIBINPUT_IGNORE_DEVICE}="1"' in nameless


# --- the crash loop ----------------------------------------------------------------------------


def test_three_restarts_in_a_row_are_a_crash_loop_and_it_stays(helper) -> None:
    state: dict = {}
    for at, restarts in ((10.0, 0), (15.0, 1), (20.0, 2)):
        state = helper._guard_crash(state, restarts, at, None)
        assert state["crash_loop"] is False
    state = helper._guard_crash(state, 3, 25.0, None)
    assert state["crash_loop"] is True
    # Up for an hour without touch, then restarted by somebody: still without.
    state = helper._guard_crash(state, 0, 4000.0, None)
    assert state["crash_loop"] is True


def test_restarts_far_apart_or_by_hand_are_not_a_crash_loop(helper) -> None:
    state: dict = {}
    for at, restarts in ((10.0, 0), (100.0, 1), (190.0, 2), (280.0, 3), (370.0, 4)):
        state = helper._guard_crash(state, restarts, at, None)
    assert state["crash_loop"] is False, "three in two minutes, not three in a day"
    # Somebody restarts the kiosk four times in a minute: systemd's count is 0 each time.
    state = {}
    for at in (10.0, 20.0, 30.0, 40.0, 50.0):
        state = helper._guard_crash(state, 0, at, None)
    assert state["crash_loop"] is False
    # systemd not answering is "not known", never a crash loop.
    state = {}
    for at in (10.0, 12.0, 14.0, 16.0):
        state = helper._guard_crash(state, None, at, None)
    assert state["crash_loop"] is False and state["starts"] == []


def test_the_agent_gets_one_more_try_a_boot_and_no_more(helper) -> None:
    state: dict = {}
    for at, restarts in ((10.0, 0), (15.0, 1), (20.0, 2), (25.0, 3)):
        state = helper._guard_crash(state, restarts, at, None)
    assert state["crash_loop"] is True
    state = helper._guard_crash(state, 4, 700.0, "boot:1")
    assert state["crash_loop"] is False and state["rechecks"] == 1
    # The same token again asks for nothing.
    assert helper._guard_crash(state, 5, 705.0, "boot:1")["rechecks"] == 1
    # It crash-loops again: off, and a second token does not bring touch back.
    for at, restarts in ((710.0, 6), (715.0, 7), (720.0, 8)):
        state = helper._guard_crash(state, restarts, at, "boot:1")
    assert state["crash_loop"] is True
    state = helper._guard_crash(state, 9, 1400.0, "boot:2")
    assert state["crash_loop"] is True and state["rechecks"] == 2


def test_a_state_file_with_nonsense_in_it_is_survived(helper) -> None:
    nonsense = {"starts": [["a", 1], [1], "x", [True, 2], [5.0, 1]], "crash_loop": "yes",
                "rechecks": "many", "recheck": 7}
    state = helper._guard_crash(nonsense, 2, 6.0, None)
    assert state == {"starts": [[5.0, 1], [6.0, 2]], "crash_loop": False, "recheck": None, "rechecks": 0}


# --- the whole guard, one kiosk start at a time ------------------------------------------------


def test_a_storming_touchscreen_is_kept_from_the_kiosk_for_this_start(pi: Pi) -> None:
    pi.touch(storm())
    state = pi.start()
    assert state["reasons"] == ["stream"]
    assert state["blocked"] == [
        {"name": "10-0038 generic ft5x06 (80)", "why": "stream", "downs_per_s": 28.0, "applied": True}
    ]
    assert state["boot"] == BOOT and state["touchscreens"] == 1
    rule = pi.rules.read_text()
    assert 'ATTRS{name}=="10-0038 generic ft5x06 (80)"' in rule and "LIBINPUT_IGNORE_DEVICE" in rule
    calls = pi.udev_calls()
    assert "control --reload" in calls
    assert "trigger --action=change --settle --subsystem-match=input --sysname-match=event*" in calls
    assert "kept from the kiosk for this start (stream" in pi.said
    # Only the touchscreen was opened and asked about: no other device is named anywhere.
    assert all("event5" in call for call in calls if call.startswith("info"))


def test_it_is_listened_to_again_at_the_next_start_and_given_back_when_quiet(pi: Pi) -> None:
    pi.touch(storm())
    assert pi.start()["reasons"] == ["stream"]
    pi.touch(taps(1))
    state = pi.start()
    assert state["reasons"] == [] and state["blocked"] == []
    assert not pi.rules.exists(), "the rule is gone, and udev was told"
    assert pi.udev_calls()[-1].startswith("info"), "asked again after the trigger"
    assert not (pi.house.root / "in-force").exists()


# --- a touchscreen kept away is listened to again, and given back ------------------------------


def test_a_burst_as_the_panel_powers_up_does_not_cost_touch_for_the_whole_boot(pi: Pi) -> None:
    """#189: twenty touches a second for the first seconds after power, then
    nothing. The guard listened in those seconds; ten seconds later its own
    timer listens again and the running kiosk gets the touchscreen back."""
    pi.touch(storm())
    state = pi.start()
    assert state["reasons"] == ["stream"] and state["relisten"]["tries"] == 0
    assert isinstance(state["up_s"], float)
    timers = pi.timer_calls()
    assert len(timers) == 1
    assert "--on-active=10s" in timers[0] and timers[0].endswith("hadash-helper kiosk-guard-relisten")
    assert "listened to again in 10 seconds" in pi.said
    pi.udev_log.write_text("")

    pi.touch([])  # the burst is over
    state = pi.relisten()
    assert state["reasons"] == [] and state["blocked"] == []
    assert state["relisten"] == {"tries": 0, "due": None, "given_back": 1, "live": 1}
    assert not pi.rules.exists()
    calls = pi.udev_calls()
    # udev rereads its rules, and announces that one device as new: libinput
    # in the running compositor takes an "add", never a "change".
    assert calls[0] == "control --reload"
    assert calls[1] == f"trigger --action=add --settle --name-match={pi.dev}/event5"
    assert all("event5" in call for call in calls[1:]), "no other device is announced or asked about"
    assert "given back to the kiosk" in pi.said
    assert len(pi.timer_calls()) == 1, "nothing left to listen for"


def test_a_touchscreen_that_keeps_streaming_is_listened_to_again_and_again(pi: Pi) -> None:
    pi.touch(storm())
    pi.start()
    waits = []
    for _ in range(5):
        state = pi.relisten()
        assert state["reasons"] == ["stream"]
        assert state["blocked"][0]["name"] == "10-0038 generic ft5x06 (80)"
        assert pi.rules.exists(), "still kept from the kiosk"
        waits.append(pi.timer_calls()[-1].split("--on-active=")[1].split()[0])
        # That timer fires (its due time is cleared by the job it starts).
    assert waits == ["30s", "120s", "300s", "300s", "300s"]
    assert state["relisten"]["tries"] == 5 and state["relisten"]["given_back"] == 0
    assert not any("--action=add" in call for call in pi.udev_calls())
    # Quiet at last, two minutes or two hours in: given back all the same.
    pi.touch(taps(1))
    assert pi.relisten()["reasons"] == []


def test_only_one_timer_waits_however_often_the_kiosk_starts(pi: Pi) -> None:
    pi.touch(storm())
    pi.start()
    pi.start()
    pi.start()
    assert len(pi.timer_calls()) == 1


def test_a_new_start_of_the_kiosk_begins_the_waits_again(pi: Pi) -> None:
    """Minutes into a storm the next look is five minutes off. The kiosk
    starts again (found in the Pi lab): what it keeps away was judged now,
    and is looked at again in ten seconds, not whenever the old timer fires."""
    pi.touch(storm())
    pi.start()
    for _ in range(3):
        pi.relisten()
    assert "--on-active=300s" in pi.timer_calls()[-1]
    state = pi.start()
    assert state["relisten"]["tries"] == 0
    assert "--on-active=10s" in pi.timer_calls()[-1]
    assert "listened to again in 10 seconds" in pi.said
    # The old, later timer still fires: it does its work and adds nothing.
    pi.touch([])
    assert pi.relisten()["reasons"] == []


def test_a_timer_right_after_a_kiosk_start_waits_for_the_compositor(pi: Pi) -> None:
    """The compositor is taking its devices in those seconds: an "add" then
    could hand it the touchscreen twice."""
    pi.touch(storm())
    pi.start()
    pi.touch([])
    state = pi.relisten(HADASH_HELPER_GUARD_SETTLE_S="5")
    assert state["reasons"] == ["stream"] and pi.rules.exists()
    assert "--on-active=10s" in pi.timer_calls()[-1] and len(pi.timer_calls()) == 2
    assert not any("--action=add" in call for call in pi.udev_calls())


def test_touch_kept_away_on_purpose_is_not_given_back_by_the_timer(pi: Pi) -> None:
    pi.touch(storm())
    pi.start()
    pi.ask(ignore=True)
    assert pi.start()["reasons"] == ["asked"]
    pi.touch([])
    state = pi.relisten()
    assert state["reasons"] == ["asked"] and pi.rules.exists()
    # ...and a crash loop's block is the agent's to try again, with a restart.
    pi.ask(ignore=False)
    pi.start(0)
    pi.start(1)
    pi.start(2)
    assert pi.start(3)["crash_loop"] is True
    assert pi.relisten()["reasons"] == ["crash_loop"] and pi.rules.exists()


def test_a_touchscreen_that_only_pauses_is_not_given_back_for_ever(pi: Pi) -> None:
    """Given back three times in one boot and streaming again at a kiosk
    start: it stays away until the next start of the kiosk."""
    for _ in range(3):
        pi.touch(storm())
        pi.start()
        pi.touch([])
        assert pi.relisten()["reasons"] == []
    set_before = len(pi.timer_calls())
    pi.touch(storm())
    state = pi.start()
    assert state["reasons"] == ["stream"] and state["relisten"]["given_back"] == 3
    assert state["relisten"]["live"] == 0
    assert len(pi.timer_calls()) == set_before
    assert "listened to again at the next start" in pi.said


def test_without_systemd_run_the_guard_still_decides_and_says_so(pi: Pi) -> None:
    pi.touch(storm())
    state = pi.start(HADASH_HELPER_SYSTEMD_RUN="false")
    assert state["reasons"] == ["stream"] and state["relisten"]["due"] is None
    assert "the timer to listen again was not set" in pi.said


def test_a_stray_timer_does_not_add_a_second_one(pi: Pi) -> None:
    """A re-listen that runs while a later timer is still waiting (it was
    held up behind a kiosk start, which set its own) leaves that one be."""
    pi.touch(storm())
    pi.start()
    done = pi.house.helper("kiosk-guard-relisten", **pi._env(HADASH_HELPER_GUARD_SETTLE_S="0"))
    assert done.returncode == 0, done.stderr
    state = json.loads((pi.guard_run / "state.json").read_text())
    assert state["reasons"] == ["stream"] and state["relisten"]["due"] is not None
    assert len(pi.timer_calls()) == 1


def test_a_timer_with_no_state_of_this_boot_does_nothing(pi: Pi) -> None:
    pi.touch(storm())
    pi.start()
    (pi.house.root / "boot-id").write_text("another-boot\n")
    done = pi.house.helper("kiosk-guard-relisten", **pi._env())
    assert done.returncode == 0 and pi.rules.exists()
    assert not any("--action=add" in call for call in pi.udev_calls())


def test_a_healthy_screen_costs_no_udev_work_at_all(pi: Pi) -> None:
    pi.touch(taps(2))
    state = pi.start()
    assert state["reasons"] == [] and not pi.rules.exists()
    assert all(call.startswith("info") for call in pi.udev_calls()), "nothing reloaded or triggered"


def test_a_screen_with_no_touchscreen_starts_at_once(pi: Pi) -> None:
    pi.proc.write_text(MOUSE + "\n" + KEYBOARD)
    state = pi.start()
    assert state["touchscreens"] == 0 and state["reasons"] == []
    assert pi.udev_calls() == []


def test_ignore_touch_from_the_admin_keeps_every_touchscreen_away(pi: Pi) -> None:
    """#222's switch, below the page: no listening, one rule for all touch."""
    pi.ask(ignore=True)
    pi.touch(taps(1))
    state = pi.start()
    assert state["asked"] is True and state["reasons"] == ["asked"]
    assert state["blocked"] == [{"name": "10-0038 generic ft5x06 (80)", "why": "asked", "applied": True}]
    rule = pi.rules.read_text()
    assert 'ENV{ID_INPUT_TOUCHSCREEN}=="1", ENV{LIBINPUT_IGNORE_DEVICE}="1"' in rule
    # Switched off again: touch is back at the next start.
    pi.ask(ignore=False)
    state = pi.start()
    assert state["asked"] is False and state["blocked"] == [] and not pi.rules.exists()


@pytest.mark.parametrize("ask", ['{"ignore": "yes"}', '{"ignore": 1}', "[true]", "not json", ""])
def test_only_a_plain_true_from_the_agent_turns_touch_off(pi: Pi, ask: str) -> None:
    (pi.house.agent_state / "touch-ask.json").write_text(ask)
    assert pi.start()["asked"] is False


def test_a_symlinked_ask_is_not_followed(pi: Pi) -> None:
    real = pi.house.root / "elsewhere.json"
    real.write_text(json.dumps({"ignore": True}))
    (pi.house.agent_state / "touch-ask.json").symlink_to(real)
    assert pi.start()["asked"] is False


def test_a_kiosk_that_keeps_dying_starts_without_touch_whatever_the_cause(pi: Pi) -> None:
    """The touchscreen is quiet each time: the cause is something else, or a
    fit the one second missed. Three deaths, and the fourth start has no touch."""
    pi.touch(taps(1))
    for restarts in (0, 1, 2):
        assert pi.start(restarts)["reasons"] == []
    state = pi.start(3)
    assert state["crash_loop"] is True and state["reasons"] == ["crash_loop"]
    assert state["blocked"] == [
        {"name": "10-0038 generic ft5x06 (80)", "why": "crash_loop", "applied": True}
    ]
    assert "stopped 3 times in a row" in pi.said
    # It stays that way, and is said once.
    state = pi.start(4)
    assert state["reasons"] == ["crash_loop"] and "stopped 3 times" not in pi.said


def test_the_agents_token_gives_touch_one_more_try(pi: Pi) -> None:
    pi.touch(taps(1))
    for restarts in (0, 1, 2, 3):
        state = pi.start(restarts)
    assert state["reasons"] == ["crash_loop"]
    # A token from another boot (left in the agent's directory) asks for nothing.
    pi.ask(recheck="another-boot:1")
    assert pi.start(4)["reasons"] == ["crash_loop"]
    pi.ask(recheck=f"{BOOT}:1")
    state = pi.start(5)
    assert state["reasons"] == [] and state["rechecks"] == 1 and not pi.rules.exists()


def test_a_state_file_from_before_this_boot_is_not_this_boots(pi: Pi) -> None:
    pi.guard_run.mkdir(parents=True)
    (pi.guard_run / "state.json").write_text(json.dumps(
        {"boot": "an-earlier-boot", "crash_loop": True, "rechecks": 3, "starts": []}))
    state = pi.start()
    assert state["crash_loop"] is False and state["rechecks"] == 0


def test_udev_not_answering_is_said_not_assumed(pi: Pi) -> None:
    """`applied` is udev's own word after the rule: a guard that could not
    reach udev says so, and never holds the kiosk's start."""
    pi.touch(storm())
    broken = pi.house._script(pi.house.root / "bin" / "no-udevadm", "exit 1")
    state = pi.start(HADASH_HELPER_UDEVADM=str(broken))
    assert state["blocked"][0]["why"] == "stream" and state["blocked"][0]["applied"] is None
    assert pi.rules.exists(), "the rule is written all the same"


def test_a_guard_directory_somebody_else_can_write_is_refused(pi: Pi) -> None:
    pi.guard_run.mkdir(parents=True)
    pi.guard_run.chmod(0o777)
    done = pi.house.helper("kiosk-guard", HADASH_HELPER_GUARD_RUN=str(pi.guard_run))
    assert done.returncode == 0, "the kiosk still starts"
    assert "kiosk guard" in done.stdout and not (pi.guard_run / "state.json").exists()


# --- how it reaches a screen -------------------------------------------------------------------


def test_the_drop_in_arrives_over_the_air_where_there_is_a_kiosk_unit(
    monkeypatch: pytest.MonkeyPatch, house: House
) -> None:
    """An update is carried out by the helper from before; the new one brings
    its own list (`_sync`), and the guard's drop-in is on it. A Pi on its own
    desktop has no kiosk unit and gets no drop-in."""
    import os

    helper = load(monkeypatch, {key: value for key, value in house.env().items()
                                if key.startswith("HADASH_HELPER_")})
    assert ("systemd/25-hadash-kiosk-guard.conf", "kiosk", "25-hadash-kiosk-guard.conf", 0o644) \
        in helper._SELF_FILES
    source = SCRIPT.parents[1]
    dropin = house.units / "hadash-kiosk.service.d" / "25-hadash-kiosk-guard.conf"
    helper._self_update(str(source))
    assert not dropin.exists(), "no kiosk unit: a desktop Pi"
    (house.units / "hadash-kiosk.service").write_text("[Service]\nExecStart=/usr/bin/cage\n")
    (house.root / "systemctl.log").write_text("")
    helper._self_update(str(source))
    assert dropin.read_bytes() == (source / "systemd" / "25-hadash-kiosk-guard.conf").read_bytes()
    assert os.stat(dropin).st_mode & 0o777 == 0o644
    assert "daemon-reload" in (house.root / "systemctl.log").read_text()
    # Nothing to do the second time: systemd is not asked to read its units again.
    (house.root / "systemctl.log").write_text("")
    helper._self_update(str(source))
    assert "daemon-reload" not in (house.root / "systemctl.log").read_text()
