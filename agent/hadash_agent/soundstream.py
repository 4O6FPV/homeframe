"""This screen's sound, served as a stream the house's speakers pull (#265).

Run as its own unit (`hadash-screensound.service`), never inside the agent:
it runs an encoder, under its own memory and processor limits. The agent
(soundshare.py) starts it only while the server says somebody is playing
this screen's sound in other rooms, and stops it with a signal.

    python -m hadash_agent.soundstream <settings file> <state file>
    python -m hadash_agent.soundstream --restore

What it is: a capture of the sound server's output, the monitor of the sink
the screen plays into. It carries whatever the screen plays (a film, a video,
a sleep sound, a voice reply), and knows nothing about the page or any player
on it: nothing here reads, changes or talks to the browser.

What it does, in order:

1. Reads its settings (a token, the port, whether the screen's own speaker
   is silenced) from a file only the agent's user can read, in memory-backed
   `/run`. The token never reaches a command line, an environment variable
   or a log line.
2. Listens on the port. A request is answered only when it comes from a
   private (home network) address and names the token; anything else gets
   403 and nothing more.
3. **Captures only while somebody listens.** The first listener starts one
   ffmpeg on the sink's monitor (`-f pulse`), encoded once as MP3 and handed
   to every listener; when the last one leaves, ffmpeg ends. Nothing is
   written to disk.
4. **The screen's own speaker, silenced or not.** A muted sink has a silent
   monitor too (tools/pilab/audio-capture), so silencing is a detour: while
   a capture runs with `mute`, the browser's streams play into a null sink
   that only the capture reads, and are put back the moment it ends. The
   null sink is removed at every start and stop (`--restore`, also the
   unit's `ExecStopPost`), so a stream that died cannot leave a screen
   silent.
5. Says how it is going in the state file the agent reads: `ready` (waiting
   for a listener), `live`, or `failed` and why.

**MP3, 192 kbit/s, 48 kHz stereo.** It is the one format both Music
Assistant and a Sonos speaker itself take as an endless stream with no
length, and the lab measured 0.16 s from the page to a listener at about 5%
of one core (WAV: 0.09 s, but an endless WAV is refused by some speakers;
FLAC: 0.5 s). The speakers' own buffer, a second or two, is on top of that.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from hadash_agent import __version__
from hadash_agent.logging import configure, get_logger

log = get_logger(__name__)

DEFAULT_PORT = 8797
#: The null sink the browser plays into while the screen's speaker is silenced.
SINK = "homeframe_rooms"
CONTENT_TYPE = "audio/mpeg"
#: The path a speaker asks for: `/sound/<token>/screen.mp3`.
_PATH = re.compile(r"^/sound/([A-Za-z0-9_-]{16,128})/screen\.mp3$")
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
TOOL_TIMEOUT = 5.0
#: A listener this many chunks behind is not keeping up: it is let go.
BACKLOG = 256
CHUNK = 4096
#: No sound from the encoder this long: the capture stalled.
STALL = 10.0
#: While silenced, the browser's streams are looked for this often (seconds).
REROUTE_EVERY = 1.0
#: The programs whose sound is the page's (the kiosk's browser).
_BROWSER = re.compile(r"chrom|cog|webkit|firefox", re.IGNORECASE)

REASONS = ("bad_settings", "no_ffmpeg", "no_sound_server", "port_in_use", "stalled", "stopped")

Run = Callable[..., Any]


@dataclass(frozen=True)
class Settings:
    token: str
    port: int = DEFAULT_PORT
    mute: bool = False

    def __repr__(self) -> str:  # never the token
        return f"Settings(port={self.port}, mute={self.mute})"


def read_settings(path: Path) -> Settings | None:
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    token, port = raw.get("token"), raw.get("port", DEFAULT_PORT)
    if not isinstance(token, str) or not _TOKEN.match(token):
        return None
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        return None
    return Settings(token=token, port=port, mute=raw.get("mute") is True)


def home_address(host: str) -> bool:
    """Whether a caller's address is on the home network (or this machine)."""
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    address = mapped or address
    return bool(address.is_private or address.is_loopback or address.is_link_local)


