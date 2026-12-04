"""An e-ink display that has missed its check-ins is said to be overdue (#134).

Its glass keeps the last face whatever happens to it, so the admin is the only
place a flat battery or a lost Wi-Fi can show.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.eink.models import EinkDisplay

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def display(**fields) -> EinkDisplay:
    return EinkDisplay(id="hall-eink", name="Hall", protocol="esphome",
                       model="reterminal_e1001", width=800, height=480, **fields)


def test_a_display_back_within_twice_its_interval_and_five_minutes_is_not_overdue() -> None:
    seen = (NOW - timedelta(seconds=900 * 2 + 299)).isoformat()
    assert display(last_seen=seen, last_refresh_seconds=900).overdue(NOW) is False


def test_a_display_that_missed_its_check_ins_is_overdue() -> None:
    seen = (NOW - timedelta(seconds=900 * 2 + 301)).isoformat()
    shown = display(last_seen=seen, last_refresh_seconds=900).public(NOW)
    assert shown["overdue"] is True


def test_never_seen_or_never_told_an_interval_is_not_overdue() -> None:
    assert display().public(NOW)["overdue"] is False
    long_ago = (NOW - timedelta(days=3)).isoformat()
    assert display(last_seen=long_ago).overdue(NOW) is False
