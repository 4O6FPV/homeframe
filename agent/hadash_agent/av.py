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
- **A microphone that sends nothing.** A USB microphone that is listed and
  gives no data at all (`no_data`) may be one with a known fault that only
  root can put right (hadash-helper `audio-quirks`, which holds the table of
  such devices): the agent asks root once and tests once more.
- **A microphone array's voice channel.** A few USB microphones send several
  channels of which one is the voice (`VOICE_SOURCES`); the sound server
  would mix that one with raw and silent ones. The agent keeps a one-channel
  source made of the voice channel alone (`hf_voice_mic`), lists it as that
  device's microphone in place of the many-channel one, and picks it first.
- **Sound setup.** What root's `sound` job last said (`sound-result.json`:
  running, done, or failed and why) rides the report, so the admin sees it
  whether or not the voice assistant is on.

Privacy: nothing here opens the microphone or the camera except a test an
admin asked for. Listing devices opens neither. (Who's looking, when it is
switched on for this screen's camera, is looking.py; the house camera, when it
is switched on, is camera.py, and while it has the camera the test says so
instead of taking a picture: `camera_use`.)

Everything that touches the system goes through `run` (a subprocess runner)
and a few paths, all injectable, so the tests run without sound hardware.
"""

from __future__ import annotations

import array
import json
import math
import os
import re
import secrets
import struct
import subprocess
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.camera import CAMERA_TEST, HOUSE_CAMERA, CameraUse
from hadash_agent.logging import get_logger
from hadash_agent.picture import probe as probe_picture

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
#: How loud the chosen speaker is when the admin has set no volume: the sound
#: server brings a new device up at 40%, which is quiet on a small USB
#: speaker. The per-screen `speaker_volume` replaces it.
DEFAULT_SPEAKER_VOLUME = 80
#: Root's results (hadash-helper): sound setup, and the sound device check.
ROOT_STATE = Path("/var/lib/hadash-update")
HELPER = Path("/usr/lib/hadash-agent/hadash-helper")
#: How long root may take to check a silent microphone and put it right (a
#: device that restarts itself is back in about 8 s).
REPAIR_WAIT_S = 60.0
#: How long a voice source that was just made is listened to (`_listen_once`),
#: and how often one run of the agent asks root to put a silent one right.
VOICE_LISTEN_S = 1.0
VOICE_REPAIRS = 2
#: How often the sound server is asked whether a voice source is still there.
VOICE_CHECK_S = 60.0
#: How often the camera test tries a camera the house camera's stream was
#: asked to give up, half a second apart, until the stream has closed it.
STREAM_LETS_GO_TRIES = 20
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


def _percent(entry: Any) -> int | None:
    """A sink's or source's own level as `pactl -f json` says it (its loudest
    channel), percent; None when it does not say."""
    volume = entry.get("volume") if isinstance(entry, dict) else None
    found = []
    for channel in volume.values() if isinstance(volume, dict) else []:
        try:
            found.append(round(int(channel["value"]) * 100 / 65536))
        except (KeyError, TypeError, ValueError):
            continue
    return max(found) if found else None


def device_levels(raw: bytes) -> dict[str, int]:
    """Each listed device's level by its id, for the screen's own Volume
    sheet to open at when no level is saved for it."""
    try:
        entries = json.loads(raw or b"[]")
    except ValueError:
        return {}
    levels = {}
    for entry in entries if isinstance(entries, list) else []:
        level = _percent(entry)
        if level is not None and isinstance(entry.get("name"), str):
            levels[entry["name"][:200]] = level
    return levels


def _hex_id(value: Any) -> int | None:
    """A USB id as the sound server says it: "0x2886" or "2886"."""
    try:
        return int(str(value).strip().lower().removeprefix("0x"), 16)
    except ValueError:
        return None


def source_details(raw: bytes) -> dict[str, dict]:
    """What `pick` and the report do not need and the voice-channel rule
    does, per source name: USB ids, the channel map, the server's index (new
    each time a device comes back)."""
    try:
        entries = json.loads(raw or b"[]")
    except ValueError:
        return {}
    found: dict[str, dict] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        properties = entry.get("properties") if isinstance(entry.get("properties"), dict) else {}
        channels = entry.get("channel_map")
        found[str(entry["name"])] = {
            "vendor": _hex_id(properties.get("device.vendor.id")),
            "product": _hex_id(properties.get("device.product.id")),
            "channels": [c.strip() for c in channels.split(",")] if isinstance(channels, str)
                        else [str(c) for c in channels] if isinstance(channels, list) else [],
            "index": entry.get("index"),
        }
    return found


#: USB microphone arrays whose voice is one channel of several. Another
#: device is another row: its ids, the channel that carries the voice, and
#: the name of the one-channel source made of it.
#:
#: xvf3800-voice-channel: the XMOS XVF3800 on Seeed's reSpeaker Flex sends 6
#: channels (0: the processed, beamformed voice; 1 and 4 silent; 2, 3, 5 raw
#: microphones). The sound server's profile takes three of them as
#: front-left, front-right and lfe, and a one-channel listener (the voice
#: satellite, the microphone test) got the voice mixed with a silent channel
#: and a raw microphone: 10 to 13 dB quieter than other satellites, worse
#: transcripts, and speaker identification failed for everybody.
VOICE_SOURCES = (
    {"id": "xvf3800-voice-channel", "vendor": 0x2886, "products": (0x001E,),
     "channel": "front-left", "source": "hf_voice_mic",
     # The voice channel has the device's own speaker canceled out of it
     # (measured on the first one: the satellite's wake sound, loud on a raw
     # microphone channel, did not show above the room's silence on this
     # one). So the satellite may listen while its wake sound plays.
     "cancels_echo": True},
)


#: In `voice_plan`'s `made_for`: no device's index, so the source is remade.
_NOT_THIS_ONE = object()


def source_cancels_echo(source: str | None) -> bool:
    """Whether a microphone (a source name) is a voice channel that has its
    own device's speaker canceled out of it."""
    return any(rule["source"] == source and rule.get("cancels_echo") for rule in VOICE_SOURCES)


