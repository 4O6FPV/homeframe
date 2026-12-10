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
    assert json.loads((tmp_path / ddc.LEVEL_FILE).read_text()) == {"ceiling": 80, "last": 40}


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

