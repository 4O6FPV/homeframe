#!/usr/bin/env python3
"""What `scripts/ci.sh` may take from earlier green runs instead of running again.

    scripts/ci_reuse.py base --state DIR --head SHA --base SHA      (shell assignments)
    scripts/ci_reuse.py check-publish --state DIR [--ref REF]       (exit 0: full green)
    scripts/ci_reuse.py input-key STEP [--ref REF]                  (a step's inputs, hashed)

docs/CI.md, "Speed", says why. In short:

base: the nearest green tree. A run diffs against the requested base (the
  deployed build, or --base). If an earlier green record's commit is an
  ancestor of HEAD and the diff from it is smaller, the run diffs against that
  commit instead and records the coverage of both: its `base` stays the oldest
  commit whose changes are covered (homelab.sh's deploy gate reads it), and
  `diff_base` says what it diffed against. An identical tree diffs to nothing:
  only the always-run checks run (CI-GREEN in seconds, the earlier logs named).
  Sound for the same reason targeted selection is: a test no file of
  diff(green, HEAD) selects sees the same inputs it passed on.

  A record is a base only when it is: green on a clean tree; at most
  CI_REUSE_MAX_AGE_H hours old (72; floating images such as python:3.12-slim
  move, and the nightly full run, which never reuses, catches that drift); made
  by the same CI machinery (scripts/ci.sh, ci_select.py, this file, byte for byte);
  made with no coverage-reducing override (CI_UIQA_SET, UIQA_BOARDS,
  CI_VITEST_ARGS: its `overrides` field is empty); and covering at least what was
  asked: a full run, or its own `base` an ancestor of (or equal to) the requested base.

check-publish: the publish gate. Exit 0 when a full (`--full`), green, clean
  record without overrides exists for REF's tree (default HEAD); else say why
  and exit 1. publish-public.sh is to call `scripts/ci.sh --check-publish`.

input-key: the inputs of a content-addressed step (the UI crawl, the admin
  crawl, the demo site): a hash over `git ls-tree -r REF` of the paths the step
  reads, tests and docs left out. ci.sh skips the step when that key already
  passed (`$STATE/passed/<step>/<key>`), whichever branch or run passed it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: The CI machinery: a record made by other versions of these is never reused.
MACHINERY = ("scripts/ci.sh", "scripts/ci_select.py", "scripts/ci_reuse.py", "scripts/ci_flaky.py")
#: Environment overrides that make a run cover less than its plan says.
COVERAGE_OVERRIDES = ("CI_UIQA_SET", "UIQA_BOARDS", "CI_VITEST_ARGS")
MAX_AGE_H = 72
#: Records looked at, newest first.
SCAN = 400

# What each content-addressed step reads (git ls-tree paths), and what of that
# does not count (tests, snapshots, docs). The crawl's key also names its set.
_NOT_INPUTS = r"\.test\.(m?js|tsx?)$|testutil|/__snapshots__/|\.md$"
STEP_INPUTS: dict[str, tuple[tuple[str, ...], str]] = {
    "uiqa-crawl": (("frontend/src", "frontend/runtime", "frontend/crawl", "tools/uiqa/crawl",
                    "frontend/vite.crawl.config.mjs", "frontend/package-lock.json", "frontend/tools",
                    "scripts/uiqa-crawl.sh", "scripts/uiqa-harness.sh", "scripts/uiqa-webkit.sh"),
                   r"\.test\.m?js$|/__snapshots__/|\.md$"),
    "admin-crawl": (("frontend/admin", "frontend/runtime/css", "frontend/package-lock.json",
                     "backend/homeframe/api", "backend/homeframe/auth", "backend/homeframe/core/screen_status.py",
                     "backend/homeframe/panels/registry.py", "backend/requirements.lock", "tools/admincrawl",
                     "tools/uiqa/crawl/a11y.py", "scripts/admin-crawl.sh", "frontend/vite.admin.config.js",
                     "gallery", "tools/gallery/gallery_index.py"), _NOT_INPUTS),
    "demo-site": (("frontend/demo", "frontend/src", "frontend/runtime", "frontend/admin",
                   "frontend/vite.demo.config.js", "frontend/package.json", "frontend/package-lock.json",
                   "backend/homeframe/pictures/samples", "backend/homeframe/pages", "docs/brand", "tools/demo",
                   "scripts/demo-site.sh"), _NOT_INPUTS),
}


def git(*args: str, cwd: Path = ROOT, check: bool = True) -> str:
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and out.returncode:
        raise subprocess.CalledProcessError(out.returncode, args, out.stdout, out.stderr)
    return out.stdout.strip() if out.returncode == 0 else ""


def ok(*args: str, cwd: Path = ROOT) -> bool:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True).returncode == 0


def tree_of(ref: str, cwd: Path = ROOT) -> str:
    return git("rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}", cwd=cwd, check=False)


def machinery(ref: str, cwd: Path = ROOT) -> tuple[str, ...]:
    """The blob ids of the CI machinery at ref ("" where a file is missing)."""
    return tuple(git("rev-parse", "--verify", "--quiet", f"{ref}:{p}", cwd=cwd, check=False) for p in MACHINERY)


def input_key(step: str, ref: str = "HEAD", cwd: Path = ROOT, extra: str = "") -> str:
    paths, skip = STEP_INPUTS[step]
    listing = git("ls-tree", "-r", ref, "--", *paths, cwd=cwd)
    keep = "".join(line + "\n" for line in listing.splitlines() if not re.search(skip, line))
    return hashlib.sha256((extra + "\0" + keep).encode()).hexdigest()[:16]


def overrides_now(env: dict | None = None) -> dict:
    env = os.environ if env is None else env
    return {k: env[k] for k in COVERAGE_OVERRIDES if env.get(k)}


def load_records(state: Path) -> list[dict]:
    runs = state / "runs"
    files = sorted(runs.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:SCAN] if runs.is_dir() else []
    out = []
    for f in files:
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("sha"):
            rec["_path"] = str(f)
            out.append(rec)
    return out


def _age_hours(rec: dict, now: float) -> float:
    try:
        # tested_at: when the tests behind it last ran (a reused record keeps its source's).
        when = rec.get("tested_at") or rec.get("finished") or rec["started"]
        return (now - datetime.fromisoformat(when).timestamp()) / 3600
    except (KeyError, ValueError, TypeError):
        return float("inf")


def why_not(rec: dict, now: float, max_age_h: float, head_machinery: tuple[str, ...], cwd: Path) -> str:
    """Why a record cannot stand in for a run ("" when it can)."""
    if rec.get("result") != "green" or not rec.get("green_for_sha") or rec.get("dirty"):
        return "not green on a clean tree"
    if "overrides" not in rec:
        return "made before reuse existed"
    if rec["overrides"]:
        return f"made with {', '.join(sorted(rec['overrides']))}"
    if _age_hours(rec, now) > max_age_h:
        return f"older than {max_age_h:g} h"
    if not ok("cat-file", "-e", f"{rec['sha']}^{{commit}}", cwd=cwd):
        return "commit not here"
    if machinery(rec["sha"], cwd) != head_machinery:
        return "other CI machinery"
    return ""


def changed_between(a: str, b: str, cwd: Path) -> list[str]:
    return [p for p in git("diff", "--name-only", a, b, cwd=cwd).splitlines() if p]


def choose_base(state: Path, head: str, base: str, cwd: Path = ROOT, max_age_h: float = MAX_AGE_H,
                now: float | None = None) -> dict:
    """The diff base for a run of head that must cover changes since base."""
    now = time.time() if now is None else now
    head = git("rev-parse", head, cwd=cwd)
    base = git("rev-parse", base, cwd=cwd)
    head_tree = tree_of(head, cwd)
    want = changed_between(base, head, cwd)
    out = {"diff_base": base, "covers": base, "from": "", "same_tree": False, "logs": "",
           "why": f"{len(want)} file(s) changed since the requested base"}
    if base == head:
        return out
    head_mach = machinery(head, cwd)
    best: tuple[int, dict, list[str]] | None = None
    for rec in load_records(state):
        sha = rec["sha"]
        if why_not(rec, now, max_age_h, head_mach, cwd):
            continue
        same = tree_of(sha, cwd) == head_tree
        if not same and not ok("merge-base", "--is-ancestor", sha, head, cwd=cwd):
            continue
        # It must cover at least what was asked: all of its tree, or changes since a
        # commit no newer than the requested base.
        covers = rec.get("base") or ""
        if not rec.get("full") and not (covers and ok("merge-base", "--is-ancestor", covers, base, cwd=cwd)):
            continue
        files = [] if same else changed_between(sha, head, cwd)
        if best is None or len(files) < best[0]:
            best = (len(files), rec, files)
        if same:
            break
    if best is None or best[0] >= len(want):
        return out
    n, rec, _ = best
    same = n == 0 and tree_of(rec["sha"], cwd) == head_tree
    return {
        "diff_base": rec["sha"],
        "covers": base if rec.get("full") else rec["base"],
        "from": rec["sha"],
        "same_tree": same,
        "logs": rec.get("logs", ""),
        "why": (f"the same tree passed as {rec['sha'][:8]} ({'full' if rec.get('full') else 'deploy gate'}, "
                f"logs {rec.get('logs', '?')}): nothing to run again" if same else
                f"{n} file(s) changed since {rec['sha'][:8]}, green {rec.get('finished', '?')[:16]} "
                f"(instead of {len(want)} since the requested base)"),
    }


def check_publish(state: Path, ref: str = "HEAD", cwd: Path = ROOT) -> tuple[bool, str]:
    tree = tree_of(ref, cwd)
    if not tree:
        return False, f"{ref} is not a commit here"
    seen = ""
    for rec in load_records(state):
        if tree_of(rec["sha"], cwd) != tree:
            continue
        if not rec.get("full"):
            seen = seen or f"{rec['sha'][:8]} has this tree, but its run was not --full"
            continue
        if rec.get("result") != "green" or not rec.get("green_for_sha") or rec.get("dirty"):
            seen = f"{rec['sha'][:8]}'s --full run on this tree was {rec.get('result')}"
            continue
        if rec.get("overrides", None) != {}:
            seen = f"{rec['sha'][:8]}'s --full run had overrides ({rec.get('overrides', 'unknown')})"
            continue
        return True, (f"publish gate: full CI green for this tree ({rec['sha'][:8]}, "
                      f"{rec.get('finished', '?')[:16]}, logs {rec.get('logs', '?')})")
    return False, ("publish gate: no full CI green for this tree"
                   + (f" ({seen})" if seen else "") + ": run scripts/ci.sh --full, or wait for the nightly run")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("base")
    b.add_argument("--state", required=True)
    b.add_argument("--head", default="HEAD")
    b.add_argument("--base", required=True)
    b.add_argument("--max-age-h", type=float, default=float(os.environ.get("CI_REUSE_MAX_AGE_H", MAX_AGE_H)))
    p = sub.add_parser("check-publish")
    p.add_argument("--state", required=True)
    p.add_argument("--ref", default="HEAD")
    k = sub.add_parser("input-key")
    k.add_argument("step", choices=sorted(STEP_INPUTS))
    k.add_argument("--ref", default="HEAD")
    k.add_argument("--extra", default="")
    args = ap.parse_args()
    cwd = Path.cwd()
    if args.cmd == "base":
        got = choose_base(Path(args.state), args.head, args.base, cwd, args.max_age_h)
        for key, value in got.items():
            v = "1" if value is True else ("" if value is False else str(value))
            print(f"REUSE_{key.upper()}={shlex.quote(v)}")
        return 0
    if args.cmd == "check-publish":
        good, msg = check_publish(Path(args.state), args.ref, cwd)
        print(msg)
        return 0 if good else 1
    print(input_key(args.step, args.ref, cwd, args.extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
