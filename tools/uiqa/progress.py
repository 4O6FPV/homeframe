"""Progress smoothness: does a playing progress bar move steadily with the track?

A progress bar is judged on where its fill's edge is, frame by frame, for a
stretch of playing (default 10 s). Nothing is pressed.

- **Panels (Chromium):** the edge is read from the DOM on every animation frame
  (the fill's right edge relative to its track, `getBoundingClientRect`, which
  includes a running transition or animation's current value). The first of
  `selectors` that is on screen is the bar.
- **TVs (Android):** `screenrecord`, then in every frame the edge of the bright
  fill inside `crop` (x, y, w, h in recording pixels): the last column brighter
  than half way between the track and the fill, to a fraction of a pixel.

Flags (each an error: the bar is not moving with the music):

| flag | means |
|---|---|
| `backward` | the edge moved back by more than `backward_px` (a track change or a seek, a move of more than `reset_frac` of the bar, splits the run instead) |
| `jump` | it moved forward by more than `jump_factor` x what the elapsed time explains (and by `jump_slack_px` more) |
| `stall` | it stood still longer than `stall_min_ms` *and* than the time the track takes to cross `stall_px` |
| `uneven` | over a `window_ms` window it covered less or more than (1 +- `uneven_frac`) x what the music did: a bar that speeds up and slows down (each push restarting a glide) |

The expected rate is the bar's width over the track's duration when that is
known, else a robust fit of the whole run. `jitter_p95_ms` is the 95th
percentile of how far the edge is from that straight line, in ms of music.
"""
import json
import os
import time

from . import media

DEFAULTS = {
    "seconds": 10.0,
    "backward_px": 0.75,
    "jump_factor": 2.0,
    "jump_slack_px": 1.5,
    "stall_px": 2.0,
    "stall_min_ms": 250.0,
    "reset_frac": 0.25,
    "move_px": 0.2,
    "window_ms": 1000.0,
    "uneven_frac": 0.25,
}

SAMPLER = """(async (sels, ms) => {
  const pick = () => {
    for (const sel of sels) {
      for (const el of document.querySelectorAll(sel)) {
        const r = el.getBoundingClientRect();
        if (r.height > 0 && el.offsetParent !== null) return [sel, el];
      }
    }
    return [null, null];
  };
  const [sel, el] = pick();
  if (!el) return { selector: null, samples: [] };
  const rail = el.parentElement;
  const out = [];
  const t0 = performance.now();
  return await new Promise((resolve) => {
    const step = (t) => {
      const f = el.getBoundingClientRect();
      const r = rail.getBoundingClientRect();
      out.push([t, f.right - r.left, r.width]);
      if (t - t0 < ms) requestAnimationFrame(step); else resolve({ selector: sel, samples: out,
        epoch_ms: performance.timeOrigin });
    };
    requestAnimationFrame(step);
  });
})(%s, %d)"""


def _segments(samples, width, reset_frac):
    """Split where the bar moved more than `reset_frac` of its width in one frame (a new
    track, a seek): each piece is judged on its own."""
    out, cur = [], []
    for s in samples:
        if cur and width and abs(s[1] - cur[-1][1]) > reset_frac * width:
            out.append(cur)
            cur = []
        cur.append(s)
    if cur:
        out.append(cur)
    return out


