"""The un-themed surface check for GRID boards (themecheck.py's, on the grid
board harness crawl/board.html, src/harness/board-harness.js).

  python3 -m tools.uiqa.crawl.boardcheck HARNESS OUT [--devices wall,tv,phone]

The window crawl (themecheck.py) never sees a grid board: renderer.js lays out
only the window now, so the tiles, the widgets, the header strip, the scene
chips and the tabs are drawn only by the board harness. This loads it under the
same two contrasting themes (Clear by day, Playroom at night), fingerprints the
settled glass with the same themeprint.js, and reports every element whose
colour, face, ground, edge or corner did not move — with compare()'s own rules
and allow list. One page per device: the grid board has no menus to crawl.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import a11y as A11Y
from .themecheck import A, B, PRINT, compare

# What the grid board's audit judges: the board, else the page.
GRID_ROOT = "(document.querySelector('.hd-canvas') || document.body)"

# Reviewed exceptions on the grid board: (key fragment, property, why).
ALLOW_GRID: list[tuple[str, str, str]] = [
    ("hd-cal__event-rail", "bg", "the calendar's own colour (calendar.js colourFor), data not chrome"),
    ("hd-cal__event-rail", "radius", "a 4 px rail's rounded ends, a shape not a corner"),
    ("hd-weather__range", "radius", "the forecast range bar's 3 px ends (weather.css: not a capsule, not a corner)"),
]


def judged(fails: list[str]) -> list[str]:
    return [f for f in fails if not any(k in f and f.startswith(p + " ") for k, p, _ in ALLOW_GRID)]


DEVICES = {
    "wall": {"w": 1920, "h": 1080, "dpr": 1, "query": "device=wall"},
    "tablet": {"w": 1280, "h": 800, "dpr": 1, "query": "device=wall"},
    "tv": {"w": 1920, "h": 1080, "dpr": 1, "query": "device=tv"},
    "phone": {"w": 390, "h": 844, "dpr": 2, "query": "device=phone", "mobile": True},
}


def fingerprint(pw, port: int, dev: dict, variant: dict, a11y: str | None = None) -> tuple[dict, dict | None]:
    """The settled glass's fingerprint, and with `a11y` (axe-core's source) the
    accessibility audit of the board (a11y.py: axe's WCAG A/AA rules and the
    keyboard walk; on a TV the remote's arrows are keys, and focus is all a
    person sees of where they are)."""
    browser = pw.chromium.launch()
    try:
        ctx = browser.new_context(
            viewport={"width": dev["w"], "height": dev["h"]},
            device_scale_factor=dev["dpr"],
            has_touch=True,
            is_mobile=bool(dev.get("mobile")),
            timezone_id="UTC",
        )
        page = ctx.new_page()
        page.goto(f"http://127.0.0.1:{port}/crawl/board.html?{dev['query']}&{variant['query']}")
        page.wait_for_function("window.__crawlReady === true", timeout=30000)
        time.sleep(1.5)
        printed = page.evaluate(PRINT) or {}
        audit = None
        if a11y:
            audit = A11Y.audit(page.evaluate, lambda: page.keyboard.press("Tab"), a11y,
                               lambda src: page.add_script_tag(content=src), root=GRID_ROOT)
        return printed, audit
    finally:
        browser.close()


def main(argv=None) -> int:
    from playwright.sync_api import sync_playwright

    from .gate import serve

    ap = argparse.ArgumentParser()
    ap.add_argument("harness")
    ap.add_argument("out")
    ap.add_argument("--devices", default="wall,phone")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    srv, port = serve(args.harness)
    summary, failed = {}, False
    axe = A11Y.axe_source()
    if axe is None:
        print("   A11Y: axe-core not found (UIQA_AXE, /axe/axe.min.js or frontend/node_modules): nothing audited", flush=True)
        failed = True
    with sync_playwright() as pw:
        for name in args.devices.split(","):
            dev = DEVICES[name]
            # Audited under both themes: contrast is the theme's, by day and at night.
            fa, audit_a = fingerprint(pw, port, dev, A, axe)
            fb, audit_b = fingerprint(pw, port, dev, B, axe)
            fails = [f"UNTHEMED grid-{name}: {f}" for f in judged(compare(fa, fb))]
            fails += A11Y.judge(f"grid-{name}@{A['name']}", audit_a) + A11Y.judge(f"grid-{name}@{B['name']}", audit_b)
            both = sum(1 for k in fa if k in fb)
            summary[name] = {"compared": both, "fails": fails}
            failed = failed or bool(fails)
            print(f"== grid {name}: {both} elements compared, {len(fails)} failures (un-themed, A11Y, FOCUS)", flush=True)
            for f in fails[:400]:
                print(f"   {f}", flush=True)
    srv.shutdown()
    with open(os.path.join(args.out, "boardcheck.json"), "w") as f:
        json.dump(summary, f, indent=1)
    print("BOARDCHECK " + ("RED" if failed else "GREEN"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