def allowed(path: str, client: str, token: str) -> bool:
    found = _PATH.match(path.split("?", 1)[0])
    return bool(found and home_address(client)
                and secrets.compare_digest(found.group(1), token))


# --- the sound server ---------------------------------------------------------------


def _tool(run: Run, *argv: str) -> str | None:
    try:
        done = run(list(argv), capture_output=True, timeout=TOOL_TIMEOUT, check=False,
                   stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    out = done.stdout
    return out.decode(errors="replace") if isinstance(out, bytes) else str(out or "")


def default_sink(run: Run = subprocess.run) -> str | None:
    said = _tool(run, "pactl", "get-default-sink")
    name = (said or "").strip()
    return name if re.fullmatch(r"[A-Za-z0-9._:@+-]{1,200}", name) else None


def sink_names(run: Run = subprocess.run) -> dict[str, str]:
    """Each sink's number and its name."""
    names: dict[str, str] = {}
    for line in (_tool(run, "pactl", "list", "short", "sinks") or "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].isdigit():
            names[parts[0]] = parts[1]
    return names


def browser_inputs(text: str) -> list[tuple[str, str]]:
    """(stream, the sink it plays into) for each of the browser's streams in
    `pactl list sink-inputs`. Other programs' (the voice assistant's replies,
    a test sound) are left where they are."""
    found: list[tuple[str, str]] = []
    for block in re.split(r"(?m)^Sink Input #", text)[1:]:
        number = block.split("\n", 1)[0].strip()
        sink = re.search(r"(?m)^\s*Sink:\s*(\d+)\s*$", block)
        names = re.findall(
            r'(?m)^\s*application\.(?:name|process\.binary)\s*=\s*"([^"]*)"', block)
        if number.isdigit() and sink and any(_BROWSER.search(name) for name in names):
            found.append((number, sink.group(1)))
    return found


def remove_null_sink(run: Run = subprocess.run) -> int:
    """Take the detour away, however it was left: the streams on it go back
    to the screen's speaker. How many were removed."""
    removed = 0
    for line in (_tool(run, "pactl", "list", "short", "modules") or "").splitlines():
        parts = line.split("\t")
        ours = (len(parts) >= 3 and parts[1] == "module-null-sink"
                and f"sink_name={SINK}" in parts[2].split())
        if ours and _tool(run, "pactl", "unload-module", parts[0]) is not None:
            removed += 1
    return removed


class Detour:
    """The screen's own speaker silenced while its sound plays elsewhere: the
    browser's streams play into a null sink only the capture reads."""

    def __init__(self, run: Run = subprocess.run) -> None:
        self._run = run
        self._moved: dict[str, str] = {}  # stream -> the sink's name it came from
        self._lock = threading.Lock()
        self.on = False

    def start(self) -> str | None:
        """The source to capture, or None when the detour could not be made."""
        remove_null_sink(self._run)
        made = _tool(self._run, "pactl", "load-module", "module-null-sink",
                     f"sink_name={SINK}", "sink_properties=device.description=Homeframe-rooms")
        if made is None:
            return None
        self.on = True
        self._moved = {}
        self.sweep()
        return f"{SINK}.monitor"

    def sweep(self) -> int:
        """Move the browser's streams that are not on the detour onto it."""
        with self._lock:
            return self._sweep() if self.on else 0

    def _sweep(self) -> int:
        names = sink_names(self._run)
        ours = next((number for number, name in names.items() if name == SINK), None)
        if ours is None:
            return 0
        moved = 0
        listing = _tool(self._run, "pactl", "list", "sink-inputs") or ""
        for stream, sink in browser_inputs(listing):
            if sink == ours:
                continue
            if _tool(self._run, "pactl", "move-sink-input", stream, SINK) is not None:
                self._moved[stream] = names.get(sink, "")
                moved += 1
        return moved

    def stop(self) -> None:
        with self._lock:
            if not self.on:
                return
            self.on = False
            for stream, sink in self._moved.items():
                if sink:
                    _tool(self._run, "pactl", "move-sink-input", stream, sink)
            self._moved = {}
            remove_null_sink(self._run)


def capture_argv(source: str) -> list[str]:
    """ffmpeg on the sink's monitor, MP3 to its standard output."""
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
        # 10 ms of 48 kHz stereo from the sound server at a time.
        "-fragment_size", "1920",
        "-f", "pulse", "-i", source, "-ac", "2", "-ar", "48000",
        "-c:a", "libmp3lame", "-b:a", "192k", "-write_xing", "0", "-id3v2_version", "0",
        "-f", "mp3", "-flush_packets", "1", "pipe:1",
    ]


# --- one capture, every listener ------------------------------------------------------


class Hub:
    """One capture handed to every listener; it runs only while there is one."""

    def __init__(
        self,
        settings: Settings,
        *,
        popen: Callable[..., Any] = subprocess.Popen,
        run: Run = subprocess.run,
        on_change: Callable[[str, str | None], None] | None = None,
    ) -> None:
        self._settings = settings
        self._popen = popen
        self._run = run
        self._on_change = on_change
        self._lock = threading.Lock()
        self._listeners: list[queue.Queue] = []
        self._process: Any = None
        self._detour = Detour(run)
        self._pump: threading.Thread | None = None
        self._sweeper: threading.Thread | None = None
        self._ended = threading.Event()

    @property
    def listeners(self) -> int:
        with self._lock:
            return len(self._listeners)

    @property
    def capturing(self) -> bool:
        return self._process is not None

    def _say(self, state: str, why: str | None = None) -> None:
        if self._on_change:
            self._on_change(state, why)

    def join(self) -> queue.Queue | None:
        """A new listener's queue of sound, or None when no capture can run."""
        with self._lock:
            if self._process is None and not self._start():
                return None
            mine: queue.Queue = queue.Queue(maxsize=BACKLOG)
            self._listeners.append(mine)
            return mine

    def leave(self, mine: queue.Queue) -> None:
        with self._lock:
            if mine in self._listeners:
                self._listeners.remove(mine)
            if not self._listeners:
                self._stop()

    def _start(self) -> bool:
        source = None
        if self._settings.mute:
            source = self._detour.start()
            if source is None:
                log.warning("screen_sound_detour_failed")
        if source is None:
            sink = default_sink(self._run)
            if sink is None:
                self._say("failed", "no_sound_server")
                return False
            source = f"{sink}.monitor"
        try:
            self._process = self._popen(
                capture_argv(source), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL)
        except OSError:
            self._process = None
            self._detour.stop()
            self._say("failed", "no_ffmpeg")
            return False
        self._ended = threading.Event()
        self._pump = threading.Thread(
            target=self._read, args=(self._process, self._ended), name="capture", daemon=True)
        self._pump.start()
        if self._detour.on:
            self._sweeper = threading.Thread(
                target=self._sweep, args=(self._ended,), name="detour", daemon=True)
            self._sweeper.start()
        log.info("screen_sound_capture_on", silenced=self._detour.on)
        self._say("live")
        return True

    def _stop(self) -> None:
        process, self._process = self._process, None
        self._ended.set()
        if process is not None:
            with contextlib.suppress(OSError):
                process.terminate()
            try:
                process.wait(timeout=3)
            except (subprocess.TimeoutExpired, OSError):
                with contextlib.suppress(OSError):
                    process.kill()
            log.info("screen_sound_capture_off")
        self._detour.stop()
        self._say("ready")

    def _read(self, process: Any, ended: threading.Event) -> None:
        """The encoder's output to every listener, until it ends."""
        while not ended.is_set():
            try:
                chunk = process.stdout.read1(CHUNK)
            except (OSError, ValueError):
                chunk = b""
            if not chunk:
                break
            with self._lock:
                for mine in list(self._listeners):
                    try:
                        mine.put_nowait(chunk)
                    except queue.Full:
                        # Not keeping up: let go, so the others are not held.
                        self._listeners.remove(mine)
                        self._drain(mine)
        if ended.is_set():
            return
        # The encoder ended by itself (the sound server went away): every
        # listener is let go, and the next one starts a new capture.
        with self._lock:
            if self._process is process:
                for mine in self._listeners:
                    self._drain(mine)
                self._listeners = []
                self._stop()

    @staticmethod
    def _drain(mine: queue.Queue) -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                mine.get_nowait()
        with contextlib.suppress(queue.Full):
            mine.put_nowait(None)

    def _sweep(self, ended: threading.Event) -> None:
        """A stream the browser opens while silenced goes to the detour too."""
        while not ended.wait(REROUTE_EVERY):
            # Not under the hub's lock: the sound keeps flowing meanwhile.
            self._detour.sweep()

    def close(self) -> None:
        with self._lock:
            for mine in self._listeners:
                self._drain(mine)
            self._listeners = []
            self._stop()


def make_handler(settings: Settings, hub: Hub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # one stream, then the connection ends

        def log_message(self, *args: Any) -> None:  # the token is in the path: never logged
            pass

        def _refuse(self) -> None:
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _head(self) -> bool:
            if not allowed(self.path, self.client_address[0], settings.token):
                self._refuse()
                return False
            return True

        def _ok(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()

        def do_HEAD(self) -> None:  # a speaker asks what it is first
            if self._head():
                self._ok()

        def do_GET(self) -> None:
            if not self._head():
                return
            mine = hub.join()
            if mine is None:
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            try:
                self._ok()
                while True:
                    try:
                        chunk = mine.get(timeout=STALL)
                    except queue.Empty:
                        break
                    if chunk is None:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError:
                pass  # the listener left
            finally:
                hub.leave(mine)

    return Handler


# --- the unit ---------------------------------------------------------------------------


def write_state(path: Path, state: str, why: str | None = None, **more: Any) -> None:
    body = {"state": state, "why": why, "pid": os.getpid(), "version": __version__,
            "at": round(time.time(), 1), **more}
    temp = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        temp.write_text(json.dumps(body))
        os.replace(temp, path)
    except OSError:
        log.debug("screen_sound_state_write_failed")


def serve(settings: Settings, state_file: Path, stop: threading.Event, *,
          popen: Callable[..., Any] = subprocess.Popen, run: Run = subprocess.run,
          host: str = "") -> int:
    def said(state: str, why: str | None = None) -> None:
        write_state(state_file, state, why, port=settings.port)

    remove_null_sink(run)
    hub = Hub(settings, popen=popen, run=run, on_change=said)
    try:
        server = ThreadingHTTPServer((host, settings.port), make_handler(settings, hub))
    except OSError:
        said("failed", "port_in_use")
        return 1
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="listeners", daemon=True)
    thread.start()
    said("ready")
    log.info("screen_sound_ready", port=settings.port, silences_screen=settings.mute)
    try:
        stop.wait()
    finally:
        server.shutdown()
        hub.close()
        server.server_close()
        remove_null_sink(run)
        said("failed", "stopped")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    configure("INFO")
    if args == ["--restore"]:
        remove_null_sink()
        return 0
    if len(args) != 2:
        print("usage: python -m hadash_agent.soundstream <settings file> <state file>",
              file=sys.stderr)
        return 2
    state_file = Path(args[1])
    settings = read_settings(Path(args[0]))
    if settings is None:
        write_state(state_file, "failed", "bad_settings")
        # Not a failure to restart from: the agent writes settings, then the flag.
        time.sleep(5)
        return 1
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    return serve(settings, state_file, stop)


if __name__ == "__main__":
    raise SystemExit(main())
