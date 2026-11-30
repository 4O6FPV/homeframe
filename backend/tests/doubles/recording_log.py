"""A stand-in for a module's structlog logger, for asserting on log lines.

`core/logging.py` configures structlog with `cache_logger_on_first_use=True`
and a `PrintLoggerFactory`, so `caplog` and `capture_logs` see nothing after
the first test has touched a logger. The only reliable way to assert a line
was written is to replace the module-level `log` for the duration of a test:

    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.ha.client.log", recorder)
    ...
    assert recorder.events("ha_ready")[-1] == {"subscriptions": 1, "live": 1}
"""

from __future__ import annotations

from typing import Any


class RecordingLog:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict[str, Any]]] = []

    def _record(self, level: str, event: str, **kwargs: Any) -> None:
        self.lines.append((level, event, kwargs))

    def debug(self, event: str, **kwargs: Any) -> None:
        self._record("debug", event, **kwargs)

    def info(self, event: str, **kwargs: Any) -> None:
        self._record("info", event, **kwargs)

    def warning(self, event: str, **kwargs: Any) -> None:
        self._record("warning", event, **kwargs)

    def error(self, event: str, **kwargs: Any) -> None:
        self._record("error", event, **kwargs)

    def exception(self, event: str, **kwargs: Any) -> None:
        self._record("exception", event, **kwargs)

    def events(self, name: str) -> list[dict[str, Any]]:
        """The kwargs of every line with this event name, in order."""
        return [kwargs for _level, event, kwargs in self.lines if event == name]

    def levels(self, name: str) -> list[str]:
        return [level for level, event, _kwargs in self.lines if event == name]

    def count(self, name: str) -> int:
        return len(self.events(name))
