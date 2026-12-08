"""Is the touchscreen telling the truth (touchhealth.py, #222).

The event sequences are made up, in the shape `libinput debug-events` showed
for the reported panel: one slot, a touch-down, one move, a lift, about every
70 ms, at two fixed positions far outside the panel's 800 x 480.
"""

from __future__ import annotations

from hadash_agent import touchhealth as th
from hadash_agent.touch import TICK, TouchWatcher
from hadash_agent.touchhealth import (
    ABS_MT_POSITION_X,
    ABS_MT_POSITION_Y,
    ABS_MT_SLOT,
    ABS_MT_TRACKING_ID,
    ABS_X,
    ABS_Y,
    BTN_TOUCH,
    EV_ABS,
    EV_KEY,
    EV_SYN,
    OFF_SCREEN,
    STREAM,
    SYN_REPORT,
    Latch,
    TouchHealth,
    TouchTracker,
    Window,
    classify,
)

RANGES = {ABS_MT_POSITION_X: (0, 799), ABS_MT_POSITION_Y: (0, 479), ABS_X: (0, 799), ABS_Y: (0, 479)}
SYN = (EV_SYN, SYN_REPORT, 0)


def tap(tracking_id: int, x: int, y: int, *, to: tuple[int, int] | None = None, slot: int = 0):
    """One finger down at (x, y), optionally one move, then up: protocol B."""
    events = [
        (EV_ABS, ABS_MT_SLOT, slot),
        (EV_ABS, ABS_MT_TRACKING_ID, tracking_id),
        (EV_ABS, ABS_MT_POSITION_X, x),
        (EV_ABS, ABS_MT_POSITION_Y, y),
        (EV_KEY, BTN_TOUCH, 1),
        (EV_ABS, ABS_X, x),
        (EV_ABS, ABS_Y, y),
        SYN,
    ]
    if to:
        events += [(EV_ABS, ABS_MT_POSITION_X, to[0]), (EV_ABS, ABS_MT_POSITION_Y, to[1]), SYN]
    return [*events, (EV_ABS, ABS_MT_TRACKING_ID, -1), (EV_KEY, BTN_TOUCH, 0), SYN]


def window_of(events, seconds: float = 5.0, ranges=RANGES) -> Window:
    tracker = TouchTracker(ranges)
    for event in events:
        tracker.feed(*event)
    return tracker.take(seconds)


def ghost(count: int):
    """The reported panel: down at one far-off point, a move to another, up."""
    events = []
    for index in range(count):
        events += tap(index, 352, -1826, to=(-3242, 32))
    return events


def person(count: int):
    """Somebody tapping about: on the screen, never twice on one exact point."""
    events = []
    for index in range(count):
        events += tap(index, 100 + 37 * (index % 17), 60 + 23 * (index % 13))
    return events


# --- one window ---------------------------------------------------------------


def test_the_reported_panel_is_both_a_stream_and_off_the_screen() -> None:
    window = window_of(ghost(100))
    assert window.downs == 100, "one per touch: the pointer emulation is not counted twice"
    assert window.same == 100
    assert window.off == window.positions == 200
    assert classify(window) == {STREAM, OFF_SCREEN}


def test_a_person_tapping_about_is_neither() -> None:
    # Five a second for a whole window is quick, and still a person.
    window = window_of(person(25))
    assert window.downs == 25 and window.off == 0
    assert classify(window) == frozenset()


def test_quick_taps_on_one_spot_are_a_stream_only_when_the_points_repeat() -> None:
    same = []
    for index in range(25):
        same += tap(index, 400, 240)
    assert classify(window_of(same)) == {STREAM}
    # The same pace with a finger's usual wander: not a fault.
    wander = []
    for index in range(25):
        wander += tap(index, 400 + index % 9, 240 - index % 7)
    assert classify(window_of(wander)) == frozenset()


def test_touches_faster_than_any_person_are_a_stream_wherever_they_land() -> None:
    assert classify(window_of(person(60))) == {STREAM}
    assert classify(window_of(person(59))) == frozenset()


