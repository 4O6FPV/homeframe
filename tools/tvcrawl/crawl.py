"""The two checks: a focus-graph crawl and a scripted walk.

Graph crawl (DPAD-2, DPAD-6, DPAD-8): from every element it can reach, press each arrow,
note where the highlight lands, press the opposite arrow and note whether it came back.
Anomalies: `not_reversible` (an arrow and its opposite don't undo each other: the 2026-11-27
crawl found Up from Search then Down landing on Cameras, and an OK meant for Search opened
Hulu), `no_or_multi_focus`, `left_app` (an arrow took the TV out of the app), `lost`
(the crawl could not get back to an element it had found). Never presses OK.

Walk: a scenario's steps (keys, OK on a named element, expectations on the highlight), for
the flows a graph can't cover: open a screen, Back lands where you were, a keyboard's Back.
"""
from __future__ import annotations

import time
from collections import deque

from .device import Device, ident, pseudo_report

OPP = {"UP": "DOWN", "DOWN": "UP", "LEFT": "RIGHT", "RIGHT": "LEFT"}


class Graph:
    """Pure bookkeeping, so the logic is testable without a TV."""

    def __init__(self) -> None:
        self.edges: dict[str, dict[str, str]] = {}
        self.anomalies: list[dict] = []

    def path(self, a: str, b: str) -> list[str] | None:
        q, seen = deque([(a, [])]), {a}
        while q:
            n, p = q.popleft()
            if n == b:
                return p
            for d, m in self.edges.get(n, {}).items():
                if m not in seen:
                    seen.add(m)
                    q.append((m, p + [d]))
        return None

    def note(self, frm: str, d: str, to: str, back: str | None) -> None:
        self.edges.setdefault(frm, {})[d] = to
        if back is not None:
            self.edges.setdefault(to, {}).setdefault(OPP[d], back)
            if to != frm and back != frm:
                self.anomalies.append({"kind": "not_reversible", "from": frm, "key": d, "to": to, "back_to": back})


def crawl(dev: Device, max_nodes: int = 60, wait_s: float = 0.45, log=print) -> dict:
    g = Graph()
    pkg = dev.package

    def look():
        time.sleep(wait_s)
        return dev.focus()

    def goto(target: str, here: str) -> str:
        for _ in range(3):
            if here == target:
                return here
            p = g.path(here, target)
            if p is None:
                return here
            for k in p:
                dev.key(k)
                time.sleep(.25)
            here = ident(look())
        return here

    here = ident(look())
    todo, seen = [here], {here}
    while todo and len(g.edges) < max_nodes:
        node = todo.pop()
        here = goto(node, here)
        if here != node:
            g.anomalies.append({"kind": "lost", "node": node, "at": here})
            continue
        g.edges.setdefault(node, {})
        for d in ("UP", "DOWN", "LEFT", "RIGHT"):
            if d in g.edges[node]:
                continue
            if here != node:
                here = goto(node, here)
                if here != node:
                    g.anomalies.append({"kind": "lost", "node": node, "at": here})
                    break
            dev.key(d)
            f = look()
            to = ident(f)
            if not f or f["n_focused"] != 1:
                g.anomalies.append({"kind": "no_or_multi_focus", "from": node, "key": d, "got": f})
            if f and f["package"] and f["package"] != pkg:
                g.anomalies.append({"kind": "left_app", "from": node, "key": d, "package": f["package"]})
                return {"edges": g.edges, "anomalies": g.anomalies, "aborted": True}
            back = None
            if to != node:
                if to not in seen:
                    seen.add(to)
                    todo.append(to)
                dev.key(OPP[d])
                back = ident(look())
                if back not in seen:
                    seen.add(back)
                    todo.append(back)
                here = back
            else:
                here = to
            g.note(node, d, to, back)
            log(f"  {node[:48]:50} {d:5} -> {to[:48]}" + ("" if back in (None, node) else f"   (back: {back[:40]})"))
    return {"edges": g.edges, "anomalies": g.anomalies, "nodes": len(g.edges), "aborted": False}


def thumb_diff(a: bytes, b: bytes) -> dict:
    """How far two thumbnails are apart: mean absolute difference (0-255) and the share of
    pixels that moved by more than 24 levels (a layer left at half opacity moves many a little;
    a highlight in another place moves a few a lot)."""
    if not a or not b or len(a) != len(b):
        return {"mean": 255.0, "changed": 1.0}
    d = [abs(x - y) for x, y in zip(a, b)]
    return {"mean": round(sum(d) / len(d), 2), "changed": round(sum(1 for v in d if v > 24) / len(d), 4)}


