#!/usr/bin/env python3
"""What the kiosk's glass shows through time, from the compositor (#217).

    glass_watch.py record --out DIR [--every 0.2]
    glass_watch.py report --out DIR

`record` runs beside the compositor (the Pi OS container: `grim`, the
compositor's Wayland socket in the environment). It takes the output's
picture over and over, writes one line a picture to DIR/frames.tsv (when it
was asked for, when it came, how much of it is white, its average color, a
name), and keeps the first picture of every change of name (PPM). It stops
when DIR/stop exists. What is measured is the compositor's own output, so a
tab that is up but not the one drawn does not count.

`report` reads DIR/marks.tsv, which the checks write (nav_check.py,
nav-check.sh): one stretch of time a line, with a name and what the glass
must show in it:

    START END NAME dark      no picture in the stretch is white
    START END NAME white     at least one is (the control: a white page,
                             which the lab must be able to see)
    START END NAME any       said, not judged

A stretch with fewer than three pictures fails: nothing was proven. The exit
status is the number of stretches that failed.

Stdlib only.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

STEP = 16  # every sixteenth pixel
WHITE = 235  # every channel at least this
#: A picture this white is a blank page; this little, none of it is.
WHITE_PAGE = 0.5
NOT_WHITE = 0.2
KEEP = 60


def measure(ppm: bytes) -> tuple[float, tuple[int, int, int]] | None:
    """(share of white pixels, average color) of a binary PPM."""
    # Not split(): a pixel's byte can be white space (the ground's red is 11).
    head = re.match(rb"P6\s+\d+\s+\d+\s+\d+\s", ppm)
    if head is None:
        return None
    body = ppm[head.end() :]
    r, g, b = body[0 :: 3 * STEP], body[1 :: 3 * STEP], body[2 :: 3 * STEP]
    n = min(len(r), len(g), len(b))
    if not n:
        return None
    white = sum(1 for i in range(n) if r[i] >= WHITE and g[i] >= WHITE and b[i] >= WHITE)
    return white / n, (sum(r[:n]) // n, sum(g[:n]) // n, sum(b[:n]) // n)


def name_of(share: float) -> str:
    if share >= WHITE_PAGE:
        return "white"
    return "light" if share >= NOT_WHITE else "dark"


def record(out: Path, every: float) -> int:
    out.mkdir(parents=True, exist_ok=True)
    stop = out / "stop"
    last = None
    kept = 0
    with (out / "frames.tsv").open("a") as lines:
        while not stop.exists():
            asked = time.time()
            shot = subprocess.run(["grim", "-t", "ppm", "-"], capture_output=True, check=False)  # noqa: S603, S607
            came = time.time()
            seen = measure(shot.stdout) if shot.returncode == 0 else None
            if seen is None:
                lines.write(f"{asked:.3f}\t{came:.3f}\t-\t-\tno-picture\n")
            else:
                share, (r, g, b) = seen
                name = name_of(share)
                # A change of page in the same class is a change too.
                key = (name, r // 24, g // 24, b // 24)
                lines.write(f"{asked:.3f}\t{came:.3f}\t{share:.3f}\t{r},{g},{b}\t{name}\n")
                if key != last and kept < KEEP:
                    kept += 1
                    (out / f"change-{kept:02d}-{name}-{asked:.1f}.ppm").write_bytes(shot.stdout)
                last = key
            lines.flush()
            time.sleep(max(0.0, every - (time.time() - asked)))
    return 0


def report(out: Path) -> int:
    frames = []
    for line in (out / "frames.tsv").read_text().splitlines():
        asked, came, share, _color, _name = line.split("\t")
        if share != "-":
            frames.append((float(asked), float(came), float(share)))
    failed = 0
    marks = [line.split("\t") for line in (out / "marks.tsv").read_text().splitlines() if line.strip()]
    if not marks:
        print("FAIL no stretch was marked")
        return 1
    for start, end, name, expect in marks:
        # Asked for and delivered inside the stretch: a picture cannot be of
        # a moment before the one it was asked at.
        inside = [share for asked, came, share in frames if asked >= float(start) and came <= float(end)]
        lightest = max(inside, default=0.0)
        whites = sum(1 for share in inside if share >= WHITE_PAGE)
        detail = f"{len(inside)} pictures in {float(end) - float(start):.1f} s, {whites} white, the lightest {lightest:.0%} white"
        if expect == "any":
            print(f"     glass, {name}: not judged  [{detail}]")
            continue
        if len(inside) < 3:
            ok = False
            detail += " (too few pictures to say)"
        elif expect == "white":
            ok = whites > 0
        else:
            ok = lightest < NOT_WHITE
        failed += 0 if ok else 1
        wanted = "a white page is seen (the control)" if expect == "white" else "never white"
        print(f"{'ok  ' if ok else 'FAIL'} glass, {name}: {wanted}  [{detail}]")
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", choices=["record", "report"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--every", type=float, default=0.2)
    args = parser.parse_args()
    return record(args.out, args.every) if args.what == "record" else report(args.out)


if __name__ == "__main__":
    sys.exit(main())