def test_a_slow_repeat_is_not_a_stream() -> None:
    # Under four a second, the same point or not: a child on one button.
    events = []
    for index in range(19):
        events += tap(index, 400, 240)
    assert classify(window_of(events)) == frozenset()


def test_a_touch_down_where_the_last_one_lifted_sends_no_position() -> None:
    """Protocol B sends only what changed: the slot's last position is where
    the next touch-down is counted, on the screen or off it."""
    events = tap(1, 352, -1826)
    for index in range(2, 30):
        events += [(EV_ABS, ABS_MT_TRACKING_ID, index), SYN, (EV_ABS, ABS_MT_TRACKING_ID, -1), SYN]
    window = window_of(events)
    assert (window.downs, window.same, window.off) == (29, 29, 29)


def test_a_touch_down_never_given_a_position_is_not_called_a_repeat() -> None:
    events = []
    for index in range(30):
        events += [(EV_ABS, ABS_MT_TRACKING_ID, index), SYN, (EV_ABS, ABS_MT_TRACKING_ID, -1), SYN]
    window = window_of(events)
    assert (window.downs, window.same, window.positions) == (30, 0, 0)
    assert classify(window) == frozenset()


def test_one_step_past_the_edge_is_not_off_the_screen() -> None:
    events = []
    for index in range(10):
        events += tap(index, 800 + index % 3, 480)
    assert window_of(events).off == 0
    # More than a twentieth of the axis past it is.
    assert window_of(tap(1, 850, 240) * 3).off == 3


def test_a_few_off_screen_positions_are_enough_and_two_are_not() -> None:
    assert classify(window_of(tap(1, 5000, 240) * 3)) == {OFF_SCREEN}
    assert classify(window_of(tap(1, 5000, 240) * 2)) == frozenset()


def test_off_the_screen_is_not_measured_without_the_devices_ranges() -> None:
    window = window_of(ghost(100), ranges={})
    assert window.off == 0
    assert classify(window) == {STREAM}


def test_a_single_touch_panel_is_read_by_its_button_and_its_own_axes() -> None:
    events = []
    for index in range(25):
        events += [(EV_ABS, ABS_X, 9000), (EV_ABS, ABS_Y, 100), (EV_KEY, BTN_TOUCH, 1), SYN,
                   (EV_ABS, ABS_X, 20 + index), SYN, (EV_KEY, BTN_TOUCH, 0), SYN]
    window = window_of(events)
    assert (window.downs, window.same) == (25, 25)
    assert classify(window) == {STREAM, OFF_SCREEN}


def test_two_fingers_are_two_slots() -> None:
    events = [
        (EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, 1),
        (EV_ABS, ABS_MT_POSITION_X, 100), (EV_ABS, ABS_MT_POSITION_Y, 100),
        (EV_ABS, ABS_MT_SLOT, 1), (EV_ABS, ABS_MT_TRACKING_ID, 2),
        (EV_ABS, ABS_MT_POSITION_X, 300), (EV_ABS, ABS_MT_POSITION_Y, 9999),
        SYN,
    ]
    window = window_of(events)
    assert (window.downs, window.positions, window.off) == (2, 2, 1)


def test_taking_a_window_starts_the_count_again() -> None:
    tracker = TouchTracker(RANGES)
    for event in ghost(10):
        tracker.feed(*event)
    assert tracker.take(5.0).downs == 10
    assert tracker.take(5.0) == Window(seconds=5.0)


# --- hysteresis ---------------------------------------------------------------


def test_a_fault_is_said_after_two_windows_in_a_row() -> None:
    latch = Latch()
    assert latch.step(True, 5.0) is False
    assert latch.step(False, 5.0) is False
    assert latch.step(True, 5.0) is False, "the clean window between them started the count again"
    assert latch.step(True, 5.0) is True


def test_a_fault_is_taken_back_only_after_a_quiet_minute() -> None:
    latch = Latch()
    latch.step(True, 5.0)
    latch.step(True, 5.0)
    for _ in range(11):
        assert latch.step(False, 5.0) is True
    # One more fit inside the minute: the quiet starts over.
    assert latch.step(True, 5.0) is True
    for _ in range(11):
        assert latch.step(False, 5.0) is True
    assert latch.step(False, 5.0) is False


