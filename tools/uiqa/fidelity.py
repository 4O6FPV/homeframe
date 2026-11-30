"""Transition fidelity: does the wall's GLASS show what the page draws, through every open and close?

  PANEL_JUMP=user@jump PANEL_KEY=KEY PANEL=user@panel \\
  python3 -m tools.uiqa.fidelity --target wall-panel [--paths all|house-x,recipes-back,...] [--reps 2]
      [--out DIR] [--guard-cmd CMD] [--remote tools/uiqa/panelsh.sh]

What the page draws and what the panel shows are not the same thing on a Pi 5
wall (docs/UI-QUALITY.md, "Frames that never reached the glass"): a frame
reaches the glass only once two more frames follow it, so a press that changes
one control, the release of a press under a sheet, or the last frames of a fade
can sit unshown for seconds and then blink in when anything else draws. No
DevTools screenshot can see it (a screenshot draws a fresh frame, which is the
cure). This reads the compositor's own output (grim on the panel, as the wall's
user) and drives the page over DevTools, navigation only, silent.

For each path (a way into a sheet or page and a way out of it: the X, Back, a
tap on the scrim) and each repetition:

  PRESS-UNSEEN  the control the finger is on: held 350 ms, the page marks it
                pressed at once; the glass must show a change in its box by
                +150 ms (sampled at +150 and +300 ms; one grab each, so the
                capture does not slow the page's frames)
  BLINK         the release, then a grim burst through the transition: a
                frame unlike both its neighbours in more than BLINK_PCT % of
                the glass's cells (a layer shown again for a frame, a black
                flash), outside the cells the page reports as live
  LATE-END      the glass reaches its final picture later than END_MS after the
                release (a fade that stops short and jumps when something
                else draws: "the black isn't smooth")
  STALE         1.2 s after the release, nothing moving: the glass against a
                DevTools screenshot, then the glass again (tools/uiqa/staleglass.py
                verdict): the glass keeping something the page no longer draws

The burst runs grim in a loop (~20 frames/s): it halves the page's own frame
rate while it runs, so it judges WHAT is shown, never how smooth it was.
Timing is judged on single grabs (PRESS) and on the settle (LATE-END, STALE).

Safe on a lived-in wall: every touch the page sees that was not ours (a
pointerdown more than 1.5 s from any of our own) stops the run, and so does
`--guard-cmd` exiting non-zero before a path (an occupancy check). Every path
ends back on the board (its own way out, then Escape). Nothing is installed or
written on the panel: one python3 process (numpy is on Pi OS) reads grim's
frames and sends back grey thumbnails.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import struct
import subprocess
import sys
import time

GRID_W, GRID_H = 48, 27          # cells over the glass (each ~40 px on a 1920 wall)
BLINK_PCT = 1.0                   # % of cells unlike both neighbours: a blink
BLINK_TOL = 18                    # grey levels outside the neighbours' range
END_MS = 800                      # the glass at its final picture by then (grim halves the frame rate: a stuck tail is seconds)
PRESS_LEVELS = 4.0                # mean grey change in the pressed control's box
STALE_CELLS = 6                   # cells healed by a fresh frame: the glass had kept an old picture

# On the panel: commands on stdin, frames back as b'FR' + f64 t0 + f64 t1 + u16 w + u16 h + grey.
PI_PROG = r"""
import subprocess, sys, time, struct
import numpy as np
out = sys.stdout.buffer
def grab(step, box=None):
    t0 = time.time()
    raw = subprocess.run(['grim', '-t', 'ppm', '-'], stdout=subprocess.PIPE).stdout
    t1 = time.time()
    p = raw[:64].split(b'\n', 3)
    w, h = map(int, p[1].split()); off = len(p[0]) + len(p[1]) + len(p[2]) + 3
    a = np.frombuffer(raw, np.uint8, w * h * 3, off).reshape(h, w, 3)
    if box: x, y, bw, bh = box; a = a[y:y + bh, x:x + bw]
    a = a[::step, ::step].astype(np.uint16)
    g = ((a[..., 0] * 77 + a[..., 1] * 150 + a[..., 2] * 29) >> 8).astype(np.uint8)
    out.write(b'FR' + struct.pack('<ddHH', t0, t1, g.shape[1], g.shape[0]) + g.tobytes()); out.flush()
