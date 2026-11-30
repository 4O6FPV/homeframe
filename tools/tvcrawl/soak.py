"""Soak: a random D-pad monkey for hours, with end-state checks and memory along the way.

Sends only arrows, Back and Home (never OK: an OK at random could start a film, switch a light
or open an app), in random bursts with random gaps, from a seeded generator so a failure can be
replayed. Every `check_every_s` it stops, lets the screen rest and checks: still Homeframe in
front, exactly one highlight on screen, nothing drawing at rest beyond the budget, and notes the
app's memory (dumpsys meminfo). At the end it judges the memory trend (a leak grows steadily;
a cache levels off): the last third's median PSS against the first third's.
"""
from __future__ import annotations

import random
import statistics
import time

from .crawl import at_rest, focus_visible
from .device import Device, ident

MOVES = ["UP", "DOWN", "LEFT", "RIGHT"]


def plan(rng: random.Random, n: int) -> list[list[str]]:
    """[n] bursts: mostly arrows (1-6 at a time), now and then a Back, rarely a Home."""
    out = []
    for _ in range(n):
        r = rng.random()
        if r < 0.04:
            out.append(["HOME"])
        elif r < 0.16:
            out.append(["BACK"] * rng.randint(1, 3))
        else:
            out.append([rng.choice(MOVES) for _ in range(rng.randint(1, 6))])
    return out


def judge_memory(samples: list[dict], max_growth_kb: int = 30_000) -> str | None:
    """None when the PSS levels off; else why it looks like a leak."""
    pss = [s["pss"] for s in samples if s.get("pss")]
    if len(pss) < 6:
        return None
    third = len(pss) // 3
    first, last = statistics.median(pss[:third]), statistics.median(pss[-third:])
    if last - first > max_growth_kb:
        return f"memory grew {int(last - first)} kB (median PSS {int(first)} -> {int(last)} kB)"
    return None


def soak(dev: Device, minutes: float, seed: int = 1, check_every_s: float = 300, max_frames: int = 3,
         log=print) -> dict:
    rng = random.Random(seed)
    end = time.time() + minutes * 60
    checks, mem, fails = [], [], []
    sent = 0
    next_check = time.time()
    while time.time() < end:
        if time.time() >= next_check:
            time.sleep(2.5)
            m = dev.meminfo()
            act = dev.activity()
            f = dev.focus()
            why = None
            if dev.package not in act:
                why = f"Homeframe not in front: {act}"
                dev.key("HOME")
                time.sleep(2)
            elif not dev.awake():
                why = "the TV went to sleep"
            else:
                why = focus_visible(f) or at_rest(dev, {"max_frames": max_frames})
            c = {"t": round(time.time()), "sent": sent, "focus": ident(f), "activity": act, "mem": m, "fail": why}
            checks.append(c)
            mem.append(m)
            log(f"check {len(checks):3} after {sent:5} keys: {ident(f)[:50]:52} pss {m.get('pss')} kB"
                + (f"  <- {why}" if why else ""))
            if why:
                fails.append(c)
                if why == "the TV went to sleep":
                    break
            next_check = time.time() + check_every_s
        burst = plan(rng, 1)[0]
        if burst == ["HOME"]:
            dev.key("HOME")
        else:
            dev.keys(burst)
        sent += len(burst)
        time.sleep(rng.uniform(0.05, 1.2))
    leak = judge_memory(mem)
    if leak:
        fails.append({"fail": leak})
    return {"seed": seed, "keys": sent, "checks": checks, "fails": fails, "leak": leak}