def voice_rule(detail: dict | None) -> dict | None:
    """The `VOICE_SOURCES` row for a source, when it is such a device and
    really has the channel among several."""
    if not detail:
        return None
    for rule in VOICE_SOURCES:
        if detail.get("vendor") == rule["vendor"] and detail.get("product") in rule["products"] \
                and len(detail.get("channels") or []) > 1 and rule["channel"] in detail["channels"]:
            return rule
    return None


def voice_plan(inputs: list[dict], details: dict[str, dict], made_for: dict[str, Any]) -> list[dict]:
    """What to do about voice-channel sources, as a list of steps:

    - `load`: the device is there and its voice source is not;
    - `reload`: both are there, and the device is not the one the source was
      made for (it restarted itself or was plugged in again: the source made
      before may be joined to nothing);
    - `unload`: the voice source is there and its device is not.

    `made_for` is {voice source name: the device's server index when this
    agent made it}. A voice source this agent did not make (it restarted, the
    source lived on) is kept as it is: remaking it would stop the satellite
    for nothing."""
    names = {d["id"] for d in inputs}
    steps: list[dict] = []
    wanted: dict[str, dict] = {}
    for device in inputs:
        rule = voice_rule(details.get(device["id"]))
        if rule is not None and rule["source"] not in wanted:
            wanted[rule["source"]] = {"rule": rule, "master": device,
                                      "index": details[device["id"]].get("index")}
    for rule in VOICE_SOURCES:
        source = rule["source"]
        want = wanted.get(source)
        if want is None:
            if source in names:
                steps.append({"do": "unload", "source": source})
            continue
        step = {"source": source, "master": want["master"]["id"], "channel": rule["channel"],
                "index": want["index"]}
        if source not in names:
            steps.append({"do": "load", **step})
        elif source in made_for and made_for[source] != want["index"]:
            steps.append({"do": "reload", **step})
    return steps


def with_voice_sources(inputs: list[dict], details: dict[str, dict]) -> tuple[list[dict], set[str]]:
    """The microphones as people should see them, and the ones to pick first:
    a voice source reads as its device's microphone (its name, USB), and the
    many-channel source it is made of is left out. A device whose voice
    source is not there (it could not be made) is listed as it is."""
    names = {d["id"] for d in inputs}
    shown: list[dict] = []
    hidden: dict[str, dict] = {}
    for device in inputs:
        rule = voice_rule(details.get(device["id"]))
        if rule is not None and rule["source"] in names:
            hidden.setdefault(rule["source"], device)
    masters = {d["id"] for d in hidden.values()}
    for device in inputs:
        if device["id"] in masters:
            continue
        if device["id"] in hidden:
            shown.append({"id": device["id"], "name": hidden[device["id"]]["name"], "bus": "usb"})
        else:
            shown.append(device)
    return shown, set(hidden)


