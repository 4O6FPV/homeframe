"""#247: a level that follows the room is walked to, not jumped to.

The brightness directive's `ramp_ms` on a Pi or mini PC: small steps on a
backlight device, a few coarse ones on a monitor dimmed over its cable. The
manners the backlight learned from a display that was hurt by writes (#189)
hold under a walk too: no write that is not needed, a newer level ends a walk
on its way, and a write that fails or hangs ends it with no step after it.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from hadash_agent import ddc
from hadash_agent.backlight import (
    BacklightController,
    discover,
    ramp_levels,
    raw_brightness,
)
from tests.conftest import FakeRunner, make_backlight_sysfs
from tests.test_ddc import FakeBus, monitor


def _until(condition, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


class Recorder:
    """A sysfs writer that keeps what was written, and can fail or hang."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, int]] = []
        self.fail_at: set[int] = set()  # which brightness writes fail, counted from 1
        self.hang_at: int | None = None  # which brightness write the driver sits on
        self.entered, self.release = threading.Event(), threading.Event()
        self._levels = 0

    def __call__(self, path: Path, text: str) -> None:
        self.writes.append((path.name, int(text)))
        if path.name == "brightness":
            self._levels += 1
            if self._levels == self.hang_at:
                self.entered.set()
                self.release.wait(10)
            if self._levels in self.fail_at:
                raise TimeoutError(110, "Connection timed out")
        path.write_text(text)

    def levels(self) -> list[int]:
        return [value for name, value in self.writes if name == "brightness"]

    def forget(self) -> None:
        self.writes.clear()
        self._levels = 0


def _walked(controller: BacklightController) -> None:
    ramper = controller._ramper
    assert ramper is not None, "no walk was started"
    ramper.join(10)
    assert not ramper.is_alive()


def _controller(sysfs: Path, writer: Recorder, **over) -> BacklightController:
    settings = {"sysfs_write": writer, "ramp_step": 0.005}
    return BacklightController(discover(sysfs), **{**settings, **over})


# --- the steps ----------------------------------------------------------------


def test_the_steps_end_at_the_level_and_never_write_a_value_twice() -> None:
    down = ramp_levels(100, 70, 255, 30)
    assert down[-1] == 70 and len(down) == 30
    assert down == sorted(down, reverse=True)
    # No more steps than asked for.
    assert ramp_levels(100, 20, 255, 10)[-1] == 20
    assert len(ramp_levels(100, 20, 255, 10)) == 10
    # A driver that counts to 31: 60 percents are 19 raw levels, not 30 writes.
    coarse = ramp_levels(100, 40, 31, 30)
    raws = [raw_brightness(31, level) for level in coarse]
    assert coarse[-1] == 40
    assert raws == sorted(set(raws), reverse=True)
    assert raw_brightness(31, 100) not in raws
    # Out of range is brought in; no change is one step, the level itself.
    assert ramp_levels(150, 0, 255, 5)[-1] == 1
    assert ramp_levels(50, 50, 255, 5) == [50]


# --- a backlight device ---------------------------------------------------------


def test_a_followed_level_is_walked_to_in_small_steps(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer)
    try:
        assert controller.set_brightness(40) is True
        writer.forget()
        assert controller.set_brightness(70, ramp_ms=100) is True
        # The level the screen is going to is the level it reports.
        assert controller.brightness_percent == 70
        _walked(controller)
        levels = writer.levels()
        assert len(levels) > 5, "a walk, not a jump"
        assert levels == sorted(set(levels)), "upward, and no value twice"
        assert levels[-1] == raw_brightness(255, 70)
        assert (device / "brightness").read_text().strip() == str(raw_brightness(255, 70))
        # The power is not written at every step: once, with the last.
        assert [name for name, _ in writer.writes].count("bl_power") <= 1
    finally:
        controller.close()


def test_no_ramp_asked_is_one_write_as_before(sysfs: Path) -> None:
    make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer)
    try:
        controller.set_brightness(40)
        assert writer.levels() == [raw_brightness(255, 40)]
        assert controller._ramper is None
        # The same level again, with a ramp: nothing to walk, nothing written.
        writer.forget()
        controller.set_brightness(40, ramp_ms=3000)
        assert controller._ramper is None
        assert writer.writes == []
    finally:
        controller.close()


