#!/usr/bin/env python3
"""What `scripts/ci.sh` may take from earlier green runs instead of running again.

    scripts/ci_reuse.py base --state DIR --head SHA --base SHA      (shell assignments)
    scripts/ci_reuse.py check-publish --state DIR [--ref REF]       (exit 0: full green)
    scripts/ci_reuse.py input-key STEP [--ref REF]                  (a step's inputs, hashed)
    scripts/ci_reuse.py steps --state DIR --head SHA --covers SHA --planned "a b"   (per-step credit)
    scripts/ci_reuse.py capture-stamp --state DIR      (scripts/demo-capture.sh: this tree gave this capture)
    scripts/ci_reuse.py capture-check --state DIR      (exit 0: the committed capture is this tree's own)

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
  move, and the weekly full run, which never reuses, catches that drift); made
  by the same CI machinery (scripts/ci.sh, ci_select.py, this file, byte for byte);
  made with no coverage-reducing override (CI_UIQA_SET, UIQA_BOARDS,
  CI_VITEST_ARGS: its `overrides` field is empty); and covering at least what was
  asked: a full run, or its own `base` an ancestor of (or equal to) the requested base.

check-publish: the publish gate. Exit 0 when a full (`--full`), green, clean
  record without overrides exists for REF's tree (default HEAD); else say why
  and exit 1. publish-public.sh is to call `scripts/ci.sh --check-publish`.

steps: credit for a step that ran green in ANY earlier run, red or green
  overall (docs/CI.md, "Credit for green steps"). A red run used to give
  nothing: one red crawl, a one-file fix, and every suite ran again. Now each
  step the plan names is looked up in the earlier records: where it ran green
  (ok or flaky) on a tree T, and the diff from T to HEAD, put through the same
  selection as any diff (scripts/ci_select.py, then ci.sh's own step list:
  `ci.sh --steps-of`), would not run that step, the step is not run again:
  its record says "reused" with T and when. The reasoning is the nearest green
  tree's, one step at a time: what diff(T, HEAD) does not select sees the inputs
  it passed on. A record gives credit only when it is: of a clean tree (a dirty
  one never earns credit), a deploy-gate or full run (not --fast, --preflight,
  --crawl-only), without a coverage-reducing override, at most
  CI_REUSE_MAX_AGE_H hours old, made by the same CI machinery, of a commit
  that is an ancestor of HEAD (or the same tree), and covering at least what is
  asked (full, or its `base` no newer than this run's). A diff that touches
  anything under scripts/ gives no credit at all (a step's own harness lives
  there, and no selection rule names it). A step whose newest run on this line
  of commits was red is not taken from an older green. Never reused: the always-run checks
  (seconds), npm-deps, and the three content-addressed steps (their input keys
  are their credit). `--full`, `--no-reuse` and a dirty tree use none.
  What the tree does not hold (a floating container image, the runner's own
  tools) is not an input here: the weekly full run, which reuses nothing, is
  what sees those.

--fast (base, steps): a `scripts/ci.sh --fast` run builds on --fast runs too:
  a green --fast record can be its diff base, and the green steps of a --fast
  run (red or green) give it credit, by the same rules. Never the other way: a
  --fast step ran fewer tests than the deploy gate's, so no deploy-gate or
  full run takes anything from a --fast record.

capture-stamp, capture-check: the demo drift step captures the demo house
  afresh from the tree and compares it with the committed capture. When the
  committed capture was itself captured from this very tree (the release
  chain runs scripts/demo-capture.sh and commits the fixtures just before its
  run), that is the same capture twice, about 220 s. demo-capture.sh writes
  `$STATE/captured/<inputs>`: inputs is every tracked file but the fixtures
  (`git ls-tree -r HEAD`, only with no change outside the fixtures) and the
  demo clock; the stamp holds the hash of the fixtures it wrote. ci.sh leaves
  demo-drift out when the tree's stamp names the committed fixtures and is at
  most CI_REUSE_MAX_AGE_H old (the record: reused, by "fresh capture"). Not
  with --full, CI_REUSE=0 or a dirty tree.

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
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: The CI machinery: a record made by other versions of these is never reused.
MACHINERY = ("scripts/ci.sh", "scripts/ci_select.py", "scripts/ci_reuse.py", "scripts/ci_flaky.py",
             "scripts/ci_report.py")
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
                     # The board names and notes in the small-touchscreen picker are admin copy.
                     "backend/homeframe/esp/boards.py",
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


def touches(step: str, files: list[str]) -> list[str]:
    """The files of a diff that are the step's inputs (by STEP_INPUTS: under one
    of its paths, not a test or a doc): an uncommitted change to them is not in
    the input key, which reads HEAD, so ci.sh runs the step for it."""
    paths, skip = STEP_INPUTS[step]
    return [f for f in files if f and any(f == p or f.startswith(p.rstrip("/") + "/") for p in paths)
            and not re.search(skip, f)]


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


def why_not(rec: dict, now: float, max_age_h: float, head_machinery: tuple[str, ...], cwd: Path,
            fast: bool = False) -> str:
    """Why a record cannot stand in for a run ("" when it can). fast: for a
    --fast run, which a green --fast run can stand in for too (never the
    other way: a --fast record is not green_for_sha)."""
    green = rec.get("result") == "green" and not rec.get("dirty") and (
        rec.get("green_for_sha") or (fast and rec.get("fast") and not rec.get("preflight") and not rec.get("crawl_only")))
    if not green:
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
                now: float | None = None, fast: bool = False) -> dict:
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
        if why_not(rec, now, max_age_h, head_mach, cwd, fast):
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
        "why": (f"the same tree passed as {rec['sha'][:8]} "
                f"({'full' if rec.get('full') else 'fast' if rec.get('fast') else 'deploy gate'}, "
                f"logs {rec.get('logs', '?')}): nothing to run again" if same else
                f"{n} file(s) changed since {rec['sha'][:8]}, green {rec.get('finished', '?')[:16]} "
                f"(instead of {len(want)} since the requested base)"),
    }


FIXTURES = "frontend/demo/fixtures"


def capture_keys(cwd: Path = ROOT, clock: str = "") -> tuple[str, str] | None:
    """(inputs, fixtures): the tree a demo capture reads (every tracked file but
    the fixtures, and the demo clock), and the fixtures on disk. None when the
    tree has a change outside the fixtures: then it is not HEAD's tree."""
    status = subprocess.run(["git", "status", "--porcelain", "--", ".", f":(exclude){FIXTURES}"],
                            cwd=cwd, capture_output=True, text=True)
    if status.returncode or status.stdout.strip():
        return None
    listing = git("ls-tree", "-r", "HEAD", cwd=cwd)
    keep = "".join(line + "\n" for line in listing.splitlines() if not line.split("\t", 1)[-1].startswith(FIXTURES + "/"))
    inputs = hashlib.sha256((clock + "\0" + keep).encode()).hexdigest()[:16]
    h = hashlib.sha256()
    root = cwd / FIXTURES
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return inputs, h.hexdigest()[:16]


