"""Restarts somebody asked for are not a screen restarting itself (#213).

A device's restart totals (models/panel.py `RESTART_KINDS`, a TV's `app`)
count every time it came back: the tablet and TV apps count each start of
their process, and a Pi counts each time systemd started its browser again.
That includes the starts Homeframe or a person caused: an app update, a
screen-software update, Device health's Restart. Those must not read as
"restarted itself" or make Diagnose warn; only an unexpected one does.

Three ways an asked-for restart is told apart, any one is enough:

- **The server asked** (`ask`): Restart, Reload and every update the server
  starts leave a marker, and a total that grows within `WINDOW_S` of it is
  that request arriving. Kept in memory: a server that restarts inside the
  window forgets it, and the two below still hold for an update.
- **The version changed** (`version_changed`): the device came back on other
  software, so it was updated, whoever started it (the server, a store).
- **The app says so** (`said_asked`): the Android apps send why the process
  before this one ended (ApplicationExitInfo, as words); "updated" and
  "stopped by the user" are not the app failing.

Only the kinds a request can cause are forgiven (`ASKABLE`): a page that
hung, a renderer that died or a Wi-Fi radio that was reset inside the window
is still the screen's own trouble.

What was asked for is kept as a second running total beside the device's
(`restarts_asked`), so "its own restarts" is the difference, and whether the
device's `last_restart` was one of them (`last_restart_asked`).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

#: How long after a request a restart is taken to be that request. A Pi reads
#: its browser's restart count every five minutes and an update waits for the
#: screen to be idle, so minutes, not seconds.
WINDOW_S = 15 * 60.0

#: The kinds a requested restart or update shows up as: the app or browser
#: starting again, the Pi's kiosk, agent or the Pi itself coming back.
ASKABLE = frozenset({"app", "kiosk", "agent", "reboot"})

#: How the Android apps begin the reason of a start somebody asked for (tv-app
#: Restarts.kt / tablet RestartLog.kt: "after <why>[: more]", "first start"),
#: and the Pi agent's "after asked: <why>" for a browser it stopped on request.
_ASKED_REASONS = (
    "after asked",
    "after updated",
    "after stopped by the user",
    "after package state changed",
    "first start",
)

_lock = threading.Lock()
_asked: dict[tuple[str, str], tuple[float, str]] = {}


def ask(source: str, device_id: str, why: str, *, now: float | None = None) -> None:
    """The server is about to restart or update this device (`source` is
    "panel" or "tv"): what comes back within the window is not its fault."""
    if not device_id:
        return
    with _lock:
        _asked[(source, str(device_id))] = (time.time() if now is None else now, why)


def pending(source: str, device_id: str, *, now: float | None = None) -> str | None:
    """Why a restart of this device is expected right now, or `None`."""
    at = time.time() if now is None else now
    with _lock:
        found = _asked.get((source, str(device_id)))
        if found is None:
            return None
        if not 0 <= at - found[0] <= WINDOW_S:
            _asked.pop((source, str(device_id)), None)
            return None
        return found[1]


def reset() -> None:
    """Forget every request: a server starting (core/context.py), a test."""
    with _lock:
        _asked.clear()


def said_asked(reason: str | None) -> bool:
    """The app's own reason names a start somebody asked for."""
    text = (reason or "").strip().lower()
    return any(text.startswith(prefix) for prefix in _ASKED_REASONS)


@dataclass
class Judged:
    """One report's restarts, sorted: the screen's own, and the asked-for."""

    #: kind -> how many more since the last report, the screen's own.
    own: dict[str, int] = field(default_factory=dict)
    #: kind -> how many more since the last report that somebody asked for.
    asked: dict[str, int] = field(default_factory=dict)
    #: Why the asked-for ones were expected ("restart", "update", "app").
    why: str | None = None
    #: The running total of asked-for restarts by kind, to store.
    tally: dict[str, int] | None = None
    #: Whether the device's `last_restart` is one somebody asked for.
    last_asked: bool = False


def judge(
    source: str,
    device_id: str,
    *,
    before: dict[str, int] | None,
    totals: dict[str, int] | None,
    tally: dict[str, int] | None = None,
    last_asked: bool = False,
    last_kind: str | None = None,
    last_reason: str | None = None,
    version_changed: bool = False,
    now: float | None = None,
) -> Judged:
    """Sort the growth of `totals` over `before` into the screen's own
    restarts and the ones somebody asked for. `tally` and `last_asked` are
    what was stored; the answer carries what to store next."""
    out = Judged(tally=dict(tally) if tally else None, last_asked=bool(last_asked))
    if not totals:
        return out
    if version_changed:
        # Whatever else comes back in the next minutes is the same update (a
        # Pi's browser restart is read up to five minutes after the agent's).
        ask(source, device_id, "update", now=now)
    marker = pending(source, device_id, now=now)
    kept = dict(tally or {})
    for kind, count in totals.items():
        grew = count - (before or {}).get(kind, 0)
        if grew < 0:
            # The device counts from zero again (reinstalled): so does this.
            kept[kind] = min(kept.get(kind, 0), count)
            continue
        if grew == 0:
            continue
        why = None
        if kind in ASKABLE:
            if marker is not None:
                why = marker
            elif last_kind == kind and said_asked(last_reason):
                why = "app"
        if why is None:
            out.own[kind] = grew
        else:
            out.asked[kind] = grew
            out.why = out.why or why
            kept[kind] = kept.get(kind, 0) + grew
    kept = {k: v for k, v in kept.items() if v > 0}
    out.tally = kept or None
    if last_kind in out.own:
        out.last_asked = False
    elif last_kind in out.asked:
        out.last_asked = True
    return out


def own_totals(
    totals: dict[str, Any] | None, tally: dict[str, Any] | None
) -> dict[str, int] | None:
    """The device's totals without the asked-for ones: its own restarts."""
    if not isinstance(totals, dict):
        return None
    asked = tally if isinstance(tally, dict) else {}
    out: dict[str, int] = {}
    for kind, count in totals.items():
        if isinstance(count, bool) or not isinstance(count, int):
            continue
        took = asked.get(kind)
        took = took if isinstance(took, int) and not isinstance(took, bool) else 0
        out[kind] = max(0, count - took)
    return out
