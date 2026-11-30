"""A recorded run (run.json + frames) -> result.json + contact sheet."""
import json
import os

from . import analyse as A
from . import media

TW, TH = 320, 180
MAX_TILES = 10


def _source(run_dir, fr):
    if fr["kind"] == "video":
        return os.path.join(run_dir, fr["file"])
    return [os.path.join(run_dir, f) for f in fr["files"]]


def _pick(seg, max_tiles=MAX_TILES):
    lo, hi = seg["frames"][0], seg["frames"][-1]
    must = {lo, hi}
    for key in ("first_change_frame", "settle_frame"):
        if seg.get(key) is not None:
            must.add(seg[key])
    for f in seg["flags"]:
        if "frame" in f:
            must.add(f["frame"])
            must.add(max(lo, f["frame"] - 1))
            must.add(min(hi, f["frame"] + 1))
    must = sorted(k for k in must if lo <= k <= hi)
    if len(must) > max_tiles:          # keep flagged ones first
        flagged = sorted({f["frame"] for f in seg["flags"] if "frame" in f})
        must = sorted(set(flagged[:max_tiles - 2]) | {lo, hi})
    end = seg.get("settle_frame", hi)
    pool = [k for k in range(lo, min(hi, end + 2) + 1) if k not in must]
    room = max_tiles - len(must)
    if room > 0 and pool:
        step = len(pool) / room
        must = sorted(set(must) | {pool[int(i * step)] for i in range(min(room, len(pool)))})
    return must


def report(run_dir, opts=None, sheet=True):
    run = json.load(open(os.path.join(run_dir, "run.json")))
    fr = run.get("frames")
    if not fr or not fr.get("t_ms"):
        result = {"verdict": "skipped" if run.get("status") == "skipped" else "no_frames", "status": run.get("status"),
                  "expects": run.get("expects", []), "segments": []}
        json.dump(result, open(os.path.join(run_dir, "result.json"), "w"), indent=1)
        return result
    src = _source(run_dir, fr)
    small = media.decode(src, A.W, A.H)
    times = fr["t_ms"]
    n = min(len(small), len(times))
    if len(small) != len(times):
        run.setdefault("notes", []).append(f"decoded {len(small)} frames, {len(times)} timestamps; used {n}")
    frames = list(zip(times[:n], small[:n]))
    o = dict(run.get("analysis") or {})
    o.update(opts or {})
    result = A.analyse(frames, run.get("inputs", []), o)
    result["status"] = run.get("status", "ok")
    result["expects"] = run.get("expects", [])
    if any(not e.get("ok", True) for e in result["expects"]):
        result["verdict"] = "fail"
    result["notes"] = run.get("notes", [])
    long_tasks = run.get("long_tasks", [])
    for seg in result["segments"]:
        lo = seg["input_ms"]
        hi = lo + max(seg.get("settle_ms") or 0, 300)
        seg["long_tasks"] = [t for t in long_tasks if t["t_ms"] < hi and t["t_ms"] + t["dur_ms"] > lo - 100]
        seg["frame_t_ms"] = {str(k): round(times[k] - lo, 1) for k in (seg["frames"][0], seg["frames"][-1])}
    result["long_tasks"] = long_tasks
    if sheet and frames:
        picks = [_pick(s) for s in result["segments"]]
        allk = sorted({k for p in picks for k in p})
        thumbs = dict(zip(allk, media.decode(src, TW, TH, indices=allk, letterbox=True)))
        rows = []
        for seg, p in zip(result["segments"], picks):
            flagk = {f["frame"] for f in seg["flags"] if "frame" in f}
            fc = seg.get("first_change_ms")
            title = (f"{seg['label']}  first change {'-' if fc is None else f'{fc:.0f} ms'}"
                     f"  settle {seg.get('settle_ms', 0) or 0:.0f} ms"
                     f"  {' '.join(sorted({f['kind'] for f in seg['flags']})) or 'clean'}")
            if seg.get("long_tasks"):
                title += f"  long tasks {len(seg['long_tasks'])}"
            tiles = []
            for k in p:
                if k not in thumbs:
                    continue
                mark = []
                if k == seg["frames"][0]:
                    mark.append("base")
                if k == seg.get("first_change_frame"):
                    mark.append("first")
                if k == seg.get("settle_frame"):
                    mark.append("settled")
                mark += [f["kind"] for f in seg["flags"] if f.get("frame") == k]
                tiles.append({"rgb": thumbs[k], "flag": k in flagk,
                              "caption": f"#{k} {times[k] - seg['input_ms']:+.0f} ms {' '.join(mark)}"})
            rows.append({"title": title, "flagged": any(f["kind"] in A.ERRORS for f in seg["flags"]), "tiles": tiles})
        result["sheet"] = media.contact_sheet(rows, os.path.join(run_dir, "sheet.jpg"), TW, TH)
    json.dump(result, open(os.path.join(run_dir, "result.json"), "w"), indent=1)
    return result


def summary(result):
    lines = [f"verdict: {result['verdict']}  ({result.get('frames', 0)} frames, "
             f"{result.get('errors', 0)} errors, {result.get('warnings', 0)} warnings)"]
    for e in result.get("expects", []):
        lines.append(f"  expect {e.get('what')}: {'ok' if e.get('ok') else 'FAILED'} {e.get('detail', '')}")
    for s in result.get("segments", []):
        fc = s.get("first_change_ms")
        lines.append(f"  {s['label']}: first change {'-' if fc is None else f'{fc:.0f} ms'}, "
                     f"settle {s.get('settle_ms') or 0:.0f} ms, moving frames {s.get('moving_frames', 0)}, "
                     f"worst interval {s.get('worst_interval_ms', 0):.0f} ms, dup {len(s.get('duplicates', []))}, "
                     f"worst step {s.get('worst_step_pct', 0):.0f}%, tint {s.get('worst_tint', 0)}")
        for f in s["flags"]:
            lines.append(f"    ! {f['kind']}: {json.dumps({k: v for k, v in f.items() if k != 'kind'})}")
        for w in s.get("warnings", []):
            lines.append(f"    ~ {w}")
        for t in s.get("long_tasks", []):
            lines.append(f"    long task {t['dur_ms']:.0f} ms at {t['t_ms'] - s['input_ms']:+.0f} ms")
    if result.get("sheet"):
        lines.append(f"contact sheet: {result['sheet']}")
    return "\n".join(lines)