def focus_visible(f: dict | None, screen=(1920, 1080)) -> str | None:
    """None when the highlight is on one element that is on screen with a size."""
    if f is None:
        return "nothing has the highlight"
    if f["n_focused"] != 1:
        return f"{f['n_focused']} elements claim the highlight"
    import re as _re
    m = _re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", f.get("bounds", ""))
    if m:
        l, t, r, b = map(int, m.groups())
        if r - l <= 0 or b - t <= 0:
            return f"the highlighted element has no size ({f['bounds']})"
        if r <= 0 or b <= 0 or l >= screen[0] or t >= screen[1]:
            return f"the highlighted element is off screen ({f['bounds']})"
    return None


def at_rest(dev: Device, want: dict) -> str | None:
    """The settle checks ("nothing left half-faded"): nothing drawing at rest beyond the
    budget, and two looks 0.7 s apart the same (no layer still fading, no animation running)."""
    if want is True:
        want = {}
    window = want.get("window_ms", 1500) / 1000
    n = dev.frames_rendered(window)
    if n is not None and n > want.get("max_frames", 2):
        return f"{n} frames drawn in {window:.1f} s at rest (budget {want.get('max_frames', 2)}): something is still animating"
    a = dev.thumb()
    time.sleep(.7)
    b = dev.thumb()
    d = thumb_diff(a, b)
    if d["mean"] > want.get("max_mean", 1.5):
        return f"the screen still changes at rest (mean diff {d['mean']}, {d['changed']:.1%} of it)"
    return None


def _centre(b: str):
    import re as _re
    m = _re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", b or "")
    if not m:
        return None
    l, t, r, bt = map(int, m.groups())
    return (l + r) / 2, (t + bt) / 2


def same_element(a: dict | None, b: dict | None) -> bool:
    """The same element: same label, center within 48 px (uiautomator reports visible bounds, so a
    control partly under another layer reports a smaller box: music mode's ambient view)."""
    if not a or not b or a["label"] != b["label"]:
        return False
    ca, cb = _centre(a["bounds"]), _centre(b["bounds"])
    if ca is None or cb is None:
        return a["bounds"] == b["bounds"]
    return abs(ca[0] - cb[0]) <= 48 and abs(ca[1] - cb[1]) <= 48


def matches(f: dict | None, want: dict, saved: dict) -> str | None:
    """None when focus [f] is what [want] says, else why not."""
    if f is None:
        return "nothing has the highlight"
    if f["n_focused"] != 1:
        return f"{f['n_focused']} elements claim the highlight"
    if "label" in want and not f["label"].startswith(want["label"]):
        return f"highlight on {f['label']!r}, wanted {want['label']!r}"
    if "same_as" in want:
        s = saved.get(want["same_as"])
        if s is None or not same_element(s, f):
            return f"highlight on {ident(f)}, wanted back on {ident(s) if s else want['same_as']}"
    if "not_same_as" in want:
        s = saved.get(want["not_same_as"])
        if s is not None and same_element(s, f):
            return f"highlight did not move from {ident(f)}"
    return None


def send_command(dev: Device, cmd: dict) -> str | None:
    """A TEST chip on this TV through the server's admin test trigger (POST /api/admin/test/tv:
    the path a house alert takes to a TV), or `{"clear": true}` to take them down, by the target's
    `command_cmd` (argv; gets the TV's id and the request as JSON). Nothing else is sent."""
    import json as _json
    import subprocess as _sp
    if not dev.command_cmd or not dev.tv_id:
        return "this target has no command_cmd / tv_id: it can't ask the server for a test chip"
    if set(cmd) - {"kind", "camera", "seconds", "clear"}:
        return f"tvcrawl only sends test chips, not {sorted(cmd)}"
    p = _sp.run(list(dev.command_cmd) + [dev.tv_id, _json.dumps(cmd)], capture_output=True, timeout=60)
    return None if p.returncode == 0 else f"test chip not sent: {p.stderr.decode(errors='replace')[-200:]}"


