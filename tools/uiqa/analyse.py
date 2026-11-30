"""What the screen showed, judged frame by frame. Pure functions over small RGB frames
(see media.decode), no imaging library.

A frame is (t_ms, rgb) where rgb is W*H*3 bytes (RGB24, row-major). An interaction is
analysed from the last frame before its input up to the next input:

  first_change_ms   input -> first frame that differs visibly from the one before it
                    (largest change in any grid cell, so a focus ring moving counts)
  settle_ms         input -> last frame that still moves
  gaps              frame intervals while moving longer than gap_factor x nominal
  duplicates        repeated identical frames while moving (a stall)
  flash             a frame (or two) that departs from both neighbours, where the
                    neighbours interpolate well (a cross-fade never does that)
  colour_flash      a frame whose colour cast is off the start->end path of the
                    transition (a ground colour showing through a fade)
  blank             a frame far flatter than both before and after: background over
                    foreground, a layer drawn before its content
  pop               one step that carries most of an animated transition (content
                    popping in half way through a fade)
  layout_jump       a region that was still, moves by a large offset in one frame and
                    is still again (a reflow, not an animation)
"""

W, H = 96, 54          # analysis size
GX, GY = 8, 6          # grid for regional change

DEFAULTS = {
    "change": 8.0,            # mean |luma diff| in one grid cell that counts as visible
    "motion": 3.0,            # ... that counts as still moving (settle)
    "nominal_frame_ms": 1000 / 60,
    "gap_factor": 2.5,
    "dup": 0.25,              # whole-frame mean |diff| below which two frames are the same
    "flash_abs": 10.0,        # flash: residual vs neighbour interpolation, absolute floor
    "flash_rel": 0.75,        # ... and relative to the neighbours' own difference
    "tint": 2.0,              # colour cast off the path, in 0-255 chroma units, and
    "tint_rel": 0.12,         # ... relative to the frame's brightness (a purple ground
                              # under a dark fade is 3.4 on a mean of 15; a clean one < 0.5)
    "pop_pct": 55.0,          # one step carrying > this % of an animated transition
    "pop_min_frames": 4,      # ... with at least this many moving frames
    "jump_px": 3,             # layout jump: shift (analysis px, of 96x54) in one frame
    "jump_fit": 0.15,         # ... the shifted cell must match to within this share of its change
    "jump_share": 0.5,        # ... and at least this share of the cells that changed
    "jump_cells": 2,          # ... of at least this many grid cells, by the same offset
    "budget_first_change_ms": 100,
    "budget_settle_ms": 300,
}

ERRORS = {"flash", "colour_flash", "blank", "layout_jump", "no_response"}


class Sig:
    """Per-frame precomputation."""
    __slots__ = ("t", "rgb", "luma", "mean", "sd", "mrgb", "cells")

    def __init__(self, t, rgb, w=W, h=H):
        self.t = t
        self.rgb = rgb
        n = w * h
        r, g, b = rgb[0::3], rgb[1::3], rgb[2::3]
        self.luma = [(77 * r[i] + 150 * g[i] + 29 * b[i]) >> 8 for i in range(n)]
        self.mean = sum(self.luma) / n
        self.sd = (sum((v - self.mean) ** 2 for v in self.luma) / n) ** 0.5
        self.mrgb = (sum(r) / n, sum(g) / n, sum(b) / n)
        cw, ch = w // GX, h // GY
        cells = []
        for gy in range(GY):
            for gx in range(GX):
                s = 0
                for y in range(gy * ch, (gy + 1) * ch):
                    o = y * w + gx * cw
                    s += sum(self.luma[o:o + cw])
                cells.append(s / (cw * ch))
        self.cells = cells


def gdiff(a, b):
    """Mean |difference| over every RGB sample (0-255)."""
    return sum(abs(x - y) for x, y in zip(a.rgb, b.rgb)) / len(a.rgb)


