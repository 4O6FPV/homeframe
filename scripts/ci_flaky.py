#!/usr/bin/env python3
"""What a failed CI step retries, once (scripts/ci.sh; docs/CI.md, "Flaky steps").

    scripts/ci_flaky.py retry STEP LOG

Prints what to run again, one item per line, and exits 0; exits 2 when the
step is not retried (its failure is not the kind a second try can tell apart
from a real one, or there are so many failures that it is broken, not flaky).

  pytest-backend, pytest-agent: the failed test ids (`FAILED x::y`), at most 25.
  vitest, vitest-clock: the failed test files (`FAIL  src/x.test.js > ...`, with its
    project's name before the file: `FAIL  |vm| src/x.test.js > ...`), at most 10.
  uiqa-crawl: the board whose state failed (`== pocket@arranged: ... 1 failures`;
    phone-music is the phone's), at most 3; never a theme, the board check or the
    theme check (colors, not timings), and never a crawl that stopped after the
    jobs red in the last crawl (the rest of its set did not run).
  admin-crawl, demo-site, outage, android-tv, android-tablet: the whole step,
    only when its log shows the host failing it (a connection reset or refused, a
    timeout, a browser or Gradle daemon gone, out of memory): prints "all".
  Anything else: never (lint, types, drift, notices: deterministic).

A step that fails and then passes its retry is FLAKY: the run is green, the
step is recorded as "flaky", and the line goes to $STATE/flaky.log to be fixed.
"""

from __future__ import annotations

import re
import sys

MAX_TESTS, MAX_FILES, MAX_BOARDS = 25, 10, 3
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Not a timeout: a page that never shows what it should times out too, and is red.
INFRA = re.compile(r"Connection reset|ECONNRESET|ECONNREFUSED|Connection refused|"
                   r"net::ERR_CONNECTION|Target (page, context or browser )?(has been )?closed|"
                   r"Browser closed|Gradle build daemon disappeared|OutOfMemoryError|Cannot allocate memory|"
                   r"exit code 137|Killed")
INFRA_STEPS = ("admin-crawl", "demo-site", "outage", "android-tv", "android-tablet")


def pytest_ids(text: str) -> list[str] | None:
    ids = []
    for line in text.splitlines():
        m = re.match(r"^(?:FAILED|ERROR) (\S+?)(?: - .*)?$", line)
        if m and m.group(1) not in ids:
            ids.append(m.group(1))
    return ids if 0 < len(ids) <= MAX_TESTS else None


def vitest_files(text: str) -> list[str] | None:
    files = []
    for line in text.splitlines():
        # `FAIL  |vm| src/x.test.js > ...`: the project's name, when the config has projects.
        m = re.match(r"^\s*FAIL\s+(?:\|[^|]+\|\s+)?(\S+\.test\.\S+?)(?:\s|$)", line)
        if m and m.group(1) not in files:
            files.append(m.group(1))
    return files if 0 < len(files) <= MAX_FILES else None


def uiqa_boards(text: str) -> list[str] | None:
    if re.search(r"^(BOARDCHECK|THEMECHECK) RED", text, re.M):
        return None
    # Stopped after the jobs red in the last crawl (gate.py --first): the rest of
    # the set never ran, so a retry of these boards cannot make the step green.
    if re.search(r"^UIQA-CRAWL RED \(stopped", text, re.M):
        return None
    boards: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^== (\S+?)(?: \(day and night\))?: .*?\b([0-9]+) failures", line)
        if not m or m.group(2) == "0":
            continue
        label = m.group(1)
        if label.startswith("theme-"):
            return None
        board = "phone" if label == "phone-music" else label.split("@", 1)[0]
        if board not in boards:
            boards.append(board)
    return boards if 0 < len(boards) <= MAX_BOARDS else None


def retry(step: str, text: str) -> list[str] | None:
    text = ANSI.sub("", text)
    if step in ("pytest-backend", "pytest-agent"):
        return pytest_ids(text)
    if step in ("vitest", "vitest-clock"):
        return vitest_files(text)
    if step == "uiqa-crawl":
        return uiqa_boards(text)
    if step in INFRA_STEPS:
        return ["all"] if INFRA.search(text) else None
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] != "retry":
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 64
    try:
        with open(argv[3], encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return 2
    got = retry(argv[2], text)
    if not got:
        return 2
    print("\n".join(got))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
