"""Touch as a wake source — FR-P-1/FR-P-2.

"a tap fires the touch entity" and "a touch turns it back on < 500ms".

Read from evdev directly rather than from the browser, for a reason that only
shows up on a dark panel: with the backlight off, the *first* tap must wake the
screen and go no further. If the browser were the wake source, that tap would
also land on whatever widget happened to be under the finger — you would walk up
to a dark bedroom panel, touch it to see the time, and unlock the front door.

So the agent watches the input device, and the first touch after a blackout is
swallowed. A tap on an already-lit screen passes through untouched.

The device file is read with plain `struct` unpacking rather than the `evdev`
package: one 24-byte struct against a stable kernel ABI is less to install and
less to break on a Pi that has no build toolchain.
"""

from __future__ import annotations

import glob
import os
import select
import struct
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

from hadash_agent.logging import get_logger

log = get_logger(__name__)

# struct input_event: two longs (time), then u16 type, u16 code, s32 value.
# 64-bit ARM and x86-64 both give 16 bytes of timeval, so the struct is 24.
_EVENT_FORMAT = "llHHi"
_EVENT_SIZE = struct.calcsize(_EVENT_FORMAT)

EV_KEY = 0x01
EV_ABS = 0x03
BTN_TOUCH = 0x14A
ABS_MT_TRACKING_ID = 0x39
ABS_MT_POSITION_X = 0x35


PROC_INPUT_DEVICES = "/proc/bus/input/devices"

# INPUT_PROP_DIRECT: "the device is a touchscreen", as opposed to a pointer.
# This is the kernel telling us directly, and it is the only signal that
# survives contact with real hardware — the kitchen panel's touchscreen is
# named "ILITEK ILITEK-TP" and sits at
# `/dev/input/by-path/platform-xhci-hcd.0-usb-0:1.2:1.0-event`, so neither its
# name nor its path contains "touch" anywhere.
INPUT_PROP_DIRECT = 1


def _bitmap_has(bitmap: str, bit: int) -> bool:
    """Test a bit in the kernel's space-separated bitmap format.

    Words are printed most-significant first, 64 bits each, so word `n` counted
    *from the right* covers bits `n*64 .. n*64+63`.
    """
    words = bitmap.split()
    index = bit // 64
    if index >= len(words):
        return False
    try:
        value = int(words[len(words) - 1 - index], 16)
    except ValueError:
        return False
    return bool(value >> (bit % 64) & 1)