# --- one device, fed by its watcher ---------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def run_ghost(health: TouchHealth, clock: Clock, seconds: float) -> None:
    """Fourteen touches a second, each event at its own time."""
    index = 0
    end = clock.now + seconds
    while clock.now < end:
        for event in tap(index, 352, -1826, to=(-3242, 32)):
            health.feed(*event)
        index += 1
        clock.now += 0.07


def test_a_panel_touching_itself_is_flagged_within_a_quarter_minute_and_cleared_later() -> None:
    clock = Clock()
    health = TouchHealth(clock=clock, read_ranges=lambda _path: RANGES)
    health.attach("/dev/input/event5")
    assert health.faults == []

    run_ghost(health, clock, 6.0)
    assert health.faults == [], "one window is not enough"
    run_ghost(health, clock, 6.0)
    assert health.faults == [OFF_SCREEN, STREAM]
    assert 13.0 <= (health.downs_per_second or 0) <= 15.0

    # It stops. The watcher's silent ticks are what close the windows now.
    for _ in range(3):
        clock.now += 15.0
        health.feed(*TICK)
    assert health.faults == [OFF_SCREEN, STREAM], "45 quiet seconds: still said"
    clock.now += 15.0
    health.feed(*TICK)
    clock.now += 15.0
    health.feed(*TICK)
    assert health.faults == []


def test_a_person_using_the_screen_is_never_flagged() -> None:
    clock = Clock()
    health = TouchHealth(clock=clock, read_ranges=lambda _path: RANGES)
    health.attach("/dev/input/event5")
    for index in range(200):
        for event in tap(index, 50 + 31 * (index % 23), 40 + 19 * (index % 21)):
            health.feed(*event)
        clock.now += 0.3
    assert health.faults == []


def test_a_long_silence_does_not_water_down_the_burst_after_it() -> None:
    clock = Clock()
    health = TouchHealth(clock=clock, read_ranges=lambda _path: {})
    health.attach("/dev/input/event5")
    clock.now += 3600.0
    run_ghost(health, clock, 11.0)
    assert health.faults == [STREAM]


def test_the_verdict_outlives_the_device_dropping_off_and_coming_back() -> None:
    clock = Clock()
    health = TouchHealth(clock=clock, read_ranges=lambda _path: RANGES)
    health.attach("/dev/input/event5")
    run_ghost(health, clock, 12.0)
    health.attach("/dev/input/event6")
    assert health.path == "/dev/input/event6"
    assert health.faults == [OFF_SCREEN, STREAM]


def test_a_device_that_cannot_be_asked_has_no_ranges(tmp_path) -> None:
    # Not there, and there but not an input device: both are "not measured".
    assert th.axis_ranges(tmp_path / "missing") == {}
    plain = tmp_path / "event0"
    plain.write_bytes(b"")
    assert th.axis_ranges(plain) == {}


def test_the_ioctl_is_the_kernels_eviocgabs() -> None:
    # EVIOCGABS(ABS_MT_POSITION_X), as <linux/input.h> works it out.
    assert th._eviocgabs(ABS_MT_POSITION_X) == 0x80184575


def test_the_watcher_shows_its_observer_every_event_and_the_device_it_opened() -> None:
    seen: list = []

    class Observer:
        def attach(self, path) -> None:
            seen.append(("attach", str(path)))

        def feed(self, ev_type, code, value) -> None:
            seen.append((ev_type, code, value))

    def source(_path):
        yield TICK
        yield (EV_ABS, ABS_MT_TRACKING_ID, 7)
        yield SYN

    watcher = TouchWatcher(
        "/dev/input/event5",
        lambda: None,
        source=source,
        sleep=lambda _seconds: watcher.stop(),
        observer=Observer(),
    )
    watcher.run()
    assert seen == [("attach", "/dev/input/event5"), TICK, (EV_ABS, ABS_MT_TRACKING_ID, 7), SYN]
