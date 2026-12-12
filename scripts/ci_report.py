#!/usr/bin/env python3
"""One report for a CI run (scripts/ci.sh; docs/CI.md, "One report").

    scripts/ci_report.py write --record runs/<sha>.json --logs logs/<sha>   (writes and prints)
    scripts/ci_report.py show --state DIR [--ref REF]                       (prints it again)
    scripts/ci_report.py crawl-prev --state DIR --head SHA --out FILE       (the last red crawl's jobs)

write: reads a run's record and its step logs and writes report.txt and
  report.json into the logs directory: every red step with its findings (a
  crawl's: job, surface, check, one line each, the first try and the retry
  folded into one line), every FLAKY step with what failed first, every WARN the
  crawls printed, what the last red crawl found beside what this one found
  ("was red, now green", "still red"), what was not run and why, and each step
  reused from an earlier tree. The lead reads this one block, not five logs.

show: `scripts/ci.sh --report [REF]`: the report of REF's last run (default
  HEAD): the deploy-gate run's, else the newest of its --fast, --preflight or
  --crawl-only runs.

crawl-prev: the jobs (board@variant, as the crawl names them) that were red in
  the last UI crawl of this line of commits, when that crawl was red: ci.sh
  runs them first (gate.py --first). Prints them comma separated and writes
  their findings to FILE for the report; prints nothing when the last crawl
  was green, too old (CI_REUSE_MAX_AGE_H), or red on more than MAX_FIRST jobs
  (that is a broken build, not a finding to chase).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True      # no scripts/__pycache__ in a checkout (an untracked file is a dirty tree)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_reuse  # noqa: E402  (beside this file)

ANSI = re.compile(r"\x1b\[[0-9;]*m")
#: A crawl's line for one job: `== kitchen@rtl: 29 surfaces, ..., 1 failures, ..., host load 18.1`.
JOB = re.compile(r"^== (?P<job>.+?)(?: \(day and night\))?: (?P<rest>.*)$")
FINDING = re.compile(r"^ {3}(?P<text>\S.*)$")
LOAD = re.compile(r"host load ([0-9.]+)")
NOT_RUN = re.compile(r"^uiqa: phase 1 is red: the other \d+ job\(s\) were not run: (?P<jobs>.+)$", re.M)
#: Steps whose logs are a crawl's (jobs and findings); `crawl-N` are --crawl-only's repeats.
CRAWL_STEPS = ("uiqa-crawl", "admin-crawl", "demo-site", "outage")
MAX_LINES = 12          # of a log's tail, when nothing better names the failure
MAX_FIRST = 8           # red jobs a next crawl runs first
SUFFIXES = ("", "-fast", "-preflight", "-crawl-only")


def is_crawl(step: str) -> bool:
    return step in CRAWL_STEPS or step.startswith("crawl-")


def read(path: Path) -> str:
    try:
        return ANSI.sub("", path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def split_finding(text: str) -> tuple[str, str, str]:
    """(check, surface, detail) of a crawl's finding line.
    `INV Front door#1 > Back yard: IMG-POP hd-camera__frame ...` is the check
    INV IMG-POP on the surface `Front door#1 > Back yard`."""
    m = re.match(r"^(?:XFAIL \[[^\]]*\] )?(?P<code>[A-Z][A-Z0-9-]*)(?: (?P<body>.*))?$", text)
    if not m:
        return "", "", text
    code, body = m.group("code"), m.group("body") or ""
    surface, sep, detail = body.partition(": ")
    if not sep:
        surface, detail = "", body
    if code == "INV":
        sub = re.match(r"^([A-Z][A-Z0-9-]+)\s*(.*)$", detail)
        if sub:
            code, detail = f"INV {sub.group(1)}", sub.group(2)
    return code, surface, detail


def _same(detail: str) -> str:
    """A finding's detail without what differs from one try to the next (ids,
    numbers, evidence): the first try's and the retry's fold into one line."""
    return re.sub(r"\[.*\]|\([^)]*\)|[0-9.]+", "", detail).strip()


def crawl_findings(text: str) -> dict:
    """A crawl log's jobs and findings: {"jobs": {job: load}, "red": [...],
    "warn": [...], "not_run": [...]}; each finding {job, board, variant, check,
    surface, detail, load}."""
    jobs: dict[str, str] = {}
    red, warn = [], []
    job, load = None, ""
    for line in text.splitlines():
        m = JOB.match(line)
        if m:
            job = m.group("job")
            got = LOAD.search(m.group("rest"))
            load = got.group(1) if got else ""
            jobs[job] = load
            continue
        f = FINDING.match(line) if job else None
        if not f:
            if line and not line.startswith(" "):
                job = None
            continue
        check, surface, detail = split_finding(f.group("text"))
        board, _, variant = job.partition("@")
        item = {"job": job, "board": board, "variant": variant or "day-photo", "check": check, "surface": surface,
                "detail": detail, "load": load}
        (warn if check.startswith("WARN-") or f.group("text").startswith("XFAIL ") else red).append(item)
    not_run = [j for m in NOT_RUN.finditer(text) for j in m.group("jobs").split()]
    return {"jobs": jobs, "red": red, "warn": warn, "not_run": not_run}


def fold(tries: list[tuple[str, list[dict]]]) -> list[dict]:
    """Findings of several tries, the same one once, with the tries that saw it."""
    out: dict[tuple, dict] = {}
    for name, items in tries:
        for item in items:
            key = (item["job"], item["check"], item["surface"], _same(item["detail"]))
            if key not in out:
                out[key] = {**item, "seen": []}
            if name and name not in out[key]["seen"]:
                out[key]["seen"].append(name)
    return list(out.values())


def step_tries(step: str, logs: Path) -> list[tuple[str, str]]:
    """A step's logs by try: [("first try", text), ("retry", text)], or [("", text)]."""
    first, retry = logs / f"{step}.first-try.log", logs / f"{step}.retry.log"
    if first.exists():
        return [("first try", read(first)), ("retry", read(retry))]
    return [("", read(logs / f"{step}.log"))]


