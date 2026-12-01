"""Structured logging (NFR-8).

JSON in production so panel/HA/auth events are greppable; a human-readable
console renderer for local dev. Every log line carries the event name as a
stable key so we can assert on them in tests and alert on them in ops.
"""

from __future__ import annotations

import logging
import sys

import structlog

from homeframe.core.settings import Settings
from homeframe.system.recent_errors import remember as remember_recent

# Keys whose values must never reach a log sink. The HA long-lived token and
# friends are the whole point of FR-SEC-3; a stack trace or a debug dump is
# just as much a leak as a browser payload.
_REDACTED_KEYS = frozenset(
    {
        "token",
        "access_token",
        "long_lived_token",
        "password",
        "password_hash",
        "pin",
        "pin_hash",
        "device_token",
        "secret",
        "session",
        "csrf_token",
        "authorization",
    }
)

_REDACTED = "***redacted***"


def _redact(_logger: object, _name: str, event_dict: dict) -> dict:
    """Redact sensitive values anywhere in the event dict, recursively."""

    def scrub(value: object, depth: int = 0) -> object:
        if depth > 6:  # bounded: don't walk pathological nesting
            return value
        if isinstance(value, dict):
            return {
                k: (_REDACTED if k.lower() in _REDACTED_KEYS else scrub(v, depth + 1))
                for k, v in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [scrub(v, depth + 1) for v in value]
        return value

    return scrub(event_dict)  # type: ignore[return-value]


def configure_logging(settings: Settings) -> None:
    level = getattr(logging, settings.log_level.upper())

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
        force=True,
    )

    # httpx logs every request as "HTTP Request: GET <full url> ..." at INFO,
    # and a full URL is a credential whenever one travels in the query string.
    # Fully Kiosk's API takes its password that way and has no alternative, so
    # the tablet's password was written to the container log once per poll, in
    # the clear — undoing an encrypted secret store on the way out of the
    # process. Every time these logs were quoted during development the value
    # had to be redacted by hand, which is the tell.
    #
    # Silenced rather than filtered: the line carries a method, a URL and a
    # status, all of which we already log ourselves where they matter, so
    # nothing is lost and no future credential in any query string can leak
    # through it either. WARNING and above still comes through.
    logging.getLogger("httpx").setLevel(max(level, logging.WARNING))

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_format == "json"
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            # A copy of each warning and error, for a problem report
            # (system/recent_errors.py; redacted again before it is shown).
            remember_recent,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