def capture_stamp(state: Path, cwd: Path = ROOT, clock: str = "") -> str:
    keys = capture_keys(cwd, clock)
    if keys is None:
        return ""
    d = state / "captured"
    d.mkdir(parents=True, exist_ok=True)
    when = datetime.now().astimezone().isoformat(timespec="seconds")
    (d / keys[0]).write_text(f"{keys[1]} {when} {git('rev-parse', 'HEAD', cwd=cwd)}\n")
    return keys[0]


def capture_check(state: Path, cwd: Path = ROOT, clock: str = "", max_age_h: float = MAX_AGE_H,
                  now: float | None = None) -> tuple[str, str] | None:
    """(sha, when) of the capture that wrote the committed fixtures from this tree, or None."""
    now = time.time() if now is None else now
    keys = capture_keys(cwd, clock)
    if keys is None:
        return None
    try:
        fixtures, when, sha = (state / "captured" / keys[0]).read_text().split()[:3]
        age = (now - datetime.fromisoformat(when).timestamp()) / 3600
    except (OSError, ValueError):
        return None
    if fixtures != keys[1] or age > max_age_h or age < 0:
        return None
    return sha, when


#: Steps that never take per-step credit: the always-run checks read the diff
#: itself (and take seconds), npm-deps only prepares, the content-addressed
#: three have their input keys ($STATE/passed), `runner` is the host failing.
NEVER_REUSED = frozenset({"check-private", "us-spelling", "owner-files", "changelog", "secrets", "npm-deps",
                          "uiqa-crawl", "admin-crawl", "demo-site", "runner"})