def plain_findings(step: str, text: str) -> list[str]:
    """What failed in a step that is not a crawl: the failed tests when the log
    names them, else its last lines."""
    lines = text.splitlines()
    found: list[str] = []
    if step.startswith("pytest") or step in ("image-tests", "ha-integration"):
        found = [m.group(0) for line in lines if (m := re.match(r"^(FAILED|ERROR) \S+.*$", line))]
    elif step.startswith("vitest"):
        found = [m.group(0).strip() for line in lines if (m := re.match(r"^\s*(FAIL|×|✗)\s+\S.*$", line))]
    found = list(dict.fromkeys(f[:240] for f in found))
    if found:
        more = len(found) - 25
        return found[:25] + ([f"(+{more} more)"] if more > 0 else [])
    tail = [line.rstrip()[:240] for line in lines if line.strip()][-MAX_LINES:]
    return tail or ["(its log is empty)"]


def finding_line(f: dict) -> str:
    detail = f["detail"] if len(f["detail"]) <= 420 else f["detail"][:417] + "..."
    parts = [f["job"], f["surface"] or "-", f["check"] or "-", detail]
    extra = ([f"host load {f['load']}"] if f.get("load") else []) + ([" + ".join(f["seen"])] if f.get("seen") else [])
    return " | ".join(parts) + (f"  ({'; '.join(extra)})" if extra else "")


def build(record: dict, logs: Path) -> dict:
    steps = record.get("steps") or []
    rep: dict = {
        "sha": record.get("sha", ""), "result": record.get("result", "?"), "finished": record.get("finished", ""),
        "seconds": record.get("seconds", 0), "dirty": bool(record.get("dirty")),
        "kind": ("crawl-only" if record.get("crawl_only") else "preflight" if record.get("preflight") else
                 "fast" if record.get("fast") else "full" if record.get("full") else "deploy gate"),
        "green_for_sha": bool(record.get("green_for_sha")), "logs": str(logs), "runner": record.get("runner"),
        "red": [], "flaky": [], "warn": [], "not_run": [], "reused": [], "green": [], "crawl_prev": None,
    }
    # A --fast run says what it left to the merged batch's run (scripts/ci_select.py --fast).
    lead = "fast: left to the deploy gate: "
    rep["left"] = ([w[len(lead):] for w in record.get("why") or [] if isinstance(w, str) and w.startswith(lead)]
                   + ["the browser steps: the crawls, the demo site and drift, the outage check, "
                      "the custom tiles' sandbox, the Debian install"]
                   ) if record.get("fast") else []
    seen_jobs: dict[str, str] = {}      # job -> "red" | "flaky" | "green", over this run's UI crawl
    for step in steps:
        name, status = step.get("name", "?"), step.get("status")
        if status == "reused":
            rep["reused"].append({"step": name, "from_tree": step.get("from_tree", ""), "from_sha": step.get("from_sha", ""),
                                  "when": step.get("when", ""), "by": step.get("by", "")})
            continue
        if status == "skipped":
            rep["not_run"].append({"step": name, "why": step.get("why") or "an earlier step is red"})
            continue
        tries = step_tries(name, logs)
        if is_crawl(name):
            parsed = [(t, crawl_findings(text)) for t, text in tries]
            # Its main log holds every try: a WARN seen twice is one line.
            for f in fold([("", crawl_findings(read(logs / f"{name}.log"))["warn"])]):
                rep["warn"].append({"step": name, **f})
            for job in dict.fromkeys(j for _, p in parsed for j in p["not_run"]):
                rep["not_run"].append({"step": name, "job": job, "why": "the jobs red in the last crawl were red again (phase 1)"})
            if name == "uiqa-crawl":
                for i, (_, p) in enumerate(parsed):
                    reds = {f["job"] for f in p["red"]}
                    for job in p["jobs"]:
                        now = "red" if job in reds else "green"
                        if i and seen_jobs.get(job) == "red" and now == "green":
                            now = "flaky"
                        seen_jobs[job] = now
            red = fold([(t, p["red"]) for t, p in parsed])
        else:
            red = []
        if status == "fail":
            entry = {"step": name, "seconds": step.get("seconds", 0), "retried": len(tries) > 1, "findings": red}
            if not red:
                entry["lines"] = plain_findings(name, tries[-1][1] or tries[0][1])
            rep["red"].append(entry)
        elif status == "flaky":
            entry = {"step": name, "seconds": step.get("seconds", 0), "findings": red}
            if not red:
                entry["lines"] = plain_findings(name, tries[0][1])
            rep["flaky"].append(entry)
        else:
            rep["green"].append(name)
    # The last red crawl's findings beside this one's (ci.sh saved them before the run).
    try:
        prev = json.loads((logs / "crawl-prev.json").read_text())
    except (OSError, ValueError):
        prev = None
    if prev and prev.get("jobs"):
        now_red: dict[str, list[dict]] = {}
        for entry in rep["red"] + rep["flaky"]:
            if entry["step"] == "uiqa-crawl":
                for f in entry["findings"]:
                    now_red.setdefault(f["job"], []).append(f)
        jobs = []
        for job in prev["jobs"]:
            was = [f for f in prev.get("findings", []) if f["job"] == job]
            state = {"red": "still red", "flaky": "red on the first try, green on the retry",
                     "green": "was red, now green"}.get(seen_jobs.get(job, ""), "not run this time")
            jobs.append({"job": job, "now": state, "was": was, "findings": now_red.get(job, [])})
        rep["crawl_prev"] = {"sha": prev.get("sha", ""), "finished": prev.get("finished", ""), "jobs": jobs}
    return rep