def test_a_newer_level_ends_a_walk_on_its_way(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    writer = Recorder()
    # 30 steps a second apart: the walk has hardly begun when the next level comes.
    controller = _controller(sysfs, writer, ramp_step=1.0)
    try:
        controller.set_brightness(10, ramp_ms=30_000)
        first = controller._ramper
        assert first is not None and first.is_alive()
        assert controller.set_brightness(90) is True
        first.join(5)
        assert not first.is_alive(), "the walk ended at once"
        assert (device / "brightness").read_text().strip() == str(raw_brightness(255, 90))
        written = len(writer.writes)
        time.sleep(0.1)
        assert len(writer.writes) == written, "and wrote nothing after the newer level"
    finally:
        controller.close()


def test_a_newer_ramp_starts_from_where_the_walk_had_got_to(sysfs: Path) -> None:
    make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer, ramp_step=0.02)
    planned: list[int] = []
    plan = controller._plan_ramp

    def spy(shown: int, percent: int, ramp_ms: int):
        planned.append(shown)
        return plan(shown, percent, ramp_ms)

    controller._plan_ramp = spy  # type: ignore[method-assign]
    try:
        # A long walk down, so it is still on its way when the next level
        # comes, however slow the machine.
        controller.set_brightness(20, ramp_ms=20_000)
        assert _until(lambda: len(writer.levels()) >= 2)
        controller.set_brightness(100, ramp_ms=200)
        _walked(controller)
        # What the newer walk was planned from: the level the old one had got
        # to, not the top it left from nor the 20% it was going to. How many of
        # its steps a slow machine gets to write is not this test's business.
        assert 20 < planned[-1] < 100, planned
        levels = writer.levels()
        assert levels[-1] == 255
        tail = levels[levels.index(min(levels)):]
        assert tail == sorted(tail), "from the lowest on, only up"
    finally:
        controller.close()


def test_a_power_change_ends_a_walk(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer, ramp_step=1.0)
    try:
        controller.set_brightness(10, ramp_ms=30_000)
        walk = controller._ramper
        controller.set_power(False)
        walk.join(5)
        assert not walk.is_alive()
        assert (device / "bl_power").read_text().strip() == "4"
        written = len(writer.writes)
        time.sleep(0.1)
        assert len(writer.writes) == written
        # The level is kept for the wake, and worn at once then.
        controller.set_power(True)
        assert (device / "brightness").read_text().strip() == str(raw_brightness(255, 10))
    finally:
        controller.close()


def test_a_level_for_a_screen_that_is_off_is_kept_not_walked(sysfs: Path) -> None:
    make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer)
    try:
        controller.set_power(False)
        writer.forget()
        assert controller.set_brightness(30, ramp_ms=3000) is True
        assert controller._ramper is None and writer.writes == []
        assert controller.brightness_percent == 30
    finally:
        controller.close()


def test_a_write_that_fails_ends_the_walk_and_is_not_stepped_past(
    sysfs: Path, tmp_path: Path
) -> None:
    """The third step times out (#189). No step follows it: the writer waits
    its usual wait and writes the level the walk was going to, once."""
    from hadash_agent.backlight import UNANSWERED_FILE, unanswered

    device = make_backlight_sysfs(sysfs)
    writer = Recorder()
    memory = tmp_path / UNANSWERED_FILE
    controller = _controller(sysfs, writer, retry_delays=(0.05,), memory=memory)
    try:
        controller.set_brightness(100)
        writer.forget()
        writer.fail_at = {3}
        controller.set_brightness(40, ramp_ms=150)
        _walked(controller)
        wanted = raw_brightness(255, 40)
        assert _until(lambda: (device / "brightness").read_text().strip() == str(wanted))
        time.sleep(0.15)
        levels = writer.levels()
        # Two steps, the one that failed, then the wanted level and no more.
        assert len(levels) == 4 and levels[3] == wanted
        assert levels[0] > levels[1] > levels[2] > wanted
        assert len(controller.write_errors) == 1
        # What a timed-out write always meant still holds.
        assert controller.unanswered is True
        assert unanswered(memory) == {device.name}
        # And such a display is not walked again: one write.
        writer.forget()
        controller.set_brightness(80, ramp_ms=150)
        assert controller._ramper is None or not controller._ramper.is_alive()
        assert writer.levels() == [raw_brightness(255, 80)]
    finally:
        controller.close()


