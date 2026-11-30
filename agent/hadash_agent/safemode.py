"""Safe mode — the end of the recovery ladder, so a panel cannot loop forever.

The watchdog's ladder (kiosk.py) ends in a host reboot, capped at one per ten
minutes. On these Pis the thing that keeps needing it is the EGL wedge: the
compositor stops presenting and only a fresh GPU brings it back. A panel that
wedges again after every boot therefore reboots every ten minutes, all day,
and the counter that would notice lives in memory and starts from zero after
each of those reboots.

So the ledger is on disk. Three watchdog reboots inside two hours puts the
panel in safe mode:

  - the browser runs with GPU compositing off (`SAFE_FLAGS`) — slower, but it
    is the GPU path that wedges, and a panel that works slowly beats one that
    reboots all day;
  - one more reboot applies that, and from then on reboots are spaced at least
    `SAFE_REBOOT_GAP` apart;
  - the agent says so in every report (`safe_mode`), so the admin and the
    morning check-in name it instead of it being discovered on the wall.

Leaving is deliberate: an admin action (or deleting the ledger). Silently
dropping back to the GPU path is how the loop would start again.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

SAFE_FLAGS = ("--disable-gpu", "--disable-gpu-compositing")
WINDOW_SECONDS = 2 * 3600
LIMIT = 3
SAFE_REBOOT_GAP = 2 * 3600
# A stamp further in the future than this is from before the clock was set
# back (a Pi has no clock of its own: NTP, or no NTP, moves it), not a reboot
# that just happened.
FUTURE_SLACK = 60


class RecoveryLedger:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        self.reboots: list[float] = []
        self.safe_since: float | None = None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self.reboots = [float(t) for t in data.get("reboots", []) if isinstance(t, (int, float))]
            since = data.get("safe_since")
            self.safe_since = float(since) if isinstance(since, (int, float)) else None

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"reboots": self.reboots, "safe_since": self.safe_since}))
            tmp.replace(self.path)
        except OSError as exc:
            # A ledger that cannot be written cannot escalate; said, not fatal.
            log.error("recovery_ledger_write_failed", path=str(self.path), error=str(exc))

    @property
    def safe(self) -> bool:
        return self.safe_since is not None

    def may_reboot(self) -> bool:
        """In safe mode, reboots are spaced out rather than refused outright."""
        if not self.safe or not self.reboots:
            return True
        since = self._clock() - self.reboots[-1]
        # A last reboot "in the future" says the clock went back: held to it,
        # a safe-mode screen refused every reboot for as long as the jump.
        return since >= SAFE_REBOOT_GAP or since < -FUTURE_SLACK

    def note_reboot(self) -> bool:
        """Record a watchdog reboot. Returns True if this one enters safe mode."""
        now = self._clock()
        # Only reboots that are really recent: a stamp from the future (the
        # clock set back since) counted as recent for as long as the jump and
        # could tip a healthy screen into safe mode (resilience drill 2026-11-30).
        self.reboots = [
            t for t in self.reboots if -FUTURE_SLACK <= now - t < WINDOW_SECONDS
        ] + [now]
        entered = False
        if not self.safe and len(self.reboots) >= LIMIT:
            self.safe_since = now
            entered = True
            log.error(
                "safe_mode_entered",
                reboots=len(self.reboots),
                window_hours=WINDOW_SECONDS // 3600,
                hint="GPU compositing off from the next boot; reboots spaced "
                "two hours apart; clear it from the admin once fixed",
            )
        self._save()
        return entered

    def leave(self) -> None:
        if self.safe:
            log.warning("safe_mode_left")
        self.safe_since = None
        self.reboots = []
        self._save()


def with_safe_flags(served: list[str] | None) -> list[str]:
    """The served flags plus the safe ones, without duplicates."""
    flags = list(served or [])
    for flag in SAFE_FLAGS:
        if flag not in flags:
            flags.append(flag)
    return flags
