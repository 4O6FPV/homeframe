"""Realtime voice on a wall screen, end to end in a real browser (#241).

A demo Homeframe (the demo image: the server, its made-up house played by the
mock Home Assistant) and headless Chromium as the kitchen wall's kiosk, its
microphone a WAV file (Chromium's fake capture device). The wake word is the
agent's: this sends the page exactly the script the agent's voice.py sends
when its satellite hands a wake word over (`realtime_script`). Then the page
opens the server's realtime session, streams the WAV, and plays the answer.

    python3 tools/ci/realtime_browser.py --base URL --token-file F --wav W \
        [--provider stub|openai|gemini] [--model M] [--key-file K] [--out DIR]

- **stub** (CI, scripts/realtime-voice-browser.sh): the server runs with
  `HOMEFRAME_REALTIME_STUB=1` (backend voice/realtime/stub.py), and the WAV is
  made here: a burst of sound (the request), quiet, and a second burst while
  the answer plays. Checked: the edge light's states (Listening… then the
  answer, then Listening… again when talked over), the answer played at
  24 kHz, every playing piece stopped at the barge-in, and the server's own
  word that it switched the kitchen light (its log, read by the caller).
- **openai** / **gemini** (by hand, a short live run): the key is read from
  `--key-file` and given to the server's settings; it is never printed and
  never reaches the page. The WAV is a spoken, made-up request. Checked: the
  answer is played, and how long after the WAV's speech ended it started.

The result is `<out>/result.json`; the exit status is nonzero when a check
failed. The page's provider key check: the key's text must not appear in
anything the page received.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import sys
import time
import urllib.request
import wave
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEMO_USER, DEMO_PASSWORD = "demo", "homeframe-demo"  # noqa: S105 - the public demo account
SCREEN = "kitchen"

#: Recorded in the page before anything of Homeframe runs: every state the
#: edge light is told, every piece of the answer played and stopped, and
#: every frame the session's socket received (sizes only, and its words).
INSTRUMENT = """
(() => {
  const log = { states: [], played: [], stopped: 0, texts: [], t0: performance.now() };
  window.__rt = log;
  const now = () => Math.round(performance.now() - log.t0);
  window.addEventListener('homeframe-voice', (e) => log.states.push({ at: now(), ...e.detail }));
  window.addEventListener('homeframe-realtime', () => { if (log.wakeAt === undefined) log.wakeAt = now(); });
  const start = AudioBufferSourceNode.prototype.start;
  AudioBufferSourceNode.prototype.start = function (...args) {
    log.played.push({ at: now(), seconds: this.buffer ? this.buffer.duration : 0,
                      rate: this.buffer ? this.buffer.sampleRate : 0 });
    return start.apply(this, args);
  };
  const stop = AudioBufferSourceNode.prototype.stop;
  AudioBufferSourceNode.prototype.stop = function (...args) {
    log.stopped += 1;
    return stop.apply(this, args);
  };
  const media = navigator.mediaDevices;
  if (media && media.getUserMedia) {
    const ask = media.getUserMedia.bind(media);
    media.getUserMedia = (c) => ask(c).then((s) => { if (log.micAt === undefined) log.micAt = now(); return s; })
      .catch((e) => { log.micError = String(e && (e.name + ': ' + e.message)); throw e; });
  } else {
    log.micError = 'no mediaDevices (not a secure page?)';
  }
  const Socket = window.WebSocket;
  window.WebSocket = function (url, protocols) {
    const socket = new Socket(url, protocols);
    if (String(url).includes('/api/voice/realtime/session')) {
      log.session = String(url);
      socket.addEventListener('message', (e) => {
        if (typeof e.data === 'string') log.texts.push(e.data);
      });
      socket.addEventListener('open', () => { if (log.openAt === undefined) log.openAt = now(); });
      socket.addEventListener('close', (e) => { log.closed = { at: now(), code: e.code }; });
    }
    return socket;
  };
  window.WebSocket.prototype = Socket.prototype;
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
})();
"""


def stub_wav(path: Path, rate: int = 48000) -> dict[str, float]:
    """The request as the pretend provider hears it: loudness, not words."""
    parts = [(0.3, False), (1.2, True), (1.6, False), (0.7, True), (6.0, False)]
    samples = array.array("h")
    marks: dict[str, float] = {}
    at = 0.0
    for seconds, loud in parts:
        if loud:
            marks.setdefault("first_speech", at)
            if "first_speech_end" in marks:
                marks["barge_in"] = at
        n = int(seconds * rate)
        samples.extend(int(12000 * math.sin(2 * math.pi * 220 * i / rate)) if loud else 0
                       for i in range(n))
        at += seconds
        if loud and "first_speech_end" not in marks:
            marks["first_speech_end"] = at
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return marks


def speech_end(path: Path) -> float:
    """Where the spoken request ends in a WAV: the last loud 20 ms."""
    with wave.open(str(path), "rb") as source:
        rate, width = source.getframerate(), source.getsampwidth()
        frames = source.readframes(source.getnframes())
    samples = array.array("h")
    samples.frombytes(frames[: len(frames) - len(frames) % 2] if width == 2 else b"")
    step = rate // 50
    last = 0.0
    for i in range(0, len(samples), step):
        if max((abs(s) for s in samples[i:i + step]), default=0) > 1500:
            last = (i + step) / rate
    return last


def timings(got: dict[str, Any], speech_end_s: float) -> dict[str, Any]:
    """Where the time between the wake word and the answer's first sound
    went, in ms after the wake word (the agent's `homeframe-realtime`): the
    microphone open (the WAV starts playing then), the session's socket
    open (the server answers once the provider is ready), the first sound;
    and the first sound after the request's speech ended."""
    wake = got.get("wakeAt")
    if wake is None:
        return {"first_audio_ms_after_wake": None}

    def after(at: Any) -> int | None:
        return None if at is None else round(at - wake)

    first = got["played"][0]["at"] if got["played"] else None
    mic = got.get("micAt")
    spoken_end = None if mic is None else mic + speech_end_s * 1000
    return {"mic_open_ms": after(mic), "socket_open_ms": after(got.get("openAt")),
            "first_audio_ms_after_wake": after(first),
            "first_audio_ms_after_speech": None if first is None or spoken_end is None
            else round(first - spoken_end)}


def loopback(base: str) -> str:
    """The server on this machine's own loopback address: a page there is a
    secure page, so the browser gives it a microphone (a wall's kiosk is told
    so by policy, OverrideSecurityRestrictionsOnInsecureOrigin, which a
    one-off browser here does not take). A plain byte relay on a thread."""
    import socket
    import threading
    from urllib.parse import urlparse

    target = urlparse(base)
    if target.hostname in ("127.0.0.1", "localhost"):
        return base
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)

    def pipe(a: socket.socket, b: socket.socket) -> None:
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for end in (a, b):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def serve() -> None:
        while True:
            client, _ = listener.accept()
            upstream = socket.create_connection((target.hostname, target.port or 80))
            threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
            threading.Thread(target=pipe, args=(upstream, client), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}"


