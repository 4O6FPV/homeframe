"""What the rules decided, and why — the admin's answer to "did it fire?".

A rule that reached no screen used to look exactly like a rule that never ran:
the engine counted `fired` and `suppressed`, and the reason lived only in the
log. The camera rule makes that worse, because most of its decisions are not
to act — a dog, a neighbour on the pavement, somebody who lives here — and
each of those is the rule working.

So every decision is kept here with its reason: fired (and where), or held
back (and by what). The admin's Engine box shows the latest few, and each
rule's editor its own. In memory only, newest first and bounded: it explains
the last hours, and a restart losing it loses nothing a person relies on.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Any

KEEP = 300


class RuleHistory:
    def __init__(self, keep: int = KEEP, *, clock: Callable[[], float] = time.time) -> None:
        self._entries: deque[dict[str, Any]] = deque(maxlen=keep)
        self._clock = clock

    def record(self, rule_id: str, outcome: str, reason: str, **detail: Any) -> dict[str, Any]:
        """One decision. `outcome` is "fired" or "skipped"; `reason` a short
        sentence the admin shows as it is ("shown in Kitchen, by AI check")."""
        entry: dict[str, Any] = {
            "at": self._clock(),
            "rule_id": rule_id,
            "outcome": outcome,
            "reason": reason,
        }
        entry.update({k: v for k, v in detail.items() if v is not None})
        self._entries.append(entry)
        return entry

    def recent(self, rule_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """Newest first; one rule's, or everyone's."""
        out = []
        for entry in reversed(self._entries):
            if rule_id is None or entry["rule_id"] == rule_id:
                out.append(dict(entry))
                if len(out) >= limit:
                    break
        return out

    def forget(self, rule_id: str) -> None:
        """A deleted rule's decisions go with it."""
        kept = [entry for entry in self._entries if entry["rule_id"] != rule_id]
        self._entries.clear()
        self._entries.extend(kept)
