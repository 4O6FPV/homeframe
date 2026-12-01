"""uiqa command line.

  python3 -m tools.uiqa run SCENARIO --target NAME [--targets FILE] [--out DIR]
      (a scenario with a "progress" block is a progress-smoothness run: tools/uiqa/progress.py)
  python3 -m tools.uiqa analyse RUN_DIR [--set key=value ...]
  python3 -m tools.uiqa import-trace TRACE.json --out DIR       (a Chrome trace with screenshots)
  python3 -m tools.uiqa frames DIR_OR_VIDEO --input-ms 300 [--fps 60 | --times t.json] --out DIR
  python3 -m tools.uiqa targets [--targets FILE]
"""
import argparse
import glob
import json
import os
import shutil
import sys
import time

from . import media, report, runner

DEFAULT_TARGETS = os.environ.get("UIQA_TARGETS", os.path.expanduser("~/.config/uiqa/targets.json"))


def _targets(path):
    if not os.path.exists(path):
        raise SystemExit(f"no targets file at {path} (copy tools/uiqa/targets.example.json there, or pass --targets)")
    return json.load(open(path))


def _opts(pairs):
    o = {}
    for p in pairs or []:
        k, v = p.split("=", 1)
        o[k] = float(v)
    return o


def _out(args, name):
    return args.out or os.path.join("uiqa-runs", f"{time.strftime('%Y%m%d-%H%M%S')}-{name}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="uiqa", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a scenario on a real device")
    r.add_argument("scenario")
    r.add_argument("--target", required=True)
    r.add_argument("--targets", default=DEFAULT_TARGETS)
    r.add_argument("--out")
    a = sub.add_parser("analyse", help="re-analyse a recorded run")
    a.add_argument("run_dir")
    a.add_argument("--set", action="append", help="analysis option, e.g. budget_settle_ms=700")
    t = sub.add_parser("import-trace", help="analyze a Chrome trace recorded with screenshots")
    t.add_argument("trace")
    t.add_argument("--out")
    t.add_argument("--set", action="append")
    f = sub.add_parser("frames", help="analyze a folder of images or a video")
    f.add_argument("source")
    f.add_argument("--input-ms", type=float, action="append", default=[], help="input time(s), ms from the first frame")
    g = f.add_mutually_exclusive_group()
    g.add_argument("--fps", type=float, help="frame rate of an image folder (default 60)")
    g.add_argument("--times", help="JSON list of frame times (ms)")
    f.add_argument("--out")
    f.add_argument("--set", action="append")
    tg = sub.add_parser("targets", help="list configured targets")
    tg.add_argument("--targets", default=DEFAULT_TARGETS)
    args = ap.parse_args(argv)

    if args.cmd == "targets":
        for name, t in _targets(args.targets).items():
            print(f"{name}: {t.get('surface')} {t.get('serial') or str(t.get('host', '')) + ':' + str(t.get('port', ''))}")
        return
    if args.cmd == "run":
        sc = runner.load(args.scenario)
        tgts = _targets(args.targets)
        if args.target not in tgts:
            raise SystemExit(f"unknown target {args.target}; have {', '.join(tgts)}")
        target = dict(tgts[args.target], name=args.target)
        out = _out(args, f"{sc.get('name', 'run')}-{args.target}")
        if sc.get("progress"):
            from . import progress
            res = progress.run(sc, target, out)
            print(progress.summary(res))
            sys.exit(0 if res.get("verdict") == "pass" else 1)
        res = runner.run(sc, target, out)
    elif args.cmd == "analyse":
        res = report.report(args.run_dir, _opts(args.set))
    elif args.cmd == "import-trace":
        from .panel import from_trace
        out = _out(args, os.path.splitext(os.path.basename(args.trace))[0])
        os.makedirs(out, exist_ok=True)
        capd = from_trace(json.load(open(args.trace)), out)
        json.dump(dict(capd, scenario="import", surface="chromium", status="ok", source=os.path.basename(args.trace)),
                  open(os.path.join(out, "run.json"), "w"), indent=1)
        res = report.report(out, _opts(args.set))
    elif args.cmd == "frames":
        out = _out(args, "frames")
        os.makedirs(out, exist_ok=True)
        if os.path.isdir(args.source):
            files = sorted(p for p in glob.glob(os.path.join(args.source, "*"))
                           if p.lower().endswith((".png", ".jpg", ".jpeg")))
            os.makedirs(os.path.join(out, "frames"), exist_ok=True)
            rel = []
            for k, p in enumerate(files):
                rel.append(f"frames/{k:05d}{os.path.splitext(p)[1].lower()}")
                shutil.copyfile(p, os.path.join(out, rel[-1]))
            times = json.load(open(args.times)) if args.times else [k * 1000 / (args.fps or 60) for k in range(len(files))]
            fr = {"kind": "images", "files": rel, "t_ms": times}
        else:
            shutil.copyfile(args.source, os.path.join(out, "rec" + os.path.splitext(args.source)[1]))
            times = json.load(open(args.times)) if args.times else [p * 1000 for p in media.video_pts(args.source)]
            fr = {"kind": "video", "file": "rec" + os.path.splitext(args.source)[1], "t_ms": times}
        inputs = [{"step": k, "label": f"input {k}", "t_ms": t} for k, t in enumerate(args.input_ms)]
        json.dump({"scenario": "frames", "status": "ok", "frames": fr, "inputs": inputs},
                  open(os.path.join(out, "run.json"), "w"), indent=1)
        res = report.report(out, _opts(args.set))
    print(report.summary(res))
    sys.exit(0 if res.get("verdict") in ("pass", "warn", "skipped") else 1)
