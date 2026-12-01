"""The server's own recent warnings and errors, kept for a problem report.

The log goes to the container's output, which the server cannot read back.
A structlog processor (core/logging.py) keeps a copy of each warning and
error here as it is written: the last `KEEP`, in memory only, already through
the logging redaction of secret keys. A problem report (system/report.py)
redacts them again, fully, before anybody sees them.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from typing import Any

from homeframe.system.redact import cut

KEEP = 200
#: A line longer than this is cut: a report is read by a person.
LINE_MAX = 4000
_LEVELS = frozenset({"warning", "error", "critical", "exception"})

_lines: deque[dict[str, Any]] = deque(maxlen=KEEP)
_lock = threading.Lock()


def remember(_logger: object, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor: copy warnings and errors, pass everything on."""
    try:
        level = str(event_dict.get("level") or _name or "").lower()
        if level in _LEVELS:
            entry = {
                "at": event_dict.get("timestamp"),
                "level": level,
                "event": cut(str(event_dict.get("event", "")), 200),
            }
            # Kept as fields, each a string, never as one JSON string: the
            # redactor then sees real line breaks and quotes, and the report
            # drops a sensitive key's value whole (system/redact.py).
            rest = {
                str(k): cut(v if isinstance(v, str) else json.dumps(v, default=str), LINE_MAX)
                for k, v in event_dict.items()
                if k not in ("timestamp", "level", "event")
            }
            if rest:
                entry["detail"] = rest
            with _lock:
                _lines.append(entry)
    except Exception:  # noqa: BLE001, S110 - keeping a copy must never break logging
        pass
    return event_dict


def recent(limit: int = KEEP) -> list[dict[str, Any]]:
    """Oldest first, the last `limit`."""
    with _lock:
        return list(_lines)[-limit:]


def clear() -> None:
    with _lock:
        _lines.clear()
