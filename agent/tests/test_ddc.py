"""#59: a monitor's brightness over its cable (DDC/CI), with a fake bus.

The rules under test come from a display that was hurt by writes (#189): no
write that is not needed, every call with a timeout, a monitor that stops
answering left alone and said so, and nothing that blocks the agent.
"""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from hadash_agent import ddc
from hadash_agent.backlight import BacklightController, Mechanism
from hadash_agent.ddc import DdcMonitor
from tests.conftest import FakeRunner

DETECT = """Display 1
   I2C bus:  /dev/i2c-4
   DRM connector:    card0-HDMI-A-1
   Monitor:          ACM:Kitchen 24:

Invalid display
   I2C bus:  /dev/i2c-6
   Monitor:          XYZ:Deaf 19:
"""


@dataclass
class Result:
    returncode: int = 0
    stdout: str = ""


@dataclass
class FakeBus:
    """Stands in for subprocess.run: a monitor on /dev/i2c-4."""

    level: int = 60
    maximum: int = 100
    detect: str = DETECT
    answers: bool = True
    hangs: bool = False
    brightness: bool = True
    #: Writes that fail before one goes through.
    deaf_for: int = 0
    calls: list[list[str]] = field(default_factory=list)
    timeouts: list[float] = field(default_factory=list)

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        self.timeouts.append(kwargs.get("timeout"))
        assert kwargs.get("timeout"), "every bus call has a timeout"
        if self.hangs:
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if "detect" in argv:
            return Result(0, self.detect)
        if not self.answers:
            return Result(1, "")
        if "getvcp" in argv:
            if not self.brightness:
                return Result(1, "")
            return Result(0, f"VCP 10 C {self.level} {self.maximum}\n")
        if "setvcp" in argv:
            if self.deaf_for:
                self.deaf_for -= 1
                return Result(1, "")
            self.level = int(argv[-1])
            return Result(0, "")
        return Result(1, "")

    @property
    def writes(self) -> list[list[str]]:
        return [call for call in self.calls if "setvcp" in call]


def monitor(bus: FakeBus, tmp_path: Path | None = None, **over) -> DdcMonitor:
    settings = {
        "runner": bus,
        "which": lambda _name: "/usr/bin/ddcutil",
        "buses": lambda: (2, 2),
        "threaded": False,
        "state_dir": tmp_path,
    }
    return DdcMonitor(**{**settings, **over})


# --- finding the monitor ----------------------------------------------------


def test_reads_what_ddcutil_says() -> None:
    assert ddc.parse_detect(DETECT) == 4
    assert ddc.parse_detect("Invalid display\n   I2C bus:  /dev/i2c-6\n") is None
    assert ddc.parse_detect("No displays found\n") is None
    assert ddc.parse_level("VCP 10 C 50 100\n") == (50, 100)
    assert ddc.parse_level("VCP 10 ERR\n") is None
    assert ddc.parse_level("VCP 10 C 0 0\n") is None


def test_finds_the_monitor_that_answers_and_only_reads(tmp_path: Path) -> None:
    bus = FakeBus()
    found = monitor(bus, tmp_path)
    assert found.status == ddc.OK and found.usable
    assert bus.calls == [
        ["ddcutil", "detect", "--brief"],
        ["ddcutil", "--bus", "4", "--brief", "getvcp", "10"],
    ]
    assert bus.writes == []


def test_a_screen_without_the_tool_says_so_and_runs_nothing(tmp_path: Path) -> None:
    bus = FakeBus()
    found = monitor(bus, tmp_path, which=lambda _name: None)
    assert (found.status, found.why) == (ddc.UNAVAILABLE, "no_tool")
    assert found.request(12) is False
    assert bus.calls == []


def test_no_i2c_devices_or_no_access_is_unavailable(tmp_path: Path) -> None:
    assert monitor(FakeBus(), tmp_path, buses=lambda: (0, 0)).why == "no_i2c_devices"
    closed = monitor(FakeBus(), tmp_path, buses=lambda: (2, 0))
    assert (closed.status, closed.why) == (ddc.UNAVAILABLE, "no_i2c_access")