for line in sys.stdin:
    c = line.split()
    if not c: continue
    if c[0] == 'at':          # at T STEP [x y w h]: one grab at wall time T
        T = float(c[1]); d = T - time.time()
        if d > 0: time.sleep(d)
        grab(int(c[2]), tuple(map(int, c[3:7])) if len(c) >= 7 else None)
    elif c[0] == 'burst':     # burst T SECS STEP: grabs back to back from T for SECS
        T, secs, step = float(c[1]), float(c[2]), int(c[3])
        d = T - time.time()
        if d > 0: time.sleep(d)
        while time.time() < T + secs: grab(step)
    out.write(b'DN'); out.flush()
"""

WATCH = r"""(() => { if (!window.__fidWatch) { window.__fidWatch = [];
  addEventListener('pointerdown', () => window.__fidWatch.push(Date.now()), true); } return true; })()"""
LIVE = (".hd-win__clock, .hd-win__time, .hd-win__tile--camera, video, canvas, .hd-camera, .hd-win__progress, "
        ".hd-dock__progress, .hd-win__camera, .hd-still-fade, .hd-glass-refresh")
RECTS = r"""((sel) => [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect();
  return [r.left / innerWidth, r.top / innerHeight, r.right / innerWidth, r.bottom / innerHeight]; })
  .filter(([l, t, r, b]) => r > l && b > t))(%s)"""
FIND = r"""((sel, label) => { const ok = (e) => { const r = e.getBoundingClientRect(); if (!r.width || e.closest('[inert], .is-parked, .is-closing, .is-covered')) return null;
  const x = r.x + r.width / 2, y = r.y + r.height / 2, h = document.elementFromPoint(x, y); return h && (e.contains(h) || h.contains(e)) ? [x, y, r.width, r.height] : null; };
  const all = [...document.querySelectorAll(sel)].filter((e) => !label || (e.dataset.entry === label || (e.getAttribute('aria-label') || e.textContent || '').trim().startsWith(label)));
  for (const e of all.reverse()) { const r = ok(e); if (r) return r; } return null; })(%s, %s)"""
DEPTH = r"""(() => [...document.querySelectorAll('.hd-win__overlay, .hd-detail')].filter((o) => o.isConnected && !o.matches('.is-parked, .is-closing')).length)()"""
PRESSED = r"""((x, y) => !!document.elementFromPoint(x, y)?.closest('button, [data-control], [role=button]')?.classList.contains('is-pressed'))(%f, %f)"""
SCRIM = r"""(() => { const o = [...document.querySelectorAll('.hd-win__overlay')].filter((o) => !o.matches('.is-parked, .is-closing, .is-covered')).pop();
  if (!o) return null; const s = o.querySelector('.hd-win__sheet')?.getBoundingClientRect(); if (!s || s.top < 120) return null; return [innerWidth / 2, s.top / 2, 10, 10]; })()"""

MORE = ".hd-win__more"
CLOSE = ".hd-win__overlay > .hd-win__sheet > .hd-win__close, .hd-detail__close"
BACK = ".hd-win__back"
ENTRY = ".hd-win__chip"
TILE = ".hd-win__tile"


class Foreign(Exception):
    pass


class Glass:
    """One python3 on the panel, for the whole run."""

    def __init__(self, remote: str):
        b = base64.b64encode(PI_PROG.encode()).decode()
        cmd = f"python3 -u -c 'import sys,base64;exec(base64.b64decode(sys.argv[1]))' {b}"
        self.p = subprocess.Popen([remote, cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def ask(self, line: str):
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()

    def collect(self):
        f, out = self.p.stdout, []
        while True:
            m = f.read(2)
            if m == b"DN":
                return out
            if m != b"FR":
                raise RuntimeError(f"glass stream: {m!r}")
            t0, t1, w, h = struct.unpack("<ddHH", f.read(20))
            out.append(((t0 + t1) / 2, w, h, f.read(w * h)))

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


def cells(w, h, data, gw=GRID_W, gh=GRID_H):
    """Mean grey per grid cell."""
    cw, ch = w // gw, h // gh
    out = []
    for gy in range(gh):
        for gx in range(gw):
            s = 0
            for y in range(gy * ch, (gy + 1) * ch):
                row = y * w + gx * cw
                s += sum(data[row:row + cw])
            out.append(s / (cw * ch))
    return out


def masked(rects, gw=GRID_W, gh=GRID_H):
    m = set()
    for l, t, r, b in rects:
        for gy in range(max(0, int(t * gh)), min(gh, int(b * gh) + 1)):
            for gx in range(max(0, int(l * gw)), min(gw, int(r * gw) + 1)):
                m.add(gy * gw + gx)
    return m


def blinks(series, mask, tol=BLINK_TOL):
    """Per frame: % of unmasked cells outside both neighbours' range by more than tol."""
    n = len(series)
    res = [0.0] * n
    live = [i for i in range(len(series[0])) if i not in mask] if n else []
    for k in range(1, n - 1):
        a, b, c = series[k - 1], series[k], series[k + 1]
        bad = sum(1 for i in live if b[i] < min(a[i], c[i]) - tol or b[i] > max(a[i], c[i]) + tol)
        res[k] = 100.0 * bad / max(1, len(live))
    return res


