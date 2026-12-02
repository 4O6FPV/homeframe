#!/usr/bin/env python3
"""Helpers for the nightly Home Assistant beta and dev run (docs/CI.md).

    ha_nightly.py deps PYPROJECT          pytest-homeassistant's requirements this
                                          Python lacks (run inside the HA image)
    ha_nightly.py wait URL [--timeout S]  until a fresh Home Assistant answers
    ha_nightly.py onboard URL             create its owner; print an access token
    ha_nightly.py pypi                    the newest homeassistant on PyPI, betas too
    ha_nightly.py result DIR ...          DIR/result.json from one channel's run
    ha_nightly.py report DIR ...          the issue body, the badge and the verdict

Stdlib only: it runs on the GitHub runner, on the CI runner and inside the
Home Assistant image. scripts/ha-nightly.sh drives one channel; the workflow is
.github/workflows/ha-nightly.yml.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

CLIENT_ID = "http://127.0.0.1/"
# What the issue lists at most per channel; the run's artifacts have the rest.
MAX_FAILURES = 30
BADGE_LABEL = "works with Home Assistant"
BADGE_COLOR = "41BDF5"
ISSUE_LABEL = "ha-compat"


# --- deps ---------------------------------------------------------------------


def requirement_name(requirement: str) -> str:
    """`pytest-asyncio==1.5.0; extra == "x"` -> `pytest-asyncio`."""
    return re.split(r"[\s<>=!~;\[(]", requirement.strip(), maxsplit=1)[0]


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def missing_requirements(pyproject: dict, installed: set[str]) -> list[str]:
    """pytest-homeassistant's own requirements, less Home Assistant (the image
    is the one under test) and anything the image already has (its version is
    the one Home Assistant ships with, so it wins)."""
    have = {canonical(n) for n in installed}
    out = []
    for req in pyproject.get("project", {}).get("dependencies", []):
        name = canonical(requirement_name(req))
        if name == "homeassistant" or name in have or ";" in req:
            continue
        out.append(req)
    return out


def installed_distributions() -> set[str]:
    return {d.metadata["Name"] for d in importlib.metadata.distributions() if d.metadata["Name"]}


# --- a fresh Home Assistant ---------------------------------------------------


def _request(url: str, data: dict | None = None, form: bool = False, timeout: float = 10) -> tuple[int, str]:
    body = None
    headers = {}
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - our own loopback HA
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")


def wait(url: str, timeout: float) -> bool:
    """Home Assistant answers its onboarding list once the HTTP server is up."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = _request(f"{url}/api/onboarding", timeout=5)
            if status == 200:
                return True
        except OSError:
            pass
        time.sleep(2)
    return False


def onboard(url: str) -> str:
    """The owner account (a throwaway instance, a throwaway password), then an
    access token for it through the same code flow the frontend uses."""
    status, text = _request(f"{url}/api/onboarding/users", {
        "client_id": CLIENT_ID, "name": "Homeframe CI", "username": "homeframe-ci",
        "password": "homeframe-ci-nightly", "language": "en"})
    if status != 200:
        raise SystemExit(f"onboarding failed: HTTP {status}: {text[:300]}")
    code = json.loads(text)["auth_code"]
    status, text = _request(f"{url}/auth/token", {
        "grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID}, form=True)
    if status != 200:
        raise SystemExit(f"token exchange failed: HTTP {status}: {text[:300]}")
    return json.loads(text)["access_token"]


# --- PyPI ---------------------------------------------------------------------


def newest_release(versions: list[str], include_dev: bool = False) -> str | None:
    """The newest of PyPI's homeassistant versions, betas included
    (`pip install --pre`), dev builds not (Home Assistant publishes those only
    as the container's `dev` tag)."""
    def key(v: str) -> tuple:
        m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:(b|\.dev)(\d+))?", v)
        if not m:
            return ()
        kind = {None: 2, "b": 1, ".dev": 0}[m.group(4)]
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)), kind, int(m.group(5) or 0))
    ok = [v for v in versions if key(v) and (include_dev or ".dev" not in v)]
    return max(ok, key=key) if ok else None