def _fit_rate(samples):
    """px per ms: the median slope between samples at least 2 s apart (or the end-to-end
    slope of a shorter run). Robust to a few jumps."""
    if len(samples) < 2:
        return 0.0
    slopes = []
    j = 0
    for i in range(len(samples)):
        while j < len(samples) and samples[j][0] - samples[i][0] < 2000:
            j += 1
        if j >= len(samples):
            break
        slopes.append((samples[j][1] - samples[i][1]) / (samples[j][0] - samples[i][0]))
    if not slopes:
        dt = samples[-1][0] - samples[0][0]
        return (samples[-1][1] - samples[0][1]) / dt if dt > 0 else 0.0
    slopes.sort()
    return slopes[len(slopes) // 2]


def analyse(samples, width=None, duration_s=None, opts=None):
    """samples: [(t_ms, edge_px)] in time order. Returns the judgement (a dict)."""
    o = dict(DEFAULTS)
    o.update(opts or {})
    samples = [(float(t), float(x)) for t, x in samples if x is not None]
    width = width or (max((x for _, x in samples), default=0) or 1.0)
    flags = []
    pieces = _segments(samples, width, o["reset_frac"])
    rates = []
    jitter = []
    longest_still = 0.0
    worst_jump = 0.0
    worst_back = 0.0
    for piece in pieces:
        if len(piece) < 2:
            continue
        rate = (width / (duration_s * 1000.0)) if duration_s else _fit_rate(piece)   # px per ms
        rates.append(rate)
        t0 = piece[0][0]
        # the line: the least-squares intercept for the fixed rate
        icpt = sum(x - rate * (t - t0) for t, x in piece) / len(piece)
        if rate > 0:
            jitter += [abs(x - (icpt + rate * (t - t0))) / rate for t, x in piece]
        still_since, still_x = piece[0]
        allowed_still = max(o["stall_min_ms"], (o["stall_px"] / rate) if rate > 0 else float("inf"))
        for (ta, xa), (tb, xb) in zip(piece, piece[1:]):
            dt, dx = tb - ta, xb - xa
            expected = rate * dt
            if dx < -o["backward_px"]:
                flags.append({"kind": "backward", "t_ms": round(tb - samples[0][0], 1), "px": round(dx, 2)})
                worst_back = min(worst_back, dx)
            elif dx > max(o["jump_factor"] * expected, expected + o["jump_slack_px"]):
                flags.append({"kind": "jump", "t_ms": round(tb - samples[0][0], 1), "px": round(dx, 2),
                              "expected_px": round(expected, 2), "dt_ms": round(dt, 1)})
                worst_jump = max(worst_jump, dx - expected)
            if abs(xb - still_x) > o["move_px"]:
                still = tb - still_since
                # screenrecord writes a frame only when the screen changes: the time to
                # this frame was still too
                longest_still = max(longest_still, still)
                if still > allowed_still and rate > 0:
                    flags.append({"kind": "stall", "t_ms": round(still_since - samples[0][0], 1),
                                  "ms": round(still, 1), "allowed_ms": round(allowed_still, 1)})
                still_since, still_x = tb, xb
        if rate > 0:
            j = 0
            worst = None
            for i in range(len(piece)):
                while j < len(piece) and piece[j][0] - piece[i][0] < o["window_ms"]:
                    j += 1
                if j >= len(piece):
                    break
                dt = piece[j][0] - piece[i][0]
                expected = rate * dt
                if expected < 2 * o["move_px"]:
                    continue
                ratio = (piece[j][1] - piece[i][1]) / expected
                if abs(ratio - 1) > o["uneven_frac"] and (worst is None or abs(ratio - 1) > abs(worst[1] - 1)):
                    worst = (piece[i][0], ratio)
                if worst is not None and (piece[i][0] - worst[0] > o["window_ms"] or i == len(piece) - 1):
                    flags.append({"kind": "uneven", "t_ms": round(worst[0] - samples[0][0], 1),
                                  "speed": round(worst[1], 2)})
                    worst = None
            if worst is not None:
                flags.append({"kind": "uneven", "t_ms": round(worst[0] - samples[0][0], 1), "speed": round(worst[1], 2)})
        tail = piece[-1][0] - still_since
        longest_still = max(longest_still, tail)
        if tail > allowed_still and rate > 0:
            flags.append({"kind": "stall", "t_ms": round(still_since - samples[0][0], 1), "ms": round(tail, 1),
                          "allowed_ms": round(allowed_still, 1), "open": True})
    jitter.sort()
    p95 = jitter[min(len(jitter) - 1, int(0.95 * len(jitter)))] if jitter else 0.0
    counts = {k: sum(1 for f in flags if f["kind"] == k) for k in ("backward", "jump", "stall", "uneven")}
    span = (samples[-1][0] - samples[0][0]) if len(samples) > 1 else 0.0
    rate = sorted(rates)[len(rates) // 2] if rates else 0.0
    return {
        "verdict": "fail" if flags else ("pass" if samples else "no_samples"),
        "samples": len(samples),
        "span_ms": round(span, 1),
        "width_px": round(width, 1),
        "rate_px_per_s": round(rate * 1000, 3),
        "pieces": len(pieces),
        "counts": counts,
        "longest_still_ms": round(longest_still, 1),
        "worst_jump_px": round(worst_jump, 2),
        "worst_backward_px": round(worst_back, 2),
        "jitter_p95_ms": round(p95, 1),
        "flags": flags,
    }


# --- capture ------------------------------------------------------------------------


def edges_from_video(path, crop, t_ms):
    """The fill's edge in every frame of a recording: (t_ms, px) inside `crop`."""
    x, y, w, h = crop
    raw = media._run([media.ffmpeg(), "-v", "error", "-nostdin", "-i", path, "-vf", f"crop={w}:{h}:{x}:{y}",
                      "-fps_mode", "passthrough", "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-"])
    n = w * h
    frames = [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]
    cols = []
    for f in frames:
        cols.append([sum(f[r * w + c] for r in range(h)) / h for c in range(w)])
    flat = sorted(v for col in cols for v in col)
    if not flat:
        return [], w
    lo = flat[int(0.05 * (len(flat) - 1))]
    hi = flat[int(0.95 * (len(flat) - 1))]
    mid = (lo + hi) / 2
    out = []
    for t, col in zip(t_ms, cols):
        last = -1
        for c, v in enumerate(col):
            if v > mid:
                last = c
        if last < 0:
            out.append((t, 0.0))
            continue
        frac = 0.0
        if last + 1 < w and hi > lo:
            frac = max(0.0, min(1.0, (col[last + 1] - lo) / (hi - lo)))
        out.append((t, last + 0.5 + frac))
    return out, w


def capture_panel(target, sc, out_dir):
    from .cdp import Conn, pages, pick
    host, port = target.get("host", "127.0.0.1"), int(target.get("port", 9222))
    page = pick(pages(host, port), target.get("page_match", ""))
    c = Conn(page["webSocketDebuggerUrl"], host, port)
    p = sc["progress"]
    ms = int(1000 * p.get("seconds", DEFAULTS["seconds"]))
    shots = []
    try:
        shots.append(c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 70}).get("data"))
        got = c.evaluate(SAMPLER % (json.dumps(p.get("selectors") or [".hd-mm__fill"]), ms), timeout=ms / 1000 + 30)
        shots.append(c.call("Page.captureScreenshot", {"format": "jpeg", "quality": 70}).get("data"))
        info = c.evaluate(p["duration_js"]) if p.get("duration_js") else None
    finally:
        c.close()
    import base64
    files = []
    for k, data in enumerate(s for s in shots if s):
        files.append(os.path.join(out_dir, f"shot{k}.jpg"))
        open(files[-1], "wb").write(base64.b64decode(data))
    samples = [(t, x) for t, x, _w in got.get("samples", [])]
    width = max((wd for _t, _x, wd in got.get("samples", [])), default=None)
    return {"selector": got.get("selector"), "samples": samples, "width": width,
            "duration_s": info if isinstance(info, (int, float)) and info > 0 else None, "images": files}