def end_time(times, series, mask, release, tol=3.0):
    """When the glass reached its final picture (and stayed): ms after the release."""
    if not series:
        return None
    final = series[-1]
    live = [i for i in range(len(final)) if i not in mask]
    at = None
    for t, s in zip(times, series):
        d = sum(abs(s[i] - final[i]) for i in live) / max(1, len(live))
        if d <= tol:
            if at is None:
                at = t
        else:
            at = None
    return None if at is None else round((at - release) * 1000)


class Run:
    def __init__(self, conn, glass: Glass, guard: str | None, out: str | None):
        self.c, self.g, self.guard, self.out = conn, glass, guard, out
        self.ours: list[float] = []
        self.c.evaluate(WATCH)
        self.c.evaluate("window.__fidWatch.splice(0)")

    # -- page
    def now(self) -> float:
        return self.c.evaluate("Date.now()") / 1000

    def find(self, sel, label=None):
        return self.c.evaluate(FIND % (json.dumps(sel), json.dumps(label)))

    def foreign(self):
        for t in self.c.evaluate("window.__fidWatch ? window.__fidWatch.splice(0) : []") or []:
            if not any(-200 < t - o < 1500 for o in self.ours):
                raise Foreign(f"a touch at {t} that was not ours")

    def touch(self, kind, x=None, y=None):
        if kind == "touchStart":
            self.ours.append(self.now() * 1000)
            self.c.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        else:
            self.c.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def tap(self, at, hold=0.06):
        self.touch("touchStart", at[0], at[1])
        time.sleep(hold)
        self.touch("touchEnd")

    def board(self):
        for _ in range(6):
            if not self.c.evaluate(DEPTH):
                return True
            at = self.find(CLOSE)
            if at:
                self.tap(at)
            else:
                self.c.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
                self.c.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
            time.sleep(0.7)
        return not self.c.evaluate(DEPTH)

    def screenshot_grey(self):
        png = base64.b64decode(self.c.call("Page.captureScreenshot", {"format": "png"}, timeout=30)["data"])
        g = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-vf", "scale=480:270:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           input=png, capture_output=True, check=True).stdout
        return 480, 270, g

    # -- one path: `setup()` brings the page to where the way out starts; `out` finds the control
    def path(self, name, setup, out_sel, label=None):
        if self.guard and subprocess.run(["sh", "-c", self.guard]).returncode != 0:
            raise Foreign("the guard says the room is in use")
        self.board()
        time.sleep(0.6)
        setup()
        time.sleep(1.2)
        at = out_sel() if callable(out_sel) else self.find(out_sel, label)
        if not at:
            return {"path": name, "skipped": "no way out found"}
        x, y, w, h = at
        rects = self.c.evaluate(RECTS % json.dumps(LIVE)) or []
        box = [max(0, int(x - w / 2)), max(0, int(y - h / 2)), max(4, int(w)), max(4, int(h))]
        res = {"path": name, "fails": []}
        # PRESS: held 350 ms; the box before, at +150 and +300 ms.
        self.g.ask(f"at {self.now()} 1 {box[0]} {box[1]} {box[2]} {box[3]}")
        before = self.g.collect()[0]
        self.touch("touchStart", x, y)
        t_down = self.ours[-1] / 1000
        self.g.ask(f"at {t_down + 0.15} 1 {box[0]} {box[1]} {box[2]} {box[3]}")
        self.g.ask(f"at {t_down + 0.30} 1 {box[0]} {box[1]} {box[2]} {box[3]}")
        held = self.g.collect() + self.g.collect()
        pressed = self.c.evaluate(PRESSED % (x, y))
        diffs = [sum(abs(a - b) for a, b in zip(before[3], f[3])) / max(1, len(f[3])) for f in held]
        res["press_change"] = [round(d, 1) for d in diffs]
        if pressed and diffs and diffs[0] < PRESS_LEVELS:
            res["fails"].append(f"PRESS-UNSEEN: pressed in the page, the glass's box changed {diffs[0]:.1f} levels at +150 ms")
        # The release, the burst through the transition.
        t_rel = self.now()
        self.g.ask(f"burst {t_rel + 0.02} 1.3 4")
        time.sleep(0.03)
        self.touch("touchEnd")
        burst = self.g.collect()
        times = [b[0] for b in burst]
        series = [cells(b[1], b[2], b[3]) for b in burst]
        mask = masked(rects)
        bl = blinks(series, mask)
        worst = max(bl) if bl else 0
        res["blink_pct"] = round(worst, 2)
        if worst > BLINK_PCT:
            k = bl.index(worst)
            res["fails"].append(f"BLINK: {worst:.1f} % of the glass unlike both neighbours {round((times[k] - t_rel) * 1000)} ms after the release")
        if worst > BLINK_PCT and self.out:
            d = os.path.join(self.out, f"{name}-{int(t_rel)}")
            os.makedirs(d, exist_ok=True)
            for k, (t, w, h, data) in enumerate(burst):
                open(os.path.join(d, f"{k:02d}-{round((t - t_rel) * 1000)}ms.pgm"), "wb").write(b"P5\n%d %d\n255\n" % (w, h) + data)
        res["end_ms"] = end_time(times, series, mask, t_rel)
        if res["end_ms"] is None or res["end_ms"] > END_MS:
            res["fails"].append(f"LATE-END: the glass reached its final picture at {res['end_ms']} ms (budget {END_MS})")
        # STALE: still for 1.2 s, then glass / page / glass, no frame forced before the first look.
        time.sleep(1.2)
        rects = self.c.evaluate(RECTS % json.dumps(LIVE)) or []
        self.g.ask(f"at {self.now()} 4")
        ga = self.g.collect()[0]
        pw, ph, page = self.screenshot_grey()
        time.sleep(0.3)
        self.g.ask(f"at {self.now()} 4")
        gb = self.g.collect()[0]
        mask = masked(rects)
        ca, cp, cb = cells(ga[1], ga[2], ga[3]), cells(pw, ph, page), cells(gb[1], gb[2], gb[3])
        bad_a = [i for i in range(len(cp)) if i not in mask and abs(ca[i] - cp[i]) > 6]
        bad_b = [i for i in range(len(cp)) if i not in mask and abs(cb[i] - cp[i]) > 6]
        res["stale_cells"] = [len(bad_a), len(bad_b)]
        # Cells a fresh frame put right: the glass had kept what the page no longer draws. (Cells
        # wrong in both looks are the glass and the screenshot disagreeing for other reasons.)
        healed = len(set(bad_a) - set(bad_b))
        if healed >= STALE_CELLS:
            res["fails"].append(f"STALE: {healed} cells of the glass kept what the page no longer draws (healed by a fresh frame)")
        self.foreign()
        return res


