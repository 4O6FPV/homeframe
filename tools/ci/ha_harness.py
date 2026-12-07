#!/usr/bin/env python3
"""Is the per-push Home Assistant test harness still current? (docs/CI.md)

    ha_harness.py check [REQUIREMENTS]    compare the pytest-homeassistant pin in
                                          ha_tests/requirements.txt with the newest
                                          stable homeassistant on PyPI

The pin is the Home Assistant every push is tested against. On the newest
release: fine. One release behind (2026.12 when 2027.1 is out): a warning,
exit 0. More than one behind: an error, exit 1, until the pin is raised. A
patch release never counts. When PyPI does not answer, a warning and exit 0:
an outage there is not a reason for a red run.

Stdlib only: it runs on the GitHub runner and on the CI runner.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

PACKAGE = "pytest-homeassistant"
PYPI = "https://pypi.org/pypi/homeassistant/json"
DEFAULT = Path(__file__).resolve().parents[2] / "ha_tests" / "requirements.txt"
STABLE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d+)$")
#: How many Home Assistant releases (one a month) the pin may trail.
ALLOWED_BEHIND = 1


def pinned_version(text: str) -> str | None:
    """The `pytest-homeassistant==X` pin in a requirements file."""
    for line in text.splitlines():
        m = re.match(rf"^\s*{re.escape(PACKAGE)}\s*==\s*([^\s;#]+)", line, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def release(version: str) -> tuple[int, int] | None:
    """`2026.12.3` -> (2026, 12); None for a beta, a dev build or anything else."""
    m = STABLE.match(version)
    return (int(m.group(1)), int(m.group(2))) if m else None


def newest_stable(releases: dict) -> str | None:
    """The newest stable version in PyPI's `releases` (ones with no files, or
    with every file yanked, do not count)."""
    best: tuple[tuple[int, int, int], str] | None = None
    for version, files in releases.items():
        m = STABLE.match(version)
        if not m or not files or all(f.get("yanked") for f in files):
            continue
        key = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if best is None or key > best[0]:
            best = (key, version)
    return best[1] if best else None


def releases_behind(pinned: str, latest: str) -> int | None:
    """Monthly releases between the two (2026.12 -> 2027.2 is 2); None when
    either is not a stable version."""
    a, b = release(pinned), release(latest)
    if a is None or b is None:
        return None
    return (b[0] * 12 + b[1]) - (a[0] * 12 + a[1])


def verdict(pinned: str | None, latest: str | None) -> tuple[str, str]:
    """("ok" | "warning" | "error", what to print)."""
    if pinned is None:
        return "error", f"ha_tests/requirements.txt has no `{PACKAGE}==<version>` pin"
    if release(pinned) is None:
        return "error", f"the {PACKAGE} pin, {pinned}, is not a stable Home Assistant release"
    if latest is None:
        return "warning", (f"could not read the newest Home Assistant from PyPI; the harness pin "
                           f"({pinned}) was not checked")
    behind = releases_behind(pinned, latest)
    if behind is None or behind <= 0:
        return "ok", f"the harness tests Home Assistant {pinned}; the newest stable is {latest}"
    text = (f"the harness tests Home Assistant {pinned}, {behind} release{'s' if behind > 1 else ''} "
            f"behind the newest stable, {latest}: raise the {PACKAGE} pin in ha_tests/requirements.txt")
    return ("warning" if behind <= ALLOWED_BEHIND else "error"), text


def pypi_newest_stable() -> str | None:
    with urllib.request.urlopen(PYPI, timeout=30) as resp:  # noqa: S310 - a fixed https address
        return newest_stable(json.load(resp)["releases"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check")
    p.add_argument("requirements", type=Path, nargs="?", default=DEFAULT)
    args = ap.parse_args(argv)

    pinned = pinned_version(args.requirements.read_text(encoding="utf-8"))
    latest = None
    if pinned is not None and release(pinned) is not None:
        try:
            latest = pypi_newest_stable()
        except (OSError, ValueError, KeyError) as exc:
            print(f"PyPI: {exc}", file=sys.stderr)
    level, text = verdict(pinned, latest)
    if level == "ok":
        print(f"ha-harness: {text}")
        return 0
    # GitHub shows these on the run's summary page.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{level} title=Home Assistant test harness::{text}")
    print(f"ha-harness: {level.upper()}: {text}", file=sys.stderr)
    return 1 if level == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
