"""A monitor's own brightness, set over its cable (DDC/CI) — #59.

An HDMI or DisplayPort monitor has no backlight device under
`/sys/class/backlight`: all the agent could do with one was cut the output's
power (backlight.py, DPMS), so a night "dim" changed nothing on it. Most
monitors do take their brightness over the cable, though: VCP feature 0x10 on
the display's I2C bus. `ddcutil` speaks it, and this module drives `ddcutil`.

The rules, which come from a display that was hurt by writes (#189):

- **Nothing blocks.** Every `ddcutil` call has a timeout and is made by one
  worker thread; the agent's start and its callers never wait for a monitor.
- **No needless write.** The level is read once, when the monitor is found,
  and a level that is already there is not written.
- **A monitor that stops answering is left alone.** One request gets a few
  tries (a monitor that has just woken needs a moment); when they all fail the
  monitor is called `unanswered`, said so in the report, and not written to
  again. A later request for a different level may look once more (a read,
  never a write, and not more often than `RECHECK_S`); so may one on a screen
  whose monitor was not found at the agent's start (it was asleep).
- **Writes are spaced.** Never two less than `WRITE_GAP_S` apart: a level
  asked for too soon waits, and a newer one that arrives meanwhile replaces it.
- **A screen without the tool is not a fault**: `unavailable`, and the agent
  carries on exactly as before.

**100% is the level the monitor was found at**, not the monitor's maximum. The
owner set that level on the monitor's own buttons; an update that pushed every
kitchen monitor to its full brightness would be a change nobody asked for, and
a write nobody needed. So the level found before the agent's first write is
the ceiling, kept in the agent's state directory, and every percent is a
percent of it. When the monitor is later found at a level the agent did not
write, somebody changed it by hand, and that becomes the ceiling.

**Every monitor that answers is driven** (#246), not only the first: a screen
with two monitors has both dimmed, each to the same percent of its own
ceiling, and each is reported, and given up on, by itself. Writes are spaced
per monitor.

**Power (VCP 0xD6) is opt-in** (#246; the screen's "Monitor standby" setting,
`set_power_enabled`). Without it nothing here touches a monitor's power and
the output's power is backlight.py's alone (DPMS), as before. With it, D6 is
an addition to DPMS, never instead of it:

- **Off**: DPMS off first (backlight.py, checked against the kernel), then
  D6 standby to each monitor. Whatever the cable does, the picture is gone by
  the path that was already proven; D6 then puts to sleep a monitor that DPMS
  leaves lit (a "no signal" card, a compositor that cannot cut the output).
- **On**: D6 on is asked for first, then DPMS on, which does not wait for
  it. A monitor that still listens in standby wakes at the D6 write; one that
  does not (many) wakes when the signal is back, and the D6 write, tried
  again after `WAKE_DELAYS_S`, then finds it awake.
- **Only values the monitor lists** in its capabilities are written: 01 for
  on, and the lightest sleep it has of 02 (standby), 03 (suspend), 04 (off).
  05 is never written: it is the power button, and a monitor switched off
  that way commonly needs the button to come back. A monitor that lists no
  01, or none of 02/03/04, keeps DPMS only.
- **A monitor in a standby this module asked for is not read or written**
  (but for the write that wakes it), so its silence is never "unanswered".
- **A monitor that did not answer after a wake** (every try of D6 on, and a
  read) is `unanswered` like any other, and is never sent to standby over
  the cable again (`wake_failed`, kept) until the setting is switched off
  and on: a wall that stays black is broken.
- D6 writes are not read back by ddcutil (`--noverify`): a monitor going to
  sleep does not answer the read, and some answer D6 reads with nonsense.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: What the report says of this screen's monitor (the server's `ddc`).
OK = "ok"  # found, and its brightness is set over the cable
UNSUPPORTED = "unsupported"  # no monitor answered DDC/CI, or not for brightness
UNAVAILABLE = "unavailable"  # this screen cannot ask: no ddcutil, no I2C access
UNANSWERED = "unanswered"  # it answered once and then stopped: left alone
STATUSES = (OK, UNSUPPORTED, UNAVAILABLE, UNANSWERED)

#: VCP feature 0x10: brightness (luminance).
BRIGHTNESS = "10"
#: `ddcutil detect` asks every I2C bus in turn; a bus with nothing on it
#: costs its own timeouts.
DETECT_TIMEOUT_S = 25.0
#: One read or one write (a write is read back by ddcutil itself).
CALL_TIMEOUT_S = 6.0
#: The waits before the further tries of one request. A monitor that has just
#: been woken does not answer for a few seconds.
RETRY_DELAYS_S = (2.0, 5.0, 10.0)
#: How soon a monitor that stopped answering may be looked at again.
RECHECK_S = 600.0
#: Where the ceiling and the last level written are kept (the agent's state
#: directory).
LEVEL_FILE = "ddc-level.json"

#: A level that is walked to (the brightness directive's `ramp_ms`, #247): a
#: write over the cable takes a good part of a second and monitors do not
#: like them close together, so a walk is this many writes at most, the last
#: one included, and never two less than `RAMP_GAP_S` apart.
RAMP_WRITES = 3
RAMP_GAP_S = 1.0
#: No two writes closer than this, whatever asks (#246). A level that follows
#: a Home Assistant entity can change every few seconds; the monitor is
#: written to at most this often, with the newest level asked for in the
#: meantime (the ones between are dropped, not queued).
WRITE_GAP_S = 2.0

#: VCP feature 0xD6: power mode (the module's docstring).
POWER = "D6"
POWER_ON = 1
#: The sleep values that may be written, the lightest first. Never 05.
STANDBY_VALUES = (2, 3, 4)
#: Reading a monitor's capabilities takes several exchanges.
CAPS_TIMEOUT_S = 20.0
#: The waits before the further tries of the write that wakes a monitor: one
#: that does not listen in standby answers only once the signal has woken it.
WAKE_DELAYS_S = (2.0, 5.0, 10.0, 20.0)
#: What the report says of one monitor's power over the cable.
POWER_OK = "ok"  # it lists on and a standby: D6 is written
POWER_UNSUPPORTED = "unsupported"  # it does not: DPMS only
POWER_WAKE_FAILED = "wake_failed"  # it did not answer after a wake: DPMS only

I2C_DEVICES = "/dev/i2c-*"

_DISPLAY = re.compile(r"^Display \d+")
_BUS = re.compile(r"/dev/i2c-(\d+)")
_VCP = re.compile(r"^VCP\s+10\s+C\s+(\d+)\s+(\d+)\s*$", re.MULTILINE)
_MONITOR = re.compile(r"^\s*Monitor:[ \t]*(.*)$", re.MULTILINE)
_CONNECTOR = re.compile(r"^\s*DRM[ _]connector:\s*(?:card\d+-)?(\S+)", re.MULTILINE)
_D6_RAW = re.compile(r"\bD6\s*\(([0-9A-Fa-f\s]+)\)")
_D6_FEATURE = re.compile(r"Feature:\s*D6\b", re.IGNORECASE)
_VALUES = re.compile(r"Values[^:]*:\s*((?:[0-9A-Fa-f]{2}\b\s*)+)")
_VALUE = re.compile(r"(?:0x)?([0-9A-Fa-f]{2}):")


@dataclass(frozen=True)
class Heard:
    """One monitor `ddcutil detect` calls a display."""

    bus: int
    #: `MFG:MODEL:SERIAL` as ddcutil gives it; kept on this screen only.
    ident: str = ""
    connector: str = ""

    @property
    def name(self) -> str:
        """Maker and model, without the serial number: what is reported."""
        return " ".join(part.strip() for part in self.ident.split(":")[:2] if part.strip())


def parse_displays(text: str) -> list[Heard]:
    """Every monitor `ddcutil detect --brief` calls a display (one that
    answers DDC/CI), in its order; "Invalid display" blocks, monitors that
    are connected and do not answer, are passed over."""
    heard: list[Heard] = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.strip().splitlines()
        if not lines or not _DISPLAY.match(lines[0].strip()):
            continue
        found = _BUS.search(block)
        if not found or any(one.bus == int(found.group(1)) for one in heard):
            continue
        ident = _MONITOR.search(block)
        connector = _CONNECTOR.search(block)
        heard.append(
            Heard(
                int(found.group(1)),
                ident.group(1).strip() if ident else "",
                connector.group(1) if connector else "",
            )
        )
    return heard


def parse_detect(text: str) -> int | None:
    """The I2C bus of the first monitor of `parse_displays`."""
    heard = parse_displays(text)
    return heard[0].bus if heard else None


def parse_power_values(text: str) -> frozenset[int]:
    """The values a monitor lists for VCP 0xD6 in `ddcutil capabilities`:
    from the capabilities string itself (`D6(01 04 05)`) where it is shown,
    and from the parsed feature (`Feature: D6 (Power mode)`, then its
    values on one line or one a line). Empty: no D6, or no values given."""
    values: set[int] = set()
    for found in _D6_RAW.finditer(text):
        values.update(int(one, 16) for one in found.group(1).split())
    inside = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Feature:"):
            inside = bool(_D6_FEATURE.match(line))
            continue
        if not inside:
            continue
        found = _VALUES.match(line)
        if found:
            values.update(int(one, 16) for one in found.group(1).split())
            continue
        found = _VALUE.match(line)
        if found:
            values.add(int(found.group(1), 16))
    return frozenset(values)


def standby_value(values: frozenset[int] | None) -> int | None:
    """The D6 value that puts this monitor to sleep, or None when its power
    is not switched over the cable: it must list on (01), to be woken, and
    one of `STANDBY_VALUES`."""
    if not values or POWER_ON not in values:
        return None
    return next((value for value in STANDBY_VALUES if value in values), None)


def parse_level(text: str) -> tuple[int, int] | None:
    """(now, maximum) from `ddcutil --brief getvcp 10`: `VCP 10 C 50 100`."""
    found = _VCP.search(text)
    if not found:
        return None
    now, maximum = int(found.group(1)), int(found.group(2))
    return (now, maximum) if maximum > 0 else None


def raw_level(ceiling: int, percent: int) -> int:
    """`percent` of the ceiling, and never 0 for a percent above 0 (a monitor
    at 0 can be unreadable)."""
    percent = max(0, min(100, int(percent)))
    if percent == 0:
        return 0
    return max(1, round(ceiling * percent / 100))


def ramp_levels(current: int, target: int, seconds: float) -> list[int]:
    """The raw levels to write on the way from `current` to `target` over
    `seconds`, `target` itself not among them. Empty when the level is
    jumped to: too short a time for two writes, or too small a change."""
    writes = min(RAMP_WRITES, int(seconds / RAMP_GAP_S), abs(target - current))
    if writes < 2:
        return []
    return [round(current + (target - current) * step / writes) for step in range(1, writes)]


def _which(name: str) -> str | None:
    return shutil.which(name)


def _buses(pattern: str = I2C_DEVICES) -> tuple[int, int]:
    """(I2C devices there are, how many of them this user may open)."""
    paths = glob.glob(pattern)
    return len(paths), sum(1 for path in paths if os.access(path, os.R_OK | os.W_OK))


@dataclass
class _Display:
    """One monitor that answered, and what is known of it."""

    bus: int
    key: str  # what its kept levels are filed under
    name: str = ""
    connector: str = ""
    status: str = OK  # OK or UNANSWERED
    maximum: int = 0
    ceiling: int = 0
    current: int | None = None  # the level it is known to be at
    wrote_at: float | None = None
    gave_up_at: float | None = None
    #: The D6 values it lists. None: not asked yet.
    power_values: frozenset[int] | None = None
    #: A standby was asked of it over the cable and it was not woken since.
    asleep: bool = False
    wake_failed: bool = False

    @property
    def label(self) -> str:
        return " ".join(part for part in (self.connector, self.name) if part) or f"bus {self.bus}"


class DdcMonitor:
    """The brightness, and when asked the power, of every monitor on this
    screen that answers DDC/CI. `request` and `power` never block."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        runner=subprocess.run,
        which: Callable[[str], str | None] | None = None,
        buses: Callable[[], tuple[int, int]] | None = None,
        retry_delays: tuple[float, ...] = RETRY_DELAYS_S,
        wake_delays: tuple[float, ...] = WAKE_DELAYS_S,
        recheck_s: float = RECHECK_S,
        write_gap_s: float = WRITE_GAP_S,
        monotonic: Callable[[], float] = time.monotonic,
        threaded: bool = True,
        power: bool = False,
    ) -> None:
        self._state_dir = state_dir
        self._runner = runner
        # Resolved here, not in the signature, so a test that patches the
        # module's own is patching the ones that run.
        self._which = which or _which
        self._buses = buses or _buses
        self._retry_delays = retry_delays
        self._wake_delays = wake_delays
        self._recheck_s = recheck_s
        self._write_gap_s = write_gap_s
        self._monotonic = monotonic
        self._threaded = threaded
        self._cond = threading.Condition()
        self._closed = False
        self._base: str | None = None  # None: still looking
        self._why: str | None = None
        self._displays: list[_Display] = []
        self._kept_monitors: dict = {}
        self._wanted: int | None = None  # percent; None: nothing asked yet
        self._lit: bool | None = None  # the screen's power; None: not said yet
        self._power = bool(power)  # whether D6 is written at all (opt-in)
        self._fresh = False  # the setting was just switched on
        self._ramp_s = 0.0  # how long the wanted level may take to get there
        #: The last (lit, percent, power setting) dealt with.
        self._served: tuple[bool | None, int | None, bool] = (None, None, self._power)
        self._gave_up_at: float | None = None
        self._looked_for: int | None = None  # the last percent that had its look
        #: Every argv run, for the tests: a write is `setvcp`.
        self.calls: list[list[str]] = []
        if threaded:
            threading.Thread(target=self._work, name="ddc", daemon=True).start()
        else:
            self.detect()

    # --- state ------------------------------------------------------------

    @property
    def status(self) -> str | None:
        """One of `STATUSES`, or None while the monitors are still being
        looked for (the first seconds after the agent's start). `unanswered`
        when any monitor stopped answering (`monitors` says which)."""
        displays = self._displays
        if displays:
            return UNANSWERED if any(d.status == UNANSWERED for d in displays) else OK
        return self._base

    @property
    def why(self) -> str | None:
        """The short reason behind `unavailable` or `unsupported`, for the log."""
        return self._why

    @property
    def usable(self) -> bool:
        """Whether any monitor's brightness is being set over its cable."""
        return any(d.status == OK for d in self._displays)

    @property
    def monitors(self) -> list[dict] | None:
        """Each monitor that answered, for the report: its bus, connector
        and name (no serial number), its status, and what its power over the
        cable is (None while the setting is off, or not known yet). None
        when there is none."""
        displays = self._displays
        if not displays:
            return None
        return [
            {
                "bus": d.bus,
                "connector": d.connector or None,
                "name": d.name or None,
                "status": d.status,
                "power": self._power_word(d),
            }
            for d in displays
        ]

    def _power_word(self, d: _Display) -> str | None:
        if not self._power:
            return None
        if d.wake_failed:
            return POWER_WAKE_FAILED
        if d.power_values is None:
            return None
        return POWER_OK if standby_value(d.power_values) is not None else POWER_UNSUPPORTED

    def _want(self) -> tuple[bool | None, int | None, bool]:
        return (self._lit, self._wanted, self._power)

    # --- control ----------------------------------------------------------

    def request(self, percent: int, ramp_ms: int = 0) -> bool:
        """Ask for `percent` (of each monitor's ceiling). Returns at once:
        whether any monitor can be asked at all, not whether the level is
        there yet.

        `ramp_ms`: the level is walked to in a few coarse steps over that
        long (`RAMP_WRITES`) instead of in one. A newer request ends the
        walk; a step that fails ends it too, and the level it was going to
        then gets the tries any request gets, after the usual wait."""
        try:
            ramp_s = max(0.0, min(float(ramp_ms), 30_000.0)) / 1000
        except (TypeError, ValueError):
            ramp_s = 0.0
        with self._cond:
            if self._closed:
                return False
            self._wanted = max(0, min(100, int(percent)))
            self._ramp_s = ramp_s
            self._cond.notify_all()
        return self._asked()

    def power(self, on: bool) -> bool:
        """Say whether the screen is lit. Returns at once. Nothing is written
        for it unless the power setting is on (`set_power_enabled`); then the
        monitors are sent to standby, or woken, over the cable as well (the
        module's docstring). Called before DPMS on, and after DPMS off."""
        with self._cond:
            if self._closed:
                return False
            self._lit = bool(on)
            self._cond.notify_all()
        return self._asked()

    def set_power_enabled(self, enabled: bool) -> None:
        """The screen's setting: whether D6 is written. Switched off, a
        monitor this module put to sleep is woken at once, whatever the
        screen is doing: its power is DPMS's alone again. Switched on, a
        monitor that once failed to wake gets another chance."""
        enabled = bool(enabled)
        with self._cond:
            if self._closed or enabled == self._power:
                return
            self._power = enabled
            self._fresh = enabled
            self._cond.notify_all()
        log.info("ddc_power_setting", on=enabled)
        self._asked()

    def _asked(self) -> bool:
        if not self._threaded:
            self._serve()
        return self.status is None or self.usable

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    # --- the worker -------------------------------------------------------

    def _work(self) -> None:
        try:
            self.detect()
            while True:
                with self._cond:
                    while not self._closed and self._want() == self._served:
                        self._cond.wait()
                    closed = self._closed
                # What was asked for just before the close (the screen being
                # let go of, lit and at its full level) still gets its try.
                self._serve()
                if closed:
                    return
        except Exception as exc:  # noqa: BLE001 - never the agent's problem
            log.error("ddc_worker_failed", error=str(exc))
            for d in self._displays:
                d.status = UNANSWERED

    def _pause(self, seconds: float, want: tuple) -> bool:
        """Wait before another try. False when the wait was cut short: the
        monitor was closed, or something other than `want` is wanted now
        (and that is served instead)."""
        if not self._threaded:
            return not self._closed and self._want() == want
        with self._cond:
            end = self._monotonic() + seconds
            while not self._closed and self._want() == want:
                left = end - self._monotonic()
                if left <= 0:
                    return True
                self._cond.wait(left)
            return False

    def detect(self) -> None:
        """Find the monitors and read their levels. Reads only."""
        if self._which("ddcutil") is None:
            return self._cannot(UNAVAILABLE, "no_tool")
        there, open_to_us = self._buses()
        if there == 0:
            return self._cannot(UNAVAILABLE, "no_i2c_devices")
        if open_to_us == 0:
            return self._cannot(UNAVAILABLE, "no_i2c_access")
        found = self._run(["detect", "--brief"], DETECT_TIMEOUT_S)
        heard = parse_displays(found) if found is not None else []
        if not heard:
            return self._cannot(UNSUPPORTED, "no_monitor_answers")
        kept = self._kept()
        monitors = kept.get("monitors")
        self._kept_monitors = dict(monitors) if isinstance(monitors, dict) else {}
        displays: list[_Display] = []
        for index, one in enumerate(heard):
            level = self._read(one.bus)
            if level is None:
                continue
            now, maximum = level
            key = one.ident or f"bus-{one.bus}"
            if any(d.key == key for d in displays):
                key = f"{key}#{one.bus}"  # two of one model with no serial
            entry = self._kept_monitors.get(key)
            if not isinstance(entry, dict):
                # What an agent before 0.7.27 kept was the first monitor's.
                entry = kept if index == 0 else {}
            d = _Display(one.bus, key, one.name, one.connector, maximum=maximum, current=now)
            d.ceiling = self._ceiling_for(now, maximum, entry)
            listed = entry.get("d6")
            if isinstance(listed, list) and all(isinstance(v, int) for v in listed):
                d.power_values = frozenset(listed)
            d.asleep = entry.get("asleep") is True
            d.wake_failed = entry.get("wake_failed") is True
            displays.append(d)
            log.info(
                "ddc_monitor", bus=d.bus, reads=now, maximum=maximum, ceiling=d.ceiling,
                monitor=d.label,
            )
        if not displays:
            return self._cannot(UNSUPPORTED, "no_brightness")
        self._displays = displays
        self._base, self._why = OK, None
        self._keep()

    def _cannot(self, status: str, why: str) -> None:
        again = (self._base, self._why) == (status, why)
        self._base, self._why = status, why
        self._gave_up_at = self._monotonic()
        if again:
            return
        log.info(
            "ddc_not_used",
            status=status,
            why=why,
            hint="this monitor's brightness is not set over its cable; "
            "the screen works as before",
        )

    @staticmethod
    def _ceiling_for(now: int, maximum: int, kept: dict) -> int:
        """The level 100% means (the module's docstring)."""
        ceiling = kept.get("ceiling")
        last = kept.get("last")
        if not isinstance(ceiling, int) or not 0 < ceiling <= maximum or now != last:
            # Never kept, or the monitor is not where the agent left it:
            # somebody set it by hand, and that is the level they want.
            ceiling = now if now > 0 else maximum
        return ceiling

    def _serve(self) -> None:
        """Bring the monitors to what is wanted, or give up on them."""
        with self._cond:
            want = self._want()
            ramp_s, self._ramp_s = self._ramp_s, 0.0
            fresh, self._fresh = self._fresh, False
            self._served = want
        lit, percent, power = want
        # A monitor that is not in use is looked at again only for a level
        # that has not had its look, as before: not at every wake.
        new_level = percent != self._looked_for
        if not self._displays and not (new_level and self._look_again()):
            return
        self._looked_for = percent
        if fresh:
            for d in self._displays:
                d.wake_failed = False
                if not d.power_values:
                    d.power_values = None
        if power and lit is not False:
            self._learn_power()
        if not self._serve_power(want):
            return
        if percent is not None:
            self._serve_level(want, percent, ramp_s, new_level)

    # --- power (D6) -------------------------------------------------------

    def _learn_power(self) -> None:
        """Ask each monitor, once, which D6 values it lists. A read."""
        learned = False
        for d in self._displays:
            if d.power_values is not None or d.status != OK or d.asleep:
                continue
            said = self._run(["--bus", str(d.bus), "capabilities"], CAPS_TIMEOUT_S)
            d.power_values = parse_power_values(said) if said is not None else frozenset()
            learned = True
            log.info(
                "ddc_power", bus=d.bus, monitor=d.label, lists=sorted(d.power_values),
                standby=standby_value(d.power_values),
                hint=None if standby_value(d.power_values) is not None else
                "this monitor does not list a power mode to switch to and from "
                "over its cable; its power stays with the output (DPMS)",
            )
        if learned:
            self._keep()

    def _serve_power(self, want: tuple) -> bool:
        """Standby or wake over the cable. False when cut short (closed, or
        something else is wanted now)."""
        lit, _percent, power = want
        if not power or lit is True:
            # Also with the setting off: nothing this module put to sleep
            # stays asleep.
            return self._wake(want)
        if lit is None:
            return True
        for d in self._displays:
            value = standby_value(d.power_values)
            if d.asleep or d.status != OK or d.wake_failed or value is None:
                continue
            if not self._spaced(d, want):
                return False
            # Kept before the write: an agent that stops here still knows
            # to wake it.
            d.asleep = True
            self._keep()
            took = self._write(d, POWER, value, verify=False)
            log.info("ddc_standby", bus=d.bus, monitor=d.label, value=value, taken=took)
        return True

    def _wake(self, want: tuple) -> bool:
        pending = [d for d in self._displays if d.asleep]
        if not pending:
            return True
        for d in list(pending):
            if POWER_ON not in (d.power_values or ()):
                d.asleep = False  # nothing that may be written
                pending.remove(d)
        for attempt in range(len(self._wake_delays) + 1):
            if not pending:
                break
            if attempt and not self._pause(self._wake_delays[attempt - 1], want):
                return False
            for d in list(pending):
                if not self._spaced(d, want):
                    return False
                if self._write(d, POWER, POWER_ON, verify=False):
                    d.asleep = False
                    pending.remove(d)
                    log.info("ddc_woken", bus=d.bus, monitor=d.label, tries=attempt + 1)
        for d in pending:
            d.asleep = False
            level = self._read(d.bus)
            if level is not None:
                # It takes no D6 write and yet answers: the signal woke it.
                d.current = level[0]
                log.info("ddc_woken", bus=d.bus, monitor=d.label, tries=0)
                continue
            d.status = UNANSWERED
            d.wake_failed = True
            d.gave_up_at = self._monotonic()
            log.error(
                "ddc_not_woken",
                bus=d.bus,
                monitor=d.label,
                hint="this monitor did not answer over its cable (DDC/CI) after it was "
                "woken from a standby asked for over the cable. If it is dark, press its "
                "power button. It is not sent to standby over the cable again until the "
                "screen's monitor standby setting is switched off and on.",
            )
        self._keep()
        return True

    # --- brightness (10) --------------------------------------------------

    def _serve_level(self, want: tuple, percent: int, ramp_s: float, new_level: bool) -> None:
        targets: list[tuple[_Display, int]] = []
        for d in self._displays:
            if d.asleep:
                continue  # in a standby asked for here: not read, not written
            if d.status != OK and not (new_level and self._look_again(d)):
                continue
            raw = raw_level(d.ceiling, percent)
            if raw != d.current:
                targets.append((d, raw))
        if not targets:
            return
        tried = 0
        ways = {
            d.bus: ramp_levels(d.current, raw, ramp_s) if d.current is not None else []
            for d, raw in targets
        }
        steps = max(len(way) for way in ways.values())
        walking = [d for d, _raw in targets]
        for step in range(steps):
            for d in list(walking):
                way = ways[d.bus]
                if step >= len(way):
                    continue
                if not self._spaced(d, want):
                    return
                if not self._write(d, BRIGHTNESS, way[step]):
                    # Its walk ends at the first write that failed. It was
                    # this request's first try: the level it was going to
                    # waits as long as any second try does.
                    log.warning("ddc_ramp_stopped", bus=d.bus, at=way[step], to=way[-1])
                    tried = 1
                    walking.remove(d)
                    continue
                d.current = way[step]
                self._keep()
            if not walking:
                break
            if not self._pause(ramp_s / (steps + 1), want):
                return  # closed, or something newer is wanted: that is served
        pending = list(targets)
        for attempt in range(tried, len(self._retry_delays) + 1):
            if attempt and not self._pause(self._retry_delays[attempt - 1], want):
                return  # closed, or something newer is wanted: that is served
            for d, raw in list(pending):
                if not self._spaced(d, want):
                    return
                if self._write(d, BRIGHTNESS, raw):
                    d.current = raw
                    pending.remove((d, raw))
                    self._keep()
            if not pending:
                return
        for d, raw in pending:
            d.status = UNANSWERED
            d.gave_up_at = self._monotonic()
            log.error(
                "ddc_unanswered",
                bus=d.bus,
                monitor=d.label,
                wanted=raw,
                hint="this monitor stopped answering over its cable (DDC/CI), so its "
                "brightness is left alone. It may be switched off at its own button.",
            )

    def _look_again(self, d: _Display | None = None) -> bool:
        """One more look at what is not in use, not more often than
        `recheck_s`, and only reads: a monitor that had stopped answering
        (`d`), or, with none known, all of them (asleep at the agent's
        start, or the tool arrived since). True when it can be used now."""
        now = self._monotonic()
        gave_up_at = self._gave_up_at if d is None else d.gave_up_at
        if gave_up_at is not None and now - gave_up_at < self._recheck_s:
            return False
        if d is None:
            self._gave_up_at = now
            self.detect()
            return self.usable
        d.gave_up_at = now
        level = self._read(d.bus)
        if level is None:
            return False
        d.current = level[0]
        d.status = OK
        log.info("ddc_answers_again", bus=d.bus, monitor=d.label, reads=level[0])
        return True

    # --- ddcutil ----------------------------------------------------------

    def _read(self, bus: int) -> tuple[int, int] | None:
        said = self._run(["--bus", str(bus), "--brief", "getvcp", BRIGHTNESS], CALL_TIMEOUT_S)
        return parse_level(said) if said is not None else None

    def _spaced(self, d: _Display, want: tuple) -> bool:
        """Wait until this monitor may be written to (`write_gap_s` after
        its last write, of either feature). False when the wait was cut
        short: closed, or something other than `want` is wanted now, and
        that is served instead."""
        if d.wrote_at is None:
            return True
        left = d.wrote_at + self._write_gap_s - self._monotonic()
        if left <= 0 or self._pause(left, want):
            return True
        # A close is no reason to drop what is being served (the screen is
        # let go of lit, at its full level): it is written at once.
        return self._closed and self._want() == want

    def _write(self, d: _Display, feature: str, value: int, verify: bool = True) -> bool:
        d.wrote_at = self._monotonic()
        args = ["--bus", str(d.bus), *([] if verify else ["--noverify"])]
        return self._run([*args, "setvcp", feature, str(value)], CALL_TIMEOUT_S) is not None

    def _run(self, args: list[str], timeout: float) -> str | None:
        """ddcutil's output, or None when it failed or took too long."""
        argv = ["ddcutil", *args]
        self.calls.append(argv)
        env = dict(os.environ)
        if self._state_dir is not None:
            # ddcutil keeps what it learns about a monitor; the agent's home
            # is read-only under its unit.
            env["XDG_CACHE_HOME"] = env["XDG_STATE_HOME"] = str(self._state_dir)
        try:
            done = self._runner(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=env,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.debug("ddc_call_failed", args=args, error=str(exc))
            return None
        if getattr(done, "returncode", 1) != 0:
            log.debug("ddc_call_nonzero", args=args, returncode=done.returncode)
            return None
        return done.stdout or ""

    # --- what is kept -----------------------------------------------------

    def _kept(self) -> dict:
        if self._state_dir is None:
            return {}
        try:
            kept = json.loads((self._state_dir / LEVEL_FILE).read_text())
        except (OSError, ValueError):
            return {}
        return kept if isinstance(kept, dict) else {}

    def _keep(self) -> None:
        """Each monitor's ceiling, the last level written, and what is known
        of its power. The first monitor's pair is also at the top, where an
        agent before 0.7.27 looks for it. A monitor that is not there now
        keeps its entry."""
        if self._state_dir is None or not self._displays:
            return
        for d in self._displays:
            entry: dict = {"ceiling": d.ceiling, "last": d.current}
            if d.power_values is not None:
                entry["d6"] = sorted(d.power_values)
            if d.asleep:
                entry["asleep"] = True
            if d.wake_failed:
                entry["wake_failed"] = True
            self._kept_monitors[d.key] = entry
        first = self._displays[0]
        kept = {"ceiling": first.ceiling, "last": first.current, "monitors": self._kept_monitors}
        path = self._state_dir / LEVEL_FILE
        try:
            temp = path.with_name(f".{path.name}.{os.getpid()}")
            temp.write_text(json.dumps(kept) + "\n")
            os.replace(temp, path)
        except OSError as exc:
            log.warning("ddc_level_not_kept", error=str(exc))
