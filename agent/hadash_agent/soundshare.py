"""This screen's sound in other rooms: the agent's half (#265).

Somebody watching on a wall screen can have its sound played on the speakers
of the rooms they pick, while the picture stays where it is. The server asks
for it (music mode's source "<screen>'s sound"); this module keeps the stream
(soundstream.py, its own unit `hadash-screensound.service`) running for
exactly as long as the server says, and says whether this screen can do it
at all.

- **Whether it can** (`capable`): the stream's unit is installed (root does
  that with the screen's sound: "Set up sound on this screen"), ffmpeg and
  pactl are here, and the kiosk's sound server is up. Said in the report
  (`screen_sound`), with the screen's own address on the home network, so
  the server offers only screens that can.
- **On and off.** The unit starts while `/run/hadash/screensound-on` exists,
  with its settings in `/run/hadash/screensound.json`: a file only this user
  can read (0600), in memory-backed `/run`, so the stream's token is never
  written to the disk, a command line or a log. The settings ride the config
  only (`screen_sound`: on, token, port, mute, rev); a report's reply
  carries `screen_sound_rev`, which differs when they changed while this
  screen's socket was down: the config is read again.
- **Never on its own word.** A session the server has not confirmed for
  `LEASE` seconds (the server is away, or was restarted and forgot) is
  ended: a screen cut off from its server stops serving its sound.

While it is off this module starts nothing and opens nothing.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from hadash_agent import __version__
from hadash_agent.camera import write_private
from hadash_agent.logging import get_logger
from hadash_agent.soundstream import _TOKEN, DEFAULT_PORT

log = get_logger(__name__)

UNIT = "hadash-screensound.service"
UNITS_DIR = Path("/etc/systemd/system")
#: A session not confirmed by the server for this long is ended.
LEASE = 180.0
#: A stream that says nothing this long after it was started is not running.
START_GRACE = 30.0
#: What the capability check costs is two file looks: not more often than this.
PROBE_EVERY = 60.0

#: What the report's `screen_sound.state` can be.
STATES = ("off", "starting", "ready", "live", "failed")


def lan_address(server_url: str, *, connect: Callable[..., Any] | None = None) -> str | None:
    """This screen's own address on the way to the server: the one the
    house's speakers reach it at. No packet is sent (a UDP socket is only
    pointed at the server)."""
    host = urlsplit(server_url).hostname
    if not host:
        return None
    try:
        if connect is not None:
            return connect(host)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((host, 9))
            return str(probe.getsockname()[0])
    except OSError:
        return None


class ScreenSound:
    """The screen sound stream, as the server says it should be."""

    def __init__(
        self,
        run_dir: Path,
        *,
        sound_server: Callable[[], bool],
        address: Callable[[], str | None],
        resync: Callable[[], Any] | None = None,
        run: Callable[..., Any] = subprocess.run,
        kill: Callable[[int, int], None] = os.kill,
        clock: Callable[[], float] = time.monotonic,
        which: Callable[[str], str | None] = shutil.which,
        units_dir: Path | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self._flag = run_dir / "screensound-on"
        self._file = run_dir / "screensound.json"
        self._state_file = run_dir / "screensound-state.json"
        self._sound_server = sound_server
        self._address = address
        self._resync = resync
        self._run = run
        self._kill = kill
        self._clock = clock
        self._which = which
        self._units_dir = units_dir
        self._on_change = on_change
        # The served settings. The token is held here and in the settings
        # file, and goes nowhere else.
        self._settings: dict[str, Any] = {}
        self._rev: Any = None
        self._asked_rev: Any = None
        self._heard_at: float | None = None
        self._written: str | None = None
        self._started_at: float | None = None
        # A stream left running by an agent that died is ended at the first look.
        self._swept = False
        self._capable: bool | None = None
        self._probed_at: float | None = None
        self.state = "off"
        self.why: str | None = None
        self._sent: dict | None = None
        self._lock = threading.RLock()

    # --- whether this screen can ------------------------------------------------------

    @property
    def installed(self) -> bool:
        return ((self._units_dir or UNITS_DIR) / UNIT).exists()

    def capable(self) -> bool:
        now = self._clock()
        if (self._capable is None or self._probed_at is None
                or now - self._probed_at >= PROBE_EVERY):
            self._probed_at = now
            try:
                able = bool(self.installed and self._which("ffmpeg") and self._which("pactl")
                            and self._sound_server())
            except Exception:  # noqa: BLE001 - not knowing is "no"
                able = False
            if able != self._capable:
                self._capable = able
                log.info("screen_sound_capable", capable=able)
        return bool(self._capable)

    # --- what the server says -----------------------------------------------------------

    def apply_settings(self, served: Any) -> None:
        """`screen_sound` as the config serves it. Absent (a report's reply,
        an older server): unchanged, and a session nobody confirms runs out
        with its lease."""
        if not isinstance(served, dict):
            return
        with self._lock:
            settings = {key: served.get(key) for key in ("on", "token", "port", "mute")}
            self._rev = served.get("rev")
            self._heard_at = self._clock()
            if settings != self._settings:
                self._settings = settings
                log.info("screen_sound_settings", on=settings.get("on") is True)
        self.ensure()

    def heard_reply(self, reply: Any) -> None:
        """A report's reply: `screen_sound_rev` confirms the session, and
        differs when the settings changed while the socket was down."""
        if not isinstance(reply, dict) or "screen_sound_rev" not in reply:
            return
        rev = reply.get("screen_sound_rev")
        if rev == self._rev:
            self._heard_at = self._clock()
        elif rev != self._asked_rev and self._resync is not None:
            self._asked_rev = rev  # asked once per change, whatever the answer
            self._resync()

    def _wanted(self) -> tuple[bool, str | None]:
        """(stream now, why not when it should and cannot)."""
        settings = self._settings
        if settings.get("on") is not True:
            return False, None
        token, port = settings.get("token"), settings.get("port", DEFAULT_PORT)
        if (not isinstance(token, str) or not _TOKEN.match(token) or isinstance(port, bool)
                or not isinstance(port, int) or not 1024 <= port <= 65535):
            return False, "bad_settings"
        if self._heard_at is None or self._clock() - self._heard_at > LEASE:
            # Not on the screen's own word: the server has to keep saying so.
            return False, "server_silent"
        if not self.capable():
            return False, "not_capable"
        return True, None

    # --- what should be -------------------------------------------------------------------

    def ensure(self) -> None:
        """Bring the stream to the settings: called on a change and every
        tick, and cheap when nothing is to be done."""
        with self._lock:
            stream, why = self._wanted()
            if not stream:
                self._stop_stream()
                self._set("failed" if why else "off", why)
                return
            text = json.dumps({
                "token": self._settings.get("token"),
                "port": self._settings.get("port") or DEFAULT_PORT,
                "mute": self._settings.get("mute") is True,
            }, sort_keys=True)
            try:
                restart = False
                if text != self._written or not self._file.exists():
                    restart = self._flag.exists()
                    write_private(self._file, text)
                    self._written = text
                if not self._flag.exists():
                    with contextlib.suppress(OSError):
                        self._state_file.unlink()
                    self._flag.write_text("1")
                    self._swept = True
                    self._started_at = self._clock()
                    log.info("screen_sound_on")
            except OSError as exc:
                log.error("screen_sound_write_failed", error=str(exc))
                self._set("failed", "write_failed")
                return
            if restart:
                with contextlib.suppress(OSError):
                    self._state_file.unlink()
                self._signal()
                self._started_at = self._clock()
            self._follow()

    def _follow(self) -> None:
        """What the stream last said, as this screen's state."""
        said = self._said()
        if said is None:
            waited = self._clock() - (self._started_at or self._clock())
            self._set("failed", "not_running") if waited > START_GRACE else self._set("starting")
            return
        if said.get("version") not in (None, __version__) and said.get("pid"):
            # The agent was updated under a running stream: it starts again
            # on the new code.
            with contextlib.suppress(OSError):
                self._state_file.unlink()
            self._signal()
            self._started_at = self._clock()
            self._set("starting")
            return
        state = said.get("state")
        if state in ("ready", "live"):
            self._set(state)
        elif state == "failed":
            self._set("failed", str(said.get("why") or "failed")[:32])
        else:
            self._set("starting")

    def _said(self) -> dict | None:
        try:
            said = json.loads(self._state_file.read_text())
        except (OSError, ValueError):
            return None
        return said if isinstance(said, dict) else None

    def _stop_stream(self) -> None:
        """The stream ended and its settings (the token) gone from `/run`."""
        was_on = self._flag.exists() or (not self._swept and self.installed)
        for path in (self._flag, self._file, self._state_file):
            with contextlib.suppress(OSError):
                path.unlink()
        self._written = None
        self._started_at = None
        if was_on:
            self._signal()
            log.info("screen_sound_off")
        self._swept = True

    def _signal(self) -> None:
        """End the running stream: systemd starts it again when the flag
        still says so, with the settings as they are now."""
        try:
            done = self._run(["systemctl", "show", "-p", "MainPID", "--value", UNIT],
                             capture_output=True, timeout=5, check=False,
                             stdin=subprocess.DEVNULL)
            pid = int((done.stdout or b"0").decode().strip() or 0)
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        if pid <= 1:
            return
        try:
            self._kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass  # already gone, or still systemd's own on its way to being the stream
        except OSError as exc:
            log.warning("screen_sound_signal_failed", error=str(exc))

    def _set(self, state: str, why: str | None = None) -> None:
        if (state, why) == (self.state, self.why):
            return
        self.state, self.why = state, why
        log.info("screen_sound_state", state=state, why=why)
        if self._on_change:
            self._on_change()

    # --- the report and the end -------------------------------------------------------------

    def report_fields(self) -> dict:
        """`screen_sound` for the report, when it changed. Codes, this
        screen's address and the port: never the token."""
        able = self.capable()
        now: dict[str, Any] = {"capable": able, "state": self.state, "why": self.why}
        if able:
            now["address"] = self._address()
            now["port"] = self._settings.get("port") or DEFAULT_PORT
        if self.state != "off":
            now["rev"] = self._rev
        if now == self._sent or (self._sent is None and not able and self.state == "off"):
            return {}
        self._sent = now
        return {"screen_sound": now}

    def not_heard(self) -> None:
        self._sent = None

    def stop(self) -> None:
        """The agent is stopping. The stream stops with it."""
        with self._lock:
            self._stop_stream()