def chip_waited(log_text: str, at_least_ms: int) -> str | None:
    """None when the newest chip took the remote only after the remote had been still for
    [at_least_ms] (the key service logs every key; HomeframeChip logs the take); else why."""
    import re as _re
    from datetime import datetime as _dt
    def t(line):
        m = _re.match(r"\d\d-\d\d (\d\d:\d\d:\d\d\.\d+)", line)
        return _dt.strptime(m.group(1), "%H:%M:%S.%f") if m else None
    lines = log_text.splitlines()
    takes = [l for l in lines if "takes the remote" in l]
    if not takes:
        return "no chip took the remote"
    took = t(takes[-1])
    keys = [t(l) for l in lines if "HFKeys" in l and " key " in l and t(l) and t(l) <= took]
    if not keys:
        return None
    gap = (took - max(keys)).total_seconds() * 1000
    return None if gap >= at_least_ms else f"the chip took the remote {gap:.0f} ms after a key (wanted >= {at_least_ms})"


def shown_or_hidden(labels: list[str], shows: list[str] | str, hides: list[str] | str) -> str | None:
    """None when every `shows` starts some label on screen and no `hides` does; else why."""
    shows = [shows] if isinstance(shows, str) else shows
    hides = [hides] if isinstance(hides, str) else hides
    missing = [s for s in shows if not any(lab.startswith(s) for lab in labels)]
    there = [h for h in hides if any(lab.startswith(h) for lab in labels)]
    if missing:
        return f"not on screen: {missing}"
    if there:
        return f"on screen and should not be: {there}"
    return None


