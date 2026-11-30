"""Android surfaces (TVs, tablets) over adb: record the screen, inject remote keys and
touches, time each one on the device's own clock.

capture "screenrecord" (default): `screenrecord` to an mp4 on the device (removed
after it is pulled). On Android 12+ the mp4 carries a metadata track with every
frame's device timestamp, so frames and inputs share one clock. screenrecord only
emits a frame when the screen changes: an interval while moving is a real gap, a
long interval while still is just a still screen.
capture "screencap": rapid `screencap` bursts for devices without screenrecord
(a few frames per second; good for "what did it show", not for frame pacing).

Inputs go through `cmd input` (no JVM start, ~50-90 ms per call); each one is
bracketed by device `date +%s%N` reads and timed at the midpoint.
"""
import os
import shlex
import subprocess
import threading
import time

from . import media

KEYS = {"OK": "DPAD_CENTER", "SELECT": "DPAD_CENTER", "UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT",
        "RIGHT": "DPAD_RIGHT", "PLAY_PAUSE": "MEDIA_PLAY_PAUSE", "NEXT": "MEDIA_NEXT", "PREVIOUS": "MEDIA_PREVIOUS",
        "MUTE": "VOLUME_MUTE"}
REMOTE = f"/data/local/tmp/uiqa-{os.getpid()}.mp4"


class Device:
    surface = "android"

    def __init__(self, target, capture="screenrecord", size=None, max_s=170):
        self.adb = list(target.get("adb", ["adb"])) + ["-s", target["serial"]]
        self.mode = capture
        self.size = size or target.get("record_size", "1280x720")
        self.max_s = max_s
        self.inputs = []
        self._rec = None
        self._shots = []
        self._stop = threading.Event()

    def sh(self, cmd, timeout=30):
        p = subprocess.run(self.adb + ["shell", cmd], capture_output=True, timeout=timeout)
        if p.returncode != 0:
            raise RuntimeError(f"adb shell {cmd!r}: {p.stderr.decode(errors='replace')[-300:]}")
        return p.stdout.decode(errors="replace")

    def now_ms(self):
        return int(self.sh("date +%s%N").strip()) / 1e6

    def focus(self):
        out = self.sh("dumpsys window | grep -m1 mCurrentFocus")
        return out.strip()

    def screencap(self):
        p = subprocess.run(self.adb + ["exec-out", "screencap", "-p"], capture_output=True, timeout=30)
        return p.stdout

    # -- capture
    def start(self):
        if self.mode == "screenrecord":
            self.sh(f"rm -f {REMOTE}")
            self._rec = subprocess.Popen(self.adb + ["shell", f"screenrecord --verbose --time-limit {self.max_s} "
                                                     f"--size {self.size} --bit-rate 8000000 {REMOTE}"],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            deadline = time.time() + 6
            buf = b""
            while time.time() < deadline and b"Content area" not in buf:
                line = self._rec.stdout.readline()
                if not line:
                    break
                buf += line
            if b"Content area" not in buf:
                raise RuntimeError(f"screenrecord did not start: {buf.decode(errors='replace')[-300:]}")
            threading.Thread(target=self._rec.stdout.read, daemon=True).start()   # drain
        else:
            def loop():
                while not self._stop.is_set():
                    t = time.time() * 1000
                    png = self.screencap()
                    self._shots.append(((t + time.time() * 1000) / 2, png))
            self._host_offset = self.now_ms() - time.time() * 1000
            self._t = threading.Thread(target=loop, daemon=True)
            self._t.start()
        time.sleep(0.5)

    def stop(self, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        if self.mode == "screenrecord":
            time.sleep(1.0)    # tail: the last input's frames must be out before the stop
            subprocess.run(self.adb + ["shell", f"pkill -INT -f {REMOTE}"],
                           capture_output=True, timeout=15)
            try:
                self._rec.wait(15)
            except subprocess.TimeoutExpired:
                self._rec.kill()
            time.sleep(0.5)
            local = os.path.join(out_dir, "rec.mp4")
            with open(local, "wb") as f:
                subprocess.run(self.adb + ["exec-out", "cat", REMOTE], stdout=f, timeout=120, check=True)
            self.sh(f"rm -f {REMOTE}")
            return local
        self._stop.set()
        self._t.join(30)
        return None

    def _timed(self, cmd, step, label):
        out = self.sh(f"date +%s%N; {cmd} >/dev/null; date +%s%N")
        a, b = [int(x) / 1e6 for x in out.split()[-2:]]
        self.inputs.append({"step": step, "label": label, "dev_ms": (a + b) / 2, "window_ms": round(b - a, 1)})

    # -- inputs
    def key(self, name, step, label, long=False):
        k = KEYS.get(name.upper(), name.upper())
        if not k.isdigit() and not k.startswith("KEYCODE_"):
            k = "KEYCODE_" + k
        self._timed(f"cmd input keyevent {'--longpress ' if long else ''}{k}", step, label)

    def tap(self, x, y, step, label, hold_ms=0):
        if hold_ms:
            self._timed(f"cmd input swipe {int(x)} {int(y)} {int(x)} {int(y)} {int(hold_ms)}", step, label)
        else:
            self._timed(f"cmd input tap {int(x)} {int(y)}", step, label)

    def swipe(self, x1, y1, x2, y2, ms, step, label):
        self._timed(f"cmd input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(ms)}", step, label)

    def type(self, text, step, label):
        self._timed("cmd input text " + shlex.quote(text.replace(" ", "%s")), step, label)

    # -- results
    def write(self, out_dir, local):
        if self.mode == "screenrecord":
            times = media.android_frame_times(local)
            notes = []
            if not times:
                pts = media.video_pts(local)
                # Without the metadata track: assume the first frame came right after start.
                t0 = self.inputs[0]["dev_ms"] - 500 if self.inputs else 0
                times = [t0 + p * 1000 for p in pts]
                notes.append("no frame timestamp track: frame times are pts from an estimated start (+-200 ms)")
            t0 = times[0] if times else 0
            return {"frames": {"kind": "video", "file": "rec.mp4", "t_ms": [round(t - t0, 2) for t in times]},
                    "inputs": [{"step": i["step"], "label": i["label"], "t_ms": round(i["dev_ms"] - t0, 2),
                                "window_ms": i["window_ms"], "source": "device date around cmd input"}
                               for i in self.inputs],
                    "long_tasks": [], "notes": notes}
        os.makedirs(os.path.join(out_dir, "frames"), exist_ok=True)
        shots = sorted(self._shots)
        files = []
        for k, (_t, png) in enumerate(shots):
            files.append(f"frames/{k:05d}.png")
            open(os.path.join(out_dir, files[-1]), "wb").write(png)
        t0 = shots[0][0] if shots else 0
        return {"frames": {"kind": "images", "files": files, "t_ms": [round(t - t0, 2) for t, _ in shots]},
                "inputs": [{"step": i["step"], "label": i["label"],
                            "t_ms": round(i["dev_ms"] - self._host_offset - t0, 2), "window_ms": i["window_ms"],
                            "source": "device date, mapped to host clock"} for i in self.inputs],
                "long_tasks": [], "notes": ["screencap bursts: frame pacing not meaningful"]}

    def close(self):
        pass
