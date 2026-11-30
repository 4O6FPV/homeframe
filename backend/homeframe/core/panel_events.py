"""Per-panel event history — what happened to this screen, in order.

Every question about a panel used to start with grepping a container log for
its id: when did it last reconnect, what did the scheduler tell it at 22:00,
did a reload land, when did it go offline. The answers were all in the log,
interleaved with everything else and gone at the next restart.

This keeps them per panel: a short in-memory history for the admin (newest
first) and an append-only JSONL file per panel under `<data>/events/`, trimmed
to the last `KEEP_LINES` so it cannot grow without bound. Writes are
best-effort: a full disk must not take the panel socket down with it.
"""

from __future__ import annotations

import json
import re
import threading
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

MEMORY = 300
KEEP_LINES = 5000
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class PanelEvents:
    def __init__(self, directory: Path | None) -> None:
        self._dir = Path(directory) if directory else None
        self._recent: dict[str, deque[dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._writes: dict[str, int] = {}

    def record(self, panel_id: str | None, kind: str, **detail: Any) -> None:
        if not panel_id or not _SAFE_ID.match(panel_id):
            return
        event = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "kind": kind}
        event.update({k: v for k, v in detail.items() if v is not None})
        with self._lock:
            self._recent.setdefault(panel_id, deque(maxlen=MEMORY)).append(event)
            self._append(panel_id, event)

    def recent(self, panel_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Newest first, from memory, topped up from the file after a restart."""
        with self._lock:
            events = list(self._recent.get(panel_id) or [])
        if len(events) < limit:
            events = self._from_file(panel_id, limit) or events
        return list(reversed(events))[:limit]

    # --- file -------------------------------------------------------------

    def _path(self, panel_id: str) -> Path | None:
        return self._dir / f"{panel_id}.jsonl" if self._dir else None

    def _append(self, panel_id: str, event: dict[str, Any]) -> None:
        path = self._path(panel_id)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, default=str) + "\n")
            self._writes[panel_id] = self._writes.get(panel_id, 0) + 1
            if self._writes[panel_id] % 500 == 0:
                self._trim(path)
        except OSError as exc:
            log.warning("panel_event_write_failed", panel=panel_id, error=str(exc))

    def _trim(self, path: Path) -> None:
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > KEEP_LINES:
            tmp = path.with_suffix(".tmp")
            tmp.write_text("\n".join(lines[-KEEP_LINES:]) + "\n", encoding="utf-8")
            tmp.replace(path)

    def _from_file(self, panel_id: str, limit: int) -> list[dict[str, Any]]:
        path = self._path(panel_id)
        if path is None or not path.exists():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
        except OSError:
            return []
        events = []
        for line in lines:
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
        return events