def test_writes_that_keep_failing_under_a_walk_end_as_they_always_did(sysfs: Path) -> None:
    """Every write fails from the walk's second step on: the count of tries is
    the existing one (`UNRELIABLE_AFTER`), not one per step."""
    make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer, retry_delays=(0.01, 0.01, 0.01, 30.0))
    try:
        controller.set_brightness(100)
        writer.forget()
        writer.fail_at = set(range(2, 200))
        controller.set_brightness(20, ramp_ms=300)
        _walked(controller)
        assert _until(lambda: controller.unreliable)
        time.sleep(0.2)
        # One good step, three failed writes, then lit-and-full is asked for
        # once and waited on; nowhere near the walk's thirty steps.
        assert len(writer.levels()) == 5
        assert controller.is_on is True
    finally:
        controller.close()


def test_a_step_the_driver_sits_on_ends_the_walk(sysfs: Path) -> None:
    device = make_backlight_sysfs(sysfs)
    writer = Recorder()
    controller = _controller(sysfs, writer, write_deadline=0.05)
    try:
        controller.set_brightness(100)
        writer.forget()
        writer.hang_at = 2
        controller.set_brightness(40, ramp_ms=150)
        assert writer.entered.wait(5)
        _walked(controller)
        # The walk gave up while the driver still held its second step.
        assert len(writer.levels()) == 2
        writer.release.set()
        wanted = raw_brightness(255, 40)
        assert _until(lambda: (device / "brightness").read_text().strip() == str(wanted))
        time.sleep(0.1)
        # The step that came back, then the wanted level: one write, no walk.
        assert len(writer.levels()) == 3 and writer.levels()[-1] == wanted
    finally:
        writer.release.set()
        controller.close()


def test_a_backlight_left_alone_is_not_walked_either() -> None:
    controller = BacklightController(None, leave_lit=True)
    assert controller.set_brightness(30, ramp_ms=3000) is False
    assert controller._ramper is None


# --- a monitor over its cable ---------------------------------------------------


def test_a_monitor_is_walked_in_a_few_coarse_steps(tmp_path: Path) -> None:
    assert ddc.ramp_levels(60, 30, 3.0) == [50, 40]
    assert ddc.ramp_levels(30, 60, 3.0) == [40, 50]
    assert ddc.ramp_levels(60, 30, 30.0) == [50, 40], "never more than three writes"
    assert ddc.ramp_levels(60, 30, 1.5) == [], "no time for two writes: a jump"
    assert ddc.ramp_levels(60, 59, 3.0) == []

    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path)
    found.request(50, ramp_ms=3000)
    assert [int(call[-1]) for call in bus.writes] == [50, 40, 30]
    # No ramp asked: one write, as before. The level already there: none.
    found.request(100)
    found.request(100, ramp_ms=3000)
    assert [int(call[-1]) for call in bus.writes] == [50, 40, 30, 60]


def test_a_monitors_walk_ends_at_the_first_write_that_fails(tmp_path: Path) -> None:
    class DeafOnce(FakeBus):
        def __call__(self, argv, **kwargs):
            if "setvcp" in argv and len(self.writes) == 1:
                self.deaf_for = 1
            return super().__call__(argv, **kwargs)

    bus = DeafOnce(level=60)
    found = monitor(bus, tmp_path)
    found.request(50, ramp_ms=3000)
    # 50 went through, 40 did not: no 40 again, the wanted level next.
    assert [int(call[-1]) for call in bus.writes] == [50, 40, 30]
    assert bus.level == 30 and found.status == ddc.OK


def test_a_monitor_that_stops_answering_under_a_walk_is_left_alone(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path)
    bus.answers = False
    found.request(50, ramp_ms=3000)
    # The step that failed counts as the request's first try.
    assert len(bus.writes) == 1 + len(ddc.RETRY_DELAYS_S)
    assert found.status == ddc.UNANSWERED


def test_a_newer_level_ends_a_monitors_walk(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    found = monitor(bus, tmp_path, threaded=True)
    try:
        # Ten seconds between writes: only the first is made before the next level.
        found.request(50, ramp_ms=30_000)
        assert _until(lambda: len(bus.writes) == 1)
        found.request(100)
        assert _until(lambda: bus.level == 60)
        time.sleep(0.1)
        assert [int(call[-1]) for call in bus.writes] == [50, 60]
    finally:
        found.close()


def test_the_controller_passes_the_ramp_to_the_monitor(tmp_path: Path) -> None:
    bus = FakeBus(level=60)
    controller = BacklightController(
        None, runner=FakeRunner(), state_reader=None, ddc=monitor(bus, tmp_path)
    )
    assert controller.set_brightness(50, ramp_ms=3000) is True
    assert [int(call[-1]) for call in bus.writes] == [50, 40, 30]
    assert controller._ramper is None
