"""Is the touchscreen telling the truth (#222).

A clone DSI panel on a new kernel sent about twenty touches a second with
nobody near it, at positions far off the screen: taps did nothing, a random
tile opened now and then, and nothing anywhere said why. The fault is below
Homeframe (the panel or its driver), but the agent already reads every event
the touch watcher sees (touch.py), so it can say so.

Two faults, each judged over short windows:

- ``stream``: touch-downs arriving faster than a person keeps up, either at
  any position (`FAST_DOWNS_PER_SECOND`) or at the same one or two positions
  over and over (`STREAM_DOWNS_PER_SECOND` with `SAME_SHARE` of them alike).
- ``off_screen``: positions outside the range the device itself says its axes
  have (EVIOCGABS), by more than `OFF_SCREEN_MARGIN` of that range.

A fault is said after `RAISE_WINDOWS` windows in a row show it, and taken back
after `CLEAR_SECONDS` without it, so one odd burst raises nothing and a panel
that misbehaves in fits does not flap.

Cost: the watcher's thread is already woken for each event; this adds a few
integer comparisons to it and one clock read. There is no thread, timer or
poll of its own, and a silent touchscreen costs nothing.
"""

from __future__ import annotations

import os
import struct
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03
SYN_REPORT = 0
BTN_TOUCH = 0x14A
ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

STREAM = "stream"
OFF_SCREEN = "off_screen"

#: How long one window is. A window closes on the first event (or the
#: watcher's tick) after this long.
WINDOW_SECONDS = 5.0
#: Touch-downs a second, kept up for a whole window, that no person makes
#: wherever they land.
FAST_DOWNS_PER_SECOND = 12.0
#: Touch-downs a second that are a fault only when they repeat themselves:
#: a person can tap this fast, but not on the same exact points every time.
STREAM_DOWNS_PER_SECOND = 4.0
#: The share of a window's touch-downs at its two most common positions for
#: them to count as repeating (the reported panel alternated between two).
SAME_SHARE = 0.8
#: How far outside its axis range a position must be, as a share of the
#: range: a panel that reports one step past its edge is not broken.
OFF_SCREEN_MARGIN = 0.05
#: Off-screen positions in one window for the window to count.
OFF_SCREEN_MIN = 3
#: Windows in a row that must show a fault before it is said.
RAISE_WINDOWS = 2
#: Seconds without the fault before it is taken back.
CLEAR_SECONDS = 60.0

#: The pretend slot a single-touch device's ABS_X/ABS_Y are kept in.
_SINGLE = -1

Ranges = dict[int, tuple[int, int]]


@dataclass(frozen=True)
class Window:
    """What one window saw."""

    seconds: float
    #: Fingers arriving.
    downs: int = 0
    #: Of them, how many were at the window's two most common positions.
    same: int = 0
    #: Position reports (one per touched slot per frame).
    positions: int = 0
    #: Of them, how many were outside the device's own axis range.
    off: int = 0

    @property
    def downs_per_second(self) -> float:
        return self.downs / self.seconds if self.seconds > 0 else 0.0


def off_range(value: int | None, limits: tuple[int, int] | None) -> bool:
    """Whether a position is outside its axis, by more than the margin."""
    if value is None or limits is None:
        return False
    low, high = limits
    if high <= low:
        return False
    slack = (high - low) * OFF_SCREEN_MARGIN
    return value < low - slack or value > high + slack


def classify(window: Window) -> frozenset[str]:
    """The faults one window shows. Pure: the thresholds above are all of it."""
    found = set()
    rate = window.downs_per_second
    if window.downs:
        repeating = window.same / window.downs >= SAME_SHARE
        if rate >= FAST_DOWNS_PER_SECOND or (rate >= STREAM_DOWNS_PER_SECOND and repeating):
            found.add(STREAM)
    if window.off >= OFF_SCREEN_MIN:
        found.add(OFF_SCREEN)
    return frozenset(found)


class Latch:
    """One fault's hysteresis: slow to say, slower to take back."""

    def __init__(
        self, raise_windows: int = RAISE_WINDOWS, clear_seconds: float = CLEAR_SECONDS
    ) -> None:
        self._raise = raise_windows
        self._clear = clear_seconds
        self._seen = 0
        self._quiet = 0.0
        self.on = False

    def step(self, found: bool, seconds: float) -> bool:
        """Take one window's verdict (and how long the window was)."""
        if found:
            self._seen += 1
            self._quiet = 0.0
            if self._seen >= self._raise:
                self.on = True
        else:
            self._seen = 0
            self._quiet += seconds
            if self._quiet >= self._clear:
                self.on = False
        return self.on


