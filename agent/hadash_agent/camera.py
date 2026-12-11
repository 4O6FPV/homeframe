"""This screen's camera: who has it, and the house camera.

A wall screen with a camera can be one more camera in the house, the way a
tablet with the Homeframe app is: its picture is pushed over RTSP to the
house's go2rtc, and Frigate takes it as a camera (detection, recordings, face
recognition). The same per-screen setting as the tablet's (`camera` in the
served config: off, always, or only when nobody is home), off until the admin
turns it on. While it is off this module opens nothing and starts nothing.

Two things live here:

- **`CameraUse`, the one place that says who has the camera.** A V4L2 camera
  can be opened by one process. Something that keeps it (the house camera's
  stream; the browser, for a call that shows this camera) *claims* it; something
  that needs it for a moment (the admin's "Take one picture", the
  who's-looking watch) asks for a *moment* and is told who has it when it
  cannot. The highest-ranked claim holds the camera and the others stand
  down until it lets go.
- **`CameraHold`, the camera kept for this screen's own page.** A call that
  shows this screen's camera (#242) opens it in the browser. The server says
  so (`camera_hold`, for some seconds, again while the call goes on); the
  hold claims the camera as `intercom`, the stream stands down, and the claim
  is let go when the server says the call is over or stops saying it is on.
- **`HouseCamera`, the agent's half of the stream.** The stream itself is its
  own unit (`hadash-camera.service`, camstream.py), with its own memory and
  processor limits. It runs while `/run/hadash/camera-on` exists, with its
  settings in `/run/hadash/camera.json`: a file only the agent's user can
  read (0600), in memory-backed `/run`, so the publish URL (which may carry a
  password) is never written to the disk, a command line or a log. The agent
  runs as the same user, so it stops or restarts the stream with a signal.

**Only when nobody is home** is the server's word, as for a tablet
(`house_empty` in the config, the `camera_presence` directive and every
report's reply). Unknown is not empty, and an answer not heard again for three
minutes is forgotten: a screen cut off from its server stops streaming.

**On the glass.** While the stream has the camera, a small green dot sits in
the top corner of whatever page is up, drawn by this agent over the page (the
board has no say in it), as a phone's system draws its own.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from hadash_agent import __version__
from hadash_agent.camstream import parse_size
from hadash_agent.housezone import mains_hz
from hadash_agent.logging import get_logger
from hadash_agent.picture import set_controls
from hadash_agent.rtsp import RtspUrl

log = get_logger(__name__)

UNIT = "hadash-camera.service"
UNITS_DIR = Path("/etc/systemd/system")
#: An answer about the house not heard again for this long is forgotten.
PRESENCE_MAX_AGE = 180.0
#: The dot is drawn again this often while live: a page that reloaded has none.
DOT_EVERY = 15.0
#: A stream that says nothing this long after it was started is not running.
START_GRACE = 45.0

#: What the report's `house_camera.state` can be.
STATES = ("off", "waiting", "starting", "live", "in_use", "failed")

# --- who has the camera ----------------------------------------------------------------

HOUSE_CAMERA = "house_camera"
#: How often a camera is looked for to give it the picture settings while the
#: stream is not running, seconds.
PICTURE_LOOK = 60.0
#: A call that shows this screen's camera (#242): the browser takes the
#: camera for the call, and the house camera gives it up for that long.
INTERCOM = "intercom"
#: The longest the camera is kept for the page on one telling. The server
#: tells again every few seconds while the call is live.
HOLD_MAX = 120.0
#: The admin's camera test, while the house camera's stream has the camera:
#: the stream gives it up for the one still and starts again after (av.py
#: `_still_past_stream`). A call is not interrupted for a test.
CAMERA_TEST = "camera_test"
#: Who wins when two want to keep the camera: the higher number.
RANK = {HOUSE_CAMERA: 1, CAMERA_TEST: 2, INTERCOM: 3}


class CameraUse:
    """Who has this screen's camera. Thread-safe.

    - `claim(owner)` / `release(owner)`: for something that keeps the camera.
      Several may claim; `holder()` is the highest-ranked (`RANK`), and
      `on_change` tells the rest to look again.
    - `moment(owner)`: for one frame or one still. Yields None while the
      camera is free for it (and keeps a new holder waiting until the moment
      is over), else who has it: a holder's name, or `busy` for another moment.
    """

    def __init__(self, on_change: Callable[[], None] | None = None,
                 lock: threading.Lock | None = None) -> None:
        self._moment = lock or threading.Lock()
        self._guard = threading.Lock()
        self._claims: set[str] = set()
        self._listeners: list[Callable[[], None]] = [on_change] if on_change else []

    def listen(self, on_change: Callable[[], None]) -> None:
        self._listeners.append(on_change)

    def holder(self) -> str | None:
        with self._guard:
            return max(self._claims, key=lambda owner: RANK.get(owner, 0), default=None)

    def claim(self, owner: str) -> bool:
        """Ask to keep the camera. True when `owner` is the one who has it."""
        with self._guard:
            new = owner not in self._claims
            self._claims.add(owner)
        if new:
            self._changed()
        return self.holder() == owner

    def release(self, owner: str) -> None:
        with self._guard:
            had = owner in self._claims
            self._claims.discard(owner)
        if had:
            self._changed()

    def free_for(self, owner: str) -> bool:
        """Whether `owner`, holding the camera, may open it now: no moment
        (a still being taken) is in the way."""
        if self.holder() != owner:
            return False
        if not self._moment.acquire(blocking=False):
            return False
        self._moment.release()
        return True

    @contextlib.contextmanager
    def moment(self, owner: str, *, wait: bool = False) -> Iterator[str | None]:
        holder = self.holder()
        if holder is not None:
            yield holder
            return
        if not self._moment.acquire(blocking=wait):
            yield "busy"
            return
        try:
            # Claimed while this waited: the holder has it.
            holder = self.holder()
            yield holder
        finally:
            self._moment.release()

    def _changed(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                log.exception("camera_use_listener_failed")


class CameraHold:
    """The camera kept for this screen's own page while a call shows it.

    `hold(owner, seconds)` is the server's `camera_hold`: a claim for that
    long from now (told again, it runs from then), or, with no seconds, let
    go. `expire()` on every tick lets go of a claim nobody renewed: a call
    whose end this agent never heard of does not keep the house camera off.
    Only a call may hold it this way; any other owner is not listened to."""

    def __init__(self, use: CameraUse, clock: Callable[[], float] = time.monotonic) -> None:
        self._use = use
        self._clock = clock
        self._until: float | None = None
        self._lock = threading.Lock()

    @property
    def held(self) -> bool:
        return self._until is not None

    def hold(self, owner: Any, seconds: Any) -> bool:
        """True when the page has the camera now."""
        if owner != INTERCOM:
            return False
        wanted = (float(seconds) if isinstance(seconds, (int, float))
                  and not isinstance(seconds, bool) else 0.0)
        if wanted <= 0:
            self.release()
            return False
        with self._lock:
            new = self._until is None
            self._until = self._clock() + min(wanted, HOLD_MAX)
        if new:
            log.info("camera_hold", owner=INTERCOM)
        return self._use.claim(INTERCOM)

    def expire(self) -> None:
        with self._lock:
            over = self._until is not None and self._clock() >= self._until
        if over:
            log.info("camera_hold_ran_out")
            self.release()

    def release(self) -> None:
        with self._lock:
            had, self._until = self._until is not None, None
        if had:
            log.info("camera_hold_over")
        self._use.release(INTERCOM)


# --- the dot on the glass -----------------------------------------------------------------

DOT_ID = "hf-camera-live"


def dot_script(on: bool) -> str:
    """The script that draws (or removes) the camera-in-use dot on the page
    that is up. Drawn again it changes nothing."""
    if not on:
        return f"(()=>{{document.getElementById({DOT_ID!r})?.remove();return 'off'}})()"
    style = ("position:fixed;top:10px;inset-inline-end:10px;width:12px;height:12px;"
             "border-radius:50%;background:#22c55e;border:2px solid rgba(0,0,0,.55);"
             "box-shadow:0 0 0 1px rgba(255,255,255,.35);z-index:2147483647;"
             "pointer-events:none")
    return (
        f"(()=>{{if(document.getElementById({DOT_ID!r}))return 'on';"
        "const d=document.createElement('div');"
        f"d.id={DOT_ID!r};d.setAttribute('aria-hidden','true');"
        f"d.style.cssText={style!r};"
        "(document.body||document.documentElement).appendChild(d);return 'on'})()"
    )


# --- the house camera -----------------------------------------------------------------------


def _main_pid(run: Callable[..., Any]) -> int | None:
    try:
        done = run(["systemctl", "show", "-p", "MainPID", "--value", UNIT],
                   capture_output=True, timeout=5, check=False, stdin=subprocess.DEVNULL)
        pid = int((done.stdout or b"0").decode().strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return pid if pid > 1 else None


def write_private(path: Path, text: str) -> None:
    """Write `text` where only this user can read it (0600 from its first
    byte), replacing what was there in one step."""
    temp = path.with_name(f".{path.name}.{os.getpid()}")
    with contextlib.suppress(OSError):
        temp.unlink()
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(handle, text.encode())
    finally:
        os.close(handle)
    os.replace(temp, path)


class HouseCamera:
    """The house camera, as this screen's settings say it should be."""

    def __init__(
        self,
        run_dir: Path,
        *,
        use: CameraUse,
        camera: Callable[[], dict | None],
        emit: Callable[[str], Any] | None = None,
        resync: Callable[[], Any] | None = None,
        run: Callable[..., Any] = subprocess.run,
        kill: Callable[[int, int], None] = os.kill,
        clock: Callable[[], float] = time.monotonic,
        units_dir: Path | None = None,
        dev_dir: Path = Path("/dev"),
        proc_dir: Path = Path("/proc"),
        on_change: Callable[[], None] | None = None,
        controls: Callable[..., dict] = set_controls,
    ) -> None:
        self._flag = run_dir / "camera-on"
        self._file = run_dir / "camera.json"
        self._state_file = run_dir / "camera-state.json"
        self._use = use
        self._camera = camera
        self._emit = emit
        self._resync = resync
        self._run = run
        self._kill = kill
        self._clock = clock
        self._units_dir = units_dir
        self._dev_dir = dev_dir
        self._proc_dir = proc_dir
        self._on_change = on_change
        # The served settings. The URL is held here and in the settings file,
        # and goes nowhere else.
        self._settings: dict[str, Any] = {}
        self._zone: str | None = None  # the house's time zone: its mains frequency
        # The picture settings last given to the camera while the stream was
        # not running (`_picture_while_off`), and when a camera was last
        # looked for.
        self._controls = controls
        self._picture_set: tuple | None = None
        self._picture_looked: float | None = None
        self._rev: Any = None
        self._asked_rev: Any = None
        self._house_empty: bool | None = None
        self._heard_at: float | None = None
        self._written: str | None = None
        self._started_at: float | None = None
        # A stream left running by an agent that died is ended at the first look.
        self._swept = False
        self._dot = False
        self._dot_at = 0.0
        self.state = "off"
        self.why: str | None = None
        self.detail: dict[str, Any] = {}
        self._sent: dict | None = None
        self._lock = threading.RLock()
        self._ensuring = False

    # --- what the server says ---------------------------------------------------------

    def set_zone(self, zone: Any) -> None:
        """The house's time zone, which says its mains frequency (#242)."""
        zone = zone if isinstance(zone, str) else None
        if zone != self._zone:
            self._zone = zone
            self._picture_looked = None

    def _mains(self) -> int | None:
        """The admin's 50 or 60 (or the server's word for Japan's east and
        west), else the house's region by its time zone."""
        said = self._settings.get("mains_hz")
        return said if said in (50, 60) else mains_hz(self._zone)

    def _picture_while_off(self) -> None:
        """The picture settings (sharpness, mains frequency) given to the
        camera while the stream is not running (#242). The stream sets them
        at its every start, which left a change made with the house camera
        off, waiting or stood down for a call unused until then: the picture
        of a call, and of the admin's test, had the camera's old settings.
        Once per change and per camera (one unplugged forgets them), and a
        camera is looked for at most every `PICTURE_LOOK` seconds."""
        sharpness, hz = self._settings.get("sharpness"), self._mains()
        if sharpness is None and hz is None:
            self._picture_set = None
            return
        now = self._clock()
        if self._picture_looked is not None and now - self._picture_looked < PICTURE_LOOK:
            return
        self._picture_looked = now
        camera = self._camera()
        node = camera.get("node") if isinstance(camera, dict) else None
        key = (node, sharpness, hz) if node else None
        if key == self._picture_set:
            return
        self._picture_set = key
        if key is None:
            return
        try:
            result = self._controls(str(self._dev_dir / node), sharpness=sharpness,
                                    power_line_hz=hz)
        except Exception as exc:  # noqa: BLE001 - the camera keeps its picture
            log.info("house_camera_picture_failed", error=type(exc).__name__)
            return
        log.info("house_camera_picture_set", **result)

    def apply_settings(self, served: Any) -> None:
        """`camera` as the config serves it (the tablet's shape). Absent: an
        older server, unchanged."""
        if not isinstance(served, dict):
            return
        with self._lock:
            settings = {key: served.get(key) for key in
                        ("mode", "url", "resolution", "fps", "bitrate_kbps", "upside_down",
                         "sharpness", "mains_hz")}
            self._rev = served.get("rev")
            if "house_empty" in served:
                self.presence(served.get("house_empty"), ensure=False)
            if settings != self._settings:
                self._settings = settings
                self._picture_looked = None
                log.info("house_camera_settings", mode=settings.get("mode"),
                         has_url=bool(settings.get("url")))
        self.ensure()

    def presence(self, house_empty: Any, *, ensure: bool = True) -> None:
        """Whether the house is empty, as the server just said."""
        with self._lock:
            self._house_empty = house_empty if isinstance(house_empty, bool) else None
            self._heard_at = self._clock()
        if ensure:
            self.ensure()

    def heard_reply(self, reply: Any) -> None:
        """A report's reply: the house's presence for a camera in `away`, and
        `camera_rev`, which differs when the setting changed while this
        screen's socket was down: the config is read again."""
        if not isinstance(reply, dict):
            return
        said = reply.get("camera_presence")
        if isinstance(said, dict):
            self.presence(said.get("house_empty"))
        rev = reply.get("camera_rev")
        if (rev is not None and rev != self._rev and rev != self._asked_rev
                and self._resync is not None):
            self._asked_rev = rev  # asked once per change, whatever the answer
            self._resync()

    def _empty(self) -> bool | None:
        if self._heard_at is None or self._clock() - self._heard_at > PRESENCE_MAX_AGE:
            return None
        return self._house_empty

    # --- what should be ---------------------------------------------------------------

    @property
    def installed(self) -> bool:
        units = self._units_dir or UNITS_DIR
        return (units / UNIT).exists()

    @property
    def wanted(self) -> bool:
        """Whether the setting is on in some mode (it may still be waiting)."""
        return self._settings.get("mode") in ("always", "away") and bool(
            self._settings.get("url"))

    def _decide(self) -> tuple[bool, str, str | None]:
        """(stream now, the state when not, why)."""
        mode = self._settings.get("mode")
        if mode not in ("always", "away"):
            # An unknown mode from a newer server is off: never stream on a guess.
            return False, "off", None
        if RtspUrl.parse(self._settings.get("url")) is None:
            return False, "failed", "bad_settings"
        if mode == "away":
            empty = self._empty()
            if empty is None:
                return False, "waiting", "presence_unknown"
            if not empty:
                return False, "waiting", "someone_home"
        return True, "starting", None

    def ensure(self) -> None:
        """Bring the stream to the settings: called on a change and every
        tick, and cheap when nothing is to be done."""
        with self._lock:
            if self._ensuring:
                # Its own claim, telling whoever listens (`CameraUse.listen`).
                return
            self._ensuring = True
            try:
                self._ensure()
            finally:
                self._ensuring = False

    def _ensure(self) -> None:
        stream, state, why = self._decide()
        if not stream:
            self._off(state, why)
            self._picture_while_off()
            return
        camera = self._camera()
        if camera is None:
            self._off("failed", "no_camera")
            return
        if not self.installed:
            # Root installs the stream's unit with the screen's sound and
            # camera tools ("Set up sound on this screen"); never from here.
            self._off("failed", "not_installed")
            return
        if not self._use.claim(HOUSE_CAMERA):
            holder = self._use.holder()
            if holder == CAMERA_TEST:
                # The admin's test takes one still: the stream closes the
                # camera for it and starts again when the test lets go. The
                # dot stays lit, since the camera is in use all the while.
                self._stop_stream(dot=True)
                return
            # Something that ranks higher has the camera (a call).
            self._stop_stream()
            self._set("in_use", holder)
            self._picture_while_off()
            return
        if not self._flag.exists() and not self._use.free_for(HOUSE_CAMERA):
            # A still is being taken: the stream starts at the next tick.
            self._set("starting")
            return
        text = json.dumps({
            "url": self._settings.get("url"),
            "device": str(self._dev_dir / camera["node"]),
            "resolution": self._settings.get("resolution")
            if parse_size(self._settings.get("resolution")) else None,
            "fps": self._settings.get("fps"),
            "bitrate_kbps": self._settings.get("bitrate_kbps"),
            "upside_down": self._settings.get("upside_down") is True,
            "sharpness": self._settings.get("sharpness"),
            "power_line_hz": self._mains(),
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
                log.info("house_camera_on")
        except OSError as exc:
            log.error("house_camera_write_failed", error=str(exc))
            self._set("failed", "write_failed")
            return
        if restart:
            self._signal()
            self._started_at = self._clock()
        self._follow()

    def _follow(self) -> None:
        """What the stream last said, as this screen's state."""
        said = self._said()
        if said is None:
            waited = self._clock() - (self._started_at or self._clock())
            if waited > START_GRACE:
                self._set("failed", "not_running")
            else:
                self._set("starting")
            self._show_dot(True)
            return
        if said.get("version") not in (None, __version__) and said.get("pid"):
            # The agent was updated under a running stream: it starts again
            # on the new code.
            log.info("house_camera_restart_for_version")
            with contextlib.suppress(OSError):
                self._state_file.unlink()
            self._signal()
            self._started_at = self._clock()
            return
        state = said.get("state")
        if state == "live":
            self._set("live", None, encoder=said.get("encoder"), size=said.get("size"),
                      controls=said.get("controls"))
        elif state == "failed":
            why = str(said.get("why") or "failed")[:32]
            self._set("in_use" if why == "camera_busy" else "failed", why)
        else:
            self._set("starting")
        # The dot is there whenever the stream may have the camera open.
        self._show_dot(True)

    def _said(self) -> dict | None:
        try:
            said = json.loads(self._state_file.read_text())
        except (OSError, ValueError):
            return None
        return said if isinstance(said, dict) else None

    def _off(self, state: str = "off", why: str | None = None) -> None:
        self._stop_stream()
        self._use.release(HOUSE_CAMERA)
        self._set(state, why)

    def _stop_stream(self, *, dot: bool = False) -> None:
        """The stream ended and its settings (the URL) gone from `/run`.
        `dot`: the dot stays (a pause for the camera test's still)."""
        was_on = self._flag.exists() or (not self._swept and self.installed)
        for path in (self._flag, self._file, self._state_file):
            with contextlib.suppress(OSError):
                path.unlink()
        self._written = None
        self._started_at = None
        if was_on:
            self._signal()
            log.info("house_camera_off")
        self._swept = True
        self._show_dot(dot)

    def _signal(self) -> None:
        """End the running stream: systemd starts it again when the flag
        still says so, with the settings as they are now."""
        pid = _main_pid(self._run)
        if pid is None:
            return
        if not self._ours(pid):
            # The unit's main process is still systemd's own, on its way to
            # becoming the stream (root until the unit's user is applied, a
            # few moments after a start, and the agent's restart starts both
            # at once). It reads the settings as they are when it starts, so
            # there is nothing to end (#242).
            log.debug("house_camera_signal_skipped", pid=pid)
            return
        try:
            self._kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass  # already gone: systemd starts it again
        except PermissionError:
            log.debug("house_camera_signal_skipped", pid=pid)
        except OSError as exc:
            log.warning("house_camera_signal_failed", error=str(exc))

    def _ours(self, pid: int) -> bool:
        """Whether `pid` belongs to this user. True when it cannot be told."""
        try:
            for line in (self._proc_dir / str(pid) / "status").read_text().splitlines():
                if line.startswith("Uid:"):
                    return int(line.split()[1]) == os.getuid()
        except (OSError, ValueError, IndexError):
            pass
        return True

    def _set(self, state: str, why: str | None = None, **detail: Any) -> None:
        detail = {key: value for key, value in detail.items() if value}
        if (state, why, detail) == (self.state, self.why, self.detail):
            return
        self.state, self.why, self.detail = state, why, detail
        log.info("house_camera_state", state=state, why=why)
        if self._on_change:
            self._on_change()

    def _show_dot(self, on: bool) -> None:
        if self._emit is None:
            return
        now = self._clock()
        if on == self._dot and (not on or now - self._dot_at < DOT_EVERY):
            return
        try:
            self._emit(dot_script(on))
        except Exception:  # noqa: BLE001 - the page is not there: nothing to draw on
            log.debug("house_camera_dot_failed")
            return
        self._dot, self._dot_at = on, now

    # --- the report and the end -----------------------------------------------------------

    @property
    def has_camera(self) -> bool:
        """Whether the stream has, or is taking, the camera."""
        return self._use.holder() == HOUSE_CAMERA

    def report_fields(self) -> dict:
        """`house_camera` for the report, when it changed. A screen whose
        house camera was never on says nothing."""
        now = {"state": self.state, "why": self.why, **self.detail}
        if now == self._sent or (self._sent is None and self.state == "off"):
            return {}
        self._sent = now
        return {"house_camera": now}

    def not_heard(self) -> None:
        self._sent = None

    def stop(self) -> None:
        """The agent is stopping. The stream stops with it: nothing would be
        left to end it when the house's answer goes stale or the setting is
        turned off."""
        with self._lock:
            self._stop_stream()
            self._use.release(HOUSE_CAMERA)