def test_a_monitor_that_does_not_answer_is_unsupported(tmp_path: Path) -> None:
    deaf = monitor(FakeBus(detect="Invalid display\n   I2C bus:  /dev/i2c-6\n"), tmp_path)
    assert (deaf.status, deaf.why) == (ddc.UNSUPPORTED, "no_monitor_answers")
    no_level = monitor(FakeBus(brightness=False), tmp_path)
    assert (no_level.status, no_level.why) == (ddc.UNSUPPORTED, "no_brightness")
    hung = monitor(FakeBus(hangs=True), tmp_path)
    assert hung.status == ddc.UNSUPPORTED


# --- setting the level ------------------------------------------------------


def test_full_brightness_is_the_level_the_monitor_was_found_at(tmp_path: Path) -> None:
    """An update must not push every monitor to its maximum: 100% is what
    the owner set with the monitor's own buttons, and it is not written."""
    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path)
    assert found.request(100) is True
    assert bus.writes == []
    found.request(12)
    assert bus.level == 7  # 12% of 60
    found.request(100)
    assert bus.level == 60
    assert len(bus.writes) == 2


def test_no_write_when_the_level_is_already_there(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path)
    found.request(50)
    found.request(50)
    found.request(50)
    assert bus.writes == [["ddcutil", "--bus", "4", "setvcp", "10", "30"]]


def test_a_dim_is_never_zero(tmp_path: Path) -> None:
    bus = FakeBus(level=20)
    found = monitor(bus, tmp_path)
    found.request(1)
    assert bus.level == 1


