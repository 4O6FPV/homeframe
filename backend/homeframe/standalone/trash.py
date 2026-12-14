"""Trash day (#157): the weekday the bins go out, and the weeks recycling goes with them. Pure.

The household picks a weekday. Recycling goes out every week, never, or every
other week; for every other week they name one day in a week it does go out,
and the weeks are counted from that week's Monday, forward and back.

The screens say it twice: from the evening before (`evening_from`, 5:00 PM
unless changed) and all of the day itself. Screens word it ("Trash goes out
tomorrow", "Trash and recycling day") from `when` and `recycling`, so the
words translate.

Holidays (#136): the household lists the days the hauler takes off. A
holiday on or before the pickup day in the same week (Monday to the pickup
day) moves that week's pickup a day later, the way most haulers do it; the
screens then add "moved for the holiday". A holiday after the pickup day, or
in another week, moves nothing. With `holiday_country` set, the hauler's
usual days off are looked up too (standalone/holidays.py), less the ones
the household turned off; the typed-in days always count.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from homeframe.standalone import holidays as hauler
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


def week_pickup(trash: TrashDay, monday: date) -> tuple[date, date]:
    """The week starting `monday`: its usual pickup day, and the day it
    actually happens (a day later when a holiday comes first that week)."""
    assert trash.weekday is not None
    usual = monday + timedelta(days=trash.weekday)
    holidays = days_off(trash, {monday.year, usual.year})
    moved = any(monday <= day <= usual for day in holidays)
    return usual, usual + timedelta(days=1) if moved else usual


def days_off(trash: TrashDay, years: set[int]) -> set[date]:
    """The days with no pickup: the typed-in ones, and with a country picked,
    the looked-up ones for `years` less the ones the household turned off."""
    typed = {date.fromisoformat(day) for day in trash.holidays}
    found = hauler.looked_up(trash.holiday_country, years | {y + 1 for y in years},
                             trash.skip_holidays)
    return typed | {day for _key, day in found}


def next_pickups(trash: TrashDay, today: date) -> tuple[date, date] | None:
    """The next pickup, today included, as (usual day, actual day); None with
    no weekday picked. Last week's is looked at too: a Sunday pickup a holiday
    moved lands on this week's Monday."""
    if trash.weekday is None:
        return None
    monday = today - timedelta(days=today.weekday())
    for offset in (-1, 0, 1):
        usual, actual = week_pickup(trash, monday + timedelta(weeks=offset))
        if actual >= today:
            return usual, actual
    return None  # pragma: no cover - next week's pickup is always ahead


def next_pickup(trash: TrashDay, today: date) -> date | None:
    """The next pickup day, today included, holidays counted; None with no weekday picked."""
    found = next_pickups(trash, today)
    return found[1] if found else None


def showing(trash: TrashDay, now: datetime) -> dict[str, Any] | None:
    """What the screens say now: `{when: "today"|"tomorrow", date, recycling,
    moved}`, or None outside the evening before and the day."""
    found = next_pickups(trash, now.date())
    if found is None:
        return None
    usual, pickup = found
    days = (pickup - now.date()).days
    if days == 0:
        when = "today"
    elif days == 1 and now.time() >= time.fromisoformat(trash.evening_from):
        when = "tomorrow"
    else:
        return None
    # Recycling follows the week it belongs to, wherever the holiday put it.
    return {"when": when, "date": pickup.isoformat(), "recycling": recycling_on(trash, usual),
            "moved": pickup != usual}