def paths(r: Run):
    """name -> (setup, way out). Every way out of every kind of layer the window has."""
    more = lambda: r.tap(r.find(MORE))                         # noqa: E731
    def via(entry):
        def f():
            more(); time.sleep(1.0)
            at = r.find(ENTRY, entry)
            if at:
                r.tap(at)
        return f
    def tile(i):
        def f():
            ts = r.c.evaluate("[...document.querySelectorAll('.hd-win__tile')].filter(t => !t.matches('.hd-win__tile--camera')).length")
            if i < ts:
                at = r.c.evaluate("((i) => { const t = [...document.querySelectorAll('.hd-win__tile')].filter(t => !t.matches('.hd-win__tile--camera'))[i];"
                                  " const b = t.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2, b.width, b.height]; })(%d)" % i)
                r.tap(at)
        return f
    p = {"house-open": (lambda: None, MORE), "house-x": (more, CLOSE)}
    for e in ("recipes", "meals", "cameras", "weather", "calendar", "music", "rooms", "shopping", "watch", "people", "chores", "climate"):
        p[f"{e}-back"] = (via(e), BACK)
        p[f"{e}-x"] = (via(e), CLOSE)
    for i in range(4):
        p[f"tile{i}-x"] = (tile(i), CLOSE)
        p[f"tile{i}-scrim"] = (tile(i), lambda: r.c.evaluate(SCRIM))
    return p


