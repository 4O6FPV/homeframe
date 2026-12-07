#!/usr/bin/env python3
"""Changelog fragments: one small file per change, folded into CHANGELOG.md.

    scripts/changelog.py check [--assembled]   every fragment is well formed (ci.sh, step
                                               `changelog`); --assembled: and none is left
    scripts/changelog.py assemble              fold the fragments into "## Unreleased",
                                               newest text first, and delete them

Why: every branch used to add its line at the top of "## Unreleased", so any two
branches conflicted there. A fragment is a file of its own, changelog.d/<name>.md
(changelog.d/README.md has the format), and two new files never conflict.

`assemble` puts the fragments, in name order, above the bullets already under
"## Unreleased" and removes the files, so a second run changes nothing. It runs
where branches come together: after a batch of merges, before a release
(docs/RELEASING.md), and in the tree scripts/make-public-history.sh exports, so
the published CHANGELOG.md is always complete.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = "changelog.d"
HEADING = "## Unreleased"
NAME = re.compile(r"[a-z0-9][a-z0-9-]*\.md")


def fragments(root: Path) -> list[Path]:
    """The fragment files, in the order they are assembled (by name)."""
    d = root / DIR
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.is_file() and p.name != "README.md"), key=lambda p: p.name)


def problems(name: str, text: str) -> list[str]:
    """What is wrong with one fragment; empty when it can be assembled as it is."""
    out = []
    if not NAME.fullmatch(name):
        out.append("the name must be lower-case letters, digits and hyphens, ending in .md")
    if not text.strip():
        return out + ["the file is empty"]
    if not text.endswith("\n") or text.endswith("\n\n"):
        out.append("the file must end with exactly one newline")
    lines = text.rstrip("\n").split("\n")
    if not lines[0].startswith("- "):
        out.append('line 1: a fragment starts with a bullet ("- ")')
    for n, line in enumerate(lines, 1):
        if not line.strip():
            out.append(f"line {n}: no blank lines")
        elif "\t" in line:
            out.append(f"line {n}: a tab; indent with spaces")
        elif line != line.rstrip():
            out.append(f"line {n}: trailing space")
        elif n > 1 and not line.startswith(("- ", "  ")):
            out.append(f'line {n}: a new bullet ("- ") or a continuation indented two spaces')
    return out


def check(root: Path, assembled: bool = False) -> list[str]:
    """Every problem in the tree, one per line; empty when it is fine."""
    out = []
    frags = fragments(root)
    for p in frags:
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            out.append(f"{DIR}/{p.name}: not UTF-8 text")
            continue
        out += [f"{DIR}/{p.name}: {msg}" for msg in problems(p.name, text)]
    log = root / "CHANGELOG.md"
    if frags and (not log.is_file() or HEADING not in log.read_text(encoding="utf-8").split("\n")):
        out.append(f'CHANGELOG.md: no "{HEADING}" heading to assemble under')
    if assembled and frags:
        out.append(f"{len(frags)} fragment(s) in {DIR}/ are not in CHANGELOG.md yet: run scripts/changelog.py assemble")
    return out


def assemble(root: Path) -> int:
    """Fold the fragments into CHANGELOG.md and delete them; how many were folded."""
    bad = check(root)
    if bad:
        raise ValueError("\n".join(bad))
    frags = fragments(root)
    if not frags:
        return 0
    log = root / "CHANGELOG.md"
    lines = log.read_text(encoding="utf-8").split("\n")
    start = lines.index(HEADING) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    new = [line for p in frags for line in p.read_text(encoding="utf-8").rstrip("\n").split("\n")]
    at = next((i for i in range(start, end) if lines[i].startswith("- ")), None)
    if at is None:
        # No bullet yet: after the section's own words, a blank line either side.
        head, tail = _strip_blank(lines[:end], end=True), _strip_blank(lines[end:], end=False)
        lines = head + [""] + new + ([""] + tail if tail else [""])
    else:
        lines = lines[:at] + new + lines[at:]
    log.write_text("\n".join(lines), encoding="utf-8")
    for p in frags:
        p.unlink()
    return len(frags)


def _strip_blank(lines: list[str], end: bool) -> list[str]:
    """The lines without the blank ones at their end (or their start)."""
    lines = list(lines)
    while lines and not lines[-1 if end else 0].strip():
        lines.pop(-1 if end else 0)
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=ROOT, help="the tree (default: this script's)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--assembled", action="store_true", help="also fail when a fragment is left")
    sub.add_parser("assemble")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        bad = check(args.root, args.assembled)
        for line in bad:
            print(line)
        if bad:
            print(f"changelog: {len(bad)} problem(s); the format is in {DIR}/README.md", file=sys.stderr)
            return 1
        print(f"changelog: {len(fragments(args.root))} fragment(s), well formed")
        return 0
    try:
        n = assemble(args.root)
    except ValueError as exc:
        print(exc)
        print("changelog: nothing assembled", file=sys.stderr)
        return 1
    print(f"changelog: {n} fragment(s) folded into CHANGELOG.md" if n else "changelog: no fragments; nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