def list_audio(run: Run = _run, env: dict | None = None,
               details: dict[str, dict] | None = None) -> dict:
    """The sound server's outputs and inputs, or why they cannot be asked:
    `no_tools` (pactl is not installed) or `no_service` (nothing answers).
    `details`, when given, is filled with `source_details`."""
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
        if key == "inputs" and details is not None:
            details.update(source_details(done.stdout))
        out.setdefault("volumes", {}).update(device_levels(done.stdout))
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


def pick(devices: list[dict], wanted: str | None,
         first: set[str] | frozenset[str] = frozenset()) -> tuple[dict | None, bool]:
    """The device to use and whether it was chosen automatically: the admin's
    when it is there, else one of `first` (a microphone array's voice
    source), else a USB device before a built-in one, HDMI last."""
    for device in devices:
        if wanted and device.get("id") == wanted:
            return device, False
    if not devices:
        return None, True
    return min(devices, key=lambda d: (d.get("id") not in first,
                                       _RANK.get(str(d.get("bus")), 2))), True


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
        # The microphone is there and gave (almost) no data in the time: not
        # quiet, which is zeros, but nothing. It is not sending sound.
        return {"ok": False, "result": "no_data", "device": device["name"]}
    return {"ok": True, "device": device["name"], **levels(pcm)}


# --- a microphone that sends nothing: ask root ----------------------------------------


def request_repair(run_dir: Path, request: str, helper: Path | None = None) -> bool:
    """Ask root to check the sound devices it knows a fault of (hadash-helper
    `audio-quirks`): a small file `hadash-audio-quirks.path` watches. The
    request says nothing but its id; root decides what, if anything, is done.
    False when there is no helper to ask."""
    if not (helper or HELPER).exists():
        return False
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        temp = run_dir / f".audio-quirks-request.{os.getpid()}"
        temp.write_text(json.dumps({"request": request, "at": int(time.time())}))
        os.replace(temp, run_dir / "audio-quirks-request")
    except OSError as exc:
        log.warning("audio_repair_request_failed", error=str(exc))
        return False
    return True


