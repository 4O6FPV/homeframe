"""Key press -> the app's next frame drawn, from an atrace text dump (the TV's own clock).

Per press: the key's event time (deliverInputEvent's eventTimeNano; `input keyevent`
sends down and up with the same event time, so the first delivery of each event time
is the key down) to the end of the first RenderThread DrawFrame after it was delivered.
A press that draws nothing for NO_CHANGE_MS is reported as `no_change` (an edge of a row,
or a key that did nothing) and kept out of the timing figures.
"""
from __future__ import annotations

import re

NO_CHANGE_MS = 800
_LINE = re.compile(r"^\s*(.+?)-(\d+)\s+\(\s*(\S+)\)\s+\[\d+\]\s+\S+\s+([\d.]+): tracing_mark_write: ([BE])\|(\d+)\|?(.*)$")


def slices(text: str, pid: str) -> list[tuple[float, float, str, str]]:
    stacks: dict[str, list] = {}
    out = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m or m.group(6) != pid:
            continue
        tname, tid, _, ts, ph, _, name = m.groups()
        t = float(ts) * 1000
        st = stacks.setdefault(tid, [])
        if ph == "B":
            st.append((name, t))
        elif st:
            n, t0 = st.pop()
            out.append((t0, t, tname, n))
    out.sort()
    return out


def presses(text: str, pid: str) -> list[dict]:
    sl = slices(text, pid)
    downs, seen = [], set()
    for t0, _, _, n in sl:
        if n.startswith("deliverInputEvent"):
            m = re.search(r"eventTimeNano=(\d+)", n)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            downs.append((t0, int(m.group(1)) / 1e6))
    draws = [(a, b) for a, b, tn, n in sl if tn.startswith("RenderThread") and n.startswith("DrawFrame")]
    out = []
    for t0, ev in downs:
        d = next(((a, b) for a, b in draws if a > t0), None)
        ms = (d[1] - ev) if d else None
        out.append({"deliver_ms": round(t0 - ev, 1), "drawn_ms": None if ms is None else round(ms, 1),
                    "no_change": ms is None or ms > NO_CHANGE_MS})
    return out


def judge(ps: list[dict], budget: dict) -> dict:
    timed = sorted(p["drawn_ms"] for p in ps if not p["no_change"])
    res = {"presses": len(ps), "no_change": sum(p["no_change"] for p in ps), "timed": len(timed)}
    if timed:
        res["median_ms"] = timed[len(timed) // 2]
        res["p95_ms"] = timed[min(len(timed) - 1, int(round(.95 * (len(timed) - 1))))]
        res["max_ms"] = timed[-1]
    fails = []
    if not timed:
        fails.append("no press drew a frame")
    else:
        if "median_ms" in budget and res["median_ms"] > budget["median_ms"]:
            fails.append(f"median {res['median_ms']} ms > {budget['median_ms']}")
        if "p95_ms" in budget and res["p95_ms"] > budget["p95_ms"]:
            fails.append(f"p95 {res['p95_ms']} ms > {budget['p95_ms']}")
    if "max_no_change" in budget and res["no_change"] > budget["max_no_change"]:
        fails.append(f"{res['no_change']} presses drew nothing (budget {budget['max_no_change']})")
    res["fails"] = fails
    return res
