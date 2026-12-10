"""The house's time zone, on a screen that was never told one.

A screen from a Homeframe image starts in UTC (the image cannot know where it
will hang), and nothing set it afterwards: the board's clock read UTC, a
"tomorrow at 4 AM" for tonight's 8 PM, and the night window and the nightly
system updates ran on UTC too. The server knows the house's zone (its own
`TZ`, or Home Assistant's), and now says so in every config and report reply
(`timezone`); this keeps three things in step with it:

1. **this process** (`TZ` and `tzset`), at once: the night window is local
   time (policy.py);
2. **the system** (`timedatectl set-timezone`), through root: the agent
   leaves `/run/hadash/timezone-request` and `hadash-timezone.path` starts
   hadash-helper `timezone`, which checks the name again. The system-update
   window and the journal are then the house's time as well, and so is a
   browser that is running: Chromium watches the system's zone and follows
   it on the page that is up, with no restart (measured on a mini PC from the
   setup stick, #231). A screen updated over the air gets that unit at its
   next boot (hadash-helper `_add_missing_units`);
3. **the browser**, when it does not follow the system: a `TZ=` line in the
   kiosk's environment file, which the kiosk unit already reads (flags.py
   owns the flags line of the same file). A browser reads that line only
   when it starts, so it is restarted, by the same rule as for new browser
   flags: at once when the agent has just started, otherwise when the screen
   next rests. This is the way for a screen whose root cannot be asked yet
   (the unit arrives at the next boot). A browser started with the line
   keeps to it and no longer follows the system, so the line is written only
   when it is needed, and kept right once it is there.

Whether the browser needs the line and the restart is not assumed, it is
asked: the page itself says which zone it is in (`on_zone`: kiosk.py
`ask_page` with `ZONE_EXPRESSION`, read by `page_on_zone`). Already the
house's (root set the system and the browser followed): nothing more.
Another zone: the line, and one restart for that zone, not a second one, so
a browser that will not take it cannot bounce the wall. The page is compared
by what its clock does (its offsets from UTC in January and July), not only
by name: a browser answers `America/Los_Angeles` for a house on `US/Pacific`.
The first version wrote the line, restarted and believed it; nothing looked
at the glass (#231).

A name is used only when this machine has it (/usr/share/zoneinfo) and it is
shaped like one; anything else changes nothing. The same zone again is a
no-op: no write, no restart, no request. There is no per-screen zone: a
screen installed with `--timezone` follows the house like the others.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import time
import zoneinfo as tzdb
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


#: Where the mains is 60 Hz, by time zone (#242): the Americas and the other
#: 60 Hz places. A zone that is not here is 50 Hz, as most of the world is.
_HZ60_PREFIXES = ("America/", "US/", "Canada/")
_HZ60_ZONES = frozenset({
    "Pacific/Honolulu", "Pacific/Guam", "Pacific/Saipan", "Pacific/Pago_Pago",
    "Pacific/Palau", "Pacific/Majuro", "Pacific/Kwajalein", "Pacific/Pohnpei",
    "Pacific/Chuuk", "Pacific/Kosrae", "Atlantic/Bermuda", "Asia/Seoul",
    "Asia/Taipei", "Asia/Manila", "Asia/Riyadh", "Africa/Monrovia",
    "Mexico/General", "Brazil/East", "Cuba", "Jamaica", "Navajo",
})
#: Inside the Americas, the 50 Hz ones (the southern cone).
_HZ50_ZONES = frozenset({
    "America/Santiago", "America/Punta_Arenas", "America/Asuncion",
    "America/Montevideo", "America/Buenos_Aires",
})


def mains_hz(zone: object) -> int | None:
    """The mains frequency of the house's region, from its time zone: 60 for
    the Americas and the other 60 Hz places, 50 elsewhere. None: no zone."""
    if not isinstance(zone, str) or not zone.strip():
        return None
    name = zone.strip()
    if name.startswith("America/Argentina/") or name in _HZ50_ZONES:
        return 50
    return 60 if name.startswith(_HZ60_PREFIXES) or name in _HZ60_ZONES else 50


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


#: Asked of the page (kiosk.py `ask_page`): the zone its clock runs on, and
#: that clock's offsets from UTC, in minutes east, at noon on January 1 and
#: July 1 of this year.
ZONE_EXPRESSION = (
    "(()=>{const y=new Date().getFullYear();return JSON.stringify({"
    "zone:Intl.DateTimeFormat().resolvedOptions().timeZone,year:y,"
    "jan:-new Date(y,0,1,12).getTimezoneOffset(),"
    "jul:-new Date(y,6,1,12).getTimezoneOffset()})})()"
)


def page_on_zone(said: object, zone: str, zoneinfo: Path = ZONEINFO) -> bool | None:
    """Whether a page that answered `said` to ZONE_EXPRESSION keeps `zone`'s
    time; None when that cannot be told (no answer, or no rules for `zone`
    on this machine)."""
    if not isinstance(said, dict):
        return None
    if said.get("zone") == zone:
        return True
    try:
        year = int(said["year"])
        page = (int(said["jan"]), int(said["jul"]))
        with open(zoneinfo / zone, "rb") as handle:
            rules = tzdb.ZoneInfo.from_file(handle)
        ours = tuple(
            int(datetime.datetime(year, month, 1, 12, tzinfo=rules).utcoffset().total_seconds() // 60)
            for month in (1, 7)
        )
    except Exception:  # noqa: BLE001 - an answer or a rules file that cannot be read
        return None
    return page == ours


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

    #: How long a running browser is given to follow the system's zone once
    #: root has been asked, before a restart is decided on. Root's unit and
    #: Chromium's own watch take about a second together.
    FOLLOW_SECONDS = 6.0
    #: A restart that could not be asked for (the screen started less than
    #: ten minutes ago and has spent its one quick restart) is tried again
    #: after this long.
    RETRY_SECONDS = 600.0

    def __init__(
        self,
        *,
        env_path: Path | None,
        restart: Callable[[], bool],
        request: Path = REQUEST,
        zoneinfo: Path = ZONEINFO,
        current: Callable[[], str | None] = system_zone,
        set_process: Callable[[str], None] = _set_process,
        on_zone: Callable[[str], bool | None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._env_path = env_path
        self._restart = restart
        self._request = request
        self._zoneinfo = zoneinfo
        self._current = current
        self._set_process = set_process
        #: Whether the page that is up keeps this zone's time; None when it
        #: cannot be asked. Without one (an agent with no browser to ask) the
        #: first rule stands: a new line is a restart.
        self._on_zone = on_zone
        self._sleep = sleep
        self._clock = clock
        self._applied: str | None = None
        self._asked_root: str | None = None
        self._refused: str | None = None
        self._restarted_for: str | None = None
        self._restart_failed_at: float | None = None
        self._said_wrong: str | None = None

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
        # The system: asked of root once per zone, and only when it differs.
        # First, and waited for: a running browser follows the system's zone.
        asked = False
        if self._asked_root != zone and self._current() != zone:
            self._asked_root = zone
            asked = self._ask_root(zone)
            changed = changed or asked
        if self._settle_browser(zone, asked=asked):
            changed = True
        return "applied" if changed else "unchanged"

    def _page_right(self, zone: str, *, asked: bool) -> bool | None:
        """Whether the page keeps `zone`'s time: None when it cannot be asked.
        Root, just asked, gets a moment first, and the browser one to follow."""
        if self._on_zone is None:
            return None
        right = self._on_zone(zone)
        # By the clock, not by the count: a page that is slow to answer must
        # not stretch this past the moment it is meant to be.
        until = self._clock() + self.FOLLOW_SECONDS
        while asked and not right and self._clock() < until:
            if right is None and self._current() == zone:
                break  # the system is right and no browser is up to follow it
            self._sleep(0.5)
            right = self._on_zone(zone)
        return right

    def _settle_browser(self, zone: str, *, asked: bool) -> bool:
        """The browser's line and its restart, where they are needed; whether
        anything was written or asked for."""
        # Only where an env file is (flags.py's rule).
        line = read_env_zone(self._env_path) if self._env_path is not None else None
        if line is None:
            return False
        right = self._page_right(zone, asked=asked)
        if line == zone:
            needs_line = False
        elif line or self._on_zone is None:
            # Another zone's line (the next start would be wrong), or nothing
            # to ask the page with: the first rule, a line and a restart.
            needs_line = True
        elif right is None:
            # No page to ask: a browser with no line starts on the system's zone.
            needs_line = self._current() != zone
        else:
            needs_line = not right
        wrote = bool(needs_line and write_env_zone(self._env_path, zone))
        if wrote:
            log.warning("kiosk_zone_applied", zone=zone)
        if right:
            if asked or wrote or self._said_wrong == zone:
                log.info("kiosk_zone_shown", zone=zone)
            self._said_wrong = None
            return wrote
        if right is None:
            # Not answering (starting, or restarting for new flags in this
            # same reply): a browser that starts now reads the line; one that
            # was running when the line changed is restarted, as before.
            if wrote:
                self._restart_browser(zone)
            return wrote
        if self._restarted_for == zone and not self._may_retry():
            # Asked for already: it waits for the screen to rest, or it is
            # done and the page still says otherwise. Said once, not looped on.
            if self._said_wrong != zone and not wrote:
                self._said_wrong = zone
                log.warning("kiosk_zone_not_shown", zone=zone,
                            hint="its one restart for this zone is asked for or done; "
                                 "the page still keeps another zone")
            return wrote
        self._restarted_for = None
        self._restart_browser(zone)
        return True

    def _may_retry(self) -> bool:
        failed = self._restart_failed_at
        return failed is not None and self._clock() - failed >= self.RETRY_SECONDS

    def _restart_browser(self, zone: str) -> bool:
        if self._restarted_for == zone:
            return False
        self._restarted_for = zone
        self._restart_failed_at = None
        log.warning("kiosk_zone_restart", zone=zone)
        if not self._restart():
            self._restart_failed_at = self._clock()
            log.error("kiosk_zone_needs_restart",
                      hint="written; the browser shows it after its next start")
        return True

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