def repair_result(request: str, root_state: Path | None = None) -> dict | None:
    """Root's answer to `request`, once it is there."""
    try:
        data = json.loads(((root_state or ROOT_STATE) / "audio-quirks.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("request") == request else None


def repair_microphone(run_dir: Path, *, root_state: Path | None = None, helper: Path | None = None,
                      wait: float | None = None, sleep: Callable[[float], Any] = time.sleep,
                      clock: Callable[[], float] = time.monotonic) -> bool:
    """Ask root to put a silent microphone right and wait for its answer.
    True only when root says a device was silent and now gives data."""
    request = secrets.token_hex(16)
    if not request_repair(run_dir, request, helper):
        return False
    deadline = clock() + (REPAIR_WAIT_S if wait is None else wait)
    while clock() < deadline:
        result = repair_result(request, root_state)
        if result is not None:
            devices = result.get("devices")
            outcomes = [d.get("outcome") for d in devices if isinstance(d, dict)] \
                if isinstance(devices, list) else []
            # Root writes the file once before it sends a device its command
            # (so a count of tries survives whatever happens) and that device
            # has no outcome yet: the answer is the file with every outcome.
            if all(isinstance(outcome, str) for outcome in outcomes):
                log.info("audio_repair", outcomes=outcomes)
                return "fixed" in outcomes
        sleep(0.5)
    log.warning("audio_repair_no_answer")
    return False


def sound_setup_state(raw: Any) -> dict | None:
    """Root's `sound-result.json` as the report carries it: `running`, `done`
    or `failed`, why, and when. A file from a helper before 0.7.3 has only
    `ok`; it reads as done or failed."""
    if not isinstance(raw, dict):
        return None
    state = raw.get("state")
    if state not in ("running", "done", "failed"):
        if raw.get("ok") is True:
            state = "done"
        elif raw.get("ok") is False:
            state = "failed"
        else:
            return None
    reason, at = raw.get("reason"), raw.get("at")
    return {
        "state": state,
        "reason": reason[:64] if isinstance(reason, str) and state == "failed" else None,
        "voice": raw.get("voice") is True,
        "at": at[:40] if isinstance(at, str) else None,
    }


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
                 env: dict | None = None, voice: int | None = None) -> dict:
    """Play the test tone on `device` at `volume` percent.

    The volume is the speaker's own (the sound server's volume for that
    device, the one `speaker_volume` sets), and the tone plays at full
    level into it: the test is as loud as everything else the screen plays.
    Turning the tone itself down as well made the test quieter than the
    screen's real sounds.

    `voice`: the voice satellite's own playback level, percent, while it
    runs (voice.py `reply_level`). Its replies go through its player at
    that level and then the speaker's, the two multiplied, so the tone is
    played at that level too and the test is as loud as a reply. The
    player's scale (mpv's `volume`) and the sound server's are the same
    cubic one: N% here is the gain N% is there."""
    if device is None:
        return {"ok": False, "result": "no_speaker"}
    level = max(0, min(100, int(volume)))
    own = None if voice is None else max(0, min(100, int(voice)))
    stream = 65536 if own is None else round(65536 * own / 100)
    try:
        for argv in (["pactl", "set-sink-mute", device["id"], "0"],
                     ["pactl", "set-sink-volume", device["id"], f"{level}%"]):
            run(argv, timeout=5.0, env=env)
        done = run(
            ["paplay", f"--device={device['id']}", f"--volume={stream}", str(test_tone(tone))],
            timeout=TOOL_TIMEOUT, env=env,
        )
    except FileNotFoundError:
        return {"ok": False, "result": "no_tools"}
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "result": "failed", "device": device["name"]}
    if done.returncode != 0:
        return {"ok": False, "result": "failed", "device": device["name"]}
    played = {"ok": True, "result": "played", "device": device["name"], "volume": level}
    return played if own is None else {**played, "voice_volume": own}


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
        on_microphone: Callable[[], None] | None = None,
        repair: Callable[[], bool] | None = None,
        root_state: Path | None = None,
        sleep: Callable[[float], Any] | None = None,
        voice_level: Callable[[], int | None] | None = None,
        probe: Callable[[str], dict] | None = None,
    ) -> None:
        # The voice satellite's own playback level while it runs, so the
        # speaker test is as loud as its replies (`speaker_test`).
        self._voice_level = voice_level
        # Looked up now, not when the class was made, so the tests' pins on
        # this module (tests/conftest.py) hold for an agent built with none.
        self._state_dir = state_dir
        self._run = run or _run
        self._popen = popen or subprocess.Popen
        self._env = env or pulse_env
        self._cameras = cameras or list_cameras
        self._probe = probe or probe_picture
        self._picture_key: tuple | None = None
        self._picture_seen: dict = {}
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
        # Who has the camera (camera.py): the camera test here and the
        # who's-looking watch (looking.py) take it for a moment; the house
        # camera's stream keeps it, and then both stand down.
        self.camera_use = CameraUse()
        # Voice-channel sources this agent made: {name: the device's index
        # then}. `on_microphone`: one was (re)made, so whoever listens on the
        # default microphone (the voice satellite) starts again on it.
        self._voice_made: dict[str, Any] = {}
        self._voice_first: set[str] = set()
        # A voice source was made and nobody has checked that it gives data;
        # and how often this run of the agent asked root to put one right.
        self._voice_unheard = False
        self._voice_repairs = 0
        self._voice_checked = 0.0
        self._voice_reset = False
        # Whether this run of the agent has looked for a second copy of a
        # voice source left by an earlier one (`_voice_sources`).
        self._voice_deduped = False
        self._last_details: dict[str, dict] = {}
        self._on_microphone = on_microphone
        # Asks root to put a silent microphone right; True when it did.
        self._repair = repair
        self._sleep = sleep or (time.sleep if self._threaded else (lambda _s: None))
        # Root's sound setup, as it was last seen and last sent.
        self._root_state = root_state or ROOT_STATE
        self._setup_stamp: tuple | None = None
        self._setup_local: dict | None = None
        self._setup_sent: dict | None = None
        self._levels_lock = threading.Lock()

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
        elif self._voice_first and time.monotonic() - self._voice_checked > VOICE_CHECK_S:
            # A voice source lives in the sound server, not in the kernel: a
            # sound server that restarted has lost it and no card changed.
            self.refresh()
        self._watch_setup()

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
                if changed:
                    # A device that came (back) starts at the sound server's
                    # own volume: the defaults and volumes are set again.
                    self._applied = None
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
                    break
            self._listen_once()
        except Exception:
            log.exception("av_refresh_failed")
        finally:
            with self._lock:
                self._refreshing = False

    def _voice_sources(self, audio: dict, details: dict[str, dict], env: dict) -> dict:
        """Carry out `voice_plan` and hand back the list as it is after."""
        self._voice_checked = time.monotonic()
        steps = voice_plan(audio["inputs"], details, self._voice_made)
        if not steps and not self._voice_deduped:
            # Once per run, when the source is there and nothing is to be
            # done: an agent before 0.7.8 could leave two modules making one
            # name, and the plan (which reads names) sees nothing wrong.
            # Made again as one: every module of the name goes first.
            try:
                twice = {rule["source"] for rule in VOICE_SOURCES
                         if len(self._voice_modules(rule["source"], env)) > 1}
            except (OSError, subprocess.SubprocessError):
                twice = set()
            if twice:
                log.info("av_voice_source_twice", sources=sorted(twice))
                steps = [step for step in voice_plan(audio["inputs"], details,
                                                     dict.fromkeys(twice, _NOT_THIS_ONE))
                         if step["do"] == "reload" and step["source"] in twice]
        self._voice_deduped = True
        if not steps:
            return audio
        made = False
        for step in steps:
            source = step["source"]
            try:
                # Also before `load`: the sound server can drop a voice
                # source from its list while its device restarts and keep the
                # module, and a second one of the same name would stay.
                if step["do"] in ("unload", "reload", "load"):
                    self._unload_voice(source, env)
                    self._voice_made.pop(source, None)
                if step["do"] in ("load", "reload"):
                    done = self._run(
                        ["pactl", "load-module", "module-remap-source", f"master={step['master']}",
                         f"master_channel_map={step['channel']}", "channel_map=mono",
                         "remix=false", f"source_name={source}"], timeout=5.0, env=env)
                    if done.returncode == 0:
                        self._voice_made[source] = step["index"]
                        made = True
                    log.info("av_voice_source", source=source, did=step["do"],
                             ok=done.returncode == 0)
            except (OSError, subprocess.SubprocessError) as exc:
                log.warning("av_voice_source_failed", source=source, error=str(exc)[:120])
        details.clear()
        audio = list_audio(self._run, env, details)
        if made:
            # The default goes to it again, and the satellite starts on it.
            self._applied = None
            self._voice_reset = True
            # And it is listened to once: see `_listen_once`.
            self._voice_unheard = True
        return audio

    def _listen_once(self) -> None:
        """A voice source that was just made is listened to for a moment, with
        nobody asking: a microphone array with a known fault gives no data
        after every start of the computer until root puts it right
        (`repair`), and without this nobody would know until a microphone test
        or a wake word that is never heard. At most `VOICE_REPAIRS` requests
        to root in one run of the agent; root keeps its own count as well."""
        with self._lock:
            if not self._voice_unheard or self._testing or self._repair is None:
                return
            self._voice_unheard = False
            self._testing = True
        try:
            snapshot = self._snapshot or self._look()
            picked = snapshot["picked"].get("microphone")
            microphone = next((d for d in snapshot["audio"]["inputs"] if d["id"] == picked), None)
            if microphone is None or microphone["id"] not in self._voice_first \
                    or microphone.get("bus") != "usb":
                return
            env = self._env()
            heard = mic_test(microphone, env=env, seconds=VOICE_LISTEN_S, popen=self._popen)
            if heard.get("result") != "no_data":
                log.info("av_voice_source_heard", result=heard.get("result"))
                return
            if self._voice_repairs >= VOICE_REPAIRS:
                log.warning("av_voice_source_silent", repairs=self._voice_repairs)
                return
            self._voice_repairs += 1
            again = self._put_right(microphone, env)
            log.info("av_voice_source_repair",
                     result=again.get("result") if again else "not_fixed")
        except Exception:
            log.exception("av_voice_listen_failed")
        finally:
            with self._lock:
                self._testing = False

    def _voice_modules(self, source: str, env: dict) -> list[str]:
        """The numbers of every remap module that makes `source`. From the
        short listing (number, name, arguments, tab-separated): the JSON
        listing of the sound server on Debian 13 carries no module number, so
        nothing was ever unloaded there and a second source of one name stayed."""
        done = self._run(["pactl", "list", "short", "modules"], timeout=5.0, env=env)
        text = (done.stdout or b"").decode("utf-8", "replace") if done.returncode == 0 else ""
        found = []
        for line in text.splitlines():
            index, _, rest = line.partition("\t")
            name, _, argument = rest.partition("\t")
            if name == "module-remap-source" and index.isdigit() \
                    and f"source_name={source}" in argument.split():
                found.append(index)
        return found

    def _unload_voice(self, source: str, env: dict) -> None:
        """Unload every remap module that makes `source`."""
        for index in self._voice_modules(source, env):
            self._run(["pactl", "unload-module", index], timeout=5.0, env=env)

    def _look(self) -> dict:
        env = self._env()
        details: dict[str, dict] = {}
        audio = list_audio(self._run, env, details)
        if audio["ok"]:
            audio = self._voice_sources(audio, details, env)
            self._last_details = details
            if audio["ok"]:
                audio["inputs"], self._voice_first = with_voice_sources(audio["inputs"], details)
        volumes = audio.pop("volumes", {})
        if not audio["ok"]:
            # No sound server: say what the kernel sees, so the admin knows
            # there is something to set up.
            audio["hardware"] = self._cards()
        cameras = self._cameras()
        settings = dict(self._settings)
        microphone, mic_auto = pick(audio["inputs"], self._microphone_wanted(audio["inputs"]),
                                    self._voice_first)
        speaker, speaker_auto = pick(audio["outputs"], settings.get("speaker"))
        camera, camera_auto = pick(cameras, settings.get("camera"))
        return {
            "audio": audio,
            "cameras": [
                {**{k: v for k, v in c.items() if k != "node"},
                 **self._picture(c, camera)} for c in cameras],
            "picked": {
                "microphone": microphone and microphone["id"],
                "microphone_auto": mic_auto,
                "speaker": speaker and speaker["id"],
                "speaker_auto": speaker_auto,
                "camera": camera and camera["id"],
                "camera_auto": camera_auto,
            },
            # The picked devices' own levels as they were read (percent).
            "levels": {
                "speaker": volumes.get(speaker["id"]) if speaker else None,
                "microphone": volumes.get(microphone["id"]) if microphone else None,
            },
        }

    def _picture(self, one: dict, picked: dict | None) -> dict:
        """What the picked camera offers for its picture (`picture`: Motion-JPEG
        sizes and a sharpness range, picture.py), read again only when the
        camera is another or was plugged anew. Nothing for the others."""
        if picked is None or one.get("id") != picked.get("id"):
            return {}
        key = (picked.get("node"), picked.get("name"), self._sign())
        if self._picture_key != key:
            self._picture_key = key
            self._picture_seen = self._probe(str(Path("/dev") / str(picked["node"])))
        return {"picture": self._picture_seen} if self._picture_seen else {}

    def _microphone_wanted(self, inputs: list[dict]) -> str | None:
        """The admin's microphone. One chosen before its voice source
        existed names the many-channel source, which is no longer listed:
        that choice means the device, so its voice source."""
        wanted = self._settings.get("microphone")
        if wanted and not any(d["id"] == wanted for d in inputs):
            rule = voice_rule(self._details_of(wanted))
            if rule is not None and any(d["id"] == rule["source"] for d in inputs):
                return rule["source"]
        return wanted

    def _details_of(self, name: str) -> dict | None:
        return self._last_details.get(name)

    def _said_microphone(self) -> None:
        if self._voice_reset:
            self._voice_reset = False
            if self._on_microphone is not None:
                try:
                    self._on_microphone()
                except Exception:
                    log.exception("av_on_microphone_failed")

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
            # Always set, and never left muted: a speaker nobody chose a
            # volume for is at Homeframe's default, not the sound server's.
            commands.append(["pactl", "set-sink-mute", picked["speaker"], "0"])
            commands.append(["pactl", "set-sink-volume", picked["speaker"],
                             f"{self.speaker_volume()}%"])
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
            self._said_microphone()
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
            was, self._settings = self._settings, settings
            if not self._levels_now(was):
                self.refresh()

    # --- a level alone changed (the screen's Volume sheet, the admin): at once ---

    def _levels_now(self, was: dict) -> bool:
        """When only a volume changed and the devices are known, set it on
        the picked devices now: reading the list again waits for a USB card
        to settle, which a finger on a slider should not. False when the
        whole refresh is needed instead."""
        snapshot = self._snapshot
        if snapshot is None or not snapshot["audio"]["ok"] or self._refreshing:
            return False
        if any(was.get(key) != self._settings.get(key)
               for key in ("microphone", "speaker", "camera")):
            return False
        self._spawn(lambda: self._set_levels(snapshot["picked"]), "av-levels")
        return True

    def _set_levels(self, picked: dict) -> None:
        # One at a time, each with the settings as they are when it runs: two
        # quick changes end at the later one whichever thread is last.
        with self._levels_lock:
            settings = dict(self._settings)
            env = self._env()
            ok = True
            for device, key, verb in (
                (picked["speaker"], "speaker_volume", "set-sink-volume"),
                (picked["microphone"], "microphone_volume", "set-source-volume"),
            ):
                if not device:
                    continue
                if key == "speaker_volume":
                    # Nobody chose one (or took the choice away): the default.
                    level = self.speaker_volume()
                elif isinstance(settings.get(key), int):
                    level = settings[key]
                else:
                    continue
                try:
                    ok = self._run(["pactl", verb, device, f"{level}%"],
                                   timeout=5.0, env=env).returncode == 0 and ok
                except (OSError, subprocess.SubprocessError):
                    ok = False
            # What `_apply` compares with: a failure here is tried again there.
            self._applied = (picked["speaker"], picked["microphone"],
                             settings.get("speaker_volume"),
                             settings.get("microphone_volume")) if ok else None
            if not ok:
                log.warning("av_levels_failed", speaker=picked["speaker"],
                            microphone=picked["microphone"])

    def speaker_volume(self) -> int:
        """The chosen speaker's volume, percent: the admin's, else the default."""
        volume = self._settings.get("speaker_volume")
        if isinstance(volume, int) and not isinstance(volume, bool):
            return max(0, min(100, volume))
        return DEFAULT_SPEAKER_VOLUME

    def report_fields(self, wanted: bool = False) -> dict:
        """`av` (and `sound_setup`) for the report, each when it changed since
        it was last sent (or the server asked again): a steady screen sends
        nothing."""
        fields: dict[str, Any] = {}
        with self._lock:
            if self._snapshot is not None and (self._unsent or wanted):
                self._unsent = False
                fields["av"] = self._snapshot
        setup = self.setup_state()
        if setup is not None and (setup != self._setup_sent or wanted):
            self._setup_sent = setup
            fields["sound_setup"] = setup
        return fields

    def not_heard(self) -> None:
        """The report that carried the list did not arrive: send it again."""
        with self._lock:
            self._unsent = True
        self._setup_sent = None

    @property
    def snapshot(self) -> dict | None:
        return self._snapshot

    def cancels_echo(self) -> bool:
        """Whether the microphone in use cancels this screen's own speaker
        (`VOICE_SOURCES`), and that speaker is the one in use: what plays
        there is then not heard back."""
        snapshot = self._snapshot
        if snapshot is None or not snapshot["audio"]["ok"]:
            return False
        picked = snapshot["picked"]
        return source_cancels_echo(picked.get("microphone")) and bool(picked.get("speaker")) \
            and "usb" in str(picked.get("speaker")).lower()

    def picked_camera(self) -> dict | None:
        """The camera this screen uses, with its device node (looking.py)."""
        cameras = self._cameras()
        camera, _auto = pick(cameras, self._settings.get("camera"))
        return camera

    # --- sound setup state -------------------------------------------------------

    def setup_state(self) -> dict | None:
        """How root's sound setup stands (`sound_setup_state`), or that it
        could not even be asked for."""
        if self._setup_local is not None:
            return self._setup_local
        try:
            raw = json.loads((self._root_state / "sound-result.json").read_text())
        except (OSError, ValueError):
            return None
        return sound_setup_state(raw)

    def setup_asked(self, asked: bool) -> None:
        """The admin asked for sound to be set up; `asked` is whether root
        could be asked at all (a screen installed without the helper cannot)."""
        self._setup_local = None if asked else {
            "state": "failed", "reason": "no_helper", "voice": False,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
        }
        if self._on_change:
            self._on_change()

    def _watch_setup(self) -> None:
        """Every tick, one stat: root's result changed, so the report goes now
        (running, then done or failed), not at the next heartbeat."""
        try:
            info = os.stat(self._root_state / "sound-result.json")
            stamp: tuple | None = (info.st_mtime_ns, info.st_ino)
        except OSError:
            stamp = None
        if stamp != self._setup_stamp:
            self._setup_stamp = stamp
            if self._on_change:
                self._on_change()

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

    def _repaired(self, request: str, microphone: dict, env: dict) -> dict | None:
        """A USB microphone gave no data: ask root, which knows the devices
        with such a fault, to check it and put it right, then test once more.
        None when nothing was put right (the first result stands). Once: the
        second result is the answer whatever it is."""
        if self._repair is None or microphone.get("bus") != "usb":
            return None
        # The admin is told why this test takes longer than three seconds.
        self._answer({"id": request, "test": "microphone", "ok": False, "result": "fixing",
                      "device": microphone["name"]})
        return self._put_right(microphone, env)

    def _put_right(self, microphone: dict, env: dict) -> dict | None:
        """Ask root to put a silent microphone right and listen once more:
        that second result, or None when nothing was put right."""
        try:
            fixed = bool(self._repair())
        except Exception:
            log.exception("av_repair_failed")
            fixed = False
        log.info("av_microphone_repair", fixed=fixed)
        if not fixed:
            return None
        # The device restarted itself: the sound server lists it again a
        # moment later, under the same name. A voice source made of it was
        # made for the device as it was: it is made again (`voice_plan`).
        self._voice_made = dict.fromkeys(self._voice_first)
        again = None
        for _ in range(15):
            snapshot = self._look()
            inputs = snapshot["audio"]["inputs"]
            again = next((d for d in inputs if d["id"] == microphone["id"]), None)
            if again is not None:
                self._apply(snapshot)
                break
            self._sleep(1.0)
        if again is None:
            return None
        self._sleep(1.0)
        return mic_test(again, env=env, popen=self._popen)

    def _still_past_stream(self, camera: dict | None) -> tuple[dict, bytes | None]:
        """The test's one still while the house camera's stream has the
        camera: only one process can hold it, so the stream gives it up for
        the still (camera.py: a claim that ranks above it; its dot stays
        lit) and starts again when the claim is let go. The camera is tried
        until the stream's process has closed it."""
        if camera is None:
            return camera_still(None)
        if not self.camera_use.claim(CAMERA_TEST):
            # Something that ranks higher (a call) has it.
            self.camera_use.release(CAMERA_TEST)
            return {"ok": False, "result": "busy", "device": camera["name"]}, None
        try:
            for _ in range(STREAM_LETS_GO_TRIES):
                result, image = camera_still(camera, run=self._run)
                if result["result"] != "busy":
                    break
                self._sleep(0.5)
        finally:
            self.camera_use.release(CAMERA_TEST)
        if result["result"] == "busy":
            # It never let go: said as before, with no picture.
            return {"ok": False, "result": HOUSE_CAMERA}, None
        return result, image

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
                camera = chosen(cameras, picked["camera"])
                with self.camera_use.moment("test", wait=True) as holder:
                    if holder is None:
                        result, image = camera_still(camera, run=self._run)
                    elif holder == HOUSE_CAMERA:
                        result, image = self._still_past_stream(camera)
                    else:
                        result = {"ok": False, "result": "busy"}
            elif not audio["ok"]:
                result = {"ok": False, "result": audio.get("why") or "no_service"}
            elif kind == "microphone":
                microphone = chosen(audio["inputs"], picked["microphone"])
                result = mic_test(microphone, env=env, popen=self._popen)
                if result.get("result") == "no_data" and microphone is not None:
                    result = self._repaired(request, microphone, env) or result
            else:
                volume = directive.get("volume")
                result = speaker_test(
                    chosen(audio["outputs"], picked["speaker"]),
                    volume if isinstance(volume, int) else self.speaker_volume(),
                    self._state_dir / "av" / "test-tone.wav", run=self._run, env=env,
                    voice=self._voice_level() if self._voice_level else None,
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
