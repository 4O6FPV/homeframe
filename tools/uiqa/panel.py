"""Chromium surfaces (wall panels, kiosks): drive a page over DevTools and record
every frame it composites.

capture "trace" (default): a performance trace with the screenshot category. Every
compositor frame arrives as a JPEG timestamped on the device's clock, in the same
clock as the input dispatch and the long tasks, so latency needs no clock sync.
capture "screencast": Page.startScreencast (lighter on the device, frames may be
skipped under load; times are the device's wall clock, inputs are timed with
Date.now() on the page right before they are sent; no long tasks).
"""
import base64
import json
import os
import threading
import time

from . import trace as T
from .cdp import Conn, CDPError, pages, pick

KEYS = {
    "Escape": 27, "Enter": 13, "Tab": 9, "Backspace": 8, "Space": 32, " ": 32, "Delete": 46,
    "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40, "Home": 36, "End": 35,
    "PageUp": 33, "PageDown": 34,
}


class Panel:
    surface = "chromium"

    def __init__(self, target, capture="trace"):
        self.host = target.get("host", "127.0.0.1")
        self.port = int(target.get("port", 9222))
        page = pick(pages(self.host, self.port), target.get("page_match", ""))
        self.url = page.get("url")
        self.c = Conn(page["webSocketDebuggerUrl"], self.host, self.port)
        self.mode = capture
        self.inputs = []       # [{"step", "label", "marker" (trace us) | "wall_ms"}]
        self._frames = []
        self._done = threading.Event()
        self._stream = None
        self._n = 0

    # -- capture
    def start(self):
        if self.mode == "trace":
            self.c.on("Tracing.tracingComplete", self._complete)
            self.c.call("Tracing.start", {"transferMode": "ReturnAsStream", "traceConfig": {
                "recordMode": "recordAsMuchAsPossible", "includedCategories": T.CATEGORIES}})
        else:
            def frame(p):
                self._frames.append((p["metadata"]["timestamp"] * 1000.0, base64.b64decode(p["data"])))
                self.c.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
            self.c.on("Page.screencastFrame", frame)
            self.c.call("Page.startScreencast", {"format": "jpeg", "quality": 70, "everyNthFrame": 1})
        time.sleep(0.3)        # a first frame / baseline before anything happens

    def _complete(self, p):
        self._stream = p.get("stream")
        self._done.set()

    def stop(self):
        if self.mode == "trace":
            self.c.call("Tracing.end")
            if not self._done.wait(120):
                raise CDPError("trace did not complete")
            chunks = []
            while True:
                r = self.c.call("IO.read", {"handle": self._stream, "size": 1 << 20}, timeout=60)
                d = r.get("data", "")
                chunks.append(base64.b64decode(d) if r.get("base64Encoded") else d.encode())
                if r.get("eof"):
                    break
            self.c.call("IO.close", {"handle": self._stream})
            return json.loads(b"".join(chunks))
        self.c.call("Page.stopScreencast")
        time.sleep(0.2)
        return None

    def _mark(self, label, step):
        self._n += 1
        tag = f"{self._n}"
        wall = self.c.evaluate(f"console.timeStamp('uiqa:{tag}'), Date.now()")
        self.inputs.append({"step": step, "label": label, "marker": tag, "wall_ms": wall})
        return self.inputs[-1]

    # -- inputs
    def tap(self, x, y, step, label, hold_ms=60, via="touch"):
        self._mark(label, step)
        if via == "mouse":
            base = {"x": x, "y": y, "button": "left", "clickCount": 1}
            self.c.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            self.c.call("Input.dispatchMouseEvent", dict(base, type="mousePressed"))
            time.sleep(hold_ms / 1000)
            self.c.call("Input.dispatchMouseEvent", dict(base, type="mouseReleased"))
        else:
            self.c.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            time.sleep(hold_ms / 1000)
            self.c.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def swipe(self, x1, y1, x2, y2, ms, step, label):
        self._mark(label, step)
        n = max(2, int(ms / 16))
        self.c.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x1, "y": y1}]})
        for i in range(1, n + 1):
            f = i / n
            time.sleep(ms / 1000 / n)
            self.c.call("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [
                {"x": x1 + (x2 - x1) * f, "y": y1 + (y2 - y1) * f}]})
        self.c.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def key(self, name, step, label, hold_ms=0):
        self._mark(label, step)
        code = KEYS.get(name, ord(name.upper()) if len(name) == 1 else 0)
        base = {"key": name, "code": name if len(name) > 1 else f"Key{name.upper()}", "windowsVirtualKeyCode": code}
        self.c.call("Input.dispatchKeyEvent", dict(base, type="rawKeyDown"))
        if hold_ms:
            time.sleep(hold_ms / 1000)
        self.c.call("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def type(self, text, step, label):
        self._mark(label, step)
        self.c.call("Input.insertText", {"text": text})

    def evaluate(self, expr):
        return self.c.evaluate(expr)

    def close(self):
        self.c.close()

    # -- results
    def write(self, out_dir, raw_trace):
        """Write frames/ and the capture part of run.json. Returns that dict."""
        os.makedirs(os.path.join(out_dir, "frames"), exist_ok=True)
        if self.mode == "trace":
            if raw_trace is not None:
                with open(os.path.join(out_dir, "trace.json"), "w") as f:
                    json.dump(raw_trace, f)
            return from_trace(raw_trace, out_dir, self.inputs)
        shots = sorted(self._frames)
        t0 = shots[0][0] if shots else 0
        files = []
        for k, (_t, jpg) in enumerate(shots):
            files.append(f"frames/{k:05d}.jpg")
            open(os.path.join(out_dir, files[-1]), "wb").write(jpg)
        inputs = [{"step": i["step"], "label": i["label"], "t_ms": round(i["wall_ms"] - t0, 2), "source": "page Date.now()"}
                  for i in self.inputs]
        return {"frames": {"kind": "images", "files": files, "t_ms": [round(t - t0, 2) for t, _ in shots]},
                "inputs": inputs, "long_tasks": []}


def from_trace(raw, out_dir, marked_inputs=None):
    """Trace events -> frames/*.jpg + capture dict. marked_inputs: inputs sent after a
    console.timeStamp marker; without them (an imported trace) every touchstart /
    pointerdown / mousedown / keydown becomes an input."""
    p = T.parse(raw)
    os.makedirs(os.path.join(out_dir, "frames"), exist_ok=True)
    shots = p["shots"]
    t0 = shots[0][0] if shots else 0
    files = []
    for k, (_t, jpg) in enumerate(shots):
        files.append(f"frames/{k:05d}.jpg")
        with open(os.path.join(out_dir, files[-1]), "wb") as f:
            f.write(jpg)
    inputs = []
    if marked_inputs:
        for i in marked_inputs:
            m = p["markers"].get(i["marker"])
            if m is None:
                inputs.append({"step": i["step"], "label": i["label"], "t_ms": None, "source": "missing marker"})
                continue
            ts, src = T.input_time(p, m)
            inputs.append({"step": i["step"], "label": i["label"], "t_ms": round((ts - t0) / 1000, 2), "source": src,
                           "marker_to_input_ms": round((ts - m) / 1000, 1)})
    else:
        last = None
        for ts, typ in p["dispatch"]:
            if typ in ("touchstart", "pointerdown", "mousedown", "keydown") and (last is None or ts - last > 200_000):
                inputs.append({"step": len(inputs), "label": typ, "t_ms": round((ts - t0) / 1000, 2), "source": "dispatch"})
                last = ts
    inputs = [i for i in inputs if i["t_ms"] is not None]
    return {"frames": {"kind": "images", "files": files, "t_ms": [round((t - t0) / 1000, 2) for t, _ in shots]},
            "inputs": inputs,
            "long_tasks": [{"t_ms": round((ts - t0) / 1000, 1), "dur_ms": round(d / 1000, 1)} for ts, d in p["long_tasks"]]}