def rdiff(a, b, w=W, h=H):
    """Largest mean |luma difference| of any grid cell."""
    cw, ch = w // GX, h // GY
    best = 0.0
    la, lb = a.luma, b.luma
    for gy in range(GY):
        for gx in range(GX):
            s = 0
            for y in range(gy * ch, (gy + 1) * ch):
                o = y * w + gx * cw
                s += sum(abs(x - z) for x, z in zip(la[o:o + cw], lb[o:o + cw]))
            best = max(best, s / (cw * ch))
    return best


def _chroma(m):
    y = (m[0] + m[1] + m[2]) / 3
    return (m[0] - y, m[1] - y, m[2] - y)


def _residual(f, p, n, frac):
    """Mean |f - interpolation of p->n at frac| over RGB samples."""
    return sum(abs(x - (a + (b - a) * frac)) for x, a, b in zip(f.rgb, p.rgb, n.rgb)) / len(f.rgb)


def _fit_alpha(f, b, e):
    num = den = 0
    for x, p, q in zip(f.rgb, b.rgb, e.rgb):
        d = q - p
        num += (x - p) * d
        den += d * d
    return min(1.0, max(0.0, num / den)) if den else 0.0


def _shift_sad(la, lb, x0, y0, cw, ch, dx, dy, w=W, h=H):
    s = n = 0
    for y in range(max(y0, y0 - dy, 0), min(y0 + ch, y0 + ch - dy, h)):
        for x in range(max(x0, x0 - dx, 0), min(x0 + cw, x0 + cw - dx, w)):
            s += abs(la[y * w + x] - lb[(y + dy) * w + x + dx])
            n += 1
    return s / n if n else 1e9


def moved_cells(a, b, max_shift=8, w=W, h=H, min_change=8.0, fit=0.15):
    """Grid cells whose content b shows shifted (dx, dy) from a: ([(cell, dx, dy)], number
    of cells that changed at all)."""
    cw, ch = w // GX, h // GY
    out = []
    changed = 0
    for gy in range(GY):
        for gx in range(GX):
            x0, y0 = gx * cw, gy * ch
            zero = _shift_sad(a.luma, b.luma, x0, y0, cw, ch, 0, 0)
            if zero < min_change:
                continue
            changed += 1
            best = (zero, 0, 0)
            for d in range(-max_shift, max_shift + 1):
                if d == 0:
                    continue
                for dx, dy in ((d, 0), (0, d)):
                    s = _shift_sad(a.luma, b.luma, x0, y0, cw, ch, dx, dy)
                    if s < best[0]:
                        best = (s, dx, dy)
            if (best[1] or best[2]) and best[0] < fit * zero:
                out.append((gy * GX + gx, best[1], best[2]))
    return out, changed


