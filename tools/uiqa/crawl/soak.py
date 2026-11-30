"""The soak: a seeded monkey over one fixture board, invariants after every burst.

  python3 -m tools.uiqa.crawl.soak HARNESS_DIR OUT [--board kitchen] [--seed N]
        [--bursts 200] [--matrix photo,night,alert,rest,popup] [--stop]

On demand, never in the fast gate. The crawl presses one thing and waits 1.2 s;
a wall is pressed twice in 80 ms, rested mid-slide, woken by a doorbell card
over a half-closed menu, and left up for days. Each burst here is 1-4 actions
with 50-300 ms between them (open/close/open, a second tap mid-transition, a
Back during a push), sometimes with a state change from the matrix in the
middle (rest and wake, an alert, an announcement card, night, a photo behind
the board). Then the glass settles and invariants.js is asked. A violation
saves a screenshot and the burst log; the seed replays the run exactly
(the page's own timing aside).

Controls are chosen from engine.kind's whitelist, but a random tap on open
glass can land on anything: the harness records services (it has no house to
send them to), and the soak reports how many were made.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import sys
import time

from .engine import BACKS, CLOSES, Crawl, kind
from .gate import PROFILES, serve, triage

MATRIX = ("photo", "night", "music", "alert", "rest", "popup", "toast")
ALERT = [{"rule_id": "door_open", "entity_id": "binary_sensor.back_gate", "name": "Back gate",
          "text": "Back gate — open", "severity": "warning", "seconds": 300}]


class Soak:
    def __init__(self, crawl: Crawl, rng: random.Random, out: str, matrix: set[str], log=print):
        self.c, self.rng, self.out, self.matrix, self.log = crawl, rng, out, matrix, log
        self.state = {"photo": False, "night": False, "music": False, "alert": False, "rest": False}
        self.found: list[dict] = []

    def candidates(self):
        ks = [k for k in self.c.hittable() if kind(k) in ("nav", "swap")]
        ways = [k for k in self.c.hittable() if k["cls"].split(" ")[0] in BACKS + CLOSES]
        return ks, ways

    def act(self):
        """One action, chosen at random; returns its log line."""
        c, r = self.c, self.rng
        roll = r.random()
        if self.matrix and roll < 0.12:
            what = r.choice(sorted(self.matrix))
            if what in self.state:
                self.state[what] = not self.state[what]
                on = self.state[what]
                if what == "photo":
                    c.ev(f"__hf.setPhoto({str(on).lower()})")
                elif what == "music":
                    c.ev(f"__hf.setMusic({str(on).lower()})")
                elif what == "night":
                    c.ev(f"__hf.setNight({str(on).lower()})")
                elif what == "alert":
                    c.ev(f"__hf.setAlerts({json.dumps(ALERT if on else [])})")
                elif what == "rest":
                    c.ev(f"__hf.setRest({str(on).lower()})")
                return f"{what}={'on' if on else 'off'}"
            if what == "popup":
                c.ev(f"__hf.popup('Dinner is ready', {r.choice([2, 5, 8])})")
            else:
                c.ev("__hf.toast('A passing line')")
            return what
        ks, ways = self.candidates()
        if roll < 0.55 and ks:
            k = r.choice(ks)
            c.tap(k["x"], k["y"], hold=r.choice([0.03, 0.06, 0.12]))
            return f"tap {k['label'] or k['cls'].split(' ')[0]}"
        if roll < 0.80 and ways:
            k = r.choice(ways)
            c.tap(k["x"], k["y"])
            return f"tap {k['cls'].split(' ')[0]}"
        if roll < 0.90:
            # The same spot twice, a double tap's second half mid-transition.
            pick = r.choice(ks or ways or [None])
            if pick:
                c.tap(pick["x"], pick["y"], hold=0.03)
                time.sleep(r.uniform(0.04, 0.12))
                c.tap(pick["x"], pick["y"], hold=0.03)
                return f"double {pick['label'] or pick['cls'].split(' ')[0]}"
        # A backdrop or the board's open glass.
        x, y = c.ev("innerWidth") * r.uniform(0.02, 0.98), c.ev("innerHeight") * r.uniform(0.02, 0.98)
        c.tap(x, y)
        return f"tap ({int(x)},{int(y)})"

    def burst(self, i: int):
        steps = []
        for _ in range(self.rng.choice([1, 1, 2, 3, 4])):
            try:
                steps.append(self.act())
            except Exception as error:  # a harness hook that threw is logged, not fatal
                steps.append(f"error {str(error)[:80]}")
            time.sleep(self.rng.uniform(0.05, 0.30))
        if self.state["rest"] and self.rng.random() < 0.5:
            self.state["rest"] = False
            self.c.ev("__hf.setRest(false)")
            steps.append("rest=off")
        # Long enough for every close timer, popup and note to have run out.
        time.sleep(self.rng.choice([0.3, 0.8, 2.0]))
        bad = self.c.check()
        if bad:
            shot = os.path.join(self.out, f"v{len(self.found):03d}.jpg")
            try:
                r = self.c.c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 55}, timeout=30)
                open(shot, "wb").write(base64.b64decode(r["data"]))
            except Exception:  # evidence, not a verdict
                shot = None
            self.found.append({"burst": i, "steps": steps, "state": dict(self.state), "violations": bad, "shot": shot})
            self.log(f"#{i} {' / '.join(steps)} -> {bad[:4]}")
        return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("harness")
    ap.add_argument("out")
    ap.add_argument("--board", default="kitchen", choices=list(PROFILES))
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--bursts", type=int, default=200)
    ap.add_argument("--matrix", default=",".join(MATRIX))
    ap.add_argument("--query", default="", help="extra harness params, e.g. photo=1&night=1")
    ap.add_argument("--stop", action="store_true", help="stop at the first violation")
    args = ap.parse_args(argv)
    seed = args.seed if args.seed is not None else random.randrange(1 << 30)
    matrix = {m for m in args.matrix.split(",") if m in MATRIX}
    os.makedirs(args.out, exist_ok=True)
    srv, port = serve(args.harness)
    prof = PROFILES[args.board]
    from playwright.sync_api import sync_playwright
    found, calls = [], []
    with sync_playwright() as pw:
        cdp = 9480
        browser = pw.chromium.launch(args=[f"--remote-debugging-port={cdp}", "--remote-debugging-address=127.0.0.1"])
        try:
            ctx = browser.new_context(viewport={"width": prof["w"], "height": prof["h"]}, device_scale_factor=prof["dpr"],
                                      has_touch=True, is_mobile=bool(prof.get("mobile")), timezone_id="UTC")
            page = ctx.new_page()
            q = f"&{args.query}" if args.query else ""
            page.goto(f"http://127.0.0.1:{port}/crawl/index.html?board={args.board}&touch={prof['touch']}{q}")
            page.wait_for_function("window.__crawlReady === true", timeout=30000)
            time.sleep(7)  # the heavy pages built ahead and parked (window-open.js)
            crawl = Crawl({"host": "127.0.0.1", "port": cdp, "page_match": "/crawl/"}, args.out, log=print)
            soak = Soak(crawl, random.Random(seed), args.out, matrix)
            print(f"soak {args.board} seed={seed} bursts={args.bursts} matrix={sorted(matrix)}", flush=True)
            base = crawl.check()
            if base:
                print(f"at boot: {base}", flush=True)
            for i in range(args.bursts):
                if soak.burst(i) and args.stop:
                    break
            found = soak.found
            calls = page.evaluate("window.__crawlCalls")
        finally:
            browser.close()
    srv.shutdown()
    codes: dict[str, int] = {}
    unknown = 0
    for f in found:
        lines = [f"INV soak: {v[0]} {v[1]}" for v in f["violations"]]
        red, xfail, _ = triage(lines, strict_set=False)
        f["known"] = xfail
        unknown += bool(red)
        for v in f["violations"]:
            codes[v[0]] = codes.get(v[0], 0) + 1
    json.dump({"seed": seed, "board": args.board, "found": found, "codes": codes, "service_calls": calls},
              open(os.path.join(args.out, "soak.json"), "w"), indent=1)
    print(f"SOAK seed={seed}: {len(found)} bursts with violations ({unknown} not known) {codes}"
          + (f"; {len(calls)} service calls recorded" if calls else ""))
    return 1 if unknown else 0


if __name__ == "__main__":
    sys.exit(main())