def pypi_latest() -> str | None:
    with urllib.request.urlopen("https://pypi.org/pypi/homeassistant/json", timeout=30) as resp:  # noqa: S310
        data = json.load(resp)
    return newest_release([v for v, files in data["releases"].items() if files])


# --- results ------------------------------------------------------------------


def junit_failures(path: Path) -> tuple[int, list[str]]:
    """(tests run, the failed or errored ones) from a pytest junit XML."""
    if not path.is_file():
        return 0, []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return 0, [f"{path.name}: unreadable junit XML ({exc})"]
    total, failed = 0, []
    for case in root.iter("testcase"):
        total += 1
        if case.find("failure") is not None or case.find("error") is not None:
            cls = case.get("classname", "")
            failed.append(f"{cls}::{case.get('name', '?')}" if cls else case.get("name", "?"))
    return total, failed


def channel_result(out: Path, meta: dict, steps: dict[str, str]) -> dict:
    """One channel's record: what ran against which Home Assistant, and what
    failed. A step that failed without failing a test (the install, the
    container not starting) is named as the failure."""
    result = dict(meta)
    result["steps"] = {}
    result["failures"] = []
    for step, status in steps.items():
        total, failed = junit_failures(out / f"{step}.xml")
        result["steps"][step] = {"status": status, "tests": total, "failed": len(failed)}
        result["failures"] += [f"{step}: {name}" for name in failed]
        if status != "ok" and not failed:
            result["failures"].append(f"{step}: failed before any test failed (see {step}.log)")
    result["green"] = all(s["status"] == "ok" for s in result["steps"].values())
    return result


def load_results(dirs: list[Path], expect: list[str] = ()) -> list[dict]:
    """Every channel's result.json; a channel expected but missing (its job
    failed before writing one: the image did not pull, the runner died) is red."""
    results = []
    for d in dirs:
        for path in sorted(d.rglob("result.json")):
            results.append(json.loads(path.read_text()))
    seen = {r.get("channel") for r in results}
    for channel in expect:
        if channel not in seen:
            results.append({"channel": channel, "version": "?", "green": False, "steps": {},
                            "failures": ["the job failed before it wrote a result (see its log)"]})
    order = {"beta": 0, "dev": 1}
    return sorted(results, key=lambda r: (order.get(r.get("channel"), 9), r.get("channel", "")))


def badge(results: list[dict]) -> dict | None:
    """The README badge: the newest Home Assistant release (beta or stable;
    the `beta` tag is the stable release between betas) the whole suite passed
    on. Dev builds are not releases, so they never name the badge."""
    green = [r for r in results if r.get("channel") == "beta" and r.get("green")]
    if not green:
        return None
    return {"schemaVersion": 1, "label": BADGE_LABEL, "message": green[0]["version"],
            "color": BADGE_COLOR, "namedLogo": "homeassistant"}


