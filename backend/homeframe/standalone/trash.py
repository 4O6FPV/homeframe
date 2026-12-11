"""Trash day (#157): the weekday the bins go out, and the weeks recycling goes with them. Pure.

The household picks a weekday. Recycling goes out every week, never, or every
other week; for every other week they name one day in a week it does go out,
and the weeks are counted from that week's Monday, forward and back.

The screens say it twice: from the evening before (`evening_from`, 5:00 PM
unless changed) and all of the day itself. Screens word it ("Trash goes out
tomorrow", "Trash and recycling day") from `when` and `recycling`, so the
words translate. Nothing is skipped: a holiday that moves the pickup is not
known here.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from homeframe.standalone.model import TrashDay


def recycling_on(trash: TrashDay, day: date) -> bool:
    """Whether recycling goes out with the trash on `day` (a pickup day)."""
    if trash.recycling == "every":
        return True
    if trash.recycling != "alternate" or not trash.recycling_starts:
        return False
    first = date.fromisoformat(trash.recycling_starts)
    first_monday = first - timedelta(days=first.weekday())
    monday = day - timedelta(days=day.weekday())
    return ((monday - first_monday).days // 7) % 2 == 0


def next_pickup(trash: TrashDay, today: date) -> date | None:
    """The next pickup day, today included; None with no weekday picked."""
    if trash.weekday is None:
        return None
    return today + timedelta(days=(trash.weekday - today.weekday()) % 7)


def showing(trash: TrashDay, now: datetime) -> dict[str, Any] | None:
    """What the screens say now: `{when: "today"|"tomorrow", date, recycling}`,
    or None outside the evening before and the day."""
    pickup = next_pickup(trash, now.date())
    if pickup is None:
        return None
    days = (pickup - now.date()).days
    if days == 0:
        when = "today"
    elif days == 1 and now.time() >= time.fromisoformat(trash.evening_from):
        when = "tomorrow"
    else:
        return None
    return {"when": when, "date": pickup.isoformat(), "recycling": recycling_on(trash, pickup)}
