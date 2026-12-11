#!/usr/bin/env python3
"""Can a wall screen's browser sound be captured and served as a stream? (#265, phase B)

Runs inside the lab container (Dockerfile here; `run.sh` starts it). It does
what the agent would do on a mini PC, with the tools the PC image ships:

1. PipeWire with its PulseAudio server, and a null sink standing in for the
   screen's speaker (the lab has no sound card, and makes no sound).
2. Chromium, started as the kiosk starts it (no user gesture for sound), on a
   page that beeps every 2 seconds and logs when each beep sounds.
3. A capture: `ffmpeg -f pulse -i <sink>.monitor`, encoded and served over
   HTTP on the loopback only, behind a token, only while a client is
   connected. Nothing is written to disk.
4. A client that fetches the stream as a speaker would, decodes it, and notes
   the wall-clock time each beep arrives. Beep heard minus beep sounded is the
   end-to-end delay of the chain (the speaker's own buffer comes on top).
5. The capture's CPU time over the run, as a share of one core.

Prints one RESULT line per codec, and exits 0 when every codec carried the
browser's beeps.
"""

from __future__ import annotations

import array
import http.server
import json
import os
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import threading
import time
import urllib.request

SINK = "kiosk"
PORT = 8765
TOKEN = secrets.token_urlsafe(16)
SECONDS = int(os.environ.get("LAB_SECONDS", "40"))
RATE = 8000  # what the client decodes to, to find the beeps
CODECS = {
    "mp3": (["-c:a", "libmp3lame", "-b:a", "192k", "-f", "mp3"], "audio/mpeg"),
    "flac": (["-c:a", "flac", "-compression_level", "0", "-f", "flac"], "audio/flac"),
    "wav": (["-c:a", "pcm_s16le", "-f", "wav"], "audio/wav"),
}
captures: list[subprocess.Popen] = []


def sh(*argv: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=check, text=True, capture_output=True, **kw)


def start_sound() -> None:
    runtime = os.environ.setdefault("XDG_RUNTIME_DIR", f"/tmp/run-{os.getuid()}")
    os.makedirs(runtime, mode=0o700, exist_ok=True)
    for name in ("pipewire", "wireplumber", "pipewire-pulse"):
        subprocess.Popen([name], stdout=subprocess.DEVNULL, stderr=open(f"/out/{name}.log", "w"))
        time.sleep(1.0)
    for _ in range(40):
        if sh("pactl", "info", check=False).returncode == 0:
            break
        time.sleep(0.5)
    else:
        sys.exit("RESULT sound-server FAILED: pactl never answered")
    sh("pactl", "load-module", "module-null-sink", f"sink_name={SINK}",
       "sink_properties=device.description=LabSpeaker")
    sh("pactl", "set-default-sink", SINK)
    print("pactl info:", *[line for line in sh("pactl", "info").stdout.splitlines()
                            if line.startswith(("Server Name", "Default Sink"))], sep="\n  ")


class Stream(http.server.BaseHTTPRequestHandler):
    """The agent's part: the sink's monitor, encoded, to one listener at a time."""

    def log_message(self, *args) -> None:  # the token is in the path: never logged
        pass

    def do_GET(self) -> None:  # noqa: N802
        match = re.fullmatch(r"/stream\.(\w+)\?token=([\w-]+)", self.path)
        if not match or match.group(1) not in CODECS or not secrets.compare_digest(match.group(2), TOKEN):
            self.send_error(403)
            return
        encode, kind = CODECS[match.group(1)]
        capture = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
             "-fragment_size", "1920",  # 10 ms of 48 kHz stereo s16 from the server at a time
             "-f", "pulse", "-i", f"{SINK}.monitor", "-ac", "2", "-ar", "48000",
             *encode, "-flush_packets", "1", "pipe:1"],
            stdout=subprocess.PIPE, stderr=open("/out/capture-ffmpeg.log", "a"))
        captures.append(capture)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while chunk := capture.stdout.read1(4096):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:  # the listener left: the capture ends with it
            capture.terminate()
            capture.wait()


