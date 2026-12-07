"""Running, but can it be on the screen? (#189)

The kiosk's browser can be up, answering on its DevTools port and loading
pages, while nothing it draws reaches the glass: every signal the agent had
was green on a Pi whose screen showed a text cursor. That Pi ran the Raspberry
Pi OS desktop: the desktop's session had the display and the touch input, and
seatd, which gives Homeframe's own kiosk its seat, was not running.

What is read here, from small files, with nothing run and nothing changed:

- **Another graphical session on the seat**: a desktop, or a display
  manager's login screen. logind keeps one small file per session in
  /run/systemd/sessions. A console login (a `tty` session) is not one.
- **seatd is not running** (its socket, /run/seatd.sock, is not there):
  Homeframe's own kiosk cannot take the display or open the touchscreen.
- **A desktop is set to start at boot**: the boot target is the graphical one
  and a display manager is enabled. It will have the display after the next
  restart even if it does not now.

The last two are only faults for Homeframe's own kiosk (the agent runs as the
kiosk's user, `hadash`). On a Pi installed beside its desktop the agent runs
as the desktop's user: the desktop session is its own and is meant to be
there, and nothing is said.

`why_not` answers with one short reason, or None when nothing is wrong or
nothing can be told: None is "not said", never "fine". `explain` is the same
reason in plain words, for the log line and for `hadash-doctor`.

Which display the picture goes to is not judged here: a ribbon (DSI) panel
that reads `connected` is as ordinary as an HDMI one. And the kiosk's journal
(the compositor's own seat and input errors) is not read: the agent runs as
the kiosk's user, which cannot read the system journal; `sudo hadash-doctor`
does.
"""

from __future__ import annotations

import os
import pwd
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

ROOT = Path("/")

#: Session types that draw on the display (a `tty` session is a console
#: login, which the kiosk has always shared a Pi with).
GRAPHICAL = ("x11", "wayland", "mir")

DESKTOP_SESSION = "desktop-session"
NO_SEATD = "seatd-not-running"
DESKTOP_AT_BOOT = "desktop-at-boot"
#: The last write to the display's backlight failed while the screen is meant
#: to be on (backlight.py `state_unknown`): it may be dark, whatever it reads.
BACKLIGHT_UNKNOWN = "backlight-write-failed"

#: The kiosk keeps dying as it starts (kiosk.py `crash_loop`); how follows a
#: colon ("kiosk-crashing:SIGSEGV").
KIOSK_CRASHING = "kiosk-crashing"

#: The account Homeframe's own kiosk (and then its agent) runs as.
KIOSK_USER = "hadash"

_PLAIN = {
    DESKTOP_SESSION: (
        "another graphical session (a desktop or its login screen) has this Pi's "
        "display, so Homeframe's kiosk runs where it cannot be seen"
    ),
    NO_SEATD: (
        "seatd is not running, so Homeframe's kiosk cannot take the display or "
        "open the touchscreen"
    ),
    BACKLIGHT_UNKNOWN: (
        "the last write to this display's backlight failed, so the screen may be "
        "dark even though it is meant to be on (and reads as on)"
    ),
    KIOSK_CRASHING: (
        "Homeframe's kiosk keeps crashing as it starts, so nothing is drawn and "
        "the screen shows the text console"
    ),
    DESKTOP_AT_BOOT: (
        "this Pi is set to start a desktop at boot, which takes the display from "
        "Homeframe's kiosk"
    ),
}


def explain(reason: str | None) -> str:
    """The reason in plain words (the part before a `:` names the kind)."""
    if not reason:
        return ""
    kind = reason.partition(":")[0]
    return _PLAIN.get(kind, kind)


@dataclass(frozen=True)
class Connector:
    """One display connector, as the kernel names it without its card:
    `HDMI-A-1`, `DSI-1`: the name a wlroots compositor uses too."""

    name: str
    status: str
    enabled: str


def connectors(root: Path = ROOT) -> list[Connector]:
    """Every connector the kernel lists, in name order."""
    found: list[Connector] = []
    try:
        entries = sorted((root / "sys/class/drm").iterdir())
    except OSError:
        return found
    for entry in entries:
        match = re.fullmatch(r"card\d+-(.+)", entry.name)
        if not match:
            continue
        found.append(
            Connector(match.group(1), _read(entry / "status"), _read(entry / "enabled"))
        )
    return found


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def sessions(root: Path = ROOT) -> list[dict[str, str]]:
    """logind's sessions, each its file's KEY=VALUE pairs."""
    found: list[dict[str, str]] = []
    try:
        entries = sorted((root / "run/systemd/sessions").iterdir())
    except OSError:
        return found
    for entry in entries:
        if entry.name.endswith(".ref") or not entry.is_file():
            continue
        fields = {"ID": entry.name}
        for line in _read(entry).splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.startswith("#"):
                fields[key.strip()] = value.strip()
        found.append(fields)
    return found


