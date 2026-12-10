#!/usr/bin/env python3
"""What the lab VM's screen shows while it starts: the splash, then the kiosk.

    splash_watch.py record --monitor WORK/monitor.sock --out DIR [--seconds 300] [--every 0.25]
    splash_watch.py report --out DIR [--compositor-at EPOCH] [--splash-ended-at EPOCH] [--clock-offset SECONDS]

`record` asks QEMU for the guest's picture (the monitor's `screendump`) a few
times a second (four by default; at ten the guest's display fell behind and
the splash was never drawn at its start, so do not go faster), names what each one is, and keeps the first picture of every
change (PPM) and one line a picture in DIR/frames.tsv. It runs on the machine
QEMU runs on, for as long as it is told; start it before the guest restarts.

`report` prints the changes as a timeline and checks the hand-over (#217):
the Homeframe wordmark was on the screen, and it was still there when the
kiosk's compositor started (`--compositor-at`, the guest's clock; with
`--clock-offset`, guest minus host). Between the wordmark and the first page
the browser draws, a new compositor shows its own empty, black output until
the kiosk paints its ground (agent/kiosk/hadash-browser): how long the black
and the ground each lasted is printed, not judged. The exit status is the
number of checks that failed.

The splash, the kiosk's ground and the browser's starting page are all on the
same dark paper (#0b0e13), so a picture is named by what is on it:

    black       all of it black: a console with no text, or a compositor
                with nothing drawn yet
    text        black with something on it: boot text, a login prompt
    splash      the paper with something in one light color on it: the
                wordmark
    ground      the paper and nothing on it: the kiosk's ground, before the
                browser has drawn
    page        the paper with a color on it (the starting page's amber
                line), or any other picture: the browser has drawn

A page in one light color on the paper (the pairing code) reads as "splash"
by that rule, so `report` goes by order as well: once a page has been seen,
what follows is a page until the screen has been black or text again (the
next start).

Stdlib only.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from collections import Counter
from pathlib import Path

SPLASH_GROUND = (11, 14, 19)
STEP = 4  # every fourth pixel each way


def read_ppm(path: Path) -> tuple[int, int, bytes] | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    parts: list[bytes] = []
    at = 0
    while len(parts) < 4 and at < len(data):
        while at < len(data) and data[at:at + 1].isspace():
            at += 1
        if data[at:at + 1] == b"#":
            while at < len(data) and data[at:at + 1] != b"\n":
                at += 1
            continue
        end = at
        while end < len(data) and not data[end:end + 1].isspace():
            end += 1
        parts.append(data[at:end])
        at = end
    if len(parts) < 4 or parts[0] != b"P6":
        return None
    width, height = int(parts[1]), int(parts[2])
    body = data[at + 1:]
    if len(body) < width * height * 3:
        return None
    return width, height, body


def name_it(width: int, height: int, body: bytes) -> tuple[str, str, float]:
    """(what it is, its ground as #rrggbb, the share of it that is not ground)."""
    def at(x: int, y: int) -> tuple[int, int, int]:
        i = (y * width + x) * 3
        return body[i], body[i + 1], body[i + 2]

    corners = Counter(at(x, y) for x in (2, width - 3) for y in (2, height - 3))
    ground = corners.most_common(1)[0][0]
    ink = colored = seen = 0
    for y in range(0, height, STEP):
        row = y * width * 3
        for x in range(0, width, STEP):
            i = row + x * 3
            seen += 1
            r, g, b = body[i], body[i + 1], body[i + 2]
            if abs(r - ground[0]) > 24 or abs(g - ground[1]) > 24 or abs(b - ground[2]) > 24:
                ink += 1
                # The wordmark is one warm white; the starting page has amber.
                if max(r, g, b) - min(r, g, b) > 60:
                    colored += 1
    share = ink / max(1, seen)
    near = all(abs(a - b) <= 8 for a, b in zip(ground, SPLASH_GROUND))
    if max(ground) <= 6:
        what = "text" if ink else "black"
    elif near and not colored:
        what = "splash" if ink else "ground"
    else:
        what = "page"
    return what, "#%02x%02x%02x" % ground, share


class Monitor:
    def __init__(self, path: str) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(10)
        self.sock.connect(path)
        self._until_prompt()

    def _until_prompt(self) -> bytes:
        seen = b""
        while not seen.endswith(b"(qemu) "):
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("the monitor closed")
            seen += chunk
        return seen

    def screendump(self, path: Path) -> None:
        self.sock.sendall(f"screendump {path}\n".encode())
        self._until_prompt()


def record(args) -> int:
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.ppm"):
        old.unlink()
    log = out / "frames.tsv"
    monitor = Monitor(args.monitor)
    end = time.time() + args.seconds
    last = None
    n = 0
    with log.open("w") as lines:
        while time.time() < end and not (out / "stop").exists():
            started = time.time()
            frame = out / "frame.ppm"
            try:
                monitor.screendump(frame)
            except OSError as exc:
                lines.write(f"{started:.3f}\terror\t{exc}\t0\n")
                break
            got = read_ppm(frame)
            if got is not None:
                what, ground, share = name_it(*got)
                lines.write(f"{started:.3f}\t{what}\t{ground}\t{share:.5f}\n")
                lines.flush()
                if what != last:
                    n += 1
                    os.replace(frame, out / f"change-{n:02d}-{what}.ppm")
                    last = what
            time.sleep(max(0.0, args.every - (time.time() - started)))
    (out / "stop").unlink(missing_ok=True)
    return 0


def report(args) -> int:
    rows = []
    drawn = False  # the browser has drawn, at this start
    for line in (Path(args.out) / "frames.tsv").read_text().splitlines():
        when, what, ground, share = line.split("\t")
        if what == "error":
            continue
        if what in ("black", "text"):
            drawn = False
        elif what == "page":
            drawn = True
        elif drawn:
            what = "page"  # one light color on the paper, after a page: a page
        rows.append((float(when), what, ground, float(share)))
    fails = 0

    def say(ok: bool, text: str, detail: str = "") -> None:
        nonlocal fails
        fails += 0 if ok else 1
        print(f"{'ok   ' if ok else 'FAIL '} {text}{': ' + detail if detail else ''}", flush=True)

    if not rows:
        say(False, "the screen was watched", "no pictures")
        return fails
    runs: list[list] = []  # [what, first, last, ground]
    for when, what, ground, _share in rows:
        if runs and runs[-1][0] == what:
            runs[-1][2] = when
        else:
            runs.append([what, when, when, ground])
    start = rows[0][0]
    print("      the screen, from the first picture (seconds: what, for how long):")
    for index, (what, first, last, ground) in enumerate(runs):
        until = runs[index + 1][1] if index + 1 < len(runs) else last
        print(f"        {first - start:7.2f}  {what:<7} {until - first:6.2f} s  {ground}")
    splash = [when for when, what, _g, _s in rows if what == "splash"]
    say(bool(splash), "the wordmark was on the screen at this start",
        f"{len(splash)} pictures" if splash else "never seen (no 'splash' on the kernel line?)")
    if not splash:
        return fails
    # The last start in the watch: the wordmark of a shutdown comes before it.
    gone = splash[-1]
    after = [(when, what) for when, what, _g, _s in rows if when > gone]
    page = next((when for when, what in after if what == "page"), None)
    text = [when for when, what in after if what == "text" and (page is None or when < page)]
    dark = [when for when, what in after if what in ("black", "ground") and (page is None or when < page)]
    say(not text, "no text on the screen between the wordmark and the first page",
        f"{len(text)} pictures with text" if text else "")
    say(page is not None, "the browser drew a page after the wordmark",
        f"{page - gone:.2f} s after the last picture of the wordmark" if page else "not within the watch")
    if page is not None:
        lasted = {"black": 0.0, "ground": 0.0}
        for index, (what, first, _last, _ground) in enumerate(runs):
            if what in lasted and gone < first < page and index + 1 < len(runs):
                lasted[what] += runs[index + 1][1] - first
        print(f"      between the wordmark and the first page: about {max(0.0, page - gone):.1f} s "
              f"({len(dark)} pictures), of which black about {lasted['black']:.1f} s (the compositor is up, "
              f"nothing has drawn) and the kiosk's own ground about {lasted['ground']:.1f} s", flush=True)
    if args.compositor_at:
        on_guest = gone + args.clock_offset
        late = args.compositor_at - on_guest
        # A picture is taken every `every`; the clocks are read over SSH.
        say(late <= 0.6, "the wordmark was still up when the kiosk's compositor started",
            f"last seen {-late:+.2f} s from the compositor's start")
        if args.splash_ended_at:
            print(f"      the wordmark was last seen {on_guest - args.splash_ended_at:+.2f} s from the splash's end "
                  f"(the kiosk's last step), which came {args.splash_ended_at - args.compositor_at:.2f} s after "
                  "the compositor's start", flush=True)
    return fails


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--monitor", required=True)
    rec.add_argument("--out", required=True)
    rec.add_argument("--seconds", type=float, default=300)
    rec.add_argument("--every", type=float, default=0.25)
    rep = sub.add_parser("report")
    rep.add_argument("--out", required=True)
    rep.add_argument("--compositor-at", type=float, default=0)
    rep.add_argument("--splash-ended-at", type=float, default=0)
    rep.add_argument("--clock-offset", type=float, default=0)
    args = ap.parse_args()
    return record(args) if args.command == "record" else report(args)


if __name__ == "__main__":
    sys.exit(main())
