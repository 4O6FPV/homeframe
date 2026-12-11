"""What each screen showed lately, for "No repeats" (#122, pictures/rules.py).

A screen with the rule on tells the server each photo as it shows it
(`POST /api/photos/shown`); the server keeps the refs and when, per screen,
and puts the photos not yet shown first in that screen's list. So a Frame
that reloads, a wall that rests ten times a day and a server that restarts
all carry on where the screen left off rather than starting the same shuffle
again. When every photo in the screen's collection has been shown the round
is over: the memory is cleared and the round number moves on (it salts the
next shuffle).

Kept in one small JSON file beside the picture library's data, written as it
changes. Losing it costs nothing but a repeat.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tv import store as db

log = get_logger(__name__)

#: The most refs remembered for one screen (the oldest go first): as many as
#: one search brings back (pictures/library.py SEARCH_MOST), and a little.
MOST = 6000

_lock = threading.Lock()
_known: dict[str, dict[str, Any]] = {}
_loaded_from: str | None = None


def _path() -> str:
    return db.path("photos-shown.json")


def _load() -> None:
    global _loaded_from
    path = _path()
    if _loaded_from == path:
        return
    _known.clear()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        for screen, record in (data or {}).items():
            if isinstance(record, dict) and isinstance(record.get("seen"), dict):
                _known[str(screen)] = {
                    "round": int(record.get("round") or 0),
                    "seen": {str(ref): float(at) for ref, at in record["seen"].items()},
                }
    except (OSError, ValueError, TypeError):
        pass
    _loaded_from = path


def _save() -> None:
    path = _path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{uuid.uuid4().hex[:6]}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(_known, handle, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        log.info("photos_shown_not_saved")


def seen(screen: str) -> dict[str, float]:
    """ref -> when this screen showed it, this round."""
    with _lock:
        _load()
        return dict((_known.get(screen) or {}).get("seen") or {})


def round_of(screen: str) -> int:
    with _lock:
        _load()
        return int((_known.get(screen) or {}).get("round") or 0)


def mark(screen: str, refs: list[str], now: float | None = None) -> int:
    """This screen showed these; how many it remembers now."""
    stamp = time.time() if now is None else now
    with _lock:
        _load()
        record = _known.setdefault(screen, {"round": 0, "seen": {}})
        memory: dict[str, float] = record["seen"]
        for at, ref in enumerate(refs):
            memory.pop(ref, None)
            # A hair apart, so two shown together keep their order.
            memory[ref] = stamp + at / 1000
        if len(memory) > MOST:
            for ref in sorted(memory, key=memory.__getitem__)[: len(memory) - MOST]:
                del memory[ref]
        _save()
        return len(memory)


def new_round(screen: str) -> int:
    """Every photo has been shown: forget them and start the next round."""
    with _lock:
        _load()
        record = _known.setdefault(screen, {"round": 0, "seen": {}})
        record["round"] = int(record.get("round") or 0) + 1
        record["seen"] = {}
        _save()
        return int(record["round"])


def unmark(screen: str, refs: list[str]) -> None:
    """These have not been shown after all: a small set inside the collection
    (the kids' drawings, pictures/drawings.py) starts its own round again
    while the photos' round goes on."""
    with _lock:
        _load()
        memory = (_known.get(screen) or {}).get("seen") or {}
        gone = [ref for ref in refs if memory.pop(ref, None) is not None]
        if gone:
            _save()


def forget(screen: str) -> None:
    """A screen that is gone, or whose rule was turned off."""
    with _lock:
        _load()
        if _known.pop(screen, None) is not None:
            _save()
