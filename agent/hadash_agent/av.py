"""The screen's microphone, speaker and camera (#232).

A wall screen on a mini PC or a Pi can have a USB microphone, a speaker and a
camera. This module is how the agent knows about them, and how an admin tests
them from the screen's Device page:

- **What is there.** Sound devices are asked of the sound server (PipeWire,
  through its PulseAudio protocol: `pactl -f json list sinks|sources`), each
  with a stable id (the server's node name, which names the USB device and
  survives a reboot and another port) and a person's name for it. Cameras are
  read from sysfs (`/sys/class/video4linux`), with the `/dev/v4l/by-id` name
  as the stable id. Looking costs two small kernel reads a tick; the sound
  server is asked only when those change (a device plugged in or pulled), at
  start, and when a setting changes.
- **Which is used.** The admin's choice per screen, or "automatic": a USB
  device before a built-in one, HDMI sound last (`pick`). The choice is made
  the sound server's default, so the kiosk browser and the voice satellite
  (voice.py) use it without being told, and the volumes are set there.
- **The tests.** Microphone level (about 3 s read with `parec`; only levels
  leave this process, never the sound), speaker (a short tone this module
  makes from arithmetic, `paplay`), camera (one still, `v4l2-ctl`). Each runs
  on a worker thread, one at a time, and ends in a plain result code.

Privacy: nothing here opens the microphone or the camera except a test an
admin asked for. Listing devices opens neither.

Everything that touches the system goes through `run` (a subprocess runner)
and a few paths, all injectable, so the tests run without sound hardware.
"""

from __future__ import annotations

import array
import json
import math
import os
import re
import struct
import subprocess
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: The sound server install.sh sets up for a kiosk that has no login session
#: (systemd/hadash-audio*.service): its runtime directory, and the PulseAudio
#: socket in it. A screen on somebody's desktop uses that session's instead.
AUDIO_RUNTIME = Path("/run/hadash-audio")

RATE = 16000
MIC_SECONDS = 3.0
#: Buckets in the level series the admin draws.
LEVEL_BUCKETS = 30
#: Peak, dBFS: below the first nothing was heard, below the second it is low.
SILENT_DB = -60.0
LOW_DB = -30.0
#: Longest a tool may take before the test says so.
TOOL_TIMEOUT = 10.0
MAX_STILL_BYTES = 4 * 1024 * 1024
#: Whether the manager works on threads of its own; the tests turn it off.
THREADED = True

Run = Callable[..., "subprocess.CompletedProcess[bytes]"]


def _run(argv: list[str], *, timeout: float = TOOL_TIMEOUT, env: dict | None = None,
         ) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # list argv, fixed tools
        argv, capture_output=True, timeout=timeout, env=env, check=False,
        stdin=subprocess.DEVNULL,
    )


def pulse_env(runtime: Path = AUDIO_RUNTIME, environ: dict | None = None) -> dict:
    """The environment the sound tools run in: the kiosk's own sound server
    when there is one, else whatever session this process is in."""
    env = dict(os.environ if environ is None else environ)
    socket = runtime / "pulse" / "native"
    if socket.exists():
        env["PULSE_SERVER"] = f"unix:{socket}"
        env["XDG_RUNTIME_DIR"] = str(runtime)
    return env


# --- what is there --------------------------------------------------------------


def _bus(properties: dict, name: str) -> str:
    bus = str(properties.get("device.bus") or "").lower()
    if bus in ("usb", "bluetooth"):
        return bus
    if "hdmi" in name.lower() or "hdmi" in str(properties.get("device.profile.name", "")).lower():
        return "hdmi"
    return "built_in"


