"""Whether phone notifications through ntfy are getting out (messages/push.py).

A failed send used to leave only a log line. This keeps the time of the last
notification ntfy accepted and of the last one it did not, with why as one of
the Integrations page's problem codes, so Settings -> Integrations can say
"ntfy notifications: not working since ..." (docs/INTEGRATIONS.md).

Kept on disk, so a restart does not forget a failure nobody has seen yet.
Never a topic, a token, a message or who it was for: the server's host, two
times and a code.
"""

from __future__ import annotations

import time
from typing import Any

from homeframe.integrations.model import host_of

RECORD = "ntfy"
_FIELDS = ("last_ok", "last_failed", "ok_since", "failed_since")


def failure_code(status: int | None, error: BaseException | None = None) -> str:
    """An ntfy answer, or the error reaching it, as a problem code."""
    if status is None:
        name = type(error).__name__.lower() if error is not None else ""
        return "timeout" if "timeout" in name else "no_answer"
    if status in (401, 403):
        return "refused"
    if status == 404:
        return "not_found"
    return "error"


class DeliveryHealth:
    def __init__(self, collection: Any = None, clock: Any = time.time) -> None:
        self._col = collection
        self._clock = clock
        self.last_ok: float | None = None
        self.last_failed: float | None = None
        #: When the present run of successes, or of failures, began.
        self.ok_since: float | None = None
        self.failed_since: float | None = None
        self.failure = ""
        self.host = ""
        self._load()

    def _load(self) -> None:
        if self._col is None:
            return
        try:
            record = self._col.get(RECORD)
        except Exception:  # noqa: BLE001 - none yet, or unreadable: start empty
            return
        for name in _FIELDS:
            value = record.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                setattr(self, name, float(value))
        self.failure = str(record.get("failure") or "")[:20]
        self.host = str(record.get("host") or "")[:255]

    def _save(self) -> None:
        if self._col is None:
            return
        try:
            self._col.put(RECORD, {
                "id": RECORD, **{name: getattr(self, name) for name in _FIELDS},
                "failure": self.failure, "host": self.host,
            })
        except Exception:  # noqa: BLE001 - a notification is not held up for this
            return

    def delivered(self, url: str) -> None:
        now = self._clock()
        if self.ok_since is None or (self.last_failed or 0.0) >= (self.last_ok or 0.0):
            self.ok_since = now
        self.last_ok = now
        self.host = host_of(url)
        self._save()

    def failed(self, url: str, *, status: int | None = None,
               error: BaseException | None = None) -> None:
        now = self._clock()
        if self.failed_since is None or (self.last_ok or 0.0) > (self.last_failed or 0.0):
            self.failed_since = now
        self.last_failed = now
        self.failure = failure_code(status, error)
        self.host = host_of(url)
        self._save()