def walk(dev: Device, steps: list[dict], wait_s: float = 0.8, log=print, shots: str | None = None) -> dict:
    """Run [steps]; each a dict with one of key / ok / wait_ms / save, plus an optional expect.
    The first failed step ends the walk (later steps would start from the wrong place).
    `{"shot": "name"}` saves the screen as `name.png` in [shots] (the run's folder), to look at."""
    saved: dict[str, dict] = {}
    looks: dict[str, bytes] = {}
    results = []
    for i, st in enumerate(steps):
        label = st.get("label", "")
        if "wait_ms" in st:
            time.sleep(st["wait_ms"] / 1000)
            continue
        if "shot" in st:
            time.sleep(st.get("after_ms", 0) / 1000)
            if shots:
                import os as _os
                dev.screencap(_os.path.join(shots, f"{st['shot']}.png"))
            continue
        if "save" in st:
            saved[st["save"]] = dev.focus()
            if "save_look" in st:
                time.sleep(st.get("after_ms", 0) / 1000)
                looks[st["save_look"]] = dev.thumb()
            continue
        if "pseudo_check" in st:
            # Under the pseudo-locale every strings.xml sentence on screen is bracketed and
            # accented; plain English is a sentence still in code (recorded, not a failure).
            time.sleep(st.get("after_ms", 0) / 1000)
            rep = pseudo_report(dev.texts())
            r = {"i": i, "step": st, "pseudo": rep}
            if st["pseudo_check"] == "required" and not rep["pseudo"]:
                r["fail"] = "no pseudo-locale text on screen: a debug/qa build, Android 13+, locale en-XA?"
                results.append(r)
                log(f"FAIL {i} {label}: {r['fail']}")
                break
            results.append(r)
            log(f"pseudo {i} {label}: {len(rep['pseudo'])} from strings.xml, {len(rep['plain'])} plain: {rep['plain'][:6]}")
            continue
        if "locale" in st:
            why = dev.set_locale(st["locale"])
            if why:
                results.append({"i": i, "step": st, "fail": why})
                log(f"FAIL {i} {label}: {why}")
                break
            time.sleep(st.get("after_ms", 1500) / 1000)
            continue
        if "screen" in st:
            dev.open_screen(st["screen"])
        elif "music_fake" in st:
            dev.music_fake(bool(st["music_fake"]))
        if "ok" in st:
            pressed = dev.ok(st["ok"])
            if pressed is None:
                results.append({"i": i, "step": st, "fail": f"OK not pressed: the highlight is not on {st['ok']!r}"})
                log(f"FAIL {i} {label}: OK target not focused")
                break
        elif "burst" in st:
            if not dev.burst(st["burst"], st.get("ok_on")):
                results.append({"i": i, "step": st, "fail": f"burst not sent: OK in it and the highlight is not on {st.get('ok_on')!r}"})
                log(f"FAIL {i} {label}: burst OK target not focused")
                break
        elif "sofabaton" in st:
            if not dev.sofabaton(st["sofabaton"], st.get("ok_on"), st.get("gap_ms", 700)):
                results.append({"i": i, "step": st, "fail": f"Sofabaton keys not sent: OK in them and the highlight is not on {st.get('ok_on')!r}"})
                log(f"FAIL {i} {label}: Sofabaton OK target not focused")
                break
        elif "test_chip" in st:
            during = st.get("while_sofabaton")
            if during:
                # keys pressed on a replayed remote all along: the chip arrives mid-navigation
                import threading as _th
                t = _th.Thread(target=dev.sofabaton, args=(during, None, st.get("gap_ms", 700)))
                t.start()
                time.sleep(st.get("chip_after_ms", 3500) / 1000)
                why = send_command(dev, st["test_chip"])
                t.join()
            else:
                why = send_command(dev, st["test_chip"])
            if why:
                results.append({"i": i, "step": st, "fail": why})
                log(f"FAIL {i} {label}: {why}")
                break
        elif "back_out" in st:
            # Back out of another app, one press at a time until Homeframe is in front again (each
            # app takes its own number); its "exit?" dialog answered with OK only on a named button
            for _ in range(st["back_out"]):
                if dev.package in dev.activity():
                    break
                f = dev.focus()
                if f and any(f["label"].startswith(x) for x in st.get("ok_exit", [])):
                    dev.ok(f["label"])
                else:
                    dev.key("BACK")
                time.sleep(st.get("gap_ms", 1500) / 1000)
        elif "keys" in st:
            dev.keys(st["keys"])
        elif "key" in st:
            for _ in range(st.get("repeat", 1)):
                dev.key(st["key"])
                time.sleep(st.get("gap_ms", 0) / 1000)
        time.sleep(st.get("after_ms", wait_s * 1000) / 1000)
        f = dev.focus()
        act = dev.activity()
        why = None
        want = st.get("expect")
        if want and want.get("focus", True):
            why = matches(f, want, saved)
            if not why and "activity" in want and want["activity"] not in act:
                why = f"activity {act}, wanted {want['activity']}"
        elif f is not None and f["n_focused"] != 1:
            why = f"{f['n_focused']} elements claim the highlight"
        if "save_as" in st:
            saved[st["save_as"]] = f
        soft = False       # a screen-state failure (not at rest, a ghost) leaves the walk where it was: carry on
        if not why and want:
            if "settled" in want:
                why = at_rest(dev, want["settled"])
                soft = why is not None
            if not why and want.get("focus", True) and f is not None:
                why = focus_visible(f)
            if not why and ("shows" in want or "hides" in want):
                why = shown_or_hidden(dev.labels(), want.get("shows", []), want.get("hides", []))
            if not why and "chip_waits_ms" in want:
                why = chip_waited(dev.sh("logcat -d -t 600 -s HFKeys:I HomeframeChip:I"), want["chip_waits_ms"])
            if not why and "looks_like" in want:
                ref = looks.get(want["looks_like"])
                d = thumb_diff(ref, dev.thumb()) if ref else None
                if d is None:
                    why = f"no saved look {want['looks_like']!r}"
                elif d["mean"] > want.get("max_mean", 6) or d["changed"] > want.get("max_changed", .03):
                    why = (f"the screen does not look like {want['looks_like']!r} again (mean diff {d['mean']}, "
                           f"{d['changed']:.1%} changed): a layer left behind or half faded?")
                    soft = True
        if "save_look" in st:
            looks[st["save_look"]] = dev.thumb()
        r = {"i": i, "step": st, "focus": f, "activity": act}
        if why:
            r["fail"] = why
            # what the app said about its own moves and chips just before (MusicModeUi logs HFStage)
            r["logcat"] = dev.sh("logcat -d -t 400 -s HFStage:I HomeframeChip:I HFKeys:I").splitlines()[-60:]
        results.append(r)
        log(f"{'FAIL' if why else 'ok  '} {i:2} {label or st.get('key') or ' '.join(st.get('keys', st.get('burst', []))) or 'OK ' + st.get('ok', '')}: {ident(f)[:70]}" + (f"  <- {why}" if why else ""))
        if why and not soft:
            break
    return {"steps": results, "failed": [r for r in results if "fail" in r]}