def capture_tv(target, sc, out_dir):
    from .android import Device
    p = sc["progress"]
    cap = sc.get("capture") or {}
    dev = Device(target, "screenrecord", cap.get("size"))
    if p.get("open"):
        dev.sh(p["open"])
        time.sleep(p.get("open_wait_s", 3))
    try:
        dev.start()
        time.sleep(p.get("seconds", DEFAULTS["seconds"]))
        local = dev.stop(out_dir)
    finally:
        if p.get("restore"):
            dev.sh(p["restore"])
    times = media.android_frame_times(local)
    pts = [t * 1000 for t in media.video_pts(local)]
    t_ms = times if times and len(times) >= len(pts) else pts
    samples, width = edges_from_video(local, p["crop"], t_ms)
    k = len(t_ms)
    picks = sorted({0, k // 2, max(0, k - 1)}) if k else []
    return {"samples": samples, "width": width, "duration_s": p.get("duration_s"),
            "video": local, "frame_picks": picks, "clock": "device" if t_ms is times else "pts"}


# --- the sheet ----------------------------------------------------------------------


def plot(samples, result, w=640, h=360):
    """Edge position over time as an RGB image: the samples white, the expected line
    grey, flagged frames red."""
    img = bytearray(b"\x16\x16\x1a" * (w * h))

    def dot(x, y, c, r=1):
        for yy in range(int(y) - r, int(y) + r + 1):
            for xx in range(int(x) - r, int(x) + r + 1):
                if 0 <= xx < w and 0 <= yy < h:
                    o = (yy * w + xx) * 3
                    img[o:o + 3] = c
    if len(samples) < 2:
        return bytes(img)
    t0, t1 = samples[0][0], samples[-1][0]
    xs = [x for _, x in samples]
    lo, hi = min(xs), max(xs)
    if hi - lo < 1:
        hi = lo + 1
    pad = 12

    def at(t, x):
        return pad + (t - t0) / max(1.0, t1 - t0) * (w - 2 * pad), h - pad - (x - lo) / (hi - lo) * (h - 2 * pad)
    rate = result.get("rate_px_per_s", 0) / 1000
    if rate:
        icpt = sum(x - rate * (t - t0) for t, x in samples) / len(samples)
        for k in range(200):
            t = t0 + (t1 - t0) * k / 199
            dot(*at(t, icpt + rate * (t - t0)), b"\x60\x60\x68", 0)
    for t, x in samples:
        dot(*at(t, x), b"\xf0\xf0\xf0", 1)
    for f in result.get("flags", []):
        t = t0 + f["t_ms"]
        near = min(samples, key=lambda s: abs(s[0] - t))
        dot(*at(*near), b"\xe0\x30\x30", 3)
    return bytes(img)


def run(sc, target, out_dir, log=print):
    os.makedirs(out_dir, exist_ok=True)
    surface = sc["surface"]
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    got = capture_panel(target, sc, out_dir) if surface == "chromium" else capture_tv(target, sc, out_dir)
    opts = dict(sc.get("analysis") or {})
    result = analyse(got["samples"], got.get("width"), got.get("duration_s"), opts)
    result.update(scenario=sc.get("name"), surface=surface, target=target.get("name"), started=started,
                  selector=got.get("selector"))
    json.dump({"samples": [[round(t, 2), round(x, 3)] for t, x in got["samples"]], "width": got.get("width")},
              open(os.path.join(out_dir, "samples.json"), "w"))
    TW, TH = 640, 360
    tiles = [{"rgb": plot(got["samples"], result, TW, TH),
              "caption": f"edge px over {result['span_ms'] / 1000:.1f} s", "flag": bool(result["flags"])}]
    if got.get("images"):
        for k, rgb in enumerate(media.decode(got["images"], TW, TH, letterbox=True)):
            tiles.append({"rgb": rgb, "caption": ["start", "end"][min(k, 1)]})
    elif got.get("video") and got.get("frame_picks"):
        for k, rgb in zip(got["frame_picks"], media.decode(got["video"], TW, TH, indices=got["frame_picks"],
                                                           letterbox=True)):
            tiles.append({"rgb": rgb, "caption": f"frame {k}"})
    c = result["counts"]
    title = (f"{sc.get('name')} on {target.get('name')}: {result['verdict']}  backward {c['backward']}  "
             f"jump {c['jump']}  stall {c['stall']}  uneven {c['uneven']}  longest still {result['longest_still_ms']:.0f} ms  "
             f"jitter p95 {result['jitter_p95_ms']:.0f} ms")
    result["sheet"] = media.contact_sheet([{"title": title, "flagged": bool(result["flags"]), "tiles": tiles}],
                                          os.path.join(out_dir, "sheet.jpg"), TW, TH)
    json.dump(result, open(os.path.join(out_dir, "result.json"), "w"), indent=1)
    return result


def summary(result):
    c = result.get("counts", {})
    lines = [f"verdict: {result.get('verdict')}  ({result.get('samples', 0)} samples over "
             f"{result.get('span_ms', 0) / 1000:.1f} s, {result.get('rate_px_per_s', 0):.2f} px/s)",
             f"  backward {c.get('backward', 0)}  jump {c.get('jump', 0)}  stall {c.get('stall', 0)}  "
             f"uneven {c.get('uneven', 0)}  "
             f"longest still {result.get('longest_still_ms', 0):.0f} ms  worst jump {result.get('worst_jump_px', 0)} px  "
             f"jitter p95 {result.get('jitter_p95_ms', 0):.0f} ms"]
    if result.get("sheet"):
        lines.append(f"contact sheet: {result['sheet']}")
    return "\n".join(lines)