def agent_report(base: str, token: str) -> None:
    body = {"screen_state": "on", "voice": {
        "service": "running", "why": None, "connected": True, "installed": True,
        "supported": True, "volume": 60, "realtime": True}}
    request = urllib.request.Request(base.rstrip("/") + "/api/agent/report",
                                     data=json.dumps(body).encode(), method="POST", headers={
                                         "Content-Type": "application/json",
                                         "X-Panel-Token": token})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - the test server
        response.read()


class Admin:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Content-Type": "application/json", "X-CSRF-Token": self.csrf})
        with self.opener.open(request, timeout=30) as response:
            text = response.read().decode()
        return json.loads(text) if text else None

    def sign_in(self) -> None:
        deadline = time.monotonic() + 120
        while True:
            try:
                answer = self.call("POST", "/api/auth/login",
                                   {"username": DEMO_USER, "password": DEMO_PASSWORD})
                self.csrf = answer["csrf_token"]
                listed = self.call("GET", "/api/panels")["panels"]
                if any(p.get("id") == SCREEN and p.get("board") for p in listed):
                    return
            except Exception:  # noqa: BLE001, S110 - not up or not seeded yet
                pass
            if time.monotonic() > deadline:
                raise SystemExit("realtime-browser: the demo server did not come up seeded")
            time.sleep(1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--wav", required=True, type=Path)
    parser.add_argument("--provider", default="stub", choices=("stub", "openai", "gemini"))
    parser.add_argument("--model", default="")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--out", type=Path, default=Path("."))
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--cold", action="store_true",
                        help="no connection opened ahead: the screen reports no agent")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "agent"))
    from hadash_agent.voice import realtime_script

    live = args.provider != "stub"
    if live:
        if args.key_file is None:
            raise SystemExit("realtime-browser: a live run needs --key-file")
        key = args.key_file.read_text().strip()
        marks = {"first_speech_end": speech_end(args.wav)}
    else:
        key = "made-up-test-key-0123456789"  # noqa: S105 - the stub never reads it
        marks = stub_wav(args.wav)
    provider = "openai" if args.provider == "stub" else args.provider

    admin = Admin(args.base)
    admin.sign_in()
    saved = admin.call("PUT", "/api/voice/realtime", {
        "enabled": True, "provider": provider, "model": args.model, "voice": "",
        "screens": [SCREEN], "allow_sensitive": False, "keys": {provider: key}})
    assert SCREEN in saved["screens"], "the kitchen wall was not taken on the list"
    assert key not in json.dumps(saved), "the key came back"
    listed = admin.call("GET", "/api/panels")["panels"]
    board = next((p.get("board") or {}).get("board_id") for p in listed if p["id"] == SCREEN)
    token = json.loads(args.token_file.read_text())[SCREEN]

    from playwright.sync_api import sync_playwright

    page_base = loopback(args.base)

    failures: list[str] = []
    warm_wait: float | None = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={args.wav}%noloop",
            "--autoplay-policy=no-user-gesture-required",
        ])
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.add_init_script(INSTRUMENT)
        page.goto(f"{page_base}/dashboards/{board}?token={token}")
        console: list[str] = []
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}"[:300]))
        try:
            # The board is drawn: the runtime has started (runtime/index.js).
            page.wait_for_selector(".hd-root", state="attached", timeout=45000)
        except Exception:
            page.screenshot(path=str(args.out / "no-board.png"))
            print("\n".join(console[-20:]))
            raise
        page.wait_for_timeout(1500)
        if not args.cold:
            # What the kitchen's agent says (agent service.py report): its
            # screen is on and its satellite hands the wake word over. Then
            # the server opens a connection ahead for it (voice/realtime/warm.py).
            agent_report(args.base, token)
            asked = time.monotonic()
            while time.monotonic() - asked < 30:
                if SCREEN in (admin.call("GET", "/api/voice/realtime").get("warm") or []):
                    warm_wait = round(time.monotonic() - asked, 2)
                    break
                time.sleep(0.25)
            else:
                failures.append("no connection was opened ahead for the kitchen wall")
        # The agent's own words, at the wake word (agent voice.py).
        assert page.evaluate(realtime_script()) == "ok"
        started = time.monotonic()

        def log() -> dict[str, Any]:
            return page.evaluate("window.__rt")

        def done(got: dict[str, Any]) -> bool:
            states = [s["state"] for s in got["states"]]
            if live:
                return bool(got["played"]) and "done" in "".join(got["texts"]) \
                    and states[-1:] == ["listening"]
            return got["stopped"] > 0 and states.count("listening") >= 2 and "replying" in states

        got = log()
        while time.monotonic() - started < args.seconds and not done(got):
            page.wait_for_timeout(250)
            got = log()
        page.evaluate("window.__hfRealtime && window.__hfRealtime.end && window.__hfRealtime.end('idle')")
        page.wait_for_timeout(500)
        got = log()
        browser.close()

    states = [s["state"] for s in got["states"]]
    played = sum(p["seconds"] for p in got["played"])
    timing = timings(got, marks["first_speech_end"])
    said = [json.loads(t).get("text") for t in got["texts"]
            if json.loads(t).get("type") == "said"]
    if "/api/voice/realtime/session" not in str(got.get("session")):
        failures.append("the page opened no realtime session")
    if states[:1] != ["listening"]:
        failures.append(f"the edge light did not start at Listening…: {states[:3]}")
    if "replying" not in states:
        failures.append("the answer was never shown as spoken")
    if played < 0.5:
        failures.append(f"only {played:.2f} s of the answer was played")
    if any(p["rate"] != 24000 for p in got["played"]):
        failures.append("the answer was not played at 24 kHz")
    if key in json.dumps(got):
        failures.append("the provider key reached the page")
    if not args.cold and not live and (timing.get("socket_open_ms") or 1e9) > 1000:
        failures.append(f"the session waited for the provider ({timing.get('socket_open_ms')} ms)"
                        " though a connection was opened ahead")
    if not live:
        if got["stopped"] == 0:
            failures.append("talking over the answer did not stop it")
        after = states[states.index("replying"):] if "replying" in states else []
        if "listening" not in after:
            failures.append("after being talked over it did not listen again")
        if played >= 2.9:
            failures.append(f"the whole answer played ({played:.2f} s) though it was talked over")
    result = {
        "provider": args.provider, "model": args.model or None, "states": states,
        "answer_played_s": round(played, 2), "pieces_stopped": got["stopped"],
        "warm": not args.cold, "warm_ready_s": warm_wait, **timing, "said": said,
        "wav_speech_end_s": round(marks["first_speech_end"], 2),
        "closed": got.get("closed"), "mic_error": got.get("micError"),
        "console": console[-15:], "failures": failures,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "said"}, indent=2))
    print("said:", said)
    if failures:
        print("realtime-browser: FAILED:", "; ".join(failures))
        return 1
    print("realtime-browser: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