def cpu_seconds(pid: int) -> float:
    with open(f"/proc/{pid}/stat") as stat:
        fields = stat.read().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def listen(codec: str, beeps: list[float]) -> dict:
    """Fetch the stream as a speaker would and time each beep's arrival."""
    url = f"http://127.0.0.1:{PORT}/stream.{codec}?token={TOKEN}"
    client = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
         "-fflags", "nobuffer", "-probesize", "32", "-analyzeduration", "0",
         "-i", url, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        stdout=subprocess.PIPE, stderr=open("/out/client-ffmpeg.log", "a"))
    heard: list[float] = []
    loud = False
    started = time.time()
    first_byte = None
    capture = None
    cpu0 = t0 = 0.0
    block = RATE // 100 * 2  # 10 ms of mono s16
    while time.time() - started < SECONDS:
        data = client.stdout.read(block)
        now = time.time()
        if not data:
            break
        if first_byte is None:
            first_byte = now
            capture = captures[-1]
            cpu0, t0 = cpu_seconds(capture.pid), now
        samples = array.array("h", data[: len(data) // 2 * 2])
        peak = max(abs(s) for s in samples) if samples else 0
        if peak > 6000 and not loud:
            heard.append(now)
        loud = peak > 6000
    cpu = (cpu_seconds(capture.pid) - cpu0) / max(time.time() - t0, 1e-6) if capture else 0.0
    client.terminate()
    client.wait()
    # Each beep heard is the newest beep sounded before it.
    delays = []
    for at in heard:
        before = [b for b in beeps if b <= at]
        if before:
            delays.append(at - before[-1])
    return {
        "codec": codec, "beeps_heard": len(heard), "startup_s": round((first_byte or started) - started, 2),
        "delay_s": {"median": round(statistics.median(delays), 3), "min": round(min(delays), 3),
                    "max": round(max(delays), 3)} if delays else None,
        "capture_cpu_percent_of_one_core": round(cpu * 100, 1),
    }


def main() -> int:
    start_sound()
    beeps: list[float] = []
    browser = shutil.which("chromium") or shutil.which("chromium-browser")
    chrome = subprocess.Popen(
        ["xvfb-run", "-a", browser, "--no-sandbox", "--kiosk", "--no-first-run",
         "--autoplay-policy=no-user-gesture-required", "--enable-logging=stderr", "--v=0",
         "--user-data-dir=/tmp/ud", "file:///lab/tone.html"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def read_log() -> None:
        with open("/out/chromium.log", "w") as log:
            for line in chrome.stderr:
                found = re.search(r"LABBEEP (\d+)", line)
                if found:
                    beeps.append(int(found.group(1)) / 1000)
                elif "ERROR" in line:
                    log.write(line)

    threading.Thread(target=read_log, daemon=True).start()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Stream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for _ in range(60):
        if len(beeps) >= 2:
            break
        time.sleep(0.5)
    else:
        print("RESULT browser FAILED: the page never logged a beep")
        return 1
    inputs = sh("pactl", "list", "short", "sink-inputs").stdout.strip()
    print(f"browser is playing into the sink: {bool(inputs)} ({inputs!r})")

    # Without the token, nothing.
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/stream.mp3?token=wrong", timeout=3)
        print("RESULT token FAILED: a wrong token was served")
        return 1
    except urllib.error.HTTPError as refused:
        print(f"wrong token refused: {refused.code}")

    ok = True
    results = []
    for codec in CODECS:
        result = listen(codec, beeps)
        results.append(result)
        good = result["beeps_heard"] >= SECONDS // 2 - 4 and result["delay_s"] is not None
        ok = ok and good
        print(f"RESULT {codec} {'OK' if good else 'FAILED'} {json.dumps(result)}")
        time.sleep(1.0)
    still = [c for c in captures if c.poll() is None]
    print(f"captures still running after the listeners left: {len(still)}")
    with open("/out/results.json", "w") as out:
        json.dump({"seconds_per_codec": SECONDS, "results": results,
                   "captures_left_running": len(still)}, out, indent=2)
    chrome.terminate()
    return 0 if ok and not still else 1


if __name__ == "__main__":
    sys.exit(main())
