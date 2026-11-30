"""Local time is Home Assistant's when nobody chose a time zone (core/timezone.py)."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from homeframe.core import timezone


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "Etc/UTC")
    monkeypatch.setattr(timezone, "_set_by_env", False)
    time.tzset()
    yield
    monkeypatch.setenv("TZ", "Etc/UTC")
    time.tzset()


def test_home_assistants_zone_is_adopted() -> None:
    class HA:
        async def send_command(self, kind):
            assert kind == "get_config"
            return {"time_zone": "America/New_York"}

    asyncio.run(timezone.follower(HA())())

    assert os.environ["TZ"] == "America/New_York"
    assert time.tzname[0] in ("EST", "EDT")


def test_a_chosen_zone_wins(monkeypatch) -> None:
    monkeypatch.setattr(timezone, "_set_by_env", True)

    assert timezone.adopt("America/New_York") is False
    assert os.environ["TZ"] == "Etc/UTC"


def test_nonsense_and_failures_change_nothing() -> None:
    assert timezone.adopt("Not/AZone") is False
    assert timezone.adopt(None) is False

    class Down:
        async def send_command(self, kind):
            raise ConnectionError("down")

    asyncio.run(timezone.follower(Down())())
    assert os.environ["TZ"] == "Etc/UTC"


def test_the_day_starts_at_local_midnight_on_a_daylight_saving_change_day(monkeypatch) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    # 2026-11-01: clocks went back at 2 AM, so 07:45 is PST but midnight was PDT.
    now = datetime(2026, 11, 1, 7, 45).astimezone()
    midnight = datetime(2026, 11, 1).timestamp()
    assert now.replace(hour=0, minute=0).timestamp() != midnight  # the old, hour-off way
    assert timezone.start_of_day(now).timestamp() == midnight
    assert timezone.start_of_day(now, 1).timestamp() == datetime(2026, 11, 2).timestamp()
    zoned = datetime(2026, 11, 1, 7, 45, tzinfo=ZoneInfo("America/Los_Angeles"))
    assert timezone.start_of_day(zoned).timestamp() == midnight
    assert timezone.start_of_day(datetime(2026, 11, 1, 7, 45)) == datetime(2026, 11, 1)