def analyse_segment(sigs, t_in, t_end=None, opts=None, label=""):
    """sigs: [Sig] in time order. Judge the interaction whose input was at t_in (ms),
    using frames up to t_end (exclusive; default all)."""
    o = dict(DEFAULTS, **(opts or {}))
    res = {"label": label, "input_ms": round(t_in, 1), "flags": []}
    before = [k for k, s in enumerate(sigs) if s.t <= t_in]
    base_k = before[-1] if before else 0
    after = [k for k, s in enumerate(sigs) if s.t > t_in and (t_end is None or s.t < t_end)]
    if not after:
        res["flags"].append({"kind": "no_frames", "detail": "no frame after the input"})
        res["frames"] = [base_k]
        return res
    last_k = after[-1]
    base = sigs[base_k]
    res["frames"] = [base_k, last_k]
    first = next((k for k in after if rdiff(sigs[k - 1] if k - 1 >= base_k else base, sigs[k]) > o["change"]
                  or rdiff(base, sigs[k]) > o["change"]), None)
    if first is None:
        res["first_change_ms"] = None
        res["flags"].append({"kind": "no_response", "detail": "nothing visible changed"})
        return res
    res["first_change_ms"] = round(sigs[first].t - t_in, 1)
    res["first_change_frame"] = first
    moving = [k for k in range(first, last_k + 1) if k > base_k and rdiff(sigs[k - 1], sigs[k]) > o["motion"]]
    settle_k = moving[-1] if moving else first
    res["settle_ms"] = round(sigs[settle_k].t - t_in, 1)
    res["settle_frame"] = settle_k
    end = sigs[settle_k]
    lo, hi = max(base_k, first - 1), settle_k
    res["moving_frames"] = hi - lo
    # frame pacing while moving
    gap_ms = o["gap_factor"] * o["nominal_frame_ms"]
    ivs = [(sigs[k].t - sigs[k - 1].t, k) for k in range(first + 1, hi + 1)]
    gaps = [(round(d, 1), k) for d, k in ivs if d > gap_ms]
    res["worst_interval_ms"] = round(max((d for d, _ in ivs), default=0), 1)
    res["gaps"] = [{"ms": d, "frame": k} for d, k in gaps]
    dups = [k for k in range(lo + 2, hi + 1) if gdiff(sigs[k - 1], sigs[k]) < o["dup"]]
    res["duplicates"] = dups
    # whole-transition magnitude
    total = gdiff(base, end)
    res["change_magnitude"] = round(total, 2)
    flagged = set()
    lo_f = max(1, base_k)
    for k in range(lo_f, min(last_k, len(sigs) - 1) + 1):
        for L in (1, 2):
            p, n = k - 1, k + L
            if n > last_k or n >= len(sigs) or k in flagged:
                continue
            d_pn = gdiff(sigs[p], sigs[n])
            run = range(k, k + L)
            # distance from the straight p->n path at the best point on it: a fade or a
            # step (a frame still showing p, or already n) is on it, a flash is not
            res_k = [_residual(sigs[j], sigs[p], sigs[n], _fit_alpha(sigs[j], sigs[p], sigs[n])) for j in run]
            inner = gdiff(sigs[k], sigs[k + L - 1]) if L == 2 else 0
            if min(res_k) > max(o["flash_abs"], o["flash_rel"] * d_pn) and inner < min(res_k):
                for j in run:
                    flagged.add(j)
                res["flags"].append({"kind": "flash", "frame": k, "frames": L, "ms": round(sigs[k].t - t_in, 1),
                                     "residual": round(min(res_k), 1), "neighbours_diff": round(d_pn, 1)})
                break
    floor = min(base.sd, sigs[last_k].sd)
    for k in range(base_k + 1, last_k + 1):
        if floor > 5 and sigs[k].sd < max(2.5, 0.5 * floor):
            res["flags"].append({"kind": "blank", "frame": k, "ms": round(sigs[k].t - t_in, 1),
                                 "sd": round(sigs[k].sd, 1), "sd_around": round(floor, 1)})
    # colour cast off the base->end path (only meaningful for a real transition)
    if total > 2:
        cb, ce = _chroma(base.mrgb), _chroma(end.mrgb)
        worst = (0, None)
        for k in range(lo + 1, hi):
            a = _fit_alpha(sigs[k], base, end)
            ck = _chroma(sigs[k].mrgb)
            dev = max(abs(ck[i] - (cb[i] + a * (ce[i] - cb[i]))) for i in range(3))
            rel = dev / max(10.0, sum(sigs[k].mrgb) / 3)
            if dev > o["tint"] and rel > o["tint_rel"] and dev > worst[0]:
                worst = (dev, k)
            res["worst_tint"] = max(res.get("worst_tint", 0), round(dev, 1))
        if worst[1] is not None and not any(f.get("frame") == worst[1] for f in res["flags"]):
            k = worst[1]
            res["flags"].append({"kind": "colour_flash", "frame": k, "ms": round(sigs[k].t - t_in, 1),
                                 "cast": round(worst[0], 1),
                                 "rgb": [round(v) for v in sigs[k].mrgb]})
        steps = [(gdiff(sigs[k - 1], sigs[k]) / total * 100, k) for k in range(lo + 1, hi + 1)]
        pct, k = max(steps, default=(0, None))
        res["worst_step_pct"] = round(pct, 1)
        # > 100 %: the transition passes through states further away than its end (not
        # a fade); pop is only meaningful for fades
        if k is not None and hi - lo >= o["pop_min_frames"] and o["pop_pct"] < pct <= 100:
            res["flags"].append({"kind": "pop", "frame": k, "ms": round(sigs[k].t - t_in, 1), "pct": round(pct, 1)})
    # layout jump: still -> moved by a big offset in one frame -> still
    for k in range(max(base_k + 1, 1), last_k + 1):
        if rdiff(sigs[k - 1], sigs[k]) <= o["change"]:
            continue
        groups = {}
        moved, changed = moved_cells(sigs[k - 1], sigs[k], fit=o["jump_fit"])
        for cell, dx, dy in moved:
            if max(abs(dx), abs(dy)) < o["jump_px"]:
                continue
            still_before = k - 2 < 0 or _cell_still(sigs[k - 2], sigs[k - 1], cell, o["motion"])
            still_after = k + 1 > last_k or _cell_still(sigs[k], sigs[k + 1], cell, o["motion"])
            if still_before and still_after:
                groups.setdefault((dx, dy), []).append(cell)
        # a block of layout moving together (>= jump_cells cells by the same offset);
        # one small thing hopping (a focus highlight, a cursor) is not a reflow
        (dx, dy), cells = max(groups.items(), key=lambda kv: len(kv[1]), default=((0, 0), []))
        # ... and explaining most of what changed (else it is new content, a swap)
        if len(cells) >= o["jump_cells"] and len(cells) >= o["jump_share"] * changed:
            res["flags"].append({"kind": "layout_jump", "frame": k, "ms": round(sigs[k].t - t_in, 1),
                                 "cells": cells, "dx_pct": round(dx / W * 100, 1), "dy_pct": round(dy / H * 100, 1)})
    over = []
    if res["first_change_ms"] is not None and res["first_change_ms"] > o["budget_first_change_ms"]:
        over.append(f"first change {res['first_change_ms']:.0f} ms > {o['budget_first_change_ms']} ms")
    if res["settle_ms"] > o["budget_settle_ms"]:
        over.append(f"settle {res['settle_ms']:.0f} ms > {o['budget_settle_ms']} ms")
    if gaps:
        over.append(f"{len(gaps)} frame gap(s), worst {max(d for d, _ in gaps):.0f} ms")
    res["warnings"] = over
    return res


