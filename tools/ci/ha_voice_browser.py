"""Talking over Home Assistant's answer on a wall screen, end to end (#241).

The same demo server and headless Chromium as realtime_browser.py (the kitchen
wall's kiosk, its microphone a WAV), with realtime voice off: the wall's voice
is Home Assistant's pipeline. What a wall's satellite and Home Assistant do is
played by a pretend satellite here, driven through the agent's own code
(agent hadash_agent/voice.py `VoiceService`), and the agent's side of the
server is this script on the agent's own socket (`/api/agent/ws`):

1. the satellite says `tts` (Home Assistant's answer is playing): the agent's
   code tells the page `replying`, and the page opens its microphone
   (runtime/ha-voice-turns.js); the WAV is quiet for a while (the answer's
   echo is learned), then someone talks over the answer;
2. the page asks the server (`POST /api/voice/screen/barge-in`), the server
   tells the agent (`voice_turn`), and the agent's code asks the satellite to
   stop the answer (`listening_stop`) and listen again (`listening_start`);
3. the satellite says it listens: the page shows Listening… again.

    python3 tools/ci/ha_voice_browser.py --base URL --token-file F --wav W [--out DIR]

The result is `<out>/ha-result.json`; nonzero exit when a check failed.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from realtime_browser import INSTRUMENT, SCREEN, Admin, loopback  # noqa: E402

#: quiet while the answer plays (its echo, here none), then someone talks over it.
PARTS = [(1.2, False), (0.8, True), (5.0, False)]


def make_wav(path: Path, rate: int = 48000) -> float:
    samples = array.array("h")
    at, talked = 0.0, 0.0
    for seconds, loud in PARTS:
        if loud:
            talked = at
        samples.extend(int(14000 * math.sin(2 * math.pi * 200 * i / rate)) if loud else 0
                       for i in range(int(seconds * rate)))
        at += seconds
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return talked


class Satellite:
    """linux-voice-assistant's peripheral socket, as the agent holds it: the
    commands it is sent, and what it says back (its v2 states)."""

    def __init__(self) -> None:
        self.service: Any = None
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        command = json.loads(text).get("command")
        self.sent.append(command)
        # It cuts the answer and goes idle; asked to listen, it listens.
        if command == "listening_stop":
            self.say("idle")
        elif command == "listening_start":
            self.say("listening")

    def say(self, state: str) -> None:
        self.service.heard(json.dumps({"event": "state", "data": {"state": state}}))

    def close(self) -> None: ...


def agent_socket(base: str, token: str, service: Any, seen: list[dict],
                 stop: threading.Event) -> None:
    """The agent's directives socket: `voice_turn` goes to the agent's code,
    as service.py does."""
    from websocket import create_connection  # the agent's vendored websocket-client

    url = base.replace("http://", "ws://").rstrip("/") + "/api/agent/ws"
    sock = create_connection(url, header=[f"X-Panel-Token: {token}"], timeout=1)
    try:
        while not stop.is_set():
            try:
                raw = sock.recv()
            except Exception as exc:  # noqa: BLE001 - a quiet second
                if type(exc).__name__ == "WebSocketTimeoutException":
                    continue
                raise
            directive = json.loads(raw)
            if directive.get("type") == "voice_turn":
                seen.append(directive)
                if directive.get("action") == "barge_in":
                    service.barge_in()
    finally:
        sock.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--wav", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "agent"))
    from hadash_agent.voice import VoiceService

    talked_at = make_wav(args.wav)
    admin = Admin(args.base)
    admin.sign_in()
    # Home Assistant's pipeline on the kitchen wall: realtime off.
    admin.call("PUT", "/api/voice/realtime", {"enabled": False, "screens": [],
                                              "follow_up": "asked", "keys": {}})
    listed = admin.call("GET", "/api/panels")["panels"]
    board = next((p.get("board") or {}).get("board_id") for p in listed if p["id"] == SCREEN)
    token = json.loads(args.token_file.read_text())[SCREEN]

    scripts: list[str] = []
    lock = threading.Lock()

    def emit(script: str) -> str:
        with lock:
            scripts.append(script)
        return "ok"

    work = Path(tempfile.mkdtemp())
    (work / "run").mkdir()
    service = VoiceService(work / "state", work / "run", emit=emit)
    satellite = Satellite()
    satellite.service = service
    service._socket = satellite  # noqa: SLF001 - the satellite's socket, held
    service._settings = {"enabled": True, "follow_up": "asked"}  # noqa: SLF001

    seen: list[dict] = []
    stop = threading.Event()
    failures: list[str] = []
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={args.wav}%noloop",
            "--autoplay-policy=no-user-gesture-required",
        ])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.add_init_script(INSTRUMENT)
        console: list[str] = []
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}"[:300]))
        page.goto(f"{loopback(args.base)}/dashboards/{board}?token={token}")
        page.wait_for_selector(".hd-root", state="attached", timeout=45000)
        page.wait_for_timeout(1500)
        listener = threading.Thread(target=agent_socket,
                                    args=(args.base, token, service, seen, stop), daemon=True)
        listener.start()
        time.sleep(1.0)

        def show() -> None:
            with lock:
                pending, scripts[:] = list(scripts), []
            for script in pending:
                page.evaluate(script)

        # A request was heard and Home Assistant answers.
        for state in ("wake_word", "listening", "thinking", "tts"):
            satellite.say(state)
        show()
        started = time.monotonic()
        while time.monotonic() - started < 15:
            show()
            if satellite.sent[-1:] == ["listening_start"]:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(500)
        show()
        got = page.evaluate("({rt: window.__rt, barged: window.__hfHaBargeIn || 0})")
        stop.set()
        browser.close()

    states = [s["state"] for s in got["rt"]["states"] if s.get("source") == "wall"]
    replying_at = next((s["at"] for s in got["rt"]["states"] if s.get("state") == "replying"), None)
    listening_again = [s["at"] for s in got["rt"]["states"]
                       if s.get("state") == "listening" and replying_at is not None
                       and s["at"] > replying_at]
    mic = got["rt"].get("micAt")
    if got["barged"] != 1:
        failures.append(f"the page did not hear the person over the answer once ({got['barged']})")
    if seen != [{"type": "voice_turn", "action": "barge_in"}]:
        failures.append(f"the agent was not told once: {seen}")
    if satellite.sent != ["listening_stop", "listening_start"]:
        failures.append(f"the satellite was asked {satellite.sent}, not to stop and listen again")
    if "replying" not in states or not listening_again:
        failures.append(f"the page did not go from the answer to Listening… again: {states}")
    if mic is None:
        failures.append(f"the page opened no microphone over the answer: {got['rt'].get('micError')}")
    result = {
        "states": states, "satellite_was_asked": satellite.sent, "agent_told": seen,
        "barged": got["barged"],
        "mic_open_ms_after_answer": None if mic is None or replying_at is None
        else round(mic - replying_at),
        "listening_again_ms_after_talking_over": None if not listening_again or mic is None
        else round(listening_again[0] - (mic + talked_at * 1000)),
        "console": console[-10:], "failures": failures,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ha-result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    if failures:
        print("ha-voice-browser: FAILED:", "; ".join(failures))
        return 1
    print("ha-voice-browser: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
