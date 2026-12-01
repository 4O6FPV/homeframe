"""The demo house's clock, for a capture that does not hang on when it runs.

The demo's answers follow the time of day: the morning brief lists the events
still to come today, the calendar's "now/next", the countdowns, the timers, the
greeting. A capture (scripts/demo-capture.sh) made at 05:00 UTC and one made in
the afternoon differ, and the drift check (tools/demo/drift.py) read the
difference as the server changing shape (2026-12-01: a brief event's `location`
there in one capture and gone from the next, the dentist's appointment over).

So the capture sets the clock: `HOMEFRAME_DEMO_NOW` (an ISO moment with its
offset) is what the clock reads at `HOMEFRAME_DEMO_NOW_SINCE` (Unix seconds of
the real clock; the moment `freeze` first runs when unset), and from there it
runs on at the normal pace, so timers, sessions and heartbeats behave. Every
process of the demo (demo/run.py, its mock Home Assistant and seeder, the
server it starts) and the capture's browser (tools/demo/capture.py) read the
same two variables, so they agree on the time. Unset, the demo is on the real
clock, as the demo image always is.

The Python processes are moved with time-machine (MIT), installed in the
capture's venv only (scripts/demo-capture.sh): it moves the clock's C functions
(datetime.now, date.today, time.time...), so modules that imported `datetime`
before it still see the demo's time, and leaves the monotonic clock asyncio
runs on alone.

    python -m demo.clock MODULE [ARGS...]    run MODULE (`python -m MODULE`) on the demo's clock
"""

from __future__ import annotations

import os
import runpy
import sys
import time
from datetime import datetime

NOW = "HOMEFRAME_DEMO_NOW"
SINCE = "HOMEFRAME_DEMO_NOW_SINCE"


def moment(environ: dict[str, str] | None = None, real: float | None = None) -> float | None:
    """The demo's time now (Unix seconds), or None when the clock is not set."""
    environ = os.environ if environ is None else environ
    at = environ.get(NOW, "").strip()
    if not at:
        return None
    start = datetime.fromisoformat(at)
    if start.tzinfo is None:
        raise ValueError(f"{NOW}={at} needs its UTC offset")
    real = time.time() if real is None else real
    since = float(environ.get(SINCE) or real)
    return start.timestamp() + (real - since)


def freeze() -> bool:
    """Put this process on the demo's clock, when one is set; whether it was."""
    if not os.environ.get(NOW, "").strip():
        return False
    os.environ.setdefault(SINCE, repr(time.time()))  # children start where this one did
    import time_machine  # the capture's venv only (see the module's docstring)

    time_machine.travel(moment(), tick=True).start()
    return True


def main(argv: list[str]) -> None:
    if not argv:
        print(__doc__)
        raise SystemExit(2)
    freeze()
    sys.argv = argv
    runpy.run_module(argv[0], run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main(sys.argv[1:])
