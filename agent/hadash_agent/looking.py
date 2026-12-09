"""Who's looking, from this screen's own camera.

A wall screen with a camera can say hello to whoever walks up to it, the way a
tablet does. The tablet streams its camera to Frigate, which names the faces.
A Pi has no processor to spare for a stream, and its camera is shared with the
admin's test (av.py) and the browser, so this does much less, and only while
the server says Who's looking uses this screen's camera (`looking.own_camera`
in the config and the report's reply; off, nothing here runs and the camera is
never opened):

1. **A small frame every few seconds** (`v4l2-ctl`, 160x120, one frame, then
   the camera is closed again), reduced in memory to about a thousand
   brightness samples and compared with the one before. The frame is dropped
   at once. Nothing leaves the screen while nothing moves, or in the dark.
2. **One still when something moved** (640x480 Motion-JPEG, straight from the
   tool's output into memory: no file), posted to the server, which asks
   Frigate's recognizer whose face it is and keeps nothing. The server answers
   with how long to wait; while nobody is recognized the wait doubles, up to a
   minute, and a recognized person is not looked for again for two minutes.
3. **Two more looks when nobody was recognized.** Whoever walks up moves, and
   then stands still to read the screen: the still for the movement can show
   a face too far away or turned aside, and nothing moves after it. So the
   next two rounds send a still without waiting for movement, a few seconds
   apart and within half a minute of the movement, and then it is movement's
   turn again. They do not lengthen the wait for the next movement.

The camera is opened for a fraction of a second each time and never held: the
admin's "Take one picture" waits for a look in progress, and a look that finds
the camera in use (the browser has it) backs off for half a minute instead of
trying again at once. Who has the camera is one object's business
(`CameraUse`, camera.py): while the house camera's stream has it this watch
stands down (`house_camera`), since Frigate then recognizes faces from the
stream itself, as it does for a tablet.

No recognition runs here, and this agent carries no model and no picture
library: a frame is compared by arithmetic on its bytes.

Everything that touches the system goes through `run` and the clock, both
injectable, so the tests run without a camera.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent import av
from hadash_agent.camera import CAMERA_TEST, CameraUse
from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: Whether the watch runs on a thread of its own; the tests turn it off.
THREADED = True
#: Seconds between two small frames, unless the server says otherwise.
INTERVAL = 3.0
MIN_INTERVAL, MAX_INTERVAL = 2.0, 60.0
#: Brightness samples kept of a frame.
SAMPLES = 1024
#: A sample that moved this far (of 255, after the frame's own mean is taken
#: out, so the camera's exposure settling is not movement) has changed...
SAMPLE_DELTA = 18
#: ...and this share of them changing is something moving.
CHANGED_SHARE = 0.03
#: A Motion-JPEG-only camera's frame cannot be read here; its size moving by
#: this share stands in for movement.
JPEG_SHARE = 0.04
#: Mean brightness (of 255) under which the room is dark: no face to find.
DARK = 24
#: The wait after a still nobody was recognized in: doubled each time, to the cap.
WAIT_NOBODY, WAIT_NOBODY_MAX = 5.0, 60.0
#: With no movement for this long the doubling starts over.
QUIET = 60.0
#: After a still for movement in which nobody was recognized: this many more
#: stills without movement (somebody who walked up and now stands still),
#: none later than this long after the movement.
FOLLOW_UPS = 2
FOLLOW_WITHIN = 30.0
#: The camera is in use by something else: leave it alone this long.
WAIT_BUSY = 30.0
#: The server did not answer the still.
WAIT_NOT_HEARD = 60.0
WAIT_NO_CAMERA = 30.0
WAIT_NO_TOOLS = 600.0
WAIT_FAILED, WAIT_FAILED_MAX = 10.0, 300.0
#: The longest the server may ask this to wait.
MAX_SERVED_WAIT = 3600.0
MAX_STILL_BYTES = 1024 * 1024
TOOL_TIMEOUT = 6.0

STATES = ("off", "watching", "dark", "no_camera", "busy", "no_tools", "failed",
          # The house camera's stream has the camera: this watch is not needed.
          "house_camera")


def sample(frame: bytes) -> tuple[str, Any]:
    """What is kept of a frame to compare it with the next: for a raw frame,
    about a thousand brightness samples spread over it; for a Motion-JPEG
    frame (a camera with no raw mode), its size."""
    if frame.startswith(b"\xff\xd8"):
        return "jpeg", len(frame)
    # YUYV: every other byte is brightness. Another raw layout still gives the
    # same bytes of the same picture each time, which is all a comparison needs.
    luma = frame[0::2]
    step = max(1, len(luma) // SAMPLES)
    return "raw", luma[::step][:SAMPLES]


def moved(before: tuple[str, Any] | None, after: tuple[str, Any]) -> bool:
    """Whether something moved between two samples. Samples that cannot be
    compared (the first one, another format or size) are not movement."""
    if before is None or before[0] != after[0]:
        return False
    if after[0] == "jpeg":
        return abs(after[1] - before[1]) > JPEG_SHARE * max(after[1], before[1], 1)
    a, b = before[1], after[1]
    if not a or len(a) != len(b):
        return False
    shift = sum(b) / len(b) - sum(a) / len(a)
    changed = sum(1 for x, y in zip(a, b, strict=True) if abs(y - x - shift) > SAMPLE_DELTA)
    return changed >= CHANGED_SHARE * len(a)


def dark(sampled: tuple[str, Any]) -> bool:
    """A raw frame too dark to hold a face. A Motion-JPEG frame cannot say."""
    return sampled[0] == "raw" and bool(sampled[1]) and sum(sampled[1]) / len(sampled[1]) < DARK


def grab(camera: dict, *, width: int, height: int, pixelformat: str, skip: int,
         run: av.Run, dev_dir: Path = Path("/dev")) -> tuple[str, bytes]:
    """One frame from the camera into memory (the tool writes it to its
    output, never to a file), and how it went: `ok`, `busy`, `no_tools`, `failed`."""
    try:
        done = run(
            ["v4l2-ctl", "-d", str(dev_dir / camera["node"]),
             f"--set-fmt-video=width={width},height={height},pixelformat={pixelformat}",
             "--stream-mmap=3", f"--stream-skip={skip}", "--stream-count=1", "--stream-to=-"],
            timeout=TOOL_TIMEOUT,
        )
    except FileNotFoundError:
        return "no_tools", b""
    except (OSError, subprocess.SubprocessError):
        return "failed", b""
    if "busy" in (done.stderr or b"").decode(errors="replace").lower():
        return "busy", b""
    frame = done.stdout or b""
    if done.returncode != 0 or not frame:
        return "failed", b""
    return "ok", frame


class LookingWatch:
    """The camera watch: off until the server turns it on, then a thread that
    takes a small frame every few seconds and sends one still when something
    moved. `step()` is one round and says how long to wait before the next."""

    def __init__(
        self,
        *,
        camera: Callable[[], dict | None],
        post: Callable[[bytes], dict | None] | None,
        camera_lock: threading.Lock | None = None,
        camera_use: CameraUse | None = None,
        run: av.Run | None = None,
        clock: Callable[[], float] = time.monotonic,
        on_change: Callable[[], None] | None = None,
        threaded: bool | None = None,
    ) -> None:
        self._camera = camera
        self._post = post
        self._use = camera_use or CameraUse(lock=camera_lock)
        # Looked up now, so the tests' pin on av._run holds (tests/conftest.py).
        self._run = run or av._run
        self._clock = clock
        self._on_change = on_change
        self._threaded = THREADED if threaded is None else threaded
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._on = False
        self._interval = INTERVAL
        self._state = "off"
        self._unsent = False
        # The watch's own memory: the last frame's sample and when it was
        # taken, when something last moved, and the wait after a still.
        self._before: tuple[str, Any] | None = None
        self._before_at = 0.0
        self._moved_at: float | None = None
        self._nobody_wait = WAIT_NOBODY
        self._follow_ups = 0
        self._failures = 0

    # --- settings and the report ---------------------------------------------------

    @property
    def on(self) -> bool:
        return self._on

    @property
    def state(self) -> str:
        return self._state

    def apply_settings(self, served: Any) -> None:
        """`looking` as the server serves it. Absent (an older server): unchanged."""
        if not isinstance(served, dict):
            return
        interval = served.get("interval")
        if isinstance(interval, (int, float)) and not isinstance(interval, bool):
            self._interval = max(MIN_INTERVAL, min(MAX_INTERVAL, float(interval)))
        on = served.get("own_camera") is True
        if on == self._on:
            return
        self._on = on
        log.info("looking_camera", on=on)
        if not on:
            self._forget()
            self._set_state("off")
            self._wake.set()
            return
        if self._threaded:
            with self._lock:
                if self._thread is None or not self._thread.is_alive():
                    self._wake.clear()
                    self._thread = threading.Thread(
                        target=self._loop, name="looking-watch", daemon=True)
                    self._thread.start()

    def stop(self) -> None:
        self._on = False
        self._wake.set()

    def report_fields(self) -> dict:
        """`looking` for the report, when it changed since it was last sent."""
        with self._lock:
            if not self._unsent:
                return {}
            self._unsent = False
            return {"looking": {"state": self._state}}

    def not_heard(self) -> None:
        with self._lock:
            self._unsent = True

    def _set_state(self, state: str) -> None:
        with self._lock:
            if state == self._state:
                return
            self._state = state
            self._unsent = True
        log.info("looking_camera_state", state=state)
        if self._on_change:
            self._on_change()

    def _forget(self) -> None:
        self._before = None
        self._moved_at = None
        self._nobody_wait = WAIT_NOBODY
        self._follow_ups = 0
        self._failures = 0

    # --- the watch -------------------------------------------------------------------

    def _loop(self) -> None:
        while self._on:
            try:
                wait = self.step()
            except Exception:  # a watch that died would look "on" forever
                log.exception("looking_step_failed")
                wait = WAIT_FAILED_MAX
            if self._wake.wait(max(0.5, wait)):
                self._wake.clear()

    def step(self) -> float:
        """One round: a small frame, and a still when something moved. Returns
        the seconds to wait before the next round."""
        if not self._on:
            return self._interval
        camera = self._camera()
        if camera is None:
            self._forget()
            self._set_state("no_camera")
            return WAIT_NO_CAMERA
        with self._use.moment("looking") as holder:
            if holder in ("busy", CAMERA_TEST):
                # The admin's camera test has the camera: this round is skipped.
                return self._interval
            if holder is not None:
                # Something keeps the camera (the house camera's stream).
                self._forget()
                self._set_state(holder if holder in STATES else "busy")
                return WAIT_BUSY
            return self._round(camera)

    def _round(self, camera: dict) -> float:
        how, frame = grab(camera, width=160, height=120, pixelformat="YUYV", skip=3,
                          run=self._run)
        if how != "ok":
            return self._failed(how)
        self._failures = 0
        now = self._clock()
        after = sample(frame)
        del frame
        # A sample from long ago (a pause, a wait after a still) is not one to
        # compare with: this frame starts over.
        fresh = self._before is not None and now - self._before_at <= max(30.0, 5 * self._interval)
        before, self._before, self._before_at = (self._before if fresh else None), after, now
        if self._moved_at is not None and now - self._moved_at > QUIET:
            self._nobody_wait = WAIT_NOBODY
        if dark(after):
            self._set_state("dark")
            return 3 * self._interval
        self._set_state("watching")
        if not self._on:
            return self._interval
        moving = moved(before, after)
        # Nothing moves, and the still for the last movement named nobody:
        # they may be standing in front of it by now.
        follow_up = (not moving and self._follow_ups > 0 and self._moved_at is not None
                     and now - self._moved_at <= FOLLOW_WITHIN)
        if not moving and not follow_up:
            self._follow_ups = 0
            return self._interval
        if moving:
            self._moved_at = now
            self._follow_ups = FOLLOW_UPS
        else:
            self._follow_ups -= 1
        how, still = grab(camera, width=640, height=480, pixelformat="MJPG", skip=4,
                          run=self._run)
        if how != "ok":
            return self._failed(how)
        if not still.startswith(b"\xff\xd8") or len(still) > MAX_STILL_BYTES:
            # No Motion-JPEG mode: this agent carries no encoder (as av.py's test).
            self._set_state("failed")
            return WAIT_FAILED_MAX
        reply = self._post(av.with_huffman_tables(still)) if self._post else None
        del still
        if not isinstance(reply, dict):
            return WAIT_NOT_HEARD
        if reply.get("seen") is True:
            self._nobody_wait = WAIT_NOBODY
            self._follow_ups = 0
            wait = WAIT_NOBODY
        elif follow_up:
            wait = WAIT_NOBODY
        else:
            wait, self._nobody_wait = self._nobody_wait, min(WAIT_NOBODY_MAX,
                                                             self._nobody_wait * 2)
        served = reply.get("wait")
        if isinstance(served, (int, float)) and not isinstance(served, bool):
            wait = max(wait, min(MAX_SERVED_WAIT, float(served)))
        return wait

    def _failed(self, how: str) -> float:
        self._before = None
        if how == "busy":
            self._set_state("busy")
            return WAIT_BUSY
        if how == "no_tools":
            self._set_state("no_tools")
            return WAIT_NO_TOOLS
        self._failures += 1
        self._set_state("failed")
        return min(WAIT_FAILED_MAX, WAIT_FAILED * 2 ** (self._failures - 1))
