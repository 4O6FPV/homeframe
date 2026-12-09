"""The house's time zone, on a screen that was never told one.

A screen from a Homeframe image starts in UTC (the image cannot know where it
will hang), and nothing set it afterwards: the board's clock read UTC, a
"tomorrow at 4 AM" for tonight's 8 PM, and the night window and the nightly
system updates ran on UTC too. The server knows the house's zone (its own
`TZ`, or Home Assistant's), and now says so in every config and report reply
(`timezone`); this keeps three things in step with it:

1. **this process** (`TZ` and `tzset`), at once: the night window is local
   time (policy.py);
2. **the browser**: a `TZ=` line in the kiosk's environment file, which the
   kiosk unit already reads (flags.py owns the flags line of the same file).
   Chromium reads its zone when it starts, so the kiosk is restarted by the
   same rule as for new browser flags: at once when the agent has just
   started, otherwise when the screen next rests;
3. **the system** (`timedatectl set-timezone`), through root: the agent
   leaves `/run/hadash/timezone-request` and `hadash-timezone.path` starts
   hadash-helper `timezone`, which checks the name again. The system-update
   window and the journal are then the house's time as well. A screen updated
   over the air gets that unit at its next boot (hadash-helper
   `_add_missing_units`); 1 and 2 need nothing from root and work at once.

A name is used only when this machine has it (/usr/share/zoneinfo) and it is
shaped like one; anything else changes nothing. The same zone again is a
no-op: no write, no restart, no request. There is no per-screen zone: a
screen installed with `--timezone` follows the house like the others.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

from hadash_agent.flags import _rewrite
from hadash_agent.logging import get_logger

log = get_logger(__name__)

ZONEINFO = Path("/usr/share/zoneinfo")
REQUEST = Path("/run/hadash/timezone-request")
KEY = "TZ"
#: `Area/City`, `Area/Region/City`, `UTC`: letters, digits, `_`, `+`, `-`.
ZONE_SHAPE = re.compile(r"^[A-Za-z][A-Za-z0-9_+-]{0,31}(/[A-Za-z0-9][A-Za-z0-9_+-]{0,31}){0,2}\Z")


def valid_zone(name: object, zoneinfo: Path = ZONEINFO) -> bool:
    """A zone this machine knows by that exact name."""
    if not isinstance(name, str) or not ZONE_SHAPE.match(name):
        return False
    return (zoneinfo / name).is_file()


def system_zone(localtime: Path = Path("/etc/localtime"), zoneinfo: Path = ZONEINFO) -> str | None:
    """The zone the system is set to (what /etc/localtime links to), or None."""
    try:
        target = os.path.realpath(localtime)
        base = os.path.realpath(zoneinfo)
    except OSError:
        return None
    if not target.startswith(base + os.sep):
        return None
    return target[len(base) + 1 :] or None


def _set_process(zone: str) -> None:
    os.environ["TZ"] = zone
    time.tzset()


def read_env_zone(env_path: Path) -> str | None:
    """The kiosk env file's TZ ("" when it has none); None when unreadable."""
    try:
        lines = env_path.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith(f"{KEY}="):
            return line[len(KEY) + 1 :].strip().strip('"')
    return ""


def write_env_zone(env_path: Path, zone: str) -> bool:
    """Put `TZ=zone` in the kiosk env file, every other line kept."""
    try:
        original = env_path.read_text()
    except OSError:
        return False
    kept = [line for line in original.splitlines() if not line.startswith(f"{KEY}=")]
    kept.append(f"{KEY}={zone}")
    try:
        _rewrite(env_path, "\n".join(kept) + "\n")
    except OSError as exc:
        log.error("kiosk_zone_write_failed", path=str(env_path), error=str(exc))
        try:
            _rewrite(env_path, original)
        except OSError as again:
            log.error("kiosk_env_restore_failed", path=str(env_path), error=str(again))
        return False
    return True


class HouseZone:
    """Keeps this screen on the zone the server serves."""

    def __init__(
        self,
        *,
        env_path: Path | None,
        restart: Callable[[], bool],
        request: Path = REQUEST,
        zoneinfo: Path = ZONEINFO,
        current: Callable[[], str | None] = system_zone,
        set_process: Callable[[str], None] = _set_process,
    ) -> None:
        self._env_path = env_path
        self._restart = restart
        self._request = request
        self._zoneinfo = zoneinfo
        self._current = current
        self._set_process = set_process
        self._applied: str | None = None
        self._asked_root: str | None = None
        self._refused: str | None = None

    def apply(self, zone: object) -> str:
        """Bring this screen to `zone`. Returns what happened, for the tests
        and the log: "unchanged", "applied", or "invalid"."""
        if not valid_zone(zone, self._zoneinfo):
            if zone and zone != self._refused:
                self._refused = str(zone)[:64]
                log.warning("house_zone_unknown", zone=self._refused,
                            hint="not a time zone this screen has; nothing changed")
            return "invalid"
        assert isinstance(zone, str)  # valid_zone  # nosec B101
        changed = False
        if zone != self._applied:
            self._set_process(zone)
            self._applied = zone
        # The browser: only where an env file is (flags.py's rule).
        stale = self._env_path is not None and read_env_zone(self._env_path) not in (None, zone)
        if stale and write_env_zone(self._env_path, zone):
            changed = True
            log.warning("kiosk_zone_applied", zone=zone)
            if not self._restart():
                log.error("kiosk_zone_needs_restart",
                          hint="written; the browser shows it after its next start")
        # The system: asked of root once per zone, and only when it differs.
        if self._asked_root != zone and self._current() != zone:
            self._asked_root = zone
            if self._ask_root(zone):
                changed = True
        return "applied" if changed else "unchanged"

    def _ask_root(self, zone: str) -> bool:
        try:
            tmp = self._request.with_name(f".{self._request.name}.tmp")
            tmp.write_text(json.dumps({"zone": zone}))
            tmp.replace(self._request)
        except OSError as exc:
            # No /run/hadash (a dev checkout, an install from before the
            # helper): the browser and this process still follow the house.
            log.debug("house_zone_request_failed", error=str(exc))
            return False
        log.info("house_zone_requested", zone=zone)
        return True
