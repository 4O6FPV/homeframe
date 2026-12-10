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

Power is not switched here: DDC's power feature (0xD6) leaves some monitors
unable to hear the command that would wake them, and a wall that is black is
broken. The output's power stays with backlight.py.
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

I2C_DEVICES = "/dev/i2c-*"

_DISPLAY = re.compile(r"^Display \d+")
_BUS = re.compile(r"/dev/i2c-(\d+)")
_VCP = re.compile(r"^VCP\s+10\s+C\s+(\d+)\s+(\d+)\s*$", re.MULTILINE)


def parse_detect(text: str) -> int | None:
    """The I2C bus of the first monitor `ddcutil detect --brief` calls a
    display (one that answers DDC/CI); "Invalid display" blocks, monitors
    that are connected and do not answer, are passed over."""
    for block in re.split(r"\n\s*\n", text):
        lines = block.strip().splitlines()
        if not lines or not _DISPLAY.match(lines[0].strip()):
            continue
        found = _BUS.search(block)
        if found:
            return int(found.group(1))
    return None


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


class DdcMonitor:
    """One monitor's brightness over DDC/CI. `request` never blocks."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        runner=subprocess.run,
        which: Callable[[str], str | None] | None = None,
        buses: Callable[[], tuple[int, int]] | None = None,
        retry_delays: tuple[float, ...] = RETRY_DELAYS_S,
        recheck_s: float = RECHECK_S,
        write_gap_s: float = WRITE_GAP_S,
        monotonic: Callable[[], float] = time.monotonic,
        threaded: bool = True,
    ) -> None:
        self._state_dir = state_dir
        self._runner = runner
        # Resolved here, not in the signature, so a test that patches the
        # module's own is patching the ones that run.
        self._which = which or _which
        self._buses = buses or _buses
        self._retry_delays = retry_delays
        self._recheck_s = recheck_s
        self._write_gap_s = write_gap_s
        self._wrote_at: float | None = None
        self._monotonic = monotonic
        self._threaded = threaded
        self._cond = threading.Condition()
        self._closed = False
        self._status: str | None = None  # None: still looking
        self._why: str | None = None
        self._bus: int | None = None
        self._maximum = 0
        self._ceiling = 0
        self._current: int | None = None  # the level the monitor is known to be at
        self._wanted: int | None = None  # percent; None: nothing asked yet
        self._ramp_s = 0.0  # how long the wanted level may take to get there
        self._served: int | None = None  # the last percent dealt with
        self._gave_up_at: float | None = None
        #: Every argv run, for the tests: a write is `setvcp`.
        self.calls: list[list[str]] = []
        if threaded:
            threading.Thread(target=self._work, name="ddc", daemon=True).start()
        else:
            self.detect()

    # --- state ------------------------------------------------------------

    @property
    def status(self) -> str | None:
        """One of `STATUSES`, or None while the monitor is still being looked
        for (the first seconds after the agent's start)."""
        return self._status

    @property
    def why(self) -> str | None:
        """The short reason behind `unavailable` or `unsupported`, for the log."""
        return self._why

    @property
    def usable(self) -> bool:
        return self._status == OK

    # --- control ----------------------------------------------------------

    def request(self, percent: int, ramp_ms: int = 0) -> bool:
        """Ask for `percent` (of the ceiling). Returns at once: whether this
        monitor can be asked at all, not whether the level is there yet.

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
            status = self._status
        if not self._threaded:
            self._serve()
            status = self._status
        return status in (None, OK)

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
                    while not self._closed and self._wanted == self._served:
                        self._cond.wait()
                    closed = self._closed
                # A level asked for just before the close (the screen being
                # let go of, lit and at its full level) still gets its try.
                self._serve()
                if closed:
                    return
        except Exception as exc:  # noqa: BLE001 - never the agent's problem
            log.error("ddc_worker_failed", error=str(exc))
            self._status = self._status if self._status in (UNSUPPORTED, UNAVAILABLE) else UNANSWERED

    def _pause(self, seconds: float, wanted: int | None = None) -> bool:
        """Wait before another try. False when the wait was cut short: the
        monitor was closed, or a different level is wanted now (different
        from `wanted`, when the caller says what it is serving)."""
        if not self._threaded:
            return not self._closed and wanted in (None, self._wanted)
        with self._cond:
            wanted = self._wanted if wanted is None else wanted
            end = self._monotonic() + seconds
            while not self._closed and self._wanted == wanted:
                left = end - self._monotonic()
                if left <= 0:
                    return True
                self._cond.wait(left)
            return False

    def detect(self) -> None:
        """Find the monitor and read its level. Reads only."""
        if self._which("ddcutil") is None:
            return self._cannot(UNAVAILABLE, "no_tool")
        there, open_to_us = self._buses()
        if there == 0:
            return self._cannot(UNAVAILABLE, "no_i2c_devices")
        if open_to_us == 0:
            return self._cannot(UNAVAILABLE, "no_i2c_access")
        found = self._run(["detect", "--brief"], DETECT_TIMEOUT_S)
        bus = parse_detect(found) if found is not None else None
        if bus is None:
            return self._cannot(UNSUPPORTED, "no_monitor_answers")
        level = self._read(bus)
        if level is None:
            return self._cannot(UNSUPPORTED, "no_brightness")
        now, maximum = level
        self._bus, self._maximum, self._current = bus, maximum, now
        self._ceiling = self._ceiling_for(now, maximum)
        self._status, self._why = OK, None
        log.info("ddc_monitor", bus=bus, reads=now, maximum=maximum, ceiling=self._ceiling)

    def _cannot(self, status: str, why: str) -> None:
        again = (self._status, self._why) == (status, why)
        self._status, self._why = status, why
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

    def _ceiling_for(self, now: int, maximum: int) -> int:
        """The level 100% means (the module's docstring)."""
        kept = self._kept()
        ceiling = kept.get("ceiling")
        last = kept.get("last")
        if not isinstance(ceiling, int) or not 0 < ceiling <= maximum or now != last:
            # Never kept, or the monitor is not where the agent left it:
            # somebody set it by hand, and that is the level they want.
            ceiling = now if now > 0 else maximum
        self._keep(ceiling, now)
        return ceiling

    def _serve(self) -> None:
        """Bring the monitor to the wanted percent, or give up on it."""
        with self._cond:
            percent = self._wanted
            ramp_s, self._ramp_s = self._ramp_s, 0.0
            self._served = percent
        if percent is None or (self._status != OK and not self._look_again()):
            return
        raw = raw_level(self._ceiling, percent)
        if raw == self._current:
            return
        tried = 0
        way = ramp_levels(self._current, raw, ramp_s) if self._current is not None else []
        for level in way:
            if not self._spaced(percent):
                return
            if not self._write(level):
                # The walk ends at the first write that failed. It was this
                # request's first try: the level it was going to waits as
                # long as any second try does.
                log.warning("ddc_ramp_stopped", bus=self._bus, at=level, to=raw)
                tried = 1
                break
            self._current = level
            self._keep(self._ceiling, level)
            if not self._pause(ramp_s / (len(way) + 1), percent):
                return  # closed, or a newer level is wanted: that one is served
        for attempt in range(tried, len(self._retry_delays) + 1):
            if attempt and not self._pause(self._retry_delays[attempt - 1]):
                return  # closed, or a newer level is wanted: that one is served
            if not self._spaced(percent):
                return
            if self._write(raw):
                self._current = raw
                self._keep(self._ceiling, raw)
                return
        self._status = UNANSWERED
        self._gave_up_at = self._monotonic()
        log.error(
            "ddc_unanswered",
            bus=self._bus,
            wanted=raw,
            hint="this monitor stopped answering over its cable (DDC/CI), so its "
            "brightness is left alone. It may be switched off at its own button.",
        )

    def _look_again(self) -> bool:
        """One more look at a monitor that is not in use, not more often than
        `recheck_s`, and only reads: a monitor that had stopped answering, or
        one that was never found (asleep at the agent's start, or the tool
        arrived since). True when it can be used now."""
        now = self._monotonic()
        if self._gave_up_at is not None and now - self._gave_up_at < self._recheck_s:
            return False
        self._gave_up_at = now
        if self._bus is None:
            self.detect()
            return self.usable
        level = self._read(self._bus)
        if level is None:
            return False
        self._current = level[0]
        self._status = OK
        log.info("ddc_answers_again", bus=self._bus, reads=level[0])
        return True

    # --- ddcutil ----------------------------------------------------------

    def _read(self, bus: int) -> tuple[int, int] | None:
        said = self._run(["--bus", str(bus), "--brief", "getvcp", BRIGHTNESS], CALL_TIMEOUT_S)
        return parse_level(said) if said is not None else None

    def _spaced(self, percent: int) -> bool:
        """Wait until a write may be made (`write_gap_s` after the last).
        False when the wait was cut short: closed, or a level other than
        `percent` is wanted now, and that one is served instead."""
        if self._wrote_at is None:
            return True
        left = self._wrote_at + self._write_gap_s - self._monotonic()
        if left <= 0 or self._pause(left, percent):
            return True
        # A close is no reason to drop the level being served (the screen is
        # let go of at its full level): it is written at once.
        return self._closed and self._wanted == percent

    def _write(self, raw: int) -> bool:
        self._wrote_at = self._monotonic()
        return self._run(
            ["--bus", str(self._bus), "setvcp", BRIGHTNESS, str(raw)], CALL_TIMEOUT_S
        ) is not None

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

    def _keep(self, ceiling: int, last: int) -> None:
        if self._state_dir is None:
            return
        path = self._state_dir / LEVEL_FILE
        try:
            temp = path.with_name(f".{path.name}.{os.getpid()}")
            temp.write_text(json.dumps({"ceiling": ceiling, "last": last}) + "\n")
            os.replace(temp, path)
        except OSError as exc:
            log.warning("ddc_level_not_kept", error=str(exc))
