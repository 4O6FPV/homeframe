"""Crashes the screens report, kept on the server.

The TV app and the tablet app count their own crashes and send the last
stack trace with their heartbeat; a Raspberry Pi screen whose browser keeps
failing goes into safe mode and says so. Each new one is:

- kept here (`<data>/crashes.jsonl`, the last `KEEP`), for the problem report;
- said in Activity ("The TV “Office” crashed.");
- and, only when the owner switched on "Send anonymous crash summaries" *and*
  a self-hoster set `HOMEFRAME_CRASH_REPORT_DSN` (a Sentry DSN), sent there
  as a short redacted summary (`send_summary`). Off by default; the project
  runs no server to receive them, so a stock install sends nothing.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from homeframe import __version__
from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.system.redact import cut

log = get_logger(__name__)

KEEP = 300
DETAIL_MAX = 4000
Kind = Literal["tv", "tablet", "screen"]

SETTINGS_COLLECTION = "problem_reports"
SETTINGS_ID = "settings"
COUNTS_COLLECTION = "device_crash_counts"

#: At most this many summaries an hour leave the house, however bad a night.
SEND_PER_HOUR = 10

_lock = threading.Lock()
_sent: deque[float] = deque(maxlen=SEND_PER_HOUR)


class ReportSettings(BaseModel):
    #: Off unless the owner turns it on, and only offered with a DSN set.
    send_crash_summaries: bool = False
    #: Words the owner wants hidden in every report, besides the house's names.
    extra_words: list[str] = Field(default_factory=list, max_length=200)


def settings(ctx: Any) -> ReportSettings:
    try:
        return ReportSettings.model_validate(
            ctx.store.collection(SETTINGS_COLLECTION, revisions=False).get(SETTINGS_ID)
        )
    except Exception:  # noqa: BLE001 - never set
        return ReportSettings()


def save_settings(ctx: Any, value: ReportSettings) -> ReportSettings:
    ctx.store.collection(SETTINGS_COLLECTION, revisions=False).put(SETTINGS_ID, value.model_dump())
    return value


def _path(ctx: Any) -> Path:
    return Path(ctx.settings.data_dir) / "crashes.jsonl"


def recent(ctx: Any, limit: int = 50) -> list[dict[str, Any]]:
    """Newest first."""
    try:
        lines = _path(ctx).read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _append(ctx: Any, entry: dict[str, Any]) -> None:
    path = _path(ctx)
    with _lock:
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            lines = path.read_text(encoding="utf-8").splitlines()
            if len(lines) > KEEP * 2:
                tmp = path.with_suffix(".tmp")
                tmp.write_text("\n".join(lines[-KEEP:]) + "\n", encoding="utf-8")
                tmp.replace(path)
        except OSError as exc:
            log.warning("crash_record_failed", error=str(exc))


def counted(ctx: Any, device_id: str, count: int | None) -> bool:
    """Whether a device's running crash count went up since we last heard it
    (kept across restarts). A count that went down (the app reinstalled) is
    only remembered."""
    if count is None or count < 0:
        return False
    col = ctx.store.collection(COUNTS_COLLECTION, revisions=False)
    try:
        before = int(col.get(device_id).get("count") or 0)
    except Exception:  # noqa: BLE001 - first heard
        before = None
    if before != count:
        col.put(device_id, {"count": count})
    # First heard: a baseline, not a crash (the server may simply be new).
    return before is not None and count > before


def note(
    ctx: Any,
    *,
    kind: Kind,
    device_id: str,
    name: str,
    detail: str = "",
    app_version: str | None = None,
) -> dict[str, Any]:
    entry = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "kind": kind,
        "device": device_id,
        "name": name,
        "app_version": app_version,
        "detail": cut(detail or "", DETAIL_MAX),
    }
    _append(ctx, entry)
    if not _device_allowed(device_id, time.time()):
        # A device crash-looping (or claiming to) is kept, but said once in a
        # while, not on every heartbeat.
        return entry
    try:
        ctx.audit.record(
            actor="", action="device.crash", target=device_id, detail={"kind": kind, "name": name}
        )
    except Exception:  # noqa: BLE001 - Activity is a convenience
        log.info("crash_activity_failed", device=device_id)
    log.warning("device_crash", kind=kind, device=device_id)
    if settings(ctx).send_crash_summaries and dsn() is not None:
        _send_soon(ctx, entry)
    return entry


#: Activity and summaries per device: at most this many crashes an hour.
SAY_PER_DEVICE_HOUR = 5
_said: dict[str, deque[float]] = {}


def _device_allowed(device_id: str, now: float) -> bool:
    with _lock:
        seen = _said.setdefault(device_id, deque(maxlen=SAY_PER_DEVICE_HOUR))
        while seen and now - seen[0] > 3600:
            seen.popleft()
        if len(seen) >= SAY_PER_DEVICE_HOUR:
            return False
        seen.append(now)
        return True


# --- the optional crash-summary hook ---------------------------------------------------


def dsn() -> str | None:
    """A Sentry DSN a self-hoster set, `https://<key>@<host>/<project>`."""
    value = (getenv("CRASH_REPORT_DSN") or "").strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.username or not parts.hostname:
        return None
    if not parts.path.strip("/").isdigit():
        return None
    return value


def summary(entry: dict[str, Any], words: list[str]) -> dict[str, Any]:
    """What leaves: the kind of device, the versions, and the crash's first
    lines, redacted. No device id, no name, no address."""
    from homeframe.system.redact import Redactor

    lines = [line for line in (entry.get("detail") or "").splitlines() if line.strip()][:12]
    text = Redactor(words).text("\n".join(lines))
    return {
        "kind": entry.get("kind"),
        "app_version": entry.get("app_version"),
        "server_version": __version__,
        "trace": text[:2000],
    }


def envelope(value: str, body: dict[str, Any], now: float) -> tuple[str, dict[str, str], bytes]:
    """A Sentry envelope for one event: (url, headers, body)."""
    parts = urlsplit(value)
    project = parts.path.strip("/")
    port = f":{parts.port}" if parts.port else ""
    url = f"https://{parts.hostname}{port}/api/{project}/envelope/"
    event_id = secrets.token_hex(16)
    first = (body.get("trace") or "").splitlines()[:1]
    event = {
        "event_id": event_id,
        "timestamp": now,
        "platform": "other",
        "level": "error",
        "release": f"homeframe@{__version__}",
        "logger": f"homeframe.{body.get('kind')}",
        "message": {"formatted": first[0] if first else f"{body.get('kind')} crashed"},
        "tags": {"device_kind": str(body.get("kind")), "app_version": str(body.get("app_version"))},
        "extra": {"trace": body.get("trace")},
    }
    data = "\n".join(
        [
            json.dumps({"event_id": event_id}),
            json.dumps({"type": "event"}),
            json.dumps(event),
        ]
    ).encode()
    headers = {
        "Content-Type": "application/x-sentry-envelope",
        "X-Sentry-Auth": (
            f"Sentry sentry_version=7, sentry_key={parts.username}, sentry_client=homeframe"
        ),
    }
    return url, headers, data


def _allowed(now: float) -> bool:
    with _lock:
        while _sent and now - _sent[0] > 3600:
            _sent.popleft()
        if len(_sent) >= SEND_PER_HOUR:
            return False
        _sent.append(now)
        return True


async def send_summary(
    ctx: Any, entry: dict[str, Any], *, transport: httpx.AsyncBaseTransport | None = None
) -> bool:
    target = dsn()
    if target is None or not settings(ctx).send_crash_summaries:
        return False
    now = time.time()
    if not _allowed(now):
        return False
    from homeframe.system.report import house_words

    url, headers, data = envelope(target, summary(entry, house_words(ctx)), now)
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False, transport=transport) as c:
            response = await c.post(url, content=data, headers=headers)
        return response.status_code < 300
    except Exception as exc:  # noqa: BLE001 - a summary is never worth an error
        log.info("crash_summary_not_sent", error=type(exc).__name__)
        return False


def _send_soon(ctx: Any, entry: dict[str, Any]) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return  # called off the loop (a thread): skipped, not queued
    task = loop.create_task(send_summary(ctx, entry))
    _pending.add(task)
    task.add_done_callback(_pending.discard)


_pending: set[asyncio.Task[bool]] = set()
