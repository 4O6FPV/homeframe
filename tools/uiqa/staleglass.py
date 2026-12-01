"""Stale glass: is the panel showing what its page has drawn?

  python3 -m tools.uiqa.staleglass --target wall-panel --capture "CMD" [--cycles 20] [--out DIR]

The Pi 5's GPU path (ANGLE GLES on V3D) can keep presenting a buffer that
holds an older paint of a region (core/motion.js settleRepaint). A layer that
fades out over a still photo can then stay on the glass, half drawn, while the
DOM and every DevTools screenshot are clean: a screenshot asks the compositor
for a fresh frame, it does not read what is being scanned out. Only a capture
of the display's own output can see it.

The check, at a moment when nothing on the page is moving:

  1. glass A    the compositor's output (CMD: grim on the panel's Wayland
                display, or ffmpeg kmsgrab), as PNG/PPM on stdout
  2. page       a DevTools screenshot (what the page says is there)
  3. glass B    the output again, after the screenshot's fresh frame

  A != page and B == page   STALE: a stale buffer, healed by any new frame (the H1 class)
  A != page and B != page   MISMATCH: the glass and the page disagree for another reason
  A == page                 ok

Compared on a 32x18 grid of the glass in gray, mean absolute difference per
cell; cells under anything that moves by itself (the clock's digits, camera
tiles, video, progress) are masked from the DOM's own rectangles. `--cycles N`
first opens and closes the house menu N times through DevTools touches (each
followed by the check), the sequence that left the menu ghosted on the
kitchen wall (2026-11-27).

CMD runs the capture; on a Pi kiosk under labwc as user `hadash` it is, over
the existing jump path (READ-ONLY to the panel apart from a temporary file in
memory; needs the owner's OK to run, like every action on a panel):

  ssh JUMP "ssh -i KEY USER@PANEL \\
    'sudo -n -u hadash env XDG_RUNTIME_DIR=/run/user/999 WAYLAND_DISPLAY=wayland-0 grim -t ppm -'"

Needs ffmpeg on this machine (decoding and scaling), nothing in Python.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time

GRID_W, GRID_H = 32, 18
CELL = 8  # pixels per cell side after scaling: the frames are scaled to 256x144
W, H = GRID_W * CELL, GRID_H * CELL
LIVE = (".hd-win__clock, .hd-win__time, .hd-win__tile--camera, video, canvas, .hd-camera, "
        ".hd-win__progress, .hd-dock__progress, .hd-win__camera, .hd-still-fade")
QUIET = r"""(() => (document.getAnimations ? document.getAnimations() : [])
  .filter((a) => a.playState === 'running').length)()"""
MASK = r"""((sel) => [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect();
  return [r.left / innerWidth, r.top / innerHeight, r.right / innerWidth, r.bottom / innerHeight]; })
  .filter(([l, t, r, b]) => r > l && b > t))(%s)"""


def grey(image: bytes) -> bytes:
    """Any image ffmpeg reads -> W*H bytes of gray. (Through a file: ffmpeg cannot probe a PPM on a pipe.)"""
    import tempfile
    suffix = ".png" if image[:4] == b"\x89PNG" else ".pgm" if image[:2] == b"P5" else ".ppm" if image[:2] == b"P6" else ".jpg"
    with tempfile.NamedTemporaryFile(suffix=suffix) as f:
        f.write(image)
        f.flush()
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", f.name, "-vf", f"scale={W}:{H}:flags=area",
                              "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"], capture_output=True, check=True)
    if len(out.stdout) != W * H:
        raise RuntimeError(f"decoded {len(out.stdout)} bytes, wanted {W * H}")
    return out.stdout


def cells(a: bytes, b: bytes) -> list[float]:
    """Mean absolute gray difference per grid cell (row-major)."""
    diff = []
    for gy in range(GRID_H):
        for gx in range(GRID_W):
            s = 0
            for y in range(gy * CELL, (gy + 1) * CELL):
                row = y * W
                for x in range(gx * CELL, (gx + 1) * CELL):
                    s += abs(a[row + x] - b[row + x])
            diff.append(s / (CELL * CELL))
    return diff


def masked(rects: list[list[float]]) -> set[int]:
    out = set()
    for left, top, right, bottom in rects:
        for gy in range(max(0, int(top * GRID_H)), min(GRID_H, int(bottom * GRID_H) + 1)):
            for gx in range(max(0, int(left * GRID_W)), min(GRID_W, int(right * GRID_W) + 1)):
                out.add(gy * GRID_W + gx)
    return out


def bad_cells(diff: list[float], mask: set[int], threshold: float) -> list[int]:
    return [i for i, d in enumerate(diff) if i not in mask and d > threshold]


def verdict(glass_a: bytes, page: bytes, glass_b: bytes, mask: set[int], threshold: float = 6.0) -> dict:
    a = bad_cells(cells(glass_a, page), mask, threshold)
    b = bad_cells(cells(glass_b, page), mask, threshold)
    kind = "ok" if not a else ("STALE" if not b else "MISMATCH")
    return {"verdict": kind, "cells_a": len(a), "cells_b": len(b), "where": [(i % GRID_W, i // GRID_W) for i in a[:20]]}


def check(conn, capture: list[str], threshold: float, out: str | None, tag: str) -> dict:
    for _ in range(60):  # quiet: nothing animating, for up to 3 s
        if not conn.evaluate(QUIET):
            break
        time.sleep(0.05)
    time.sleep(1.0)  # and a second of nothing: whatever is on the glass now stays
    rects = conn.evaluate(MASK % json.dumps(LIVE)) or []
    glass_a = subprocess.run(capture, capture_output=True, check=True).stdout
    shot = base64.b64decode(conn.call("Page.captureScreenshot", {"format": "png"}, timeout=30)["data"])
    time.sleep(0.3)
    glass_b = subprocess.run(capture, capture_output=True, check=True).stdout
    res = verdict(grey(glass_a), grey(shot), grey(glass_b), masked(rects), threshold)
    if out and res["verdict"] != "ok":
        for name, data in (("glass-a", glass_a), ("page.png", shot), ("glass-b", glass_b)):
            open(os.path.join(out, f"{tag}-{name}"), "wb").write(data)
    return {"tag": tag, **res}


def main(argv=None) -> int:
    from . import panel as P
    from .cli import DEFAULT_TARGETS, _targets
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--targets", default=None)
    ap.add_argument("--capture", required=True, help="a shell command printing the display's output as an image")
    ap.add_argument("--cycles", type=int, default=0, help="open and close the house menu N times, checking after each")
    ap.add_argument("--threshold", type=float, default=6.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    target = _targets(args.targets or DEFAULT_TARGETS)[args.target]
    conn = P.Panel(target).c
    capture = ["sh", "-c", args.capture]
    if args.out:
        os.makedirs(args.out, exist_ok=True)
    results = [check(conn, capture, args.threshold, args.out, "start")]
    for i in range(args.cycles):
        for sel in (".hd-win__more", ".hd-win__overlay:not(.is-parked):not(.is-closing) > .hd-win__sheet > .hd-win__close"):
            at = conn.evaluate("((s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect();"
                               " return [r.x + r.width / 2, r.y + r.height / 2]; })(%s)" % json.dumps(sel))
            if not at:
                break
            conn.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": at[0], "y": at[1]}]})
            time.sleep(0.06)
            conn.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            time.sleep(0.9)
        results.append(check(conn, capture, args.threshold, args.out, f"cycle{i + 1:02d}"))
    for r in results:
        print(json.dumps(r))
    bad = [r for r in results if r["verdict"] != "ok"]
    print(f"STALEGLASS {len(bad)} of {len(results)} checks not ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