def _cell_still(a, b, cell, thr, w=W, h=H):
    cw, ch = w // GX, h // GY
    gx, gy = cell % GX, cell // GX
    s = 0
    for y in range(gy * ch, (gy + 1) * ch):
        o = y * w + gx * cw
        s += sum(abs(x - z) for x, z in zip(a.luma[o:o + cw], b.luma[o:o + cw]))
    return s / (cw * ch) <= thr


def analyse(frames, inputs, opts=None, w=W, h=H):
    """frames: [(t_ms, rgb)]; inputs: [{"t_ms": float, "label": str, "expect_change": bool?,
    "budget": {...}?}]. Returns {"segments": [...], "verdict": "pass"|"warn"|"fail"}."""
    sigs = [Sig(t, rgb, w, h) for t, rgb in frames]
    segs = []
    if not inputs:
        inputs = [{"t_ms": (sigs[0].t if sigs else 0) - 1, "label": "whole recording", "expect_change": False}]
    for i, inp in enumerate(inputs):
        t_end = inputs[i + 1]["t_ms"] if i + 1 < len(inputs) else None
        so = dict(opts or {})
        for k, v in (inp.get("budget") or {}).items():
            so["budget_" + k] = v
        seg = analyse_segment(sigs, inp["t_ms"], t_end, so, inp.get("label", f"input {i}"))
        if inp.get("expect_change") is False:
            seg["flags"] = [f for f in seg["flags"] if f["kind"] not in ("no_response", "no_frames")]
        segs.append(seg)
    errors = sum(1 for s in segs for f in s["flags"] if f["kind"] in ERRORS)
    warns = sum(len(s.get("warnings", [])) + sum(1 for f in s["flags"] if f["kind"] not in ERRORS) for s in segs)
    return {"frames": len(sigs), "segments": segs,
            "verdict": "fail" if errors else ("warn" if warns else "pass"),
            "errors": errors, "warnings": warns}
