"""Agent logging.

Deliberately not structlog: the agent runs on a Pi that may have nothing but
the base Python, and journald wants plain lines anyway. Keyword arguments are
rendered inline so a log line is still greppable by key.
"""

from __future__ import annotations

import logging
import sys


class _KeywordLogger:
    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def _emit(self, level: int, event: str, **fields: object) -> None:
        if fields:
            rendered = " ".join(f"{key}={value!r}" for key, value in sorted(fields.items()))
            self._logger.log(level, "%s %s", event, rendered)
        else:
            self._logger.log(level, "%s", event)

    def debug(self, event: str, **fields: object) -> None:
        self._emit(logging.DEBUG, event, **fields)

    def info(self, event: str, **fields: object) -> None:
        self._emit(logging.INFO, event, **fields)

    def warning(self, event: str, **fields: object) -> None:
        self._emit(logging.WARNING, event, **fields)

    def error(self, event: str, **fields: object) -> None:
        self._emit(logging.ERROR, event, **fields)

    def exception(self, event: str, **fields: object) -> None:
        """An error with the traceback of the exception being handled."""
        rendered = " ".join(f"{key}={value!r}" for key, value in sorted(fields.items()))
        # Called from inside an `except`, which is where the traceback comes from.
        self._logger.error(
            "%s %s" if rendered else "%s%s", event, rendered, exc_info=sys.exc_info()
        )


def configure(level: str = "INFO") -> None:
    logging.basicConfig(
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(levelname)s %(name)s %(message)s",
    )


def set_level(level: str) -> None:
    """Change verbosity on a running agent — how a served log_level lands."""
    logging.getLogger().setLevel(getattr(logging, level.upper(), logging.INFO))


def get_logger(name: str) -> _KeywordLogger:
    return _KeywordLogger(logging.getLogger(name))