#: A step counts as green where it ran (a record's "reused" is not a source:
#: the run it came from is, so a step's age is always its own run's).
RAN_GREEN = ("ok", "flaky")
#: What the deploy gate takes for a planned step: ran green here, or reused.
GATE_OK = ("ok", "flaky", "reused")
#: Distinct trees whose diff to HEAD is put through the selection, at most.
CREDIT_TREES = 6
#: No selection rule names a step's own harness (scripts/test-ha-integration.sh,
#: scripts/us_spelling.py...): a diff that touches scripts/ gives no credit.
HARNESS_PREFIX = "scripts/"


def steps_selected_by(files: list[str], cwd: Path = ROOT, fast: bool = False) -> set[str]:
    """The steps a diff of these files runs: scripts/ci_select.py's plan, then
    ci.sh's own run_steps over it (`ci.sh --steps-of`), so there is one list of
    steps and one set of rules. The content-addressed steps are left out (their
    input keys decide them)."""
    plan = subprocess.run([sys.executable, str(cwd / "scripts/ci_select.py"), "--format", "sh", "--root", str(cwd),
                           *(["--fast"] if fast else [])],
                          input="".join(f + "\n" for f in files), capture_output=True, text=True, check=True).stdout
    plan += "\nCI_UIQA_MODE=none\nCI_ADMIN_CRAWL=0\nCI_DEMO_SITE=0\nPREFLIGHT=0\nFULL=0\n"
    fd, path = tempfile.mkstemp(prefix="ci-steps-of.")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(plan)
        out = subprocess.run(["bash", str(cwd / "scripts/ci.sh"), "--steps-of", path], cwd=cwd,
                             capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(path)
    return {line.strip() for line in out.splitlines() if line.strip()}


def why_no_credit(rec: dict, now: float, max_age_h: float, head_machinery: tuple[str, ...], cwd: Path,
                  fast: bool = False) -> str:
    """Why a record's green steps give no credit ("" when they do). Unlike
    why_not, the run may be red: its green steps still ran green. fast: for a
    --fast run, which takes a --fast run's green steps too (a deploy-gate run
    never does: a --fast step ran fewer tests than the gate's)."""
    if rec.get("dirty"):
        return "a dirty tree"
    if rec.get("preflight") or rec.get("crawl_only") or (rec.get("fast") and not fast):
        return "not a deploy-gate or full run"
    if rec.get("overrides", None) != {}:
        return "made with an override, or before reuse existed"
    try:
        age = (now - datetime.fromisoformat(rec.get("finished") or rec["started"]).timestamp()) / 3600
    except (KeyError, ValueError, TypeError):
        return "no time"
    if age > max_age_h:
        return f"older than {max_age_h:g} h"
    if not ok("cat-file", "-e", f"{rec['sha']}^{{commit}}", cwd=cwd):
        return "commit not here"
    if machinery(rec["sha"], cwd) != head_machinery:
        return "other CI machinery"
    return ""


def step_credit(state: Path, head: str, covers: str, planned: list[str], cwd: Path = ROOT,
                max_age_h: float = MAX_AGE_H, now: float | None = None, selected_by=None,
                fast: bool = False) -> dict[str, dict]:
    """{step: {sha, tree, when, files}} for each planned step that need not run
    again on head: it ran green on that tree, and nothing since selects it."""
    now = time.time() if now is None else now
    selected_by = selected_by or (lambda files: steps_selected_by(files, cwd, fast))
    head = git("rev-parse", head, cwd=cwd)
    covers = git("rev-parse", covers, cwd=cwd)
    head_tree = tree_of(head, cwd)
    head_mach = machinery(head, cwd)
    need = [s for s in planned if s not in NEVER_REUSED]
    out: dict[str, dict] = {}
    selections: dict[str, tuple[set[str] | None, int]] = {}
    for rec in load_records(state):
        if not need:
            break
        status = {s.get("name"): s.get("status") for s in rec.get("steps") or [] if s.get("name") in need}
        ran = [n for n, st in status.items() if st in RAN_GREEN]
        failed = [n for n, st in status.items() if st == "fail"]
        if not ran and not failed:
            continue
        sha = rec["sha"]
        if not ok("cat-file", "-e", f"{sha}^{{commit}}", cwd=cwd):
            continue
        tree = tree_of(sha, cwd)
        if tree != head_tree and not ok("merge-base", "--is-ancestor", sha, head, cwd=cwd):
            continue
        # It must cover at least what this run is asked to cover (as choose_base).
        base = rec.get("base") or ""
        usable = not why_no_credit(rec, now, max_age_h, head_mach, cwd, fast) and (
            bool(rec.get("full")) or bool(base and ok("merge-base", "--is-ancestor", base, covers, cwd=cwd)))
        if usable and ran:
            if tree not in selections:
                if len(selections) >= CREDIT_TREES:
                    break
                files = [] if tree == head_tree else changed_between(sha, head, cwd)
                if any(f.startswith(HARNESS_PREFIX) for f in files):
                    selections[tree] = (None, len(files))        # every step: no credit from this tree
                else:
                    selections[tree] = (set(selected_by(files)) if files else set(), len(files))
            selected, n = selections[tree]
            for step in ran:
                if selected is not None and step not in selected:
                    out[step] = {"sha": sha, "tree": tree, "when": rec.get("finished") or rec.get("started") or "",
                                 "files": n, "run": rec.get("result") or "?"}
                    need.remove(step)
        # A step whose last run on this line of commits was red runs again: an
        # older green of it is not taken past a newer red (whatever kind of run it was).
        for step in failed:
            if step in need:
                need.remove(step)
    return out


def gate_ok(steps: list[dict]) -> bool:
    """The deploy gate's rule for a record's steps: every one ran green here or is reused."""
    return all(s.get("status") in GATE_OK for s in steps)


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
                   + (f" ({seen})" if seen else "") + ": run scripts/ci.sh --full, or wait for the weekly full run")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("base")
    b.add_argument("--state", required=True)
    b.add_argument("--head", default="HEAD")
    b.add_argument("--base", required=True)
    b.add_argument("--max-age-h", type=float, default=float(os.environ.get("CI_REUSE_MAX_AGE_H", MAX_AGE_H)))
    b.add_argument("--fast", action="store_true", help="for a --fast run: green --fast records count too")
    p = sub.add_parser("check-publish")
    p.add_argument("--state", required=True)
    p.add_argument("--ref", default="HEAD")
    c = sub.add_parser("steps")
    c.add_argument("--state", required=True)
    c.add_argument("--head", default="HEAD")
    c.add_argument("--covers", required=True)
    c.add_argument("--planned", required=True, help="the plan's step names, space separated")
    c.add_argument("--max-age-h", type=float, default=float(os.environ.get("CI_REUSE_MAX_AGE_H", MAX_AGE_H)))
    c.add_argument("--fast", action="store_true", help="for a --fast run: the green steps of --fast runs count too")
    for name in ("capture-stamp", "capture-check"):
        cs = sub.add_parser(name)
        cs.add_argument("--state", required=True)
        cs.add_argument("--clock", default="", help="HOMEFRAME_DEMO_NOW, when set")
        cs.add_argument("--max-age-h", type=float, default=float(os.environ.get("CI_REUSE_MAX_AGE_H", MAX_AGE_H)))
    t = sub.add_parser("touches", help="exit 0 when a path on stdin is one of the step's inputs")
    t.add_argument("step", choices=sorted(STEP_INPUTS))
    k = sub.add_parser("input-key")
    k.add_argument("step", choices=sorted(STEP_INPUTS))
    k.add_argument("--ref", default="HEAD")
    k.add_argument("--extra", default="")
    args = ap.parse_args()
    cwd = Path.cwd()
    if args.cmd == "base":
        got = choose_base(Path(args.state), args.head, args.base, cwd, args.max_age_h, fast=args.fast)
        for key, value in got.items():
            v = "1" if value is True else ("" if value is False else str(value))
            print(f"REUSE_{key.upper()}={shlex.quote(v)}")
        return 0
    if args.cmd == "steps":
        got = step_credit(Path(args.state), args.head, args.covers, args.planned.split(), cwd, args.max_age_h,
                          fast=args.fast)
        # One line a step: name sha tree when files run-result (ci.sh reads them).
        for step, c in got.items():
            print(step, c["sha"], c["tree"], c["when"] or "?", c["files"], c["run"])
        return 0
    if args.cmd == "capture-stamp":
        key = capture_stamp(Path(args.state), cwd, args.clock)
        print(f"capture stamp {key}" if key else "no capture stamp: the tree has changes outside the fixtures")
        return 0
    if args.cmd == "capture-check":
        got = capture_check(Path(args.state), cwd, args.clock, args.max_age_h)
        if got:
            print(*got)
        return 0 if got else 1
    if args.cmd == "touches":
        hit = touches(args.step, sys.stdin.read().splitlines())
        for path in hit:
            print(path)
        return 0 if hit else 1
    if args.cmd == "check-publish":
        good, msg = check_publish(Path(args.state), args.ref, cwd)
        print(msg)
        return 0 if good else 1
    print(input_key(args.step, args.ref, cwd, args.extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
