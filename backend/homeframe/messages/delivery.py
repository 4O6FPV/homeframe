"""Whether phone notifications through ntfy are getting out (messages/push.py).

A failed send used to leave only a log line. This keeps the time of the last
notification ntfy accepted and of the last one it did not, with why as one of
the Integrations page's problem codes, so Settings -> Integrations can say
"ntfy notifications: not working since ..." (docs/INTEGRATIONS.md).

Per person too (#239): the same two times and code for each person's own
notifications, so the page can say whose stopped arriving. Kept by the
person's record id, never their topic.

Kept on disk, so a restart does not forget a failure nobody has seen yet.
Never a topic, a token or a message: the server's host, the times and a code,
for the house and for each person.
"""

from __future__ import annotations

import time
from typing import Any

from homeframe.integrations.model import host_of

RECORD = "ntfy"
_FIELDS = ("last_ok", "last_failed", "ok_since", "failed_since")
_PERSON_FIELDS = ("last_ok", "last_failed", "failed_since")
#: People kept at most: a house, not a directory.
PEOPLE_MAX = 64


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
        #: person record id -> {last_ok, last_failed, failed_since, failure}.
        self.people: dict[str, dict[str, Any]] = {}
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
        people = record.get("people")
        for person_id, kept in (people.items() if isinstance(people, dict) else ()):
            if not isinstance(kept, dict) or len(self.people) >= PEOPLE_MAX:
                continue
            entry: dict[str, Any] = {"failure": str(kept.get("failure") or "")[:20]}
            for name in _PERSON_FIELDS:
                value = kept.get(name)
                ok = isinstance(value, (int, float)) and not isinstance(value, bool)
                entry[name] = float(value) if ok else None
            self.people[str(person_id)[:64]] = entry

    def person(self, person_id: str) -> dict[str, Any] | None:
        """What the last notification to this person found, or None."""
        return self.people.get(person_id)

    def _person(self, person_id: str) -> dict[str, Any] | None:
        if not person_id:
            return None
        if person_id not in self.people:
            if len(self.people) >= PEOPLE_MAX:
                return None
            self.people[person_id] = {
                "last_ok": None, "last_failed": None, "failed_since": None, "failure": "",
            }
        return self.people[person_id]

    def _save(self) -> None:
        if self._col is None:
            return
        try:
            self._col.put(RECORD, {
                "id": RECORD, **{name: getattr(self, name) for name in _FIELDS},
                "failure": self.failure, "host": self.host, "people": self.people,
            })
        except Exception:  # noqa: BLE001 - a notification is not held up for this
            return

    def delivered(self, url: str, person_id: str = "") -> None:
        now = self._clock()
        if self.ok_since is None or (self.last_failed or 0.0) >= (self.last_ok or 0.0):
            self.ok_since = now
        self.last_ok = now
        self.host = host_of(url)
        theirs = self._person(person_id)
        if theirs is not None:
            theirs["last_ok"] = now
        self._save()

    def failed(self, url: str, *, status: int | None = None,
               error: BaseException | None = None, person_id: str = "") -> None:
        now = self._clock()
        if self.failed_since is None or (self.last_ok or 0.0) > (self.last_failed or 0.0):
            self.failed_since = now
        self.last_failed = now
        self.failure = failure_code(status, error)
        self.host = host_of(url)
        theirs = self._person(person_id)
        if theirs is not None:
            if theirs["failed_since"] is None or (theirs["last_ok"] or 0.0) > (
                    theirs["last_failed"] or 0.0):
                theirs["failed_since"] = now
            theirs["last_failed"] = now
            theirs["failure"] = self.failure
        self._save()