def render(rep: dict) -> str:
    out: list[str] = []
    runner = rep.get("runner") or {}
    where = f", {runner.get('host')} lane {runner.get('lane')}" if runner else ""
    gate = "" if rep["kind"] != "deploy gate" else (", deployable" if rep["green_for_sha"] else ", not deployable")
    out.append(f"===== CI report {rep['sha'][:8]}{' + uncommitted changes' if rep['dirty'] else ''}: {rep['result'].upper()} "
               f"({rep['kind']}{gate}; {rep['seconds']} s{where}; {rep['finished'][:19]})")
    if rep["red"]:
        out.append(f"RED ({len(rep['red'])})")
        for e in rep["red"]:
            out.append(f"  {e['step']} ({e['seconds']} s{', failed its retry too' if e['retried'] else ''})")
            out += [f"    {finding_line(f)}" for f in e["findings"]]
            out += [f"    | {line}" for line in e.get("lines", [])]
    if rep["flaky"]:
        out.append(f"FLAKY ({len(rep['flaky'])}): failed once, passed the retry of what failed; to be fixed")
        for e in rep["flaky"]:
            out.append(f"  {e['step']} ({e['seconds']} s)")
            out += [f"    {finding_line(f)}" for f in e["findings"]]
            out += [f"    | {line}" for line in e.get("lines", [])]
    if rep["crawl_prev"]:
        p = rep["crawl_prev"]
        out.append(f"PREVIOUSLY RED in the crawl of {p['sha'][:8]} ({p['finished'][:16]}); those jobs ran first")
        for j in p["jobs"]:
            out.append(f"  {j['job']}: {j['now']}")
            out += [f"    was: {finding_line(f)}" for f in j["was"]]
            out += [f"    now: {finding_line(f)}" for f in j["findings"]]
    if rep["warn"]:
        out.append(f"WARN ({len(rep['warn'])}): judged, not red")
        # Short here (the numbers of every try are in report.json and the log).
        out += [f"  {w['step']}: {finding_line({**w, 'detail': w['detail'][:110] + ('...' if len(w['detail']) > 110 else '')})}"
                for w in rep["warn"]]
    if rep["not_run"]:
        out.append(f"NOT RUN ({len(rep['not_run'])})")
        why: dict[tuple, list[str]] = {}
        for n in rep["not_run"]:
            why.setdefault((n["why"], n["step"] if n.get("job") else ""), []).append(n.get("job") or n["step"])
        for (reason, step), names in why.items():
            out.append(f"  {(step + ' jobs: ') if step else ''}{' '.join(names)}: {reason}")
    if rep.get("left"):
        out.append(f"LEFT TO THE DEPLOY GATE ({len(rep['left'])}): a --fast run tests what the branch's changes reach")
        out += [f"  {line}" for line in rep["left"]]
    if rep["reused"]:
        out.append(f"REUSED ({len(rep['reused'])}): green earlier, nothing changed since that would run them")
        for r in rep["reused"]:
            out.append(f"  {r['step']}: tree {r['from_tree'][:8] or '?'} ({r['from_sha'][:8] or '?'}, {r['when'][:16] or '?'}; {r['by'] or 'credit'})")
    out.append(f"RAN GREEN ({len(rep['green'])}): {' '.join(rep['green']) or '-'}")
    out.append(f"===== logs: {rep['logs']}")
    return "\n".join(out) + "\n"