def test_the_ceiling_outlives_a_restart_while_dimmed(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    monitor(bus, tmp_path).request(12)
    assert bus.level == 7
    again = monitor(bus, tmp_path)
    again.request(100)
    assert bus.level == 60


def test_a_level_set_by_hand_becomes_the_ceiling(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    monitor(bus, tmp_path).request(50)
    bus.level = 80  # somebody used the monitor's buttons
    again = monitor(bus, tmp_path)
    again.request(50)
    assert bus.level == 40
    kept = json.loads((tmp_path / ddc.LEVEL_FILE).read_text())
    # The first monitor's pair is where an agent before 0.7.27 looks for it,
    # and every monitor has its own.
    assert (kept["ceiling"], kept["last"]) == (80, 40)
    assert kept["monitors"] == {"ACM:Kitchen 24:": {"ceiling": 80, "last": 40}}


def test_what_an_older_agent_kept_is_the_first_monitors(tmp_path: Path) -> None:
    """An update must not lose the ceiling a dimmed monitor is held under."""
    (tmp_path / ddc.LEVEL_FILE).write_text('{"ceiling": 60, "last": 7}\n')
    bus = FakeBus(level=7)
    monitor(bus, tmp_path).request(100)
    assert bus.level == 60


def test_a_monitor_that_just_woke_gets_a_few_tries(tmp_path: Path) -> None:
    bus = FakeBus(level=60, deaf_for=2)
    found = monitor(bus, tmp_path)
    found.request(50)
    assert bus.level == 30 and found.status == ddc.OK
    assert len(bus.writes) == 3


def test_a_monitor_that_stops_answering_is_left_alone(tmp_path: Path) -> None:
    now = [0.0]
    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path, monotonic=lambda: now[0])
    bus.answers = False
    assert found.request(12) is False
    assert found.status == ddc.UNANSWERED
    tried = len(bus.calls)
    assert len(bus.writes) == 1 + len(ddc.RETRY_DELAYS_S)
    # Asked again and again: not one more call, not for the same level and
    # not for another, until the wait is over.
    found.request(12)
    found.request(100)
    found.request(40)
    assert len(bus.calls) == tried
    # Later, one read, and no write to a monitor that still does not answer.
    now[0] = ddc.RECHECK_S + 1
    found.request(12)
    assert bus.calls[tried:] == [["ddcutil", "--bus", "4", "--brief", "getvcp", "10"]]
    assert found.status == ddc.UNANSWERED
    # It answers again: used again.
    now[0] = 2 * ddc.RECHECK_S + 2
    bus.answers = True
    found.request(50)
    assert found.status == ddc.OK and bus.level == 30


def test_a_monitor_asleep_at_the_start_is_found_later(tmp_path: Path) -> None:
    now = [0.0]
    bus = FakeBus(level=60, detect="No displays found\n")
    found = monitor(bus, tmp_path, monotonic=lambda: now[0])
    assert found.status == ddc.UNSUPPORTED
    bus.detect = DETECT
    found.request(50)
    assert found.status == ddc.UNSUPPORTED  # not yet: no loop of looking
    now[0] = ddc.RECHECK_S + 1
    found.request(50)
    assert found.status == ddc.OK and bus.level == 30


def test_nothing_waits_for_a_slow_monitor(tmp_path: Path) -> None:
    """The real thing, on its thread: the constructor and `request` return
    while ddcutil is still busy."""
    release = threading.Event()
    bus = FakeBus(level=60)

    def slow(argv, **kwargs):
        release.wait(5)
        return bus(argv, **kwargs)

    found = monitor(bus, tmp_path, runner=slow, threaded=True)
    assert found.status is None  # still looking
    assert found.request(50) is True
    assert bus.calls == []
    release.set()
    for _ in range(200):
        if bus.level == 30:
            break
        threading.Event().wait(0.02)
    assert bus.level == 30 and found.status == ddc.OK
    found.close()


# --- with the backlight controller ------------------------------------------


def test_an_hdmi_monitor_is_dimmed_over_its_cable_and_reported_as_ddc(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    controller = BacklightController(
        None, runner=FakeRunner(), state_reader=None, ddc=monitor(bus, tmp_path)
    )
    assert controller.reported_mechanism == Mechanism.DDC.value
    assert controller.ddc_status == ddc.OK
    controller.set_power(True)
    assert bus.writes == []  # lit, at its own level: nothing to write
    assert controller.set_brightness(12) is True
    assert bus.level == 7
    controller.set_power(True)
    controller.set_brightness(100)
    assert bus.level == 60


def test_a_monitor_that_is_off_is_not_written_to(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    controller = BacklightController(
        None, runner=FakeRunner(), state_reader=None, ddc=monitor(bus, tmp_path)
    )
    controller.set_power(False)
    controller.set_brightness(12)
    assert bus.writes == []
    # The level asked for while it was off is worn when it wakes.
    controller.set_power(True)
    assert bus.level == 7


def test_without_ddc_the_report_is_what_it_was(tmp_path: Path) -> None:
    deaf = monitor(FakeBus(detect=""), tmp_path)
    controller = BacklightController(None, runner=FakeRunner(), state_reader=None, ddc=deaf)
    assert controller.reported_mechanism == controller.mechanism.value
    assert controller.ddc_status == ddc.UNSUPPORTED
    assert controller.set_brightness(12) is False
    plain = BacklightController(None, runner=FakeRunner(), state_reader=None)
    assert plain.ddc_status is None and plain.set_brightness(12) is False


def test_a_screen_that_is_left_alone_gets_no_ddc_either(tmp_path: Path) -> None:
    """ "Leave it alone" means no write of any kind (#189)."""
    bus = FakeBus(level=60)
    controller = BacklightController(None, leave_lit=True, ddc=monitor(bus, tmp_path))
    controller.set_power(True)
    controller.set_brightness(12)
    assert bus.writes == []
    assert controller.ddc_status is None
    assert controller.reported_mechanism == Mechanism.NONE.value


def test_followed_brightness_is_written_no_closer_than_the_gap(tmp_path: Path) -> None:
    """#246: a level that follows a Home Assistant entity changes every few
    seconds; the monitor gets the newest one, not each."""
    import time

    bus = FakeBus(level=100)
    mon = monitor(bus, tmp_path, threaded=True, write_gap_s=0.4)
    try:
        def settle(level: int) -> None:
            end = time.monotonic() + 5
            while bus.level != level and time.monotonic() < end:
                time.sleep(0.02)

        mon.request(90)
        settle(90)
        first = len(bus.writes)
        for percent in (80, 70, 60, 50):
            mon.request(percent)
            time.sleep(0.05)
        settle(50)
        # 80, 70 and 60 were replaced while the gap ran out.
        assert bus.level == 50
        assert len(bus.writes) - first <= 2
    finally:
        mon.close()



# --- every monitor, and their power (#246) ----------------------------------

CAPS = """Model: Wall 24
MCCS version: 2.1
VCP Features:
   Feature: 10 (Brightness)
   Feature: D6 (Power mode)
      Values:
         01: DPM: On,  DPMS: Off
         04: DPM: Off, DPMS: Off
         05: Write only value to turn off display
   Feature: DC (Display Mode)
      Values:
         00: Standard/Default mode
         02: Mixed
"""


@dataclass
class Mon:
    level: int = 60
    maximum: int = 100
    caps: str = CAPS
    power: int = 1
    answers: bool = True
    #: Like many: no answer over the cable while it sleeps.
    deaf_asleep: bool = False
    #: D6 writes that are not heard before one is (the signal woke it).
    deaf_wakes: int = 0


@dataclass
class Wall:
    """Stands in for subprocess.run: monitors by I2C bus."""

    mons: dict[int, Mon]
    calls: list[list[str]] = field(default_factory=list)

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        assert kwargs.get("timeout"), "every bus call has a timeout"
        if "detect" in argv:
            return Result(0, "\n".join(
                f"Display {n}\n   I2C bus:  /dev/i2c-{bus}\n"
                f"   DRM connector:    card0-HDMI-A-{n}\n"
                f"   Monitor:          ACM:Wall {bus}:SERIAL{bus}\n"
                for n, bus in enumerate(self.mons, 1)
            ))
        mon = self.mons[int(argv[argv.index("--bus") + 1])]
        if "setvcp" in argv and argv[-2] == "D6":
            assert "--noverify" in argv, "a monitor going to sleep is not read back"
            if not mon.answers:
                return Result(1, "")
            if mon.deaf_asleep and mon.power != 1:
                if mon.deaf_wakes <= 0:
                    return Result(1, "")
                mon.deaf_wakes -= 1
                if mon.deaf_wakes:
                    return Result(1, "")
            mon.power = int(argv[-1])
            return Result(0, "")
        if not mon.answers or (mon.deaf_asleep and mon.power != 1):
            return Result(1, "")
        if "capabilities" in argv:
            return Result(0, mon.caps)
        if "getvcp" in argv:
            return Result(0, f"VCP 10 C {mon.level} {mon.maximum}\n")
        if "setvcp" in argv:
            mon.level = int(argv[-1])
            return Result(0, "")
        return Result(1, "")

    def writes(self, feature: str | None = None) -> list[list[str]]:
        return [
            call for call in self.calls
            if "setvcp" in call and feature in (None, call[-2])
        ]


def test_reads_every_monitor_and_the_power_modes_it_lists() -> None:
    two = DETECT.replace("Invalid display", "Display 2")
    assert [(one.bus, one.connector, one.name) for one in ddc.parse_displays(two)] == [
        (4, "HDMI-A-1", "ACM Kitchen 24"),
        (6, "", "XYZ Deaf 19"),
    ]
    assert ddc.parse_power_values(CAPS) == {1, 4, 5}
    assert ddc.parse_power_values("   Feature: D6 (Power mode)\n      Values: 01 02 04\n") == {1, 2, 4}
    assert ddc.parse_power_values("vcp(10 12 60(0F 11) D6(01 04 05) DC(00 02))") == {1, 4, 5}
    assert ddc.parse_power_values("   Feature: 10 (Brightness)\n   Feature: D6 (Power mode)\n") == set()
    assert ddc.standby_value(frozenset({1, 4, 5})) == 4
    assert ddc.standby_value(frozenset({1, 2, 4})) == 2  # the lightest sleep it has
    # Never the power button's value, and never a sleep it could not be woken from.
    assert ddc.standby_value(frozenset({1, 5})) is None
    assert ddc.standby_value(frozenset({4, 5})) is None
    assert ddc.standby_value(None) is None


def test_every_monitor_is_dimmed_each_under_its_own_ceiling(tmp_path: Path) -> None:
    wall = Wall({3: Mon(level=60), 5: Mon(level=80)})
    found = monitor(wall, tmp_path)
    assert found.status == ddc.OK
    assert found.request(100) is True and wall.writes() == []
    found.request(50)
    assert (wall.mons[3].level, wall.mons[5].level) == (30, 40)
    assert found.monitors == [
        {"bus": 3, "connector": "HDMI-A-1", "name": "ACM Wall 3", "status": "ok", "power": None},
        {"bus": 5, "connector": "HDMI-A-2", "name": "ACM Wall 5", "status": "ok", "power": None},
    ]
    kept = json.loads((tmp_path / ddc.LEVEL_FILE).read_text())["monitors"]
    assert kept["ACM:Wall 5:SERIAL5"] == {"ceiling": 80, "last": 40}
    # Each ceiling outlives a restart.
    again = monitor(wall, tmp_path)
    again.request(100)
    assert (wall.mons[3].level, wall.mons[5].level) == (60, 80)


def test_the_monitor_that_stopped_answering_is_named_and_the_other_goes_on(
    tmp_path: Path,
) -> None:
    wall = Wall({3: Mon(level=60), 5: Mon(level=80)})
    found = monitor(wall, tmp_path)
    wall.mons[5].answers = False
    assert found.request(50) is True  # one of them can still be asked
    assert wall.mons[3].level == 30
    assert found.status == ddc.UNANSWERED and found.usable
    assert [(one["bus"], one["status"]) for one in found.monitors] == [
        (3, "ok"), (5, "unanswered"),
    ]
    tried = len(wall.calls)
    found.request(25)
    assert wall.mons[3].level == 15
    # The deaf one: not a call more until the wait is over.
    assert [call for call in wall.calls[tried:] if "5" in call[:3]] == []


def test_power_is_left_alone_unless_the_setting_is_on(tmp_path: Path) -> None:
    """An update changes nothing: no D6 write, not even a look at what the
    monitor lists."""
    wall = Wall({3: Mon()})
    found = monitor(wall, tmp_path)
    found.power(False)
    found.power(True)
    found.request(100)
    assert wall.writes() == []
    assert not any("capabilities" in call for call in wall.calls)


def test_standby_and_wake_write_only_the_values_the_monitor_lists(tmp_path: Path) -> None:
    only_button = CAPS.replace("         04: DPM: Off, DPMS: Off\n", "")
    wall = Wall({3: Mon(), 5: Mon(caps=only_button)})
    found = monitor(wall, tmp_path, power=True)
    found.power(True)
    assert wall.writes() == []  # lit already: nothing to write
    assert [one["power"] for one in found.monitors] == ["ok", "unsupported"]
    found.power(False)
    found.power(False)
    assert wall.writes() == [["ddcutil", "--bus", "3", "--noverify", "setvcp", "D6", "4"]]
    assert wall.mons[3].power == 4 and wall.mons[5].power == 1
    # Asleep because it was asked to be: not read, not written, not a fault.
    calls = len(wall.calls)
    found.request(12)
    assert [call for call in wall.calls[calls:] if call[2] == "3"] == []
    assert found.monitors[0]["status"] == "ok"
    found.power(True)
    assert wall.writes("D6")[-1] == ["ddcutil", "--bus", "3", "--noverify", "setvcp", "D6", "1"]
    assert len(wall.writes("D6")) == 2 and wall.mons[3].power == 1
    # And the level asked for while it slept is worn now.
    assert wall.mons[3].level == 7


def test_a_monitor_deaf_in_standby_is_woken_by_the_signal_and_is_no_fault(
    tmp_path: Path,
) -> None:
    """Many monitors stop answering in standby. DPMS brings the signal back,
    the monitor wakes, and a later try of the D6 write finds it."""
    wall = Wall({3: Mon(deaf_asleep=True)})
    found = monitor(wall, tmp_path, power=True)
    found.power(True)
    found.power(False)
    assert wall.mons[3].power == 4
    assert found.status == ddc.OK
    wall.mons[3].deaf_wakes = 3  # hears the third try
    found.power(True)
    assert wall.mons[3].power == 1
    assert found.status == ddc.OK and found.monitors[0]["power"] == "ok"
    assert len(wall.writes("D6")) == 1 + 3


def test_a_monitor_that_does_not_come_back_is_said_and_never_sent_to_standby_again(
    tmp_path: Path,
) -> None:
    wall = Wall({3: Mon(deaf_asleep=True), 5: Mon()})
    found = monitor(wall, tmp_path, power=True)
    found.power(True)
    found.power(False)
    found.power(True)
    assert len(wall.writes("D6")) == 2 + 1 + len(ddc.WAKE_DELAYS_S) + 1
    assert found.status == ddc.UNANSWERED
    assert [(one["bus"], one["status"], one["power"]) for one in found.monitors] == [
        (3, "unanswered", "wake_failed"), (5, "ok", "ok"),
    ]
    # Somebody pressed its button. It is used again, but its power stays DPMS's.
    wall.mons[3].power = 1
    again = monitor(wall, tmp_path, power=True)
    assert again.monitors[0]["power"] == "wake_failed"
    before = len(wall.writes("D6"))
    again.power(True)
    again.power(False)
    assert [call[2] for call in wall.writes("D6")[before:]] == ["5"]
    again.power(True)
    # Switched off and on in the admin: one more chance.
    again.set_power_enabled(False)
    again.set_power_enabled(True)
    assert again.monitors[0]["power"] == "ok"


def test_a_monitor_left_asleep_is_woken_after_a_restart_and_when_the_setting_goes(
    tmp_path: Path,
) -> None:
    wall = Wall({3: Mon()})
    found = monitor(wall, tmp_path, power=True)
    found.power(True)
    found.power(False)
    assert wall.mons[3].power == 4
    # The agent restarts, and the setting has not arrived yet.
    again = monitor(wall, tmp_path)
    again.power(True)
    assert wall.mons[3].power == 1
    # Switched off in the admin while the screen sleeps: woken at once.
    again.set_power_enabled(True)
    again.power(False)
    assert wall.mons[3].power == 4
    again.set_power_enabled(False)
    assert wall.mons[3].power == 1
    again.power(False)
    assert wall.mons[3].power == 1


def test_power_writes_keep_the_gap_too(tmp_path: Path) -> None:
    import time

    stamps: list[float] = []
    wall = Wall({3: Mon()})

    def timed(argv, **kwargs):
        if "setvcp" in argv:
            stamps.append(time.monotonic())
        return wall(argv, **kwargs)

    found = monitor(wall, tmp_path, runner=timed, threaded=True, write_gap_s=0.3, power=True)
    try:
        def settle(power: int) -> None:
            end = time.monotonic() + 5
            while wall.mons[3].power != power and time.monotonic() < end:
                time.sleep(0.02)

        found.power(True)
        time.sleep(0.2)  # found, and its power modes read
        found.power(False)
        settle(4)
        found.power(True)
        settle(1)
        assert wall.mons[3].power == 1 and len(stamps) == 2
        assert stamps[1] - stamps[0] >= 0.29
    finally:
        found.close()


def test_the_controller_orders_dpms_and_the_cable(tmp_path: Path) -> None:
    """On the way down DPMS first, then D6 standby; on the way up D6 on is
    asked for first, then DPMS, then the level."""
    order: list[str] = []

    class Cable:
        usable = True
        status = "ok"
        monitors = None

        def power(self, on: bool) -> bool:
            order.append(f"d6 {'on' if on else 'standby'}")
            return True

        def request(self, _percent: int, ramp_ms: int = 0) -> bool:
            order.append("level")
            return True

        def set_power_enabled(self, enabled: bool) -> None:
            order.append(f"setting {enabled}")

        def close(self) -> None:
            pass

    def dpms(command, **_kwargs):
        order.append(f"dpms {command[-1]}")
        return Result(0, "")

    from hadash_agent.backlight import DpmsPair

    controller = BacklightController(
        None,
        dpms_command=DpmsPair(on=["power", "on"], off=["power", "off"], name="fake"),
        runner=dpms,
        state_reader=None,
        compositor_probe=lambda: "cage",
        ddc=Cable(),
    )
    controller.set_ddc_power(True)
    controller.set_power(False)
    controller.set_power(True)
    assert order == ["setting True", "dpms off", "d6 standby", "d6 on", "dpms on", "level"]