def main(argv=None) -> int:
    from . import panel as P
    from .cli import DEFAULT_TARGETS, _targets
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--target", required=True)
    ap.add_argument("--targets", default=None)
    ap.add_argument("--remote", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "panelsh.sh"),
                    help="an executable that runs its one argument as a shell command on the panel as the wall's Wayland user (tools/uiqa/panelsh.sh)")
    ap.add_argument("--paths", default="all")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--guard-cmd", default=None, help="run before each path; non-zero stops the run (an occupancy check)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    target = _targets(args.targets or DEFAULT_TARGETS)[args.target]
    conn = P.Panel(target).c
    glass = Glass(args.remote)
    r = Run(conn, glass, args.guard_cmd, args.out)
    table = paths(r)
    names = list(table) if args.paths == "all" else args.paths.split(",")
    results = []
    try:
        for _ in range(args.reps):
            for n in names:
                if n not in table:
                    print(f"unknown path {n}", file=sys.stderr)
                    continue
                setup, way = table[n]
                res = r.path(n, setup, way)
                results.append(res)
                print(json.dumps(res), flush=True)
    except Foreign as e:
        print(f"FIDELITY stopped: {e}", flush=True)
    finally:
        try:
            r.board()
        finally:
            glass.close()
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        json.dump(results, open(os.path.join(args.out, "fidelity.json"), "w"), indent=1)
    fails = [f"{x['path']}: {f}" for x in results for f in x.get("fails", [])]
    by = {}
    for f in fails:
        k = f.split(": ", 1)[1].split(":")[0]
        by[k] = by.get(k, 0) + 1
    print(f"FIDELITY {len(results)} paths, {len(fails)} failures {json.dumps(by)}")
    for f in fails:
        print("  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
