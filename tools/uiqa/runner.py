"""Scenario files: a surface, a capture mode and a list of steps, run against one target.

  {
    "name": "panel-wake",
    "surface": "chromium" | "android",
    "capture": {"mode": "trace" | "screencast" | "screenrecord" | "screencap", "size": "1280x720"},
    "analysis": {"budget_settle_ms": 700, ...},          # overrides of analyse.DEFAULTS
    "steps": [
      {"expect": {"js": "document.documentElement.classList.contains('rest')"}, "on_fail": "skip"},
      {"tap": [1400, 250], "label": "wake", "after_ms": 2500, "budget": {"settle_ms": 900}},
      {"key": "Escape"}, {"type": "hello"}, {"swipe": [100, 800, 100, 300], "ms": 300},
      {"key": "DOWN", "long": true}, {"wait_ms": 500},
      {"repeat": 4, "steps": [{"key": "DOWN"}]},
      {"expect": {"activity": "HomeActivity"}, "on_fail": "warn"}
    ]
  }

Input steps: tap ([x, y], or on chromium a CSS selector: its center), key, type, swipe. Each starts an analyzed segment that runs to the
next input. Options per input: label, after_ms (wait after it), budget
({"first_change_ms", "settle_ms"}), expect_change (false for a press that should do
nothing visible), hold_ms (tap/key), long (android key), via ("touch"|"mouse").

Expectations (`expect`): chromium {"js": expr, "equals": value?} (truthy without
equals); android {"activity": substring of the focused window} or {"like_start": true,
"max_diff": 12} (the screen now looks like it did before the first step). Leading
expects are preconditions: checked before recording, default on_fail "skip" (nothing
is pressed). Later ones default to "warn"; "abort" stops the run there.
"""
import json
import os
import time
import urllib.parse

from . import analyse as A
from . import media, report

INPUTS = ("tap", "key", "type", "swipe")
CENTRE = """(() => { const e = document.querySelector(%s); if (!e) return null;
  const r = e.getBoundingClientRect(); return r.width ? [r.x + r.width / 2, r.y + r.height / 2] : null; })()"""


def load(path):
    text = open(path).read()
    if path.endswith((".yaml", ".yml")):
        import yaml  # optional dependency, only for YAML scenarios
        return yaml.safe_load(text)
    return json.loads(text)


def flatten(steps):
    out = []
    for s in steps:
        if "repeat" in s:
            for _ in range(int(s["repeat"])):
                out.extend(flatten(s["steps"]))
        else:
            out.append(s)
    return out


def describe(s):
    if "tap" in s:
        return f"tap {s['tap'][0]},{s['tap'][1]}"
    if "key" in s:
        return f"{'long ' if s.get('long') else ''}{s['key']}"
    if "type" in s:
        return f"type {s['type'][:12]}"
    if "swipe" in s:
        return "swipe"
    return next(iter(s))


def _looks(a_png, b_png):
    import tempfile
    with tempfile.TemporaryDirectory(prefix="uiqa-") as d:
        paths = []
        for k, data in enumerate((a_png, b_png)):
            paths.append(os.path.join(d, f"{k}.png"))
            open(paths[-1], "wb").write(data)
        fa, fb = media.decode(paths, A.W, A.H)
    return A.gdiff(A.Sig(0, fa), A.Sig(0, fb))


def check(driver, exp, start_png=None):
    if "js" in exp:
        v = driver.evaluate(exp["js"])
        ok = (v == exp["equals"]) if "equals" in exp else bool(v)
        return ok, f"{exp['js'][:60]} -> {json.dumps(v)[:80]}"
    if "activity" in exp:
        f = driver.focus()
        return exp["activity"] in f, f[-90:]
    if "like_start" in exp:
        d = _looks(start_png, driver.screencap())
        return d <= exp.get("max_diff", 12), f"mean diff from start {d:.1f}"
    raise ValueError(f"unknown expectation {exp}")


def open_driver(surface, target, cap):
    if surface == "chromium":
        from .panel import Panel
        return Panel(target, cap.get("mode", "trace"))
    if surface == "android":
        from .android import Device
        return Device(target, cap.get("mode", "screenrecord"), cap.get("size"))
    raise ValueError(f"unknown surface {surface}")


