"""What each optional dependency is doing right now, in words the admin can show.

Homeframe runs on strangers' homelabs: Immich may be down, MQTT may never have
been set up, a speaker may have no address to fetch a sound from. Each of
those used to show up as a log line at best and a 500 at worst. The parts
that degrade now say so here instead, and carry on with less:

- **pushed** statuses: a part that has just found out (the picture library
  when Immich stopped answering, a re-probe of Frigate) calls `report`.
- **checked** statuses: a cheap function of the current config (are the
  speakers able to reach this server?) registered with `check`, evaluated each
  time the board is read, so it can never be stale.

A status is one of four states:

- ``ok``: working.
- ``degraded``: configured, and failing now (unreachable, refused); the
  feature falls back (bundled pictures, an empty list) rather than breaking.
- ``needs``: something it depends on is missing; `message` says what, `fix`
  how to add it. Features that would otherwise be silently empty use this.
- ``off``: not set up, and nothing asked for it. Not a problem.

Read by GET /api/status/dependencies (admin) and, as bare states, /healthz.
No message carries a secret, a hostname beyond what the admin typed, or a
person's name: they are shown on the admin's pages and in support logs.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

STATES = ("ok", "degraded", "needs", "off")


@dataclass(frozen=True)
class DependencyStatus:
    key: str
    state: str
    message: str = ""
    # What the admin can do about it, as one sentence; empty when nothing.
    fix: str = ""
    # The help article (docs/help/<name>.md) that explains the dependency.
    help: str = ""
    since: float = field(default_factory=time.time)

    def public(self) -> dict[str, Any]:
        return asdict(self)


Check = Callable[[], "DependencyStatus | list[DependencyStatus] | None"]


class StatusBoard:
    def __init__(self) -> None:
        self._pushed: dict[str, DependencyStatus] = {}
        self._checks: dict[str, Check] = {}

    def report(
        self, key: str, state: str, message: str = "", *, fix: str = "", help: str = ""
    ) -> DependencyStatus:
        """Record what `key` is doing. The same state again keeps its `since`, so the
        admin can say how long Immich has been down, not when it was last asked."""
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        before = self._pushed.get(key)
        since = before.since if before is not None and before.state == state else time.time()
        status = DependencyStatus(key, state, message, fix, help, since)
        self._pushed[key] = status
        if before is None or before.state != state:
            # Once per change, not per call: the library asks Immich for every picture.
            log.info("dependency_status", key=key, state=state, message=message)
        return status

    def ok(self, key: str, message: str = "") -> DependencyStatus:
        return self.report(key, "ok", message)

    def clear(self, key: str) -> None:
        self._pushed.pop(key, None)

    def check(self, key: str, fn: Check) -> None:
        """Register a status computed on every read (see the module docstring)."""
        self._checks[key] = fn

    def pushed(self, key: str) -> DependencyStatus | None:
        """Only a reported status: its `since` is when the state began. A checked
        one is made on each read, so its `since` is always now."""
        return self._pushed.get(key)

    def get(self, key: str) -> DependencyStatus | None:
        return {s.key: s for s in self.all()}.get(key)

    def all(self) -> list[DependencyStatus]:
        out = dict(self._pushed)
        for key, fn in self._checks.items():
            try:
                found = fn()
            except Exception as exc:  # noqa: BLE001 - one broken check must not hide the rest
                log.warning("dependency_check_failed", key=key, error=str(exc))
                continue
            for status in found if isinstance(found, list) else [found]:
                if status is not None:
                    out[status.key] = status
        return sorted(out.values(), key=lambda s: s.key)

    def states(self) -> dict[str, str]:
        return {s.key: s.state for s in self.all()}


def status(
    key: str, state: str, message: str = "", *, fix: str = "", help: str = ""
) -> DependencyStatus:
    """A status for a check function to return."""
    return DependencyStatus(key, state, message, fix, help)