def parse_input_devices(text: str) -> list[dict]:
    """Parse /proc/bus/input/devices into one record per device."""
    devices, current = [], {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if current:
                devices.append(current)
                current = {}
            continue
        if line.startswith("N: Name="):
            current["name"] = line.split("=", 1)[1].strip('"')
        elif line.startswith("S: Sysfs="):
            current["sysfs"] = line.split("=", 1)[1]
        elif line.startswith("H: Handlers="):
            current["handlers"] = line.split("=", 1)[1].split()
        elif line.startswith("B: "):
            key, _, value = line[3:].partition("=")
            current.setdefault("bits", {})[key] = value
    if current:
        devices.append(current)
    return devices


def is_touchscreen(device: dict) -> bool:
    """Whether a parsed device is a touchscreen, by capability not by name.

    Three signals, any of which is sufficient:

    - `INPUT_PROP_DIRECT` — the kernel saying so outright.
    - `BTN_TOUCH` in the key bitmap — single-touch panels.
    - `ABS_MT_POSITION_X` — multitouch protocol B.

    Checked against the real panel: this matches `ILITEK ILITEK-TP` (PROP=2)
    and correctly *rejects* the two sibling interfaces the same USB device
    exposes, "ILITEK-TP Mouse" and "ILITEK-TP Keyboard", which a name match
    would have picked up as well and made every tap fire three times.
    """
    bits = device.get("bits", {})
    if _bitmap_has(bits.get("PROP", ""), INPUT_PROP_DIRECT):
        return True
    if _bitmap_has(bits.get("KEY", ""), BTN_TOUCH):
        return True
    return _bitmap_has(bits.get("ABS", ""), ABS_MT_POSITION_X)


def link_of(sysfs: str | None) -> str:
    """How a device hangs off the computer, from its kernel path: `usb`,
    `i2c` (a DSI or ribbon-cable panel), or `other`."""
    path = sysfs or ""
    if "/usb" in path:
        return "usb"
    if "/i2c-" in path:
        return "i2c"
    return "other"


def list_touchscreens(
    watched: set[str],
    blocked: dict[str, str] | None = None,
    proc_devices: str = PROC_INPUT_DEVICES,
) -> list[dict]:
    """Every touchscreen the kernel lists, for the admin's Device page:
    its name, how it is connected, whether this agent listens to it for
    touch-wake (`watched`: event node names such as "event2"), and why the
    kiosk's guard keeps it from the window system, if it does (`blocked`:
    kernel name to reason). An unreadable table is an empty list."""
    try:
        table = Path(proc_devices).read_text()
    except OSError:
        return []
    found = []
    for device in parse_input_devices(table):
        if not is_touchscreen(device):
            continue
        name = (device.get("name") or "").strip()
        if not name:
            continue
        nodes = {h for h in device.get("handlers", []) if h.startswith("event")}
        found.append({
            "name": name[:80],
            "link": link_of(device.get("sysfs")),
            "watched": bool(nodes & watched),
            "blocked": (blocked or {}).get(name),
        })
    return found[:4]


def _event_node(device: dict) -> str | None:
    for handler in device.get("handlers", []):
        if handler.startswith("event"):
            return f"/dev/input/{handler}"
    return None


def _stable_name(node: str, by_path_glob: str) -> str:
    """Prefer the by-path symlink: `/dev/input/eventN` numbering is assignment
    order and moves the first time a USB device is added."""
    for link in sorted(glob.glob(by_path_glob)):
        try:
            if os.path.realpath(link) == os.path.realpath(node):
                return link
        except OSError:
            continue
    return node


def find_touch_devices(
    by_path_glob: str = "/dev/input/by-path/*event*",
    event_glob: str = "/dev/input/event*",
    proc_devices: str = PROC_INPUT_DEVICES,
    *,
    allow_fallback: bool = True,
) -> list[str]:
    """Every input device worth watching for a touch.

    Capability-based, with a permissive fallback. If the kernel's own device
    table is unreadable or names nothing touch-capable, watch every readable
    input device rather than none: `is_touch_down` already filters events down
    to BTN_TOUCH and multitouch tracking ids, so watching a keyboard costs one
    idle thread and produces nothing — while failing to watch the real
    touchscreen means the panel never wakes, which is the failure everybody
    notices and nobody can diagnose. Over-inclusion is cheap; under-inclusion
    is the bug.
    """
    try:
        table = Path(proc_devices).read_text()
    except OSError:
        table = ""

    matched = []
    for device in parse_input_devices(table):
        if not is_touchscreen(device):
            continue
        node = _event_node(device)
        if node and can_read(node):
            matched.append(_stable_name(node, by_path_glob))

    if matched:
        log.info("touch_devices", chosen=matched, mode="capability")
        return matched

    if not allow_fallback:
        return []

    readable = [node for node in sorted(glob.glob(event_glob)) if can_read(node)]
    if readable:
        log.warning(
            "touch_devices",
            chosen=readable,
            mode="fallback",
            hint="no device advertised touch capability; watching every readable "
            "input device. Pin screen.touch_devices in the config to narrow it.",
        )
        return readable
    return []


# Yielded by `read_events` when its poll window closes with no input. Not a
# kernel event — ev_type is unsigned on the wire, so -1 cannot collide — and
# `is_touch_down` ignores it. It exists because a blocking read hands the whole
# thread to the device: the desk panel's watcher fell back to the HDMI-CEC
# node, which is open, healthy, and says nothing, and the read sat there for
# hours while the real touchscreen was back under a new event number.
TICK = (-1, 0, 0)


def read_events(
    path: str | Path, tick_seconds: float | None = 15.0
) -> Iterator[tuple[int, int, int]]:
    """Yield (type, code, value) from an input device until it is closed.

    Waits with `select` rather than blocking in `read`, and yields TICK when
    `tick_seconds` passes with nothing to read — so the caller regularly gets
    control back even from a device that never speaks. A device that only
    errors or only goes quiet is already handled by the watcher; a device that
    does neither is the one that used to hold it captive forever.
    """
    with open(path, "rb", buffering=0) as handle:
        while True:
            if tick_seconds is not None:
                ready, _, _ = select.select([handle], [], [], tick_seconds)
                if not ready:
                    yield TICK
                    continue
            data = handle.read(_EVENT_SIZE)
            if not data or len(data) < _EVENT_SIZE:
                return
            _sec, _usec, ev_type, code, value = struct.unpack(_EVENT_FORMAT, data)
            yield ev_type, code, value


def is_touch_down(ev_type: int, code: int, value: int) -> bool:
    """Whether an event represents a finger arriving.

    Two encodings in the wild: single-touch panels send BTN_TOUCH=1, multitouch
    protocol B sends a tracking id other than -1. Both count, and matching only
    one of them is the classic reason a panel wakes on some hardware and not on
    other hardware that looks identical.
    """
    if ev_type == EV_KEY and code == BTN_TOUCH and value == 1:
        return True
    return ev_type == EV_ABS and code == ABS_MT_TRACKING_ID and value != -1


class TouchObserver(Protocol):
    """Something that wants every event a watcher reads (touchhealth.py)."""

    def attach(self, path: str | Path) -> None: ...

    def feed(self, ev_type: int, code: int, value: int) -> None: ...


class TouchWatcher:
    """Watches one input device and calls back on each touch-down.

    Runs in its own thread in production; the loop itself is synchronous and
    takes an injectable event source so it is testable without a device node.
    """

    def __init__(
        self,
        path: str | Path,
        on_touch: Callable[[], None],
        *,
        debounce_seconds: float = 0.25,
        clock: Callable[[], float] = time.monotonic,
        source: Callable[[str | Path], Iterator[tuple[int, int, int]]] = read_events,
        reconnect_seconds: float = 2.0,
        max_reconnect_seconds: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        rescan: Callable[[], list[str]] | None = None,
        rescan_capability: Callable[[], list[str]] | None = None,
        rescan_seconds: float = 60.0,
        is_touchscreen_path: Callable[[str | Path], bool] | None = None,
        observer: TouchObserver | None = None,
    ) -> None:
        self._path = path
        # Shown every event read here, to judge the device itself
        # (touchhealth.py): this loop only asks "did a finger arrive".
        self.observer = observer
        # Asked again when the device we were given has gone. A USB touchscreen
        # that re-enumerates can come back on a different port, and a watcher
        # that only ever retries its original path waits forever for a node
        # that is never coming back.
        self._rescan = rescan
        # Asked on a timer while the device is merely *silent*. The rescan
        # above runs only once a read has failed, and the desk panel proved a
        # read can simply never fail: after a USB controller reset the watcher
        # fell back to the HDMI-CEC node, the real touchscreen re-enumerated
        # three minutes later, and /proc/<pid>/fd still held only event0 hours
        # on — no error, so no relocation, so no touch ever reset the idle
        # clock and the panel slept mid-use on schedule. This scan asks for
        # capability-advertising devices only: a device the kernel vouches for
        # must win over fallback watching, and fallback-to-fallback churn is
        # not worth moving for.
        self._rescan_capability = rescan_capability
        self._rescan_seconds = rescan_seconds
        self._last_capability_look = clock()
        # Once the watcher is confirmed on a capability device there is
        # nothing better to move to, so the scan goes quiet until the device
        # is next lost — a healthy panel should not grep /proc once a minute
        # forever.
        self._capability_verified = False
        self._is_touchscreen = is_touchscreen_path
        self._on_touch = on_touch
        self._debounce = debounce_seconds
        self._clock = clock
        self._source = source
        self._reconnect = reconnect_seconds
        self._max_reconnect = max_reconnect_seconds
        self._sleep = sleep
        # None, not 0.0. Encoding "no touch yet" as time zero swallows the very
        # first tap whenever the clock reads below the debounce window — which
        # `time.monotonic()` does for the first quarter-second after boot, i.e.
        # exactly when someone is standing at the panel watching it come up.
        self._last: float | None = None
        self._stopped = False
        # Whether the device is open right now, as against configured. A panel
        # whose touchscreen has disconnected still has a watcher; what it does
        # not have is a way to be woken.
        self._connected = False

    def _relocate(self) -> None:
        if self._rescan is None:
            return
        try:
            candidates = self._rescan()
        except OSError:
            return
        if not candidates or str(self._path) in {str(c) for c in candidates}:
            return
        log.info("touch_device_moved", was=str(self._path), now=str(candidates[0]))
        self._path = candidates[0]

    def _capability_due(self) -> bool:
        """Is it time to look for a device that advertises touch?

        Throttled by the clock rather than counted in events, because the two
        devices this matters for sit at the extremes: a silent CEC node yields
        only ticks, a touchscreen mid-swipe yields hundreds of events a
        second, and both should cost one scan per interval.
        """
        if self._rescan_capability is None or self._capability_verified:
            return False
        now = self._clock()
        if now - self._last_capability_look < self._rescan_seconds:
            return False
        self._last_capability_look = now
        return True

    def _seek_capability(self) -> bool:
        """Move to a capability-advertising device if we are not on one.

        Returns whether the watcher must reopen on a new path. This is the
        half `_relocate` cannot cover: relocation runs after a failed read,
        and a fallback device that is open and silent never fails a read.
        """
        try:
            capable = self._rescan_capability()
        except OSError:
            return False
        if not capable:
            return False
        if str(self._path) in {str(c) for c in capable}:
            self._capability_verified = True
            return False
        log.info(
            "touch_device_upgraded",
            was=str(self._path),
            now=str(capable[0]),
            mode="capability",
        )
        self._capability_verified = True
        self._path = capable[0]
        return True

    @property
    def node(self) -> str | None:
        """The event node ("event2") this watcher has open, or None."""
        if not self._connected:
            return None
        return os.path.basename(os.path.realpath(os.fspath(self._path)))

    @property
    def connected(self) -> bool:
        """Is a device that can actually report a touch open right now?

        The path matters, not just the file handle. `find_touch_devices` falls
        back to watching *every* readable input device when nothing advertises
        touch capability, which is the right call for waking a panel — but those
        watchers open successfully against an HDMI jack and a power button, and
        reporting that as "a tap can wake this panel" is exactly the claim that
        left the kitchen panel dark and unresponsive until it was unplugged.
        """
        if not self._connected:
            return False
        if self._is_touchscreen is None:
            return True
        return bool(self._is_touchscreen(self._path))

    def stop(self) -> None:
        self._stopped = True

    def run(self) -> None:
        """Watch, and keep watching across a device that goes away.

        Observed on the kitchen panel: the USB touchscreen re-enumerated and
        the read failed with ENODEV. The old code logged it and returned — so
        the thread ended, and wake-on-touch was dead until someone restarted
        the agent. On a wall panel whose only input is touch, the symptom is
        walking up to a dark screen and tapping it to no effect, with nothing
        anywhere saying why.

        A clean end-of-stream is treated the same way: the device disappearing
        without an error is the same event as the device disappearing with one,
        and it used to exit even more quietly.
        """
        delay = self._reconnect
        while not self._stopped:
            moved = False
            try:
                for ev_type, code, value in self._source(self._path):
                    # The first event proves the open succeeded; opening is what
                    # `_source` does lazily, so there is no earlier point.
                    if not self._connected and self.observer is not None:
                        self.observer.attach(self._path)
                    self._connected = True
                    if self.observer is not None:
                        self.observer.feed(ev_type, code, value)
                    if self._stopped:
                        return
                    # A capability device appearing must win over fallback
                    # watching. The desk panel is why this cannot wait for an
                    # error: its watcher fell back to the HDMI-CEC node after
                    # a USB reset, and a blocking read on a device that is
                    # open, healthy, and silent never raises — so the OSError
                    # relocation below never ran while the re-enumerated
                    # touchscreen sat unwatched for hours. The default source
                    # ticks precisely so this check cannot be starved by a
                    # device that says nothing.
                    if self._capability_due() and self._seek_capability():
                        moved = True
                        break
                    if not is_touch_down(ev_type, code, value):
                        continue
                    now = self._clock()
                    # A single tap emits several events; without this the touch
                    # binary_sensor would flap and every tap would look like five.
                    if self._last is not None and now - self._last < self._debounce:
                        continue
                    self._last = now
                    self._on_touch()
                    # A read that produced events means the device is healthy,
                    # so the next disconnect starts its backoff from scratch
                    # rather than from wherever the last one ended up.
                    delay = self._reconnect
            except OSError as exc:
                self._connected = False
                self._capability_verified = False
                # A disconnected touchscreen must not take the agent down — the
                # screen switch still has to work from HA.
                log.warning(
                    "touch_device_lost",
                    path=str(self._path),
                    error=str(exc),
                    retry_in=delay,
                )
            else:
                self._connected = False
                if self._stopped:
                    return
                if moved:
                    # Straight back around to open the device we just found.
                    # This is an arrival, not a loss: it must not log as an
                    # ended device or pay the reconnect backoff.
                    continue
                self._capability_verified = False
                log.warning("touch_device_ended", path=str(self._path), retry_in=delay)

            if self._stopped:
                return
            # Look again before waiting: the device may have come back
            # somewhere else, and retrying a path that no longer exists is how
            # a panel ends up with no wake source at all.
            self._relocate()
            self._sleep(delay)
            # Backoff, because a device unplugged for the evening should not
            # produce one failed open per second in the journal all night.
            delay = min(self._max_reconnect, delay * 2)


def device_name(path: str | Path, proc_devices: str = PROC_INPUT_DEVICES) -> str | None:
    """The kernel's name for an input device node ("generic ft5x06 (82)")."""
    try:
        node = os.path.basename(os.path.realpath(os.fspath(path)))
        table = Path(proc_devices).read_text()
    except OSError:
        return None
    for device in parse_input_devices(table):
        if node in device.get("handlers", []):
            return device.get("name") or None
    return None


def can_read(path: str | Path) -> bool:
    return os.access(os.fspath(path), os.R_OK)
