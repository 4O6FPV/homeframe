"""The `local_time` line is said daily, not only at boot.

The boot line states the zone and who is in their night window — the one
assertion the tests cannot make about the default clock. The host journal had
rolled the container's first days off by the time anyone looked for it, so a
line said once is a line that is gone. Daily, at midnight, it is always in the
last day of the log.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from homeframe import app as app_module
from homeframe.app import _seconds_until_local_midnight, create_app
from homeframe.core.settings import Settings

PACIFIC = timezone(timedelta(hours=-7))


def test_the_wait_ends_at_the_next_local_midnight() -> None:
    late = datetime(2026, 9, 15, 23, 59, 30, tzinfo=PACIFIC)
    assert _seconds_until_local_midnight(late) == 30.0

    just_past = datetime(2026, 9, 15, 0, 0, 0, tzinfo=PACIFIC)
    assert _seconds_until_local_midnight(just_past) == 86_400.0

    # Local midnight, not UTC midnight: 17:00 Pacific is 00:00 UTC and the
    # wait is still seven hours, because the night windows are local.
    utc_midnight = datetime(2026, 9, 16, 0, 0, tzinfo=UTC).astimezone(PACIFIC)
    assert _seconds_until_local_midnight(utc_midnight) == 7 * 3600


def test_the_wait_is_never_zero() -> None:
    """A clock that lands exactly on the boundary must not spin the loop."""
    boundary = datetime(2026, 9, 16, 0, 0, 0, 0, tzinfo=PACIFIC)
    assert _seconds_until_local_midnight(boundary) >= 1.0
    almost = datetime(2026, 9, 15, 23, 59, 59, 999_999, tzinfo=PACIFIC)
    assert _seconds_until_local_midnight(almost) >= 1.0


def test_the_line_is_said_again_while_the_app_runs(
    settings: Settings, monkeypatch, capsys
) -> None:
    """The lifespan owns a task that re-emits the line each time the wait
    elapses, and it names the trusted networks beside the zone — the other
    deployment fact that fails silently when unset."""
    monkeypatch.setattr(app_module, "_seconds_until_local_midnight", lambda _now: 0.05)
    settings.trusted_local_cidrs = "192.0.2.0/24"
    capsys.readouterr()

    with TestClient(create_app(settings)):
        time.sleep(0.4)

    output = capsys.readouterr()
    logged = output.out + output.err
    assert logged.count("local_time") >= 3  # boot, then at least two re-emits
    assert "192.0.2.0/24" in logged
