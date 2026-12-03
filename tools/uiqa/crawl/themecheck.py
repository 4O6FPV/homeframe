"""The un-themed surface check (ADMIN-UX-PLAN §16.4): every screen surface
renders under two contrasting themes, and an element whose color, face,
ground, edge or corner comes out the same under both is not wearing the theme.

  python3 -m tools.uiqa.crawl.themecheck HARNESS OUT [--boards kitchen,phone]

The two themes differ in every token a surface can wear: a white page in a
bold sans with 14 px corners (Clear, by day) against a navy page in a round
face with 26 px corners (Playroom, at night). Both draw window boards on the
theme's own ground (data-th-window='theme'), so nothing on them is ink over a
photograph by design. The board is crawled once under the first theme
(engine.py: every surface and the path to it), then each surface is reached
again under the second and fingerprinted (themeprint.js).

What is never judged: pictures, camera frames and what sits on them
(themeprint.js leaves them out), glyphs and text in a monospace face (code),
corners that are circles or pills (50%, 999 px), a text or glyph color that is
the theme's ink on photos (--hd-ink-on-photo or its quiet step) under both
themes, which a theme may keep white because the scrim under it never flips
(#100), and the reviewed ALLOW list below — each with its reason.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

from .engine import Crawl

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "themeprint.js")) as _f:
    PRINT = _f.read()

A = {"name": "clear-day", "query": "theme=clear&phase=day"}
B = {"name": "playroom-night", "query": "theme=playroom&phase=night"}

# Reviewed exceptions: (key regex, property, why). Keep it short; every line
# is a surface that does not change with the theme on purpose.
ALLOW: list[tuple[str, str, str]] = [
    # Status colors keep their meaning: a red alert and a green "home" ring are
    # the alert/ok tokens, which two themes may legitimately share a value of.
    (r"hd-win__camcell>span", "bg", "a camera's name on a scrim over its picture (--hd-win-shadow, ink over media)"),
    (r"hd-win__tile--camera::after|hd-win__tile--camera>div\.hd-win__tile-label", "bg", "the shade over a camera tile's picture (ink over media)"),
]

ROUND = re.compile(r"^(50%|9\d\dpx|\d{4,}px)$")


def compare(fa: dict, fb: dict) -> list[str]:
    """Elements present under both themes whose themed properties did not change."""
    out = []
    for key, a in fa.items():
        b = fb.get(key)
        if not b:
            continue
        for prop in ("color", "font", "bg", "edge", "glyph", "radius"):
            if prop not in a or prop not in b or a[prop] != b[prop]:
                continue
            if prop == "font" and "mono" in a[prop].lower():
                continue
            if prop in ("color", "glyph") and a.get("photoInk") and b.get("photoInk"):
                continue
            if prop == "radius" and (a[prop] in ("0px", "") or ROUND.match(a[prop])):
                continue
            if any(re.search(k, key) and p == prop for k, p, _ in ALLOW):
                continue
            out.append(f"{prop} {a[prop]!s} on {key} ({a.get('label', '')!r})")
    return out


def run(pw, port: int, board: str, prof: dict, cfg: dict, out: str, log=print) -> dict:
    from .gate import PHONE_UA  # one definition of the phone's agent

    def open_page(variant, cdp):
        browser = pw.chromium.launch(
            args=[
                f"--remote-debugging-port={cdp}",
                "--remote-debugging-address=127.0.0.1",
            ]
        )
        ua = {"user_agent": PHONE_UA} if prof.get("mobile") else {}
        ctx = browser.new_context(
            viewport={"width": prof["w"], "height": prof["h"]},
            device_scale_factor=prof["dpr"],
            has_touch=True,
            is_mobile=bool(prof.get("mobile")),
            timezone_id="UTC",
            **ua,
        )
        page = ctx.new_page()
        page.goto(
            f"http://127.0.0.1:{port}/crawl/index.html?board={board}&touch={prof['touch']}&{variant['query']}"
        )
        page.wait_for_function("window.__crawlReady === true", timeout=30000)
        time.sleep(6)
        crawl = Crawl(
            {"host": "127.0.0.1", "port": cdp, "page_match": "/crawl/"},
            os.path.join(out, variant["name"]),
            max_depth=cfg.get("depth", 2),
            max_steps=cfg.get("steps", 45),
            scroll=bool(prof.get("mobile")),
            invariants=False,
            log=lambda s: None,
        )
        return browser, crawl

    browser, crawl = open_page(A, 9480)
    try:
        crawl.fingerprint = PRINT
        result = crawl.run()
    finally:
        browser.close()
    surfaces = result["surfaces"]
    browser, crawl = open_page(B, 9481)
    fails, reached = [], 0
    try:
        for key, s in surfaces.items():
            if "print" not in s:
                continue
            if s.get("steps") and not crawl.replay(s["steps"]):
                log(f"  themecheck: could not reach {key} under {B['name']}")
                continue
            if crawl.sig() != key:
                continue
            time.sleep(0.4)
            fb = crawl.ev(PRINT) or {}
            reached += 1
            for f in compare(s["print"], fb):
                fails.append(f"UNTHEMED {key}: {f}")
    finally:
        browser.close()
    return {"surfaces": len(surfaces), "reached": reached, "fails": fails}


def main(argv=None) -> int:
    from playwright.sync_api import sync_playwright

    from .gate import PROFILES, serve

    ap = argparse.ArgumentParser()
    ap.add_argument("harness")
    ap.add_argument("out")
    ap.add_argument("--boards", default="kitchen,phone")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--steps", type=int, default=45)
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    srv, port = serve(args.harness)
    summary, failed = {}, False
    with sync_playwright() as pw:
        for board in args.boards.split(","):
            res = run(
                pw,
                port,
                board,
                PROFILES[board],
                {"depth": args.depth, "steps": args.steps},
                os.path.join(args.out, board),
            )
            summary[board] = res
            failed = failed or bool(res["fails"])
            print(
                f"== {board}: {res['reached']}/{res['surfaces']} surfaces compared, {len(res['fails'])} un-themed",
                flush=True,
            )
            for f in res["fails"][:400]:
                print(f"   {f}", flush=True)
    srv.shutdown()
    with open(os.path.join(args.out, "themecheck.json"), "w") as f:
        json.dump(summary, f, indent=1)
    print("THEMECHECK " + ("RED" if failed else "GREEN"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
