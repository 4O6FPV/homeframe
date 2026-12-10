"""The house camera's streamer: this screen's camera, pushed to the house's go2rtc.

Run as its own unit (`hadash-camera.service`), never inside the agent: it
holds the camera open and may run an encoder, under its own memory and
processor limits. The agent (camera.py) starts it only while the admin has
the house camera on for this screen, and stops it with a signal.

    python -m hadash_agent.camstream <settings file> <state file>

What it does, in order:

1. Reads its settings (the publish URL, the camera's device, size, frame
   rate, bit rate) from a file only the agent's user can read, kept in
   memory-backed `/run`. The URL is a secret: it never reaches a command
   line, an environment variable or a log line.
2. Signs in to the RTSP server **before** opening the camera, so a server
   that is away or refuses the login never has the camera opened for nothing.
3. Opens the camera in the cheapest way it offers (`plan`):
   - a camera that gives **H.264 itself** is read as it is (`v4l2-ctl`): no
     encoder and no ffmpeg;
   - otherwise ffmpeg reads the camera's raw or Motion-JPEG frames and
     encodes them with the first encoder that works here: the graphics
     chip's (`h264_vaapi`, a PC), the board's (`h264_v4l2m2m`, a Raspberry
     Pi 4), else software (`libx264`, its fastest preset). An encoder that
     gives no picture is dropped and the next is tried, so no device needs a
     rule of its own.
4. Sends the H.264 over the RTSP connection (rtsp.py), and says how it is
   going in the state file the agent reads: `starting`, `live`, or `failed`
   and why.

A lost connection, a stalled camera or a refusal ends the round; the next
starts after 2 s, doubling to a minute, and at once after a round that ran
30 s. Nothing is recorded or kept here.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hadash_agent import __version__
from hadash_agent.logging import configure, get_logger
from hadash_agent.picture import parse_ctrls, sharpness_value
from hadash_agent.rtsp import (
    NAL_AUD,
    NAL_IDR,
    NAL_PPS,
    NAL_SLICE,
    NAL_SPS,
    NalSplitter,
    Publisher,
    RtspError,
    RtspUrl,
    mask,
    nal_type,
    starts_picture,
)

log = get_logger(__name__)

DEFAULT_SIZE = (1280, 720)
DEFAULT_FPS = 5
DEFAULT_KBPS = 1200
BACKOFF_FIRST, BACKOFF_MAX = 2.0, 60.0
#: A round that ran this long was working: the next starts at once.
GOOD_RUN = 30.0
#: No first picture this long after the camera was opened: this way of
#: opening it does not work here.
FIRST_PICTURE = 20.0
#: No data this long once pictures flow: the camera stalled.
STALL = 10.0
TOOL_TIMEOUT = 8.0
_DEVICE = re.compile(r"^/dev/video\d{1,3}$")
_SIZE = re.compile(r"^(\d{3,4})x(\d{3,4})$")

#: A camera's raw formats ffmpeg is told by name; any other is not used.
RAW = {"YUYV": "yuyv422", "UYVY": "uyvy422", "NV12": "nv12", "YU12": "yuv420p"}
#: The encoders tried, in order, when the camera gives no H.264 of its own.
ENCODERS = ("h264_vaapi", "h264_v4l2m2m", "libx264")

#: Why a round ended, beyond rtsp.py's (admin.houseCamera.why.*).
REASONS = (
    "bad_settings", "no_camera", "camera_busy", "no_tools", "no_ffmpeg", "no_format",
    "encoder", "no_picture", "stalled", "stopped",
)


# --- settings ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    url: RtspUrl
    device: str
    size: tuple[int, int] = DEFAULT_SIZE
    fps: int = DEFAULT_FPS
    kbps: int = DEFAULT_KBPS
    # A camera mounted upside down: the picture is turned half a turn.
    upside_down: bool = False
    # The house's mains frequency (50 or 60), for the camera's anti-flicker
    # control (#242). None: not known, the camera keeps what it has.
    power_line_hz: int | None = None
    # The admin's sharpness (0 to 10, mapped onto the camera's own range).
    # None: the camera keeps what it has (#242).
    sharpness: int | None = None

    def __repr__(self) -> str:  # never the URL's credentials
        return (f"Settings({self.url!r}, {self.device}, {self.size[0]}x{self.size[1]}"
                f"@{self.fps}, {self.kbps}kbps)")


def parse_size(text: object) -> tuple[int, int] | None:
    found = _SIZE.match(text.strip()) if isinstance(text, str) else None
    if not found:
        return None
    width, height = int(found.group(1)), int(found.group(2))
    return (width, height) if 160 <= width <= 2592 and 120 <= height <= 1944 else None


def capped(size: tuple[int, int], fps: int, kbps: int) -> tuple[int, int]:
    """The frame rate and bit rate a picture this big is sent at: above full
    HD a Pi or a small PC cannot encode more than a few frames a second, so
    the rate is held down, and the bit rate with it. Full HD and below are
    as asked."""
    if size[0] * size[1] > 1920 * 1080:
        return min(fps, 3), min(kbps, 3000)
    return fps, kbps


def settings_from(raw: object) -> Settings | None:
    """The settings file's contents, checked: nothing in it reaches a command
    line without passing a pattern."""
    if not isinstance(raw, dict):
        return None
    url = RtspUrl.parse(raw.get("url"))
    device = raw.get("device")
    if url is None or not isinstance(device, str) or not _DEVICE.match(device):
        return None
    fps, kbps = raw.get("fps"), raw.get("bitrate_kbps")
    size = parse_size(raw.get("resolution")) or DEFAULT_SIZE
    fps = fps if isinstance(fps, int) and not isinstance(fps, bool) and 1 <= fps <= 30 \
        else DEFAULT_FPS
    kbps = kbps if isinstance(kbps, int) and not isinstance(kbps, bool) and 100 <= kbps <= 8000 \
        else DEFAULT_KBPS
    fps, kbps = capped(size, fps, kbps)
    sharp = raw.get("sharpness")
    return Settings(
        url=url,
        device=device,
        size=size,
        fps=fps,
        kbps=kbps,
        upside_down=raw.get("upside_down") is True,
        power_line_hz=raw.get("power_line_hz") if raw.get("power_line_hz") in (50, 60) else None,
        sharpness=sharp if isinstance(sharp, int) and not isinstance(sharp, bool)
        and 0 <= sharp <= 10 else None,
    )


# --- what the camera offers ----------------------------------------------------------------

_FORMAT = re.compile(r"^\s*\[\d+\]:\s*'(.{4})'")
_DISCRETE = re.compile(r"^\s*Size:\s*Discrete\s+(\d+)x(\d+)")
_STEPWISE = re.compile(r"^\s*Size:\s*(?:Stepwise|Continuous)\s+(\d+)x(\d+)\s*-\s*(\d+)x(\d+)")
_INTERVAL = re.compile(r"\(([\d.]+)\s*fps\)")

Formats = dict[str, dict[tuple[int, int], list[float]]]


def formats(text: str, wanted: tuple[int, int] = DEFAULT_SIZE) -> Formats:
    """`v4l2-ctl --list-formats-ext`, as {format: {size: [frame rates]}}. A
    format that takes any size in a range is listed at `wanted` when that is
    in the range."""
    out: Formats = {}
    fourcc: str | None = None
    size: tuple[int, int] | None = None
    for line in text.splitlines():
        found = _FORMAT.match(line)
        if found:
            fourcc, size = found.group(1).strip(), None
            out.setdefault(fourcc, {})
            continue
        if fourcc is None:
            continue
        found = _DISCRETE.match(line)
        if found:
            size = (int(found.group(1)), int(found.group(2)))
            out[fourcc].setdefault(size, [])
            continue
        found = _STEPWISE.match(line)
        if found:
            low = (int(found.group(1)), int(found.group(2)))
            high = (int(found.group(3)), int(found.group(4)))
            size = None
            if low[0] <= wanted[0] <= high[0] and low[1] <= wanted[1] <= high[1]:
                size = wanted
                out[fourcc].setdefault(size, [])
            continue
        if size is not None:
            for rate in _INTERVAL.findall(line):
                with contextlib.suppress(ValueError):
                    out[fourcc][size].append(float(rate))
    return out


def nearest_size(offered: list[tuple[int, int]], wanted: tuple[int, int],
                 ) -> tuple[int, int] | None:
    """The offered size nearest `wanted` in area with the same orientation,
    preferring one no bigger than asked (the tablet's `CameraChoice.size`)."""
    if not offered:
        return None
    if wanted in offered:
        return wanted
    area = wanted[0] * wanted[1]
    landscape = wanted[0] >= wanted[1]
    same = [s for s in offered if (s[0] >= s[1]) == landscape] or offered
    pool = [s for s in same if s[0] * s[1] <= area] or same
    return min(pool, key=lambda s: (abs(s[0] * s[1] - area), s))


def input_rate(rates: list[float], fps: int) -> int:
    """The frame rate asked of the camera: the lowest it offers that is at
    least `fps` (the encoder drops the rest), else its highest."""
    enough = [r for r in rates if r >= fps - 0.01]
    if enough:
        return max(1, round(min(enough)))
    return max(1, round(max(rates))) if rates else fps


@dataclass(frozen=True)
class Plan:
    """How the camera is opened: `copy` (its own H.264), or `encode` from
    `fourcc` frames."""

    kind: str
    fourcc: str
    size: tuple[int, int]
    rate: int


def plan(offered: Formats, wanted: tuple[int, int], fps: int, *, ffmpeg: bool,
         turn: bool = False) -> Plan | None:
    """The cheapest way this camera gives the picture asked for, or None.
    `turn`: the picture is to be turned, which the camera's own H.264 cannot
    be (it is sent as it comes), so an encoder is taken when there is one."""

    def best(fourcc: str) -> Plan | None:
        sizes = offered.get(fourcc) or {}
        size = nearest_size(list(sizes), wanted)
        if size is None:
            return None
        kind = "copy" if fourcc == "H264" else "encode"
        return Plan(kind, fourcc, size, input_rate(sizes[size], fps))

    def fast_enough(found: Plan) -> bool:
        rates = offered[found.fourcc][found.size]
        return not rates or max(rates) >= fps - 0.01

    encode: Plan | None = None
    if ffmpeg:
        raw = [found for found in (best(fourcc) for fourcc in RAW) if found is not None]
        mjpeg = best("MJPG")
        # Raw frames need no decoding: taken when the camera gives them at
        # the frame rate asked for (USB 2 rarely carries them faster) in a
        # size no further from the one asked for than Motion-JPEG's. Else
        # Motion-JPEG, else raw as it comes.
        fit = [found for found in raw if fast_enough(found) and (
            mjpeg is None
            or nearest_size([mjpeg.size, found.size], wanted) == found.size)]
        encode = fit[0] if fit else mjpeg or (raw[0] if raw else None)
    own = best("H264")
    if turn and encode is not None:
        return encode
    # The camera's own H.264, unless it only gives it bigger than asked and
    # an encoder could give the size asked for.
    if own is not None and (
            own.size[0] * own.size[1] <= wanted[0] * wanted[1] or encode is None):
        return own
    return encode


def encoders_listed(text: str) -> list[str]:
    """Of `ENCODERS`, the ones `ffmpeg -encoders` lists."""
    names = {line.split()[1] for line in text.splitlines() if len(line.split()) > 1}
    return [name for name in ENCODERS if name in names]


def encoders_here(listed: list[str], *, dri: Path = Path("/dev/dri"),
                  v4l: Path = Path("/sys/class/video4linux")) -> list[str]:
    """The listed encoders this machine can have: the graphics chip's only
    with a render node, the board's only with a codec device."""
    out = []
    for name in listed:
        if name == "h264_vaapi" and not render_node(dri):
            continue
        if name == "h264_v4l2m2m" and not _codec_device(v4l):
            continue
        out.append(name)
    return out


def render_node(dri: Path = Path("/dev/dri")) -> str | None:
    try:
        nodes = sorted(p.name for p in dri.iterdir() if p.name.startswith("renderD"))
    except OSError:
        return None
    return str(dri / nodes[0]) if nodes else None


def _codec_device(v4l: Path) -> bool:
    try:
        nodes = list(v4l.iterdir())
    except OSError:
        return False
    for node in nodes:
        try:
            if re.search(r"codec|encode", (node / "name").read_text(errors="replace"), re.IGNORECASE):
                return True
        except OSError:
            continue
    return False


def command(chosen: Plan, settings: Settings, encoder: str | None,
            *, render: str | None = None) -> list[str]:
    """The capture command. The URL is never in it: the picture comes out of
    its standard output and this process sends it."""
    width, height = chosen.size
    if chosen.kind == "copy":
        return [
            "v4l2-ctl", "-d", settings.device,
            f"--set-fmt-video=width={width},height={height},pixelformat=H264",
            f"--set-parm={chosen.rate}", "--stream-mmap=4", "--stream-to=-",
        ]
    gop = str(max(2, settings.fps * 2))
    rate = f"{settings.kbps}k"
    argv = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
    if encoder == "h264_vaapi":
        argv += ["-vaapi_device", render or "/dev/dri/renderD128"]
    argv += [
        "-f", "v4l2", "-input_format", "mjpeg" if chosen.fourcc == "MJPG" else RAW[chosen.fourcc],
        "-video_size", f"{width}x{height}", "-framerate", str(chosen.rate),
        "-i", settings.device, "-an", "-r", str(settings.fps),
    ]
    turn = ["hflip", "vflip"] if settings.upside_down else []
    if encoder == "h264_vaapi":
        argv += ["-vf", ",".join([*turn, "format=nv12", "hwupload"]),
                 "-c:v", "h264_vaapi", "-bf", "0",
                 "-b:v", rate, "-maxrate", rate, "-g", gop,
                 "-bsf:v", "dump_extra=freq=keyframe"]
    elif encoder == "h264_v4l2m2m":
        argv += [*(["-vf", ",".join(turn)] if turn else []), "-pix_fmt", "yuv420p", "-c:v", "h264_v4l2m2m", "-bf", "0",
                 "-b:v", rate, "-g", gop, "-bsf:v", "dump_extra=freq=keyframe"]
    else:
        argv += [*(["-vf", ",".join(turn)] if turn else []),
                 "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                 "-tune", "zerolatency", "-threads", "2",
                 "-b:v", rate, "-maxrate", rate, "-bufsize", f"{settings.kbps * 2}k", "-g", gop]
    return argv + ["-f", "h264", "-flush_packets", "1", "pipe:1"]


# --- the state the agent reads ---------------------------------------------------------------


class State:
    """`starting`, `live` or `failed` and why, written when it changes."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._said: tuple | None = None

    def say(self, state: str, why: str | None = None, **more: Any) -> None:
        now = (state, why, tuple(sorted(more.items())))
        if now == self._said:
            return
        self._said = now
        log.info("house_camera", state=state, why=why, **more)
        if self._path is None:
            return
        body = {"state": state, "why": why, "version": __version__, "pid": os.getpid(),
                "at": int(time.time()), **more}
        try:
            temp = self._path.with_name(f".{self._path.name}.{os.getpid()}")
            temp.write_text(json.dumps(body))
            os.replace(temp, self._path)
        except OSError as exc:
            log.warning("house_camera_state_write_failed", error=str(exc))


class RoundFailed(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- the streamer ----------------------------------------------------------------------------


class Streamer:
    def __init__(
        self,
        settings: Settings,
        state: State,
        *,
        run: Callable[..., Any] = subprocess.run,
        popen: Callable[..., Any] = subprocess.Popen,
        publisher: Callable[[RtspUrl], Any] = Publisher,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], bool] | None = None,
        which: Callable[[str], bool] | None = None,
        encoders: Callable[[list[str]], list[str]] = encoders_here,
    ) -> None:
        self.settings = settings
        self._state = state
        self._run = run
        self._popen = popen
        self._publisher = publisher
        self._clock = clock
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self._which = which or _which
        self._encoders_here = encoders
        #: Encoders that gave no picture here: not tried again by this process.
        self._dropped: set[str] = set()
        self._child: Any = None
        self._power_line_said = False
        self._sharpness_said = False
        #: What was applied to the camera this round, said with `live`.
        self._applied = ""

    def stop(self) -> None:
        self._stop.set()
        child = self._child
        if child is not None:
            with contextlib.suppress(OSError):
                child.terminate()

    # --- the rounds -------------------------------------------------------------------

    def loop(self) -> None:
        wait = BACKOFF_FIRST
        while not self._stop.is_set():
            started = self._clock()
            try:
                self.round()
                reason = "stopped"
            except RoundFailed as failed:
                reason = failed.reason
            except RtspError as failed:
                reason = failed.reason
            except Exception:  # a streamer that died would leave "live" behind
                log.exception("house_camera_round_failed")
                reason = "encoder"
            if self._stop.is_set():
                break
            if reason == "next_encoder":
                continue
            self._state.say("failed", reason)
            if self._clock() - started >= GOOD_RUN:
                wait = BACKOFF_FIRST
            if self._sleep(wait):
                break
            wait = min(BACKOFF_MAX, wait * 2)
        self._state.say("stopped")

    def round(self) -> None:
        """One try: sign in, open the camera, send until something ends it."""
        settings = self.settings
        self._state.say("starting")
        if not os.path.exists(settings.device):
            raise RoundFailed("no_camera")
        offered = self._formats()
        self._power_line()
        self._sharpness()
        ffmpeg = self._which("ffmpeg")
        chosen = plan(offered, settings.size, settings.fps, ffmpeg=ffmpeg,
                      turn=settings.upside_down)
        if chosen is None:
            # Frames an encoder could take, and no encoder: say that.
            needs = any(f in offered and offered[f] for f in ("MJPG", *RAW))
            raise RoundFailed("no_ffmpeg" if needs and not ffmpeg else "no_format")
        encoder = None
        if chosen.kind == "encode":
            usable = [e for e in self._encoders_here(self._listed()) if e not in self._dropped]
            if not usable:
                raise RoundFailed("encoder")
            encoder = usable[0]
        publisher = self._publisher(settings.url)
        # The server first: the camera is not opened for a server that is
        # away or refuses the login.
        publisher.open()
        try:
            self._send(chosen, encoder, publisher)
        finally:
            publisher.close()

    def _formats(self) -> Formats:
        try:
            done = self._run(
                ["v4l2-ctl", "-d", self.settings.device, "--list-formats-ext"],
                capture_output=True, timeout=TOOL_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
        except FileNotFoundError:
            raise RoundFailed("no_tools") from None
        except (OSError, subprocess.SubprocessError):
            raise RoundFailed("no_camera") from None
        return formats((done.stdout or b"").decode(errors="replace"), self.settings.size)

    def _power_line(self) -> None:
        """Set the camera's mains frequency (`power_line_frequency`: 1 is
        50 Hz, 2 is 60 Hz) to the house's, so indoor light does not band the
        picture. A camera without the control, or a write that fails, changes
        nothing: the stream goes on, and it is said once."""
        hz = self.settings.power_line_hz
        if hz is None:
            return
        device = self.settings.device
        try:
            listed = self._run(
                ["v4l2-ctl", "-d", device, "--list-ctrls"],
                capture_output=True, timeout=TOOL_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
            if "power_line_frequency" not in (listed.stdout or b"").decode(errors="replace"):
                return self._power_line_note("no_control", hz)
            done = self._run(
                ["v4l2-ctl", "-d", device, "--set-ctrl",
                 f"power_line_frequency={1 if hz == 50 else 2}"],
                capture_output=True, timeout=TOOL_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return self._power_line_note("write_failed", hz)
        self._power_line_note("set" if done.returncode == 0 else "write_failed", hz)

    def _sharpness(self) -> None:
        """Set the camera's `sharpness` to the admin's choice, mapped onto the
        camera's own range. A camera without the control, or one that refuses
        the write, keeps its picture: the stream goes on and it is said once.
        A camera forgets a value when it is unplugged, so this runs at every
        start, which is what makes the choice last."""
        want = self.settings.sharpness
        self._applied = ""
        if want is None:
            return
        device = self.settings.device
        result, value = "no_control", None
        try:
            listed = self._run(
                ["v4l2-ctl", "-d", device, "--list-ctrls"],
                capture_output=True, timeout=TOOL_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
            ctrl = parse_ctrls((listed.stdout or b"").decode(errors="replace")).get("sharpness")
            value = sharpness_value(want, ctrl) if ctrl else None
            if value is not None:
                done = self._run(
                    ["v4l2-ctl", "-d", device, "--set-ctrl", f"sharpness={value}"],
                    capture_output=True, timeout=TOOL_TIMEOUT, check=False,
                    stdin=subprocess.DEVNULL)
                result = "set" if done.returncode == 0 else "rejected"
        except (OSError, subprocess.SubprocessError):
            result = "rejected"
        self._applied = f"sharpness={value}" if result == "set" else f"sharpness={result}"
        if not self._sharpness_said:
            self._sharpness_said = True
            log.info("house_camera_sharpness", want=want, value=value, result=result)

    def _power_line_note(self, result: str, hz: int) -> None:
        if not self._power_line_said:
            self._power_line_said = True
            log.info("house_camera_power_line", hz=hz, result=result)

    def _listed(self) -> list[str]:
        try:
            done = self._run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True,
                             timeout=TOOL_TIMEOUT, check=False, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return []
        return encoders_listed((done.stdout or b"").decode(errors="replace"))

    def _send(self, chosen: Plan, encoder: str | None, publisher: Any) -> None:
        settings = self.settings
        argv = command(chosen, settings, encoder, render=render_node())
        how = "camera" if chosen.kind == "copy" else encoder
        size = f"{chosen.size[0]}x{chosen.size[1]}"
        log.info("house_camera_open", how=how, format=chosen.fourcc, size=size,
                 to=mask(settings.url.request_uri))
        try:
            child = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0)
        except FileNotFoundError:
            raise RoundFailed("no_tools" if chosen.kind == "copy" else "no_ffmpeg") from None
        except OSError:
            raise RoundFailed("encoder") from None
        self._child = child
        said = _Tail(child.stderr)
        live = False
        try:
            live = self._pump(child, publisher, how, size)
        finally:
            self._child = None
            _end(child)
            said.join()
        if self._stop.is_set():
            return
        words = said.text().lower()
        if "busy" in words:
            raise RoundFailed("camera_busy")
        if "no such device" in words or "no such file" in words:
            raise RoundFailed("no_camera")
        if not live and encoder is not None:
            # This encoder gave no picture here: the next one, now.
            self._dropped.add(encoder)
            log.warning("house_camera_encoder_dropped", encoder=encoder)
            left = [e for e in self._encoders_here(self._listed()) if e not in self._dropped]
            raise RoundFailed("next_encoder" if left else "encoder")
        if live:
            raise RoundFailed("stalled")
        raise RoundFailed("no_picture" if encoder is None else "encoder")

    def _pump(self, child: Any, publisher: Any, how: str | None, size: str) -> bool:
        """Read the camera's H.264 and send it. Returns whether a picture was
        sent before it ended (the capture ended, stalled, or was stopped);
        a failure to send raises."""
        splitter = NalSplitter()
        sps = pps = None
        announced = False
        after_slice = False
        held: tuple[bytes, int] | None = None
        stamp = 0
        live = False
        opened = self._clock()
        heard = opened
        fd = child.stdout.fileno()
        while not self._stop.is_set():
            ready, _, _ = select.select([fd], [], [], 1.0)
            now = self._clock()
            if not ready:
                if now - heard > (STALL if live else FIRST_PICTURE):
                    return live
                continue
            data = os.read(fd, 65536)
            if not data:
                return live
            heard = now
            for nal in splitter.feed(data):
                kind = nal_type(nal)
                if kind == NAL_SPS:
                    sps = nal
                elif kind == NAL_PPS:
                    pps = nal
                if not announced:
                    # Nothing is sent before a key frame the server can start on.
                    if kind != NAL_IDR or sps is None or pps is None:
                        continue
                    publisher.announce(sps, pps)
                    announced = True
                    stamp = int(self._clock() * 90000)
                    for first in (sps, pps):
                        publisher.send(first, stamp, False)
                    held, after_slice = (nal, stamp), True
                    continue
                if kind == NAL_AUD or kind == 12:
                    # Delimiters and filler carry nothing; a delimiter still
                    # ends the picture before it.
                    if kind == NAL_AUD and held is not None:
                        publisher.send(held[0], held[1], True)
                        held, after_slice = None, False
                        live = self._now_live(live, how, size)
                    continue
                new = starts_picture(nal, after_slice)
                if held is not None:
                    publisher.send(held[0], held[1], new)
                    if new:
                        live = self._now_live(live, how, size)
                if new or held is None:
                    stamp = int(self._clock() * 90000)
                    after_slice = False
                if kind in (NAL_SLICE, NAL_IDR):
                    after_slice = True
                held = (nal, stamp)
        return live

    def _now_live(self, live: bool, how: str | None, size: str) -> bool:
        if not live:
            more = {"controls": self._applied} if self._applied else {}
            self._state.say("live", None, encoder=how, size=size, **more)
        return True


class _Tail:
    """The last of what a tool said on its error output, read off a thread so
    a talkative tool never blocks on a full pipe."""

    def __init__(self, stream: Any, keep: int = 2048) -> None:
        self._stream = stream
        self._keep = keep
        self._data = b""
        self._thread = threading.Thread(target=self._read, name="capture-stderr", daemon=True)
        self._thread.start()

    def _read(self) -> None:
        try:
            while True:
                data = self._stream.read(4096)
                if not data:
                    return
                self._data = (self._data + data)[-self._keep:]
        except (OSError, ValueError):
            return

    def join(self) -> None:
        self._thread.join(timeout=2.0)

    def text(self) -> str:
        return self._data.decode(errors="replace")


def _end(child: Any) -> None:
    """Stop the capture: asked, then made to."""
    with contextlib.suppress(OSError):
        if child.poll() is None:
            child.terminate()
    try:
        child.wait(timeout=3.0)
    except (subprocess.TimeoutExpired, OSError):
        with contextlib.suppress(OSError):
            child.kill()
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            child.wait(timeout=3.0)
    for stream in (child.stdout, child.stderr):
        with contextlib.suppress(OSError, AttributeError):
            stream.close()


def _which(tool: str) -> bool:
    import shutil

    return shutil.which(tool) is not None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m hadash_agent.camstream <settings file> <state file>",
              file=sys.stderr)
        return 64
    configure("INFO")
    state = State(Path(args[1]))
    try:
        raw = json.loads(Path(args[0]).read_text())
    except (OSError, ValueError):
        raw = None
    settings = settings_from(raw)
    del raw
    if settings is None:
        # Nothing to run on. Not an error exit: systemd would only start it
        # again; the agent sees the state and says so.
        state.say("failed", "bad_settings")
        log.error("house_camera_bad_settings")
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        stop.wait(3600)
        return 0
    streamer = Streamer(settings, state)
    signal.signal(signal.SIGTERM, lambda *_: streamer.stop())
    signal.signal(signal.SIGINT, lambda *_: streamer.stop())
    log.info("house_camera_start", settings=repr(settings))
    streamer.loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