def write(record_path: Path, logs: Path) -> str:
    record = json.loads(record_path.read_text())
    rep = build(record, logs)
    text = render(rep)
    for name, body in (("report.json", json.dumps(rep, indent=1) + "\n"), ("report.txt", text)):
        tmp = logs / (name + ".tmp")
        tmp.write_text(body)
        os.replace(tmp, logs / name)
    return text


def show(state: Path, ref: str, cwd: Path) -> tuple[int, str]:
    sha = ci_reuse.git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=cwd, check=False)
    if not sha:
        return 1, f"ci.sh --report: {ref} is not a commit here"
    found = [p for p in (state / "logs" / f"{sha}{suffix}" / "report.txt" for suffix in SUFFIXES) if p.is_file()]
    if not found:
        return 1, f"ci.sh --report: no report for {sha[:8]} (no run of it here, or one from before reports were written)"
    # The deploy gate's run first; else the newest of the others.
    pick = found[0] if found[0].parent.name == sha else max(found, key=lambda p: p.stat().st_mtime)
    text = pick.read_text()
    others = [p.parent.name[len(sha):].lstrip("-") for p in found if p != pick]
    if others:
        text += f"(also: its {', '.join(others)} run: {state / 'logs'}/{sha}-<kind>/report.txt)\n"
    return 0, text


def crawl_prev(state: Path, head: str, cwd: Path, max_age_h: float = ci_reuse.MAX_AGE_H, now: float | None = None) -> dict | None:
    """The last UI crawl of head's line of commits, when it was red: its red jobs
    and their findings. None when it was green, is too old, or names no job."""
    now = time.time() if now is None else now
    head = ci_reuse.git("rev-parse", head, cwd=cwd)
    for rec in ci_reuse.load_records(state):
        if rec.get("preflight") or rec.get("fast") or rec.get("crawl_only") or rec.get("overrides"):
            continue
        step = next((s for s in rec.get("steps") or [] if s.get("name") == "uiqa-crawl"), None)
        if not step or step.get("status") not in ("ok", "flaky", "fail"):
            continue
        sha = rec["sha"]
        if sha != head and not ci_reuse.ok("merge-base", "--is-ancestor", sha, head, cwd=cwd):
            continue
        try:
            age = (now - datetime.fromisoformat(rec.get("finished") or rec["started"]).timestamp()) / 3600
        except (KeyError, ValueError, TypeError):
            return None
        if step["status"] != "fail" or age > max_age_h:
            return None
        logs = Path(rec.get("logs") or "")
        red = fold([(t, crawl_findings(text)["red"]) for t, text in step_tries("uiqa-crawl", logs)])
        # The gate's own jobs (board, board@variant, theme-x, phone-music): the
        # board and theme checks beside it ("grid wall") are not jobs it can run first.
        jobs = list(dict.fromkeys(f["job"] for f in red if " " not in f["job"]))
        if not jobs or len(jobs) > MAX_FIRST:
            return None
        return {"sha": sha, "finished": rec.get("finished", ""), "jobs": jobs,
                "findings": [f for f in red if f["job"] in jobs]}
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--record", required=True)
    w.add_argument("--logs", required=True)
    s = sub.add_parser("show")
    s.add_argument("--state", required=True)
    s.add_argument("--ref", default="HEAD")
    c = sub.add_parser("crawl-prev")
    c.add_argument("--state", required=True)
    c.add_argument("--head", default="HEAD")
    c.add_argument("--out", required=True)
    c.add_argument("--max-age-h", type=float, default=float(os.environ.get("CI_REUSE_MAX_AGE_H", ci_reuse.MAX_AGE_H)))
    args = ap.parse_args()
    if args.cmd == "write":
        sys.stdout.write(write(Path(args.record), Path(args.logs)))
        return 0
    if args.cmd == "show":
        code, text = show(Path(args.state), args.ref, Path.cwd())
        print(text, end="" if text.endswith("\n") else "\n")
        return code
    got = crawl_prev(Path(args.state), args.head, Path.cwd(), args.max_age_h)
    if got:
        Path(args.out).write_text(json.dumps(got, indent=1) + "\n")
        print(",".join(got["jobs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
