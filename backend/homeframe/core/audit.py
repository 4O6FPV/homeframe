"""Audit log — FR-SEC-7 ("audit log of admin changes and service calls").

Append-only JSONL on the data volume. Deliberately a separate file rather than
the application log: application logs are for operators debugging behaviour and
get filtered, sampled, and rotated aggressively, while an audit trail answers
"who changed what, when" and must survive that treatment.

Rotation is size-based with a bounded number of files, so an audit trail cannot
fill the volume — a log that takes the system down is a worse outcome than a
log that loses its oldest entries.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

MAX_BYTES = 8 * 1024 * 1024
MAX_FILES = 5

# Never write these into the trail, even if a caller passes them in a detail
# dict. The audit log records *that* a token was rotated, never its value.
_REDACTED_KEYS = frozenset(
    {"token", "password", "pin", "secret", "access_token", "device_token", "token_hash"}
)


class AuditLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        *,
        actor: str,
        action: str,
        target: str | None = None,
        detail: dict[str, Any] | None = None,
        request: Any = None,
        outcome: str = "ok",
    ) -> None:
        entry = {
            "at": datetime.now(UTC).isoformat(),
            "actor": actor,
            "action": action,
            "target": target,
            "outcome": outcome,
            "detail": _scrub(detail or {}),
        }
        if request is not None:
            # Said by the route itself, in its own words: the middleware's
            # generic line for this request would only repeat it.
            try:
                request.state.audited = True
            except AttributeError:
                pass
            client = getattr(request, "client", None)
            entry["ip"] = getattr(client, "host", None) if client else None

        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            try:
                self._rotate_if_needed()
                # 0600: the trail records who did what and from where.
                fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    os.write(fd, (line + "\n").encode())
                finally:
                    os.close(fd)
            except OSError as exc:
                # A failed audit write must not fail the action it describes —
                # but it must be loud, because it means the trail has a hole.
                log.error("audit_write_failed", error=str(exc), action=action)

    def _rotate_if_needed(self) -> None:
        try:
            if self._path.stat().st_size < MAX_BYTES:
                return
        except FileNotFoundError:
            return

        for index in range(MAX_FILES - 1, 0, -1):
            source = self._path.with_suffix(f".{index}")
            if source.exists():
                source.replace(self._path.with_suffix(f".{index + 1}"))
        self._path.replace(self._path.with_suffix(".1"))

    def mark(self) -> tuple[int, int]:
        """Moves with every new entry, without reading the trail: its size and mtime."""
        try:
            stat = self._path.stat()
        except OSError:
            return (0, 0)
        return (stat.st_size, stat.st_mtime_ns)

    def tail(self, limit: int = 100) -> list[dict[str, Any]]:
        """Most recent entries, newest first — for the admin's audit view."""
        if not self._path.exists():
            return []
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []

        entries = []
        for line in reversed(lines[-max(limit, 1) * 2 :]):
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
            if len(entries) >= limit:
                break
        return entries


def _scrub(detail: dict[str, Any], depth: int = 0) -> dict[str, Any]:
    if depth > 4:
        return {}
    scrubbed: dict[str, Any] = {}
    for key, value in detail.items():
        if key.lower() in _REDACTED_KEYS:
            scrubbed[key] = "***redacted***"
        elif isinstance(value, dict):
            scrubbed[key] = _scrub(value, depth + 1)
        else:
            scrubbed[key] = value
    return scrubbed


class AuditMiddleware:
    """Every change an admin makes reaches the trail, whether or not its route
    remembered to say so.

    `require_admin` marks a mutating request with who made it; a route that
    records its own, richer entry marks it audited. Anything marked but not
    audited gets one line here — the method and route, the ids in its path and
    how it ended — so a new endpoint cannot quietly leave a hole in the trail.
    """

    _SAFE = frozenset({"GET", "HEAD", "OPTIONS"})

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] in self._SAFE:
            await self.app(scope, receive, send)
            return
        status_code = 500

        async def send_status(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_status)
        finally:
            state = scope.get("state") or {}
            actor = state.get("audit_actor")
            if actor and not state.get("audited"):
                route = scope.get("route")
                params = scope.get("path_params") or {}
                scope["app"].state.ctx.audit.record(
                    actor=actor,
                    action=f"{scope['method']} {getattr(route, 'path', scope['path'])}",
                    target="/".join(str(v) for v in params.values()) or None,
                    outcome="ok" if status_code < 400 else f"failed {status_code}",
                )