def run(sc, target, out_dir, log=print):
    surface = sc["surface"]
    if target.get("surface", surface) != surface:
        raise SystemExit(f"scenario is for {surface}, target is {target.get('surface')}")
    os.makedirs(out_dir, exist_ok=True)
    cap = sc.get("capture") or {}
    steps = flatten(sc["steps"])
    drv = open_driver(surface, target, cap)
    expects, opts, status = [], {}, "ok"
    start_png = drv.screencap() if surface == "android" and any(
        "like_start" in (s.get("expect") or {}) for s in steps) else None
    base = {"scenario": sc.get("name"), "surface": surface, "target": target.get("name"),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "analysis": sc.get("analysis") or {}}
    if surface == "chromium":
        base["page"] = urllib.parse.urlparse(drv.url or "").path  # path only, no host
    k = 0
    while k < len(steps) and "expect" in steps[k]:
        ok, detail = check(drv, steps[k]["expect"], start_png)
        expects.append({"step": k, "what": "precondition", "ok": ok, "detail": detail})
        log(f"precondition: {'ok' if ok else 'NOT MET'} ({detail})")
        if not ok and steps[k].get("on_fail", "skip") in ("skip", "abort"):
            run_json = dict(base, status="skipped", expects=expects)
            json.dump(run_json, open(os.path.join(out_dir, "run.json"), "w"), indent=1)
            drv.close()
            return report.report(out_dir)
        k += 1
    default_after = 1500 if surface == "chromium" else 1200
    drv.start()
    raw = None
    try:
        for n in range(k, len(steps)):
            s = steps[n]
            label = s.get("label") or f"{n}: {describe(s)}"
            if "tap" in s:
                if isinstance(s["tap"], str):          # a CSS selector: its center, now
                    xy = drv.evaluate(CENTRE % json.dumps(s["tap"]))
                    if not xy:
                        expects.append({"step": n, "what": f"{s['tap']} on screen", "ok": False, "detail": "not found"})
                        log(f"  {s['tap']}: not on screen, stopped")
                        status = "aborted"
                        break
                    x, y = xy
                else:
                    x, y = s["tap"]
                kw = {"via": s.get("via", "touch")} if surface == "chromium" else {}
                drv.tap(x, y, n, label, hold_ms=s.get("hold_ms", 60 if surface == "chromium" else 0), **kw)
            elif "key" in s:
                if surface == "android":
                    drv.key(s["key"], n, label, long=s.get("long", False))
                else:
                    drv.key(s["key"], n, label, hold_ms=s.get("hold_ms", 0))
            elif "type" in s:
                drv.type(s["type"], n, label)
            elif "swipe" in s:
                drv.swipe(*s["swipe"], s.get("ms", 300), n, label)
            elif "wait_ms" in s:
                time.sleep(s["wait_ms"] / 1000)
                continue
            elif "expect" in s:
                ok, detail = check(drv, s["expect"], start_png)
                expects.append({"step": n, "what": s.get("label", "expect"), "ok": ok, "detail": detail})
                log(f"expect {s.get('label', n)}: {'ok' if ok else 'FAILED'} ({detail})")
                if not ok and s.get("on_fail", "warn") == "abort":
                    status = "aborted"
                    break
                continue
            else:
                raise ValueError(f"unknown step {s}")
            log(f"  {label}")
            opts[n] = {kk: s[kk] for kk in ("expect_change", "budget") if kk in s}
            time.sleep(s.get("after_ms", default_after) / 1000)
    finally:
        if surface == "chromium":
            raw = drv.stop()
            capd = drv.write(out_dir, raw)
        else:
            local = drv.stop(out_dir)
            capd = drv.write(out_dir, local)
        drv.close()
    for i in capd["inputs"]:
        i.update(opts.get(i["step"], {}))
    run_json = dict(base, status=status, expects=expects, **capd)
    json.dump(run_json, open(os.path.join(out_dir, "run.json"), "w"), indent=1)
    return report.report(out_dir)