def _devices(raw: bytes, *, sources: bool) -> list[dict]:
    try:
        entries = json.loads(raw or b"[]")
    except ValueError:
        return []
    found = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if not name:
            continue
        # A sink's monitor is what it plays, not a microphone.
        if sources and (name.endswith(".monitor")
                        or str(entry.get("monitor_of_sink") or "") not in ("", "n/a", "None")):
            continue
        properties = entry.get("properties") if isinstance(entry.get("properties"), dict) else {}
        if str(properties.get("device.class") or "") == "monitor":
            continue
        found.append({
            "id": name[:200],
            "name": str(entry.get("description") or properties.get("device.description")
                        or name)[:120],
            "bus": _bus(properties, name),
        })
    return found


def list_audio(run: Run = _run, env: dict | None = None) -> dict:
    """The sound server's outputs and inputs, or why they cannot be asked:
    `no_tools` (pactl is not installed) or `no_service` (nothing answers)."""
    out: dict[str, Any] = {"ok": False, "inputs": [], "outputs": []}
    for key, what in (("outputs", "sinks"), ("inputs", "sources")):
        try:
            done = run(["pactl", "-f", "json", "list", what], timeout=5.0, env=env)
        except FileNotFoundError:
            return {**out, "why": "no_tools"}
        except (OSError, subprocess.SubprocessError):
            return {**out, "why": "no_service"}
        if done.returncode != 0:
            return {**out, "why": "no_service"}
        out[key] = _devices(done.stdout, sources=key == "inputs")
    out["ok"] = True
    return out


def alsa_cards(proc: Path = Path("/proc/asound")) -> list[dict]:
    """The kernel's sound cards, for a screen whose sound server is not set
    up: enough to say "there is a USB microphone here"."""
    try:
        text = (proc / "cards").read_text(errors="replace")
    except OSError:
        return []
    cards = []
    for match in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(\S+)\s+-\s+(.+)$", text, re.MULTILINE):
        index, _card, driver, name = match.groups()
        capture = False
        try:
            capture = any(p.name.endswith("c") for p in (proc / f"card{index}").glob("pcm*"))
        except OSError:
            pass
        cards.append({
            "name": name.strip()[:120],
            "bus": "usb" if driver.lower().startswith("usb") else
                   "hdmi" if "hdmi" in name.lower() else "built_in",
            "capture": capture,
        })
    return cards


def list_cameras(sys_dir: Path = Path("/sys/class/video4linux"),
                 dev_dir: Path = Path("/dev")) -> list[dict]:
    """Video capture devices: one per camera (its first node; the others carry
    metadata), with `/dev/v4l/by-id`'s name as the id where there is one."""
    by_id: dict[str, str] = {}
    try:
        for link in sorted((dev_dir / "v4l" / "by-id").iterdir()):
            by_id.setdefault(os.path.basename(os.path.realpath(link)), link.name)
    except OSError:
        pass
    cameras = []
    try:
        nodes = sorted(sys_dir.iterdir(), key=lambda p: (len(p.name), p.name))
    except OSError:
        return []
    for node in nodes:
        if not node.name.startswith("video"):
            continue
        try:
            if (node / "index").read_text().strip() != "0":
                continue
            name = (node / "name").read_text(errors="replace").strip()
        except OSError:
            continue
        try:
            where = os.path.realpath(node / "device")
        except OSError:
            where = ""
        # A Pi's codec and ISP nodes are video devices and not cameras.
        if re.search(r"bcm2835-(codec|isp)|pispbe|rpivid|hevc", name, re.IGNORECASE):
            continue
        cameras.append({
            "id": (by_id.get(node.name) or name)[:200],
            "name": name[:120],
            "bus": "usb" if "/usb" in where else "built_in",
            "node": node.name,
        })
    return cameras


def signature(proc: Path = Path("/proc/asound"),
              sys_dir: Path = Path("/sys/class/video4linux")) -> str:
    """What changes when a sound card or a camera comes or goes: two small
    kernel reads, cheap enough for every tick."""
    try:
        cards = (proc / "cards").read_text(errors="replace")
    except OSError:
        cards = ""
    try:
        videos = ",".join(sorted(os.listdir(sys_dir)))
    except OSError:
        videos = ""
    return f"{cards}|{videos}"