def issue(results: list[dict], run_url: str) -> tuple[str, str]:
    red = [r for r in results if not r.get("green")]
    names = ", ".join(f"{r['channel']} {r.get('version', '?')}" for r in red)
    title = f"Home Assistant {names}: Homeframe's tests fail"
    lines = [
        "The nightly run against Home Assistant's upcoming releases is red "
        "(`.github/workflows/ha-nightly.yml`, docs/CI.md \"Home Assistant beta and dev\").",
        "",
        f"Run: {run_url}" if run_url else "",
        "",
        "| Channel | Home Assistant | Integration tests | Contract | Status |",
        "|---|---|---|---|---|",
    ]

    def cell(r: dict, step: str) -> str:
        s = r.get("steps", {}).get(step)
        if not s:
            return "not run"
        return f"{s['status']} ({s['tests'] - s['failed']}/{s['tests']})"

    for r in results:
        lines.append(f"| {r['channel']} | {r.get('version', '?')} | {cell(r, 'ha_tests')} "
                     f"| {cell(r, 'contract')} | {'green' if r.get('green') else 'red'} |")
    for r in red:
        lines += ["", f"### {r['channel']}: Home Assistant {r.get('version', '?')}", ""]
        lines.append(f"Image `{r.get('image', '?')}`, created {r.get('created', '?')}, "
                     f"core `{r.get('core_ref', '?')}`.")
        lines.append("")
        failures = r.get("failures", [])
        for name in failures[:MAX_FAILURES]:
            lines.append(f"- `{name}`")
        if len(failures) > MAX_FAILURES:
            lines.append(f"- and {len(failures) - MAX_FAILURES} more (the run's artifacts list them all)")
    lines += ["", "This issue is updated by each red night and closed by the first green one."]
    return title, "\n".join(lines).replace("\n\n\n", "\n\n") + "\n"


def summary(results: list[dict]) -> str:
    out = ["| Channel | Home Assistant | PyPI's newest | Result |", "|---|---|---|---|"]
    for r in results:
        out.append(f"| {r['channel']} | {r.get('version', '?')} | {r.get('pypi_latest') or '?'} "
                   f"| {'green' if r.get('green') else 'red: ' + str(len(r.get('failures', []))) + ' failure(s)'} |")
    return "\n".join(out) + "\n"


# --- cli ----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("deps")
    p.add_argument("pyproject", type=Path)
    p = sub.add_parser("wait")
    p.add_argument("url")
    p.add_argument("--timeout", type=float, default=300)
    p = sub.add_parser("onboard")
    p.add_argument("url")
    sub.add_parser("pypi")
    p = sub.add_parser("result")
    p.add_argument("out", type=Path)
    p.add_argument("--meta", required=True, help="JSON: channel, image, version, created, core_ref, pypi_latest")
    p.add_argument("--step", action="append", default=[], help="NAME=ok|fail")
    p = sub.add_parser("report")
    p.add_argument("dirs", type=Path, nargs="+")
    p.add_argument("--run-url", default="")
    p.add_argument("--expect", default="", help="channels that must have a result, comma-separated")
    p.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    if args.cmd == "deps":
        pyproject = tomllib.loads(args.pyproject.read_text())
        print("\n".join(missing_requirements(pyproject, installed_distributions())))
    elif args.cmd == "wait":
        if not wait(args.url.rstrip("/"), args.timeout):
            print(f"Home Assistant did not answer at {args.url} within {args.timeout:.0f} s", file=sys.stderr)
            return 1
    elif args.cmd == "onboard":
        print(onboard(args.url.rstrip("/")))
    elif args.cmd == "pypi":
        print(pypi_latest() or "")
    elif args.cmd == "result":
        steps = dict(s.split("=", 1) for s in args.step)
        result = channel_result(args.out, json.loads(args.meta), steps)
        (args.out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps({k: result[k] for k in ("channel", "version", "green")}))
        return 0 if result["green"] else 1
    elif args.cmd == "report":
        results = load_results(args.dirs, [c for c in args.expect.split(",") if c])
        args.out.mkdir(parents=True, exist_ok=True)
        if not results:
            print("no results: every channel's job failed before writing one", file=sys.stderr)
            return 2
        title, body = issue(results, args.run_url)
        (args.out / "issue-title.txt").write_text(title + "\n")
        (args.out / "issue.md").write_text(body)
        (args.out / "summary.md").write_text(summary(results))
        b = badge(results)
        if b:
            (args.out / "ha-compat.json").write_text(json.dumps(b) + "\n")
        green = all(r.get("green") for r in results)
        (args.out / "verdict").write_text("green\n" if green else "red\n")
        print("green" if green else "red")
    return 0


if __name__ == "__main__":
    sys.exit(main())
