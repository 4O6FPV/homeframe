"""A kiosk whose labwc dies at every start runs under cage instead (#189).

New Pis run the kiosk under labwc, because labwc can really switch a screen
off (the unit's drop-in `20-hadash-kiosk-labwc.conf`). On one Pi labwc 0.20
was killed by SIGSEGV within a second of every start, forty times in two
minutes, and the screen showed the text console until somebody moved the
drop-in away by hand: under cage the board came up at once.

So the agent does that itself, and only that:

- **When:** the kiosk is in a crash loop (kiosk.py `crash_loop`: systemd's
  restart count growing, the browser never answering), it dies of a signal
  each time, `LOOKS` reports in a row, under the labwc drop-in, and labwc has
  not once had a browser answering in this boot. A Pi whose labwc worked
  this boot is never switched: whatever broke it then is something else.
- **How:** one small file in the agent's own state directory
  (`display/compositor-fallback`), which the drop-in's start line reads:
  there, it starts cage. The agent restarts nothing: systemd is already
  starting the kiosk again every few seconds. A drop-in from before this
  (it does not read the file) is left alone, and nothing is claimed.
- **Back to labwc:** when the agent or the labwc program has changed since
  (an update may have fixed it), at the agent's next start; or by hand:
  delete the file and restart the kiosk (`hadash-doctor` says so).

Under cage the screen cannot be powered off on a Pi whose only switch is the
compositor's (an HDMI screen on a Pi 5): its "off" is black pixels. That is
reported as it always was (`power_ok`), and is better than a text console.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent import __version__
from hadash_agent.logging import get_logger
from hadash_agent.restarts import boot_id

log = get_logger(__name__)

MARKER = "compositor-fallback"
WORKED = "labwc-worked"
LABWC_DROPIN = Path("/etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf")
LABWC = Path("/usr/bin/labwc")
#: Reports in a row that found the kiosk in a crash loop, killed by a signal.
#: Each one has seen the restart count grow since the one before.
LOOKS = 3
PREFIX = "kiosk-crashing:SIG"


def _program_stamp(path: Path) -> str:
    try:
        stat = path.stat()
    except OSError:
        return ""
    return f"{stat.st_size}:{stat.st_mtime_ns}"


class Fallback:
    def __init__(
        self,
        state_dir: Path,
        *,
        dropin: Path = LABWC_DROPIN,
        labwc: Path = LABWC,
        boot: Callable[[], str | None] = boot_id,
        version: str = __version__,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.dir = Path(state_dir) / "display"
        self._dropin = dropin
        self._labwc = labwc
        self._boot = boot
        self._version = version
        self._clock = clock
        self._looks = 0
        self._worked_noted = False

    @property
    def marker(self) -> Path:
        return self.dir / MARKER

    def active(self) -> dict[str, Any] | None:
        """What the fallback file says, when the kiosk is told to use cage."""
        try:
            data = json.loads(self.marker.read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _reads_marker(self) -> bool:
        """Whether this Pi's labwc drop-in is one that reads the file."""
        try:
            return MARKER in self._dropin.read_text()
        except OSError:
            return False

    def expire(self) -> bool:
        """At the agent's start: labwc gets another try when the agent or the
        labwc program has changed since the fallback. True when it does."""
        was = self.active()
        if was is None:
            return False
        if was.get("agent") == self._version and was.get("labwc") == _program_stamp(self._labwc):
            return False
        try:
            self.marker.unlink()
        except OSError as exc:
            log.warning("compositor_fallback_not_cleared", error=str(exc))
            return False
        log.warning(
            "compositor_fallback_cleared",
            hint="the agent or labwc changed since labwc kept crashing: the kiosk "
            "starts under labwc again at its next start",
        )
        return True

    def note_working(self, compositor: str | None) -> None:
        """The browser answers: under labwc, that is labwc working this boot."""
        self._looks = 0
        if compositor != "labwc" or self._worked_noted:
            return
        self._worked_noted = True
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / WORKED).write_text(self._boot() or "")
        except OSError as exc:
            log.debug("labwc_worked_not_kept", error=str(exc))

    def _worked_this_boot(self) -> bool:
        if self._worked_noted:
            return True
        boot = self._boot()
        try:
            return bool(boot) and (self.dir / WORKED).read_text().strip() == boot
        except OSError:
            return False

    def consider(self, crashing: str | None) -> dict[str, Any] | None:
        """One report's verdict on the kiosk (`crash_loop`'s answer, or None).
        Returns what was written when this call switched the kiosk to cage."""
        if not crashing or not crashing.startswith(PREFIX):
            self._looks = 0
            return None
        self._looks += 1
        if self._looks < LOOKS:
            return None
        self._looks = 0
        if self.active() is not None or not self._reads_marker() or self._worked_this_boot():
            return None
        signal_name = crashing.partition(":")[2]
        record = {
            "compositor": "cage",
            "why": f"labwc was killed by {signal_name} at every start",
            "signal": signal_name,
            "agent": self._version,
            "labwc": _program_stamp(self._labwc),
            "at": int(self._clock()),
        }
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f".{MARKER}.tmp"
            tmp.write_text(json.dumps(record) + "\n")
            os.replace(tmp, self.marker)
        except OSError as exc:
            log.error("compositor_fallback_not_written", error=str(exc))
            return None
        log.error(
            "compositor_fallback",
            to="cage",
            why=record["why"],
            hint="the kiosk starts under cage from its next start (systemd is "
            "already restarting it). labwc is tried again after an update of the "
            f"agent or of labwc, or by hand: delete {self.marker} and restart "
            "hadash-kiosk.",
        )
        return record