def other_graphical_session(root: Path = ROOT, uid: int | None = None) -> dict[str, str] | None:
    """A graphical session on seat0 that is not this user's: a desktop, or a
    display manager's login screen. A session that is closing does not count."""
    own = str(os.getuid() if uid is None else uid)
    for session in sessions(root):
        if session.get("SEAT") != "seat0" or session.get("TYPE") not in GRAPHICAL:
            continue
        if session.get("UID") == own or session.get("STATE") == "closing":
            continue
        return session
    return None


def _link_name(path: Path) -> str:
    try:
        return os.path.basename(os.readlink(path))
    except OSError:
        return ""


def desktop_at_boot(root: Path = ROOT) -> bool:
    """Whether a desktop starts at boot: the boot target is the graphical one
    and a display manager is enabled. Either alone starts nothing."""
    target = ""
    for rel in (
        "etc/systemd/system/default.target",
        "usr/lib/systemd/system/default.target",
        "lib/systemd/system/default.target",
    ):
        target = _link_name(root / rel)
        if target:
            break
    if target != "graphical.target":
        return False
    return bool(_link_name(root / "etc/systemd/system/display-manager.service"))


def seatd_running(root: Path = ROOT) -> bool:
    return (root / "run/seatd.sock").exists()


def own_kiosk(uid: int | None = None) -> bool:
    """Whether this is Homeframe's own kiosk: the agent runs as its user."""
    try:
        return pwd.getpwuid(os.getuid() if uid is None else uid).pw_name == KIOSK_USER
    except KeyError:
        return False


def why_not(
    root: Path = ROOT, *, uid: int | None = None, kiosk: bool | None = None
) -> str | None:
    """Why the kiosk cannot be on the screen, or None.

    `kiosk` says whether this is Homeframe's own kiosk (asked of the running
    user when not given): seatd and the boot target are its business only.
    """
    session = other_graphical_session(root, uid)
    if session is not None:
        return f"{DESKTOP_SESSION}:{session.get('CLASS') or 'user'}"
    if not (own_kiosk(uid) if kiosk is None else kiosk):
        return None
    # Only where logind's files are readable at all: a container, or a test's
    # empty root, has neither them nor a seat to speak of.
    if (root / "run/systemd").is_dir() and not seatd_running(root):
        return NO_SEATD
    if desktop_at_boot(root):
        return DESKTOP_AT_BOOT
    return None


class Watch:
    """The check, kept cheap and quiet for the agent's loop.

    Read at most every `every` seconds, and a reason is only given once two
    readings in a row agree: seatd a moment from starting at boot, or a
    session on its way out, is not a fault. One line is logged when a reason
    appears and one when it clears, never one per report.
    """

    def __init__(
        self,
        *,
        root: Path | None = None,
        every: float = 30.0,
        monotonic: Callable[[], float] = time.monotonic,
        uid: int | None = None,
        kiosk: bool | None = None,
    ) -> None:
        self._root = root
        self._every = every
        self._monotonic = monotonic
        self._uid = uid
        self._kiosk = kiosk
        self._read_at = float("-inf")
        self._last: str | None = None
        #: The reason that held for two readings; None when there is none.
        self.reason: str | None = None

    def check(self) -> str | None:
        now = self._monotonic()
        if now - self._read_at < self._every:
            return self.reason
        self._read_at = now
        try:
            found = why_not(
                ROOT if self._root is None else self._root, uid=self._uid, kiosk=self._kiosk
            )
        except Exception as exc:  # noqa: BLE001 - a check must never cost the agent its loop
            log.debug("screen_check_failed", error=str(exc))
            return self.reason
        held = found if found == self._last else None
        self._last = found
        if found is not None and held is None:
            # Seen once: said at the next reading if it is still so.
            return self.reason
        if held != self.reason:
            if held:
                log.warning("screen_not_shown", reason=held, hint=explain(held))
            else:
                log.info("screen_shown_again", was=self.reason)
            self.reason = held
        return self.reason
