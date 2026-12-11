#!/usr/bin/env python3
"""Does the agent's own stream (hadash_agent/soundstream.py) carry a screen's sound? (#265)

lab.py asked whether a capture is possible. This runs the product's module,
unchanged, in the same container (`run.sh agent`): PipeWire with a null sink
for the screen's speaker, Chromium beeping as the kiosk would play, and the
stream started the way its unit starts it (a settings file, a state file).

Checked, one RESULT line each:

- `refused`: a wrong token gets 403 and starts no capture;
- `plain`: a listener hears the page's beeps; the capture runs only while it
  listens;
- `two`: two listeners at once share one capture;
- `silenced`: with `mute`, the listener hears the beeps while the screen's
  own speaker (the sink's monitor) is silent, and the speaker has its sound
  back, and the detour is gone, once the listener leaves.

Exits 0 when all four hold.
"""

from __future__ import annotations

import array
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/lab")
from lab import SINK, sh, start_sound  # noqa: E402

PORT = 8797
TOKEN = "lab-token-0123456789abcdef"
SECONDS = int(os.environ.get("LAB_SECONDS", "20"))
URL = f"http://127.0.0.1:{PORT}/sound/{TOKEN}/screen.mp3"
RATE = 8000


def stream(mute: bool) -> subprocess.Popen:
    with open("/tmp/screensound.json", "w") as out:
        json.dump({"token": TOKEN, "port": PORT, "mute": mute}, out)
    process = subprocess.Popen(
        [sys.executable, "-m", "hadash_agent.soundstream", "/tmp/screensound.json",
         "/tmp/screensound-state.json"],
        env={**os.environ, "PYTHONPATH": "/agent"}, stderr=open("/out/stream.log", "a"))
    for _ in range(40):
        if state() in ("ready", "live"):
            return process
        time.sleep(0.25)
    sys.exit("RESULT stream FAILED: never said ready")


def state() -> str | None:
    try:
        with open("/tmp/screensound-state.json") as said:
            return json.load(said).get("state")
    except (OSError, ValueError):
        return None


def encoders() -> int:
    out = sh("pgrep", "-fc", "ffmpeg .*-f pulse", check=False).stdout.strip()
    return int(out or 0)


def beeps_in(url_or_source: str, seconds: float, *, pulse: bool = False) -> int:
    """How many beeps a listener hears in `seconds`."""
    source = ["-f", "pulse", "-i", url_or_source] if pulse else ["-i", url_or_source]
    client = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *source,
         "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
        stdout=subprocess.PIPE, stderr=open("/out/client-ffmpeg.log", "a"))
    heard, loud, started = 0, False, time.time()
    while time.time() - started < seconds:
        data = client.stdout.read(RATE // 100 * 2)
        if not data:
            break
        samples = array.array("h", data[: len(data) // 2 * 2])
        peak = max((abs(s) for s in samples), default=0)
        if peak > 6000 and not loud:
            heard += 1
        loud = peak > 6000
    client.terminate()
    client.wait()
    return heard


def result(name: str, good: bool, **facts: object) -> bool:
    print(f"RESULT {name} {'OK' if good else 'FAILED'} {json.dumps(facts)}", flush=True)
    return good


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
        for line in chrome.stderr:
            if re.search(r"LABBEEP (\d+)", line):
                beeps.append(time.time())

    threading.Thread(target=read_log, daemon=True).start()
    for _ in range(60):
        if len(beeps) >= 2:
            break
        time.sleep(0.5)
    else:
        print("RESULT browser FAILED: the page never logged a beep")
        return 1
    with open("/out/sink-inputs.txt", "w") as out:
        out.write(sh("pactl", "list", "sink-inputs").stdout)
    want = max(2, SECONDS // 2 - 3)
    ok = True

    plain = stream(mute=False)
    try:
        urllib.request.urlopen(URL.replace(TOKEN, "wrong-token-0123456789"), timeout=3)
        ok &= result("refused", False, why="a wrong token was served")
    except urllib.error.HTTPError as refused:
        ok &= result("refused", refused.code == 403 and encoders() == 0, status=refused.code,
                     encoders=encoders())
    idle = encoders()
    heard = beeps_in(URL, SECONDS)
    time.sleep(1.5)
    ok &= result("plain", heard >= want and idle == 0 and encoders() == 0 and state() == "ready",
                 beeps_heard=heard, encoders_before=idle, encoders_after=encoders(),
                 state_after=state())

    counts: list[int] = []
    both = [threading.Thread(target=lambda: counts.append(beeps_in(URL, SECONDS)))
            for _ in range(2)]
    for thread in both:
        thread.start()
    time.sleep(SECONDS / 2)
    during = encoders()
    for thread in both:
        thread.join()
    time.sleep(1.5)
    ok &= result("two", during == 1 and all(count >= want for count in counts)
                 and encoders() == 0, beeps_heard=counts, encoders_during=during,
                 encoders_after=encoders())
    plain.terminate()
    plain.wait()

    silenced = stream(mute=True)
    speaker: list[int] = []
    watch = threading.Thread(
        target=lambda: (time.sleep(3), speaker.append(
            beeps_in(f"{SINK}.monitor", SECONDS - 6, pulse=True))))
    watch.start()
    heard = beeps_in(URL, SECONDS)
    watch.join()
    time.sleep(2.5)
    back = beeps_in(f"{SINK}.monitor", 8, pulse=True)
    sinks = sh("pactl", "list", "short", "sinks").stdout
    ok &= result("silenced", heard >= want and speaker == [0] and back >= 2
                 and "homeframe_rooms" not in sinks,
                 beeps_heard=heard, beeps_on_the_screens_speaker_meanwhile=speaker,
                 beeps_on_the_screens_speaker_after=back,
                 detour_left="homeframe_rooms" in sinks)
    silenced.terminate()
    silenced.wait()
    chrome.terminate()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