_RANK = {"usb": 0, "bluetooth": 1, "built_in": 2, "hdmi": 3}


def pick(devices: list[dict], wanted: str | None) -> tuple[dict | None, bool]:
    """The device to use and whether it was chosen automatically: the admin's
    when it is there, else a USB device before a built-in one, HDMI last."""
    for device in devices:
        if wanted and device.get("id") == wanted:
            return device, False
    if not devices:
        return None, True
    return min(devices, key=lambda d: _RANK.get(str(d.get("bus")), 2)), True


# --- the tests ------------------------------------------------------------------


def levels(pcm: bytes) -> dict:
    """Peak and RMS (dBFS) of 16-bit mono sound, a small series of levels
    (0-100 per bucket) and the verdict. The sound itself goes nowhere."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if struct.pack("=h", 1) != struct.pack("<h", 1):  # pragma: no cover - big-endian host
        samples.byteswap()
    if not samples:
        return {"result": "silent", "peak_db": None, "rms_db": None, "series": []}

    def db(value: float) -> float:
        return round(20 * math.log10(max(value, 1.0) / 32768.0), 1)

    peak = max(abs(s) for s in samples)
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    size = max(1, len(samples) // LEVEL_BUCKETS)
    series = []
    for start in range(0, size * LEVEL_BUCKETS, size):
        bucket = samples[start:start + size]
        if not bucket:
            break
        top = max(abs(s) for s in bucket)
        # -60 dBFS..0 on a 0..100 scale, so quiet speech still shows.
        series.append(max(0, min(100, round((db(top) + 60) * 100 / 60))))
    peak_db = db(peak)
    result = "silent" if peak_db < SILENT_DB else "low" if peak_db < LOW_DB else "good"
    return {"result": result, "peak_db": peak_db, "rms_db": db(rms), "series": series}


def mic_test(device: dict | None, *, env: dict | None = None, seconds: float = MIC_SECONDS,
             popen: Callable[..., Any] = subprocess.Popen) -> dict:
    """Listen for about three seconds and say how loud it was."""
    if device is None:
        return {"ok": False, "result": "no_microphone"}
    wanted = int(RATE * 2 * seconds)
    try:
        proc = popen(  # list argv, fixed tool
            ["parec", f"--device={device['id']}", f"--rate={RATE}", "--channels=1",
             "--format=s16le", "--raw", "--latency-msec=50"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env,
        )
    except FileNotFoundError:
        return {"ok": False, "result": "no_tools"}
    except OSError:
        return {"ok": False, "result": "failed"}
    chunks: list[bytes] = []

    def read() -> None:
        got = 0
        while got < wanted:
            chunk = proc.stdout.read(min(4096, wanted - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)

    reader = threading.Thread(target=read, name="av-mic-read", daemon=True)
    reader.start()
    reader.join(seconds + 4.0)
    try:
        proc.kill()
        proc.wait(timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass
    pcm = b"".join(chunks)
    if len(pcm) < wanted // 4:
        # The microphone gave (almost) nothing in the time: it did not answer.
        return {"ok": False, "result": "failed", "device": device["name"]}
    return {"ok": True, "device": device["name"], **levels(pcm)}


def test_tone(path: Path) -> Path:
    """The speaker test's sound: two soft rising notes, made here from
    arithmetic (nothing recorded, nothing to license), written once."""
    if path.exists() and path.stat().st_size > 44:
        return path
    rate = 44100
    frames = array.array("h")
    for freq, length in ((660.0, 0.35), (880.0, 0.55)):
        count = int(rate * length)
        for i in range(count):
            # A quick attack and a long decay, so it reads as a chime.
            envelope = min(1.0, i / (rate * 0.01)) * math.exp(-3.5 * i / count)
            value = math.sin(2 * math.pi * freq * i / rate) + 0.3 * math.sin(
                4 * math.pi * freq * i / rate)
            frames.append(int(12000 * envelope * value))
    if struct.pack("=h", 1) != struct.pack("<h", 1):  # pragma: no cover - big-endian host
        frames.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(frames.tobytes())
    return path


def speaker_test(device: dict | None, volume: int, tone: Path, *, run: Run = _run,
                 env: dict | None = None) -> dict:
    """Play the test tone on `device` at `volume` percent."""
    if device is None:
        return {"ok": False, "result": "no_speaker"}
    level = max(0, min(100, int(volume)))
    try:
        done = run(
            ["paplay", f"--device={device['id']}", f"--volume={round(65536 * level / 100)}",
             str(test_tone(tone))],
            timeout=TOOL_TIMEOUT, env=env,
        )
    except FileNotFoundError:
        return {"ok": False, "result": "no_tools"}
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "result": "failed", "device": device["name"]}
    if done.returncode != 0:
        return {"ok": False, "result": "failed", "device": device["name"]}
    return {"ok": True, "result": "played", "device": device["name"], "volume": level}


# The Huffman tables of baseline JPEG (ITU T.81, Annex K.3). A USB camera's
# Motion-JPEG frames often leave them out, since every frame uses the same
# ones; a browser will not draw such a frame until they are put back.
_DC_LUMA = ([0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0], list(range(12)))
_DC_CHROMA = ([0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0], list(range(12)))
_AC_LUMA = ([0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D], [
    0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61,
    0x07, 0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52,
    0xD1, 0xF0, 0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25,
    0x26, 0x27, 0x28, 0x29, 0x2A, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45,
    0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64,
    0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83,
    0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99,
    0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6,
    0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3,
    0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8,
    0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA,
])
_AC_CHROMA = ([0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77], [
    0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61,
    0x71, 0x13, 0x22, 0x32, 0x81, 0x08, 0x14, 0x42, 0x91, 0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33,
    0x52, 0xF0, 0x15, 0x62, 0x72, 0xD1, 0x0A, 0x16, 0x24, 0x34, 0xE1, 0x25, 0xF1, 0x17, 0x18,
    0x19, 0x1A, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44,
    0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63,
    0x64, 0x65, 0x66, 0x67, 0x68, 0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A,
    0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97,
    0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4,
    0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA,
    0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7,
    0xE8, 0xE9, 0xEA, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8, 0xF9, 0xFA,
])
HUFFMAN_TABLES = ((0x00, _DC_LUMA), (0x10, _AC_LUMA), (0x01, _DC_CHROMA), (0x11, _AC_CHROMA))


def _dht_segment() -> bytes:
    body = b"".join(bytes([table]) + bytes(bits) + bytes(values)
                    for table, (bits, values) in HUFFMAN_TABLES)
    return b"\xff\xc4" + struct.pack(">H", len(body) + 2) + body


def with_huffman_tables(jpeg: bytes) -> bytes:
    """A camera's Motion-JPEG frame as a JPEG any viewer draws: the standard
    Huffman tables put in before the scan when the frame carries none."""
    at = 2
    while at + 4 <= len(jpeg) and jpeg[at] == 0xFF:
        marker = jpeg[at + 1]
        if marker == 0xC4:
            return jpeg
        if marker == 0xDA:
            return jpeg[:at] + _dht_segment() + jpeg[at:]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            at += 2
            continue
        at += 2 + struct.unpack(">H", jpeg[at + 2:at + 4])[0]
    return jpeg


def camera_still(camera: dict | None, *, run: Run = _run, dev_dir: Path = Path("/dev"),
                 work: Path | None = None) -> tuple[dict, bytes | None]:
    """One frame from the camera, as a JPEG, and the result."""
    if camera is None:
        return {"ok": False, "result": "no_camera"}, None
    name = camera["name"]
    handle, target = tempfile.mkstemp(prefix="hf-still-", suffix=".jpg",
                                      dir=str(work) if work else None)
    os.close(handle)
    try:
        try:
            done = run(
                ["v4l2-ctl", "-d", str(dev_dir / camera["node"]),
                 "--set-fmt-video=width=1280,height=720,pixelformat=MJPG",
                 "--stream-mmap=3", "--stream-skip=4", "--stream-count=1",
                 f"--stream-to={target}"],
                timeout=8.0,
            )
        except FileNotFoundError:
            return {"ok": False, "result": "no_tools", "device": name}, None
        except subprocess.TimeoutExpired:
            return {"ok": False, "result": "no_answer", "device": name}, None
        except (OSError, subprocess.SubprocessError):
            return {"ok": False, "result": "failed", "device": name}, None
        said = (done.stderr or b"").decode(errors="replace").lower()
        if "busy" in said:
            return {"ok": False, "result": "busy", "device": name}, None
        try:
            with open(target, "rb") as picture:
                image = picture.read(MAX_STILL_BYTES + 1)
        except OSError:
            image = b""
        if not image:
            return {"ok": False, "result": "no_answer", "device": name}, None
        if not image.startswith(b"\xff\xd8") or len(image) > MAX_STILL_BYTES:
            # The camera has no Motion-JPEG mode: its raw frame is not a picture
            # a browser can show, and this agent carries no encoder.
            return {"ok": False, "result": "no_jpeg", "device": name}, None
        return {"ok": True, "result": "ok", "device": name}, with_huffman_tables(image)
    finally:
        try:
            os.unlink(target)
        except OSError:
            pass


# --- the manager ----------------------------------------------------------------

SETTINGS = ("microphone", "speaker", "camera", "speaker_volume", "microphone_volume")
TESTS = ("microphone", "speaker", "camera")


class AvManager:
    """What the agent holds about its sound and camera devices: the list, the
    settings, which were picked, and the one test that may run at a time.

    `poll()` is called every tick and is nearly free; the sound server is
    asked on a worker thread, so nothing here blocks the main loop.
    """

    def __init__(
        self,
        state_dir: Path,
        *,
        run: Run | None = None,
        popen: Callable[..., Any] | None = None,
        env: Callable[[], dict] | None = None,
        cameras: Callable[[], list[dict]] | None = None,
        cards: Callable[[], list[dict]] | None = None,
        sign: Callable[[], str] | None = None,
        post_result: Callable[[dict], Any] | None = None,
        post_still: Callable[[str, bytes], Any] | None = None,
        on_change: Callable[[], None] | None = None,
        threaded: bool | None = None,
    ) -> None:
        # Looked up now, not when the class was made, so the tests' pins on
        # this module (tests/conftest.py) hold for an agent built with none.
        self._state_dir = state_dir
        self._run = run or _run
        self._popen = popen or subprocess.Popen
        self._env = env or pulse_env
        self._cameras = cameras or list_cameras
        self._cards = cards or alsa_cards
        self._sign = sign or signature
        self._threaded = THREADED if threaded is None else threaded
        self._post_result = post_result
        self._post_still = post_still
        self._on_change = on_change
        self._lock = threading.Lock()
        self._settings: dict[str, Any] = {}
        self._signature: str | None = None
        self._snapshot: dict | None = None
        self._unsent = False
        self._refreshing = False
        self._again = False
        self._testing = False
        self._applied: tuple | None = None

    # --- the list ---------------------------------------------------------------

    def poll(self) -> None:
        """Every tick: look again only when a device came or went."""
        try:
            now = self._sign()
        except Exception:  # noqa: BLE001 - never lose a tick over it
            return
        if now != self._signature:
            self._signature = now
            self.refresh()

    def refresh(self) -> None:
        """Ask the sound server what is there, off the main loop."""
        with self._lock:
            if self._refreshing:
                self._again = True
                return
            self._refreshing = True
        self._spawn(self._refresh, "av-refresh")

    def _spawn(self, target: Callable[[], None], name: str) -> None:
        if self._threaded:
            threading.Thread(target=target, name=name, daemon=True).start()
        else:
            target()

    def _refresh(self) -> None:
        try:
            while True:
                # A USB sound card is a kernel device a moment before the
                # sound server lists it.
                if self._threaded:
                    time.sleep(1.5)
                snapshot = self._look()
                with self._lock:
                    changed = snapshot != self._snapshot
                    self._snapshot = snapshot
                    self._unsent = self._unsent or changed
                    again, self._again = self._again, False
                self._apply(snapshot)
                if changed:
                    log.info(
                        "av_devices",
                        inputs=len(snapshot["audio"]["inputs"]),
                        outputs=len(snapshot["audio"]["outputs"]),
                        cameras=len(snapshot["cameras"]),
                        why=snapshot["audio"].get("why"),
                    )
                    if self._on_change:
                        self._on_change()
                if not again:
                    return
        except Exception:
            log.exception("av_refresh_failed")
        finally:
            with self._lock:
                self._refreshing = False

    def _look(self) -> dict:
        audio = list_audio(self._run, self._env())
        if not audio["ok"]:
            # No sound server: say what the kernel sees, so the admin knows
            # there is something to set up.
            audio["hardware"] = self._cards()
        cameras = self._cameras()
        settings = dict(self._settings)
        microphone, mic_auto = pick(audio["inputs"], settings.get("microphone"))
        speaker, speaker_auto = pick(audio["outputs"], settings.get("speaker"))
        camera, camera_auto = pick(cameras, settings.get("camera"))
        return {
            "audio": audio,
            "cameras": [{k: v for k, v in c.items() if k != "node"} for c in cameras],
            "picked": {
                "microphone": microphone and microphone["id"],
                "microphone_auto": mic_auto,
                "speaker": speaker and speaker["id"],
                "speaker_auto": speaker_auto,
                "camera": camera and camera["id"],
                "camera_auto": camera_auto,
            },
        }

    def _apply(self, snapshot: dict) -> None:
        """Make the picked devices the sound server's defaults, at the set
        volumes: the browser and the voice satellite then use them."""
        if not snapshot["audio"]["ok"]:
            return
        picked = snapshot["picked"]
        settings = dict(self._settings)
        wanted = (picked["speaker"], picked["microphone"],
                  settings.get("speaker_volume"), settings.get("microphone_volume"))
        if wanted == self._applied:
            return
        env = self._env()
        commands = []
        if picked["speaker"]:
            commands.append(["pactl", "set-default-sink", picked["speaker"]])
            if isinstance(settings.get("speaker_volume"), int):
                commands.append(["pactl", "set-sink-volume", picked["speaker"],
                                 f"{settings['speaker_volume']}%"])
        if picked["microphone"]:
            commands.append(["pactl", "set-default-source", picked["microphone"]])
            if isinstance(settings.get("microphone_volume"), int):
                commands.append(["pactl", "set-source-volume", picked["microphone"],
                                 f"{settings['microphone_volume']}%"])
        ok = True
        for argv in commands:
            try:
                ok = self._run(argv, timeout=5.0, env=env).returncode == 0 and ok
            except (OSError, subprocess.SubprocessError):
                ok = False
        if ok:
            self._applied = wanted
        else:
            log.warning("av_defaults_failed", speaker=picked["speaker"],
                        microphone=picked["microphone"])

    # --- settings and the report ------------------------------------------------

    def apply_settings(self, served: Any) -> None:
        """The screen's choices as the server serves them (`av` in the config
        and the report reply). Absent: unchanged."""
        if not isinstance(served, dict):
            return
        settings = {key: served.get(key) for key in SETTINGS}
        if settings != self._settings:
            self._settings = settings
            self.refresh()

    def report_fields(self, wanted: bool = False) -> dict:
        """`av` for the report, when it changed since it was last sent (or the
        server asked for it again): a steady screen sends nothing."""
        with self._lock:
            if self._snapshot is None or not (self._unsent or wanted):
                return {}
            self._unsent = False
            return {"av": self._snapshot}

    def not_heard(self) -> None:
        """The report that carried the list did not arrive: send it again."""
        with self._lock:
            self._unsent = True

    @property
    def snapshot(self) -> dict | None:
        return self._snapshot

    # --- sound setup state -------------------------------------------------------

    def duck(self, on: bool) -> None:
        """Lower (or restore) what the kiosk browser is playing while the
        voice satellite listens and speaks through the same speaker."""
        env = self._env()
        try:
            done = self._run(["pactl", "-f", "json", "list", "sink-inputs"], timeout=3.0, env=env)
            inputs = json.loads(done.stdout or b"[]") if done.returncode == 0 else []
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        for entry in inputs if isinstance(inputs, list) else []:
            properties = entry.get("properties") if isinstance(entry, dict) else None
            if not isinstance(properties, dict):
                continue
            who = f"{properties.get('application.name', '')} " \
                  f"{properties.get('application.process.binary', '')}".lower()
            if "chrom" not in who:
                continue
            try:
                self._run(["pactl", "set-sink-input-volume", str(int(entry["index"])),
                           "25%" if on else "100%"], timeout=3.0, env=env)
            except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
                continue

    # --- the tests --------------------------------------------------------------

    def test(self, directive: dict) -> bool:
        """Start a test the admin asked for. False when it was not started
        (one is running, or the request makes no sense); the answer to the
        admin is posted either way."""
        kind = directive.get("test")
        request = str(directive.get("id") or "")[:64]
        if kind not in TESTS or not request:
            log.warning("av_test_rejected", directive=str(directive)[:120])
            return False
        with self._lock:
            if self._testing:
                self._answer({"id": request, "test": kind, "ok": False, "result": "busy_test"})
                return False
            self._testing = True
        self._spawn(lambda: self._test(kind, request, directive), f"av-test-{kind}")
        return True

    def _answer(self, result: dict) -> None:
        if self._post_result is None:
            return
        try:
            self._post_result(result)
        except Exception:  # a lost answer is the admin's timeout
            log.exception("av_test_answer_failed")

    def _test(self, kind: str, request: str, directive: dict) -> None:
        try:
            snapshot = self._snapshot or self._look()
            audio = snapshot["audio"]
            env = self._env()
            picked = snapshot["picked"]

            def chosen(devices: list[dict], default: str | None) -> dict | None:
                wanted = directive.get("device") or default
                return next((d for d in devices if d["id"] == wanted), None)

            image = None
            if kind == "camera":
                cameras = self._cameras()
                result, image = camera_still(chosen(cameras, picked["camera"]), run=self._run)
            elif not audio["ok"]:
                result = {"ok": False, "result": audio.get("why") or "no_service"}
            elif kind == "microphone":
                result = mic_test(chosen(audio["inputs"], picked["microphone"]), env=env,
                                  popen=self._popen)
            else:
                volume = directive.get("volume")
                result = speaker_test(
                    chosen(audio["outputs"], picked["speaker"]),
                    volume if isinstance(volume, int) else 60,
                    self._state_dir / "av" / "test-tone.wav", run=self._run, env=env,
                )
            log.info("av_test", test=kind, result=result.get("result"), ok=result.get("ok"))
            if image is not None and self._post_still is not None:
                try:
                    sent = bool(self._post_still(request, image))
                except Exception:  # noqa: BLE001
                    sent = False
                if not sent:
                    result = {"ok": False, "result": "failed", "device": result.get("device")}
            self._answer({"id": request, "test": kind, **result})
        except Exception:
            log.exception("av_test_failed", test=kind)
            self._answer({"id": request, "test": kind, "ok": False, "result": "failed"})
        finally:
            with self._lock:
                self._testing = False