class TouchTracker:
    """Turns raw (type, code, value) events into windows.

    Multitouch protocol B sends only what changed, so a finger that comes down
    where the last one in its slot lifted sends no position at all: the slot's
    last position is kept and is where that touch-down is counted. A touch-down
    whose position was never seen counts as a touch-down, never as a repeat.
    """

    def __init__(self, ranges: Ranges | None = None) -> None:
        self._ranges = ranges or {}
        self._slot = 0
        self._tracked = False  # the device speaks protocol B (tracking ids)
        self._at: dict[int, list[int | None]] = {}
        self._new: set[int] = set()
        self._moved: set[int] = set()
        self._downs = 0
        self._where: Counter[tuple[int | None, int | None]] = Counter()
        self._positions = 0
        self._off = 0

    def _set(self, slot: int, axis: int, value: int) -> None:
        self._at.setdefault(slot, [None, None])[axis] = value
        self._moved.add(slot)

    def feed(self, ev_type: int, code: int, value: int) -> None:
        if ev_type == EV_ABS:
            if code == ABS_MT_SLOT:
                self._slot = value
            elif code == ABS_MT_TRACKING_ID:
                self._tracked = True
                if value != -1:
                    self._new.add(self._slot)
                    self._moved.add(self._slot)
            elif code == ABS_MT_POSITION_X:
                self._set(self._slot, 0, value)
            elif code == ABS_MT_POSITION_Y:
                self._set(self._slot, 1, value)
            elif code == ABS_X:
                self._set(_SINGLE, 0, value)
            elif code == ABS_Y:
                self._set(_SINGLE, 1, value)
        elif ev_type == EV_KEY:
            if code == BTN_TOUCH and value == 1:
                self._new.add(_SINGLE)
                self._moved.add(_SINGLE)
        elif ev_type == EV_SYN and code == SYN_REPORT:
            self._frame()

    def _frame(self) -> None:
        # A protocol B device also sends BTN_TOUCH and ABS_X/Y for old
        # clients: the same finger twice. Its slots are the ones counted.
        single = not self._tracked
        for slot in self._moved:
            if (slot == _SINGLE) != single:
                continue
            x, y = self._at.get(slot, [None, None])
            if slot in self._new:
                self._downs += 1
                if x is not None and y is not None:
                    self._where[(x, y)] += 1
            if x is None and y is None:
                continue
            self._positions += 1
            x_axis, y_axis = (ABS_X, ABS_Y) if single else (ABS_MT_POSITION_X, ABS_MT_POSITION_Y)
            if off_range(x, self._ranges.get(x_axis)) or off_range(y, self._ranges.get(y_axis)):
                self._off += 1
        self._new.clear()
        self._moved.clear()

    def take(self, seconds: float) -> Window:
        """Close the window: what it saw, and a clean count for the next.
        Where each slot's finger is carries over."""
        window = Window(
            seconds=seconds,
            downs=self._downs,
            same=sum(count for _, count in self._where.most_common(2)),
            positions=self._positions,
            off=self._off,
        )
        self._downs = self._positions = self._off = 0
        self._where.clear()
        return window


def _eviocgabs(axis: int) -> int:
    # _IOR('E', 0x40 + axis, struct input_absinfo): six s32, read.
    return (2 << 30) | (24 << 16) | (ord("E") << 8) | (0x40 + axis)


def axis_ranges(path: str | Path) -> Ranges:
    """The device's own word on each position axis: `{axis: (min, max)}`.

    Empty when it cannot be asked (not readable, not an input device, an axis
    it does not have): off-screen is then not measured, never assumed.
    """
    import fcntl

    ranges: Ranges = {}
    try:
        fd = os.open(os.fspath(path), os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return ranges
    try:
        for axis in (ABS_X, ABS_Y, ABS_MT_POSITION_X, ABS_MT_POSITION_Y):
            try:
                raw = fcntl.ioctl(fd, _eviocgabs(axis), bytes(24))
            except OSError:
                continue
            _value, low, high, _fuzz, _flat, _res = struct.unpack("6i", raw)
            if high > low:
                ranges[axis] = (low, high)
    finally:
        os.close(fd)
    return ranges


class TouchHealth:
    """One touch device's verdict, fed by its watcher (touch.py `observer`)."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        read_ranges: Callable[[str | Path], Ranges] = axis_ranges,
    ) -> None:
        self._clock = clock
        self._read_ranges = read_ranges
        self._tracker = TouchTracker()
        self._latches = {STREAM: Latch(), OFF_SCREEN: Latch()}
        self._opened = clock()
        self.path: str | None = None
        #: Touch-downs a second in the last window that showed a fault.
        self.downs_per_second: float | None = None
        #: When a window last showed a fault (the clock's time), or when
        #: this began: `quiet_seconds` counts from it (touchguard.py).
        self._quiet_since = clock()

    def attach(self, path: str | Path) -> None:
        """The watcher opened a device. The verdict so far is kept: a panel
        that drops off its bus and comes back is the same panel."""
        self.path = str(path)
        self._tracker = TouchTracker(self._read_ranges(path))
        self._opened = self._clock()

    def feed(self, ev_type: int, code: int, value: int) -> None:
        """Every event the watcher reads, its silent ticks included (they are
        what closes a window on a device that has gone quiet)."""
        now = self._clock()
        if now - self._opened >= WINDOW_SECONDS:
            self._close(now)
        if ev_type >= 0:
            self._tracker.feed(ev_type, code, value)

    def _close(self, now: float) -> None:
        window = self._tracker.take(now - self._opened)
        self._opened = now
        found = classify(window)
        if found:
            self.downs_per_second = round(window.downs_per_second, 1)
            self._quiet_since = now
        for name, latch in self._latches.items():
            latch.step(name in found, window.seconds)

    @property
    def faults(self) -> list[str]:
        return sorted(name for name, latch in self._latches.items() if latch.on)

    @property
    def quiet_seconds(self) -> float:
        """How long since a window showed any fault (or since this began)."""
        return self._clock() - self._quiet_since
