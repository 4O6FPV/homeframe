"""tvcrawl: the TV app's D-pad regression gate, run against a real TV over adb.

    python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/home.json --target bedroom-tv
    python3 -m tools.tvcrawl run SCENARIO --target T --only walk      # or graph / latency
    python3 -m tools.tvcrawl targets

Targets are tools/uiqa's (same file: --targets, $UIQA_TARGETS or ~/.config/uiqa/targets.json).
Writes OUT/result.json (default tvcrawl-runs/<time>-<scenario>-<target>/) and exits 1 when any
part is over its budget. See README.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import crawl, latency, soak
from .device import Device

DEFAULT_TARGETS = os.environ.get("UIQA_TARGETS", os.path.expanduser("~/.config/uiqa/targets.json"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tvcrawl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("scenario")
    r.add_argument("--target", required=True)
    r.add_argument("--targets", default=DEFAULT_TARGETS)
    r.add_argument("--out")
    r.add_argument("--only", choices=["walk", "graph", "latency"])
    k = sub.add_parser("soak", help="a random D-pad monkey for MINUTES, with end-state and memory checks")
    k.add_argument("--target", required=True)
    k.add_argument("--targets", default=DEFAULT_TARGETS)
    k.add_argument("--minutes", type=float, default=120)
    k.add_argument("--seed", type=int, default=1)
    k.add_argument("--check-every", type=float, default=300)
    k.add_argument("--out")
    t = sub.add_parser("targets")
    t.add_argument("--targets", default=DEFAULT_TARGETS)
    a = ap.parse_args(argv)
    targets = json.load(open(a.targets))
    if a.cmd == "targets":
        for k, v in targets.items():
            if v.get("surface") == "android":
                print(k, v.get("serial"))
        return 0
    if a.cmd == "soak":
        dev = Device(targets[a.target])
        if not dev.awake():
            print("FAIL: the TV is asleep")
            return 2
        out = a.out or os.path.join("tvcrawl-runs", time.strftime("%Y%m%d-%H%M%S") + f"-soak-{a.target}")
        os.makedirs(out, exist_ok=True)
        dev.key("HOME")
        time.sleep(2)
        r = soak.soak(dev, a.minutes, a.seed, a.check_every)
        dev.key("HOME")
        r["verdict"] = "fail" if r["fails"] else "pass"
        with open(os.path.join(out, "result.json"), "w") as fh:
            json.dump(r, fh, indent=1, default=str)
        print(("FAIL\n  " + "\n  ".join(str(f.get("fail")) for f in r["fails"])) if r["fails"] else "PASS",
              f"{r['keys']} keys, {len(r['checks'])} checks\n{out}/result.json")
        return 1 if r["fails"] else 0
    sc = json.load(open(a.scenario))
    dev = Device(targets[a.target], sc.get("package", "app.homeframe.tv"))
    out = a.out or os.path.join("tvcrawl-runs", time.strftime("%Y%m%d-%H%M%S") + f"-{sc['name']}-{a.target}")
    os.makedirs(out, exist_ok=True)
    res: dict = {"scenario": sc["name"], "target": a.target, "started": time.time()}
    if not dev.awake():
        # keys sent to a sleeping box are lost (the house may have put it to sleep mid-run)
        print("FAIL: the TV is asleep; wake it (or let the house) and run again")
        return 2
    fails: list[str] = []

    def start():
        for st in sc.get("start", []):
            if "key" in st:
                dev.key(st["key"])
            if "music_fake" in st:
                dev.music_fake(bool(st["music_fake"]))
            if "demo" in st:
                dev.demo(st["demo"])
            if "screen" in st:
                dev.open_screen(st["screen"])
            if "locale" in st:
                why = dev.set_locale(st["locale"])
                if why:
                    fails.append(f"start: {why}")
            time.sleep(st.get("wait_ms", 600) / 1000)

    if a.only in (None, "walk") and sc.get("walk"):
        print(f"== walk ({len(sc['walk'])} steps)")
        start()
        w = crawl.walk(dev, sc["walk"], shots=out)
        res["walk"] = w
        fails += [f"walk step {f['i']} ({f['step'].get('label', '')}): {f['fail']}" for f in w["failed"]]
    if a.only in (None, "graph") and sc.get("graph"):
        gcfg = sc["graph"]
        print(f"== graph (up to {gcfg.get('max_nodes', 60)} elements)")
        start()
        for st in gcfg.get("from", []):
            dev.key(st["key"]) if "key" in st else None
            time.sleep(st.get("wait_ms", 600) / 1000)
        g = crawl.crawl(dev, gcfg.get("max_nodes", 60))
        res["graph"] = g
        budget = gcfg.get("budget", {})
        kinds: dict[str, int] = {}
        for an in g["anomalies"]:
            kinds[an["kind"]] = kinds.get(an["kind"], 0) + 1
        res["graph"]["counts"] = kinds
        for kind, n in kinds.items():
            if n > budget.get(kind, 0):
                fails.append(f"graph: {n} x {kind} (budget {budget.get(kind, 0)})")
        if g.get("aborted"):
            fails.append("graph: an arrow left the app")
    if a.only in (None, "latency") and sc.get("latency"):
        lcfg = sc["latency"]
        print(f"== latency ({len(lcfg['keys'])} presses)")
        start()
        for st in lcfg.get("from", []):
            dev.key(st["key"]) if "key" in st else None
            time.sleep(st.get("wait_ms", 600) / 1000)
        text = dev.trace_keys(lcfg["keys"], lcfg.get("gap_s", 1.0))
        with open(os.path.join(out, "latency.trace"), "w") as fh:
            fh.write(text)
        ps = latency.presses(text, dev.pid())
        j = latency.judge(ps, lcfg.get("budget", {}))
        res["latency"] = {"presses": ps, **j}
        print(f"   median {j.get('median_ms')} ms, p95 {j.get('p95_ms')} ms, max {j.get('max_ms')} ms, "
              f"{j['no_change']} of {j['presses']} drew nothing")
        fails += [f"latency: {x}" for x in j["fails"]]
    for st in sc.get("finish", []):          # leave the TV as the scenario found it
        if "key" in st:
            dev.key(st["key"])
        if "music_fake" in st:
            dev.music_fake(bool(st["music_fake"]))
        if "demo" in st:
            dev.demo(st["demo"])
        if "locale" in st:
            dev.set_locale(st["locale"])
        time.sleep(st.get("wait_ms", 600) / 1000)
    res["fails"] = fails
    res["verdict"] = "fail" if fails else "pass"
    with open(os.path.join(out, "result.json"), "w") as fh:
        json.dump(res, fh, indent=1, default=str)
    print(("FAIL\n  " + "\n  ".join(fails)) if fails else "PASS", f"\n{out}/result.json")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
