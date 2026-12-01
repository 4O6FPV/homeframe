"""Countdowns: birthdays, trips, the last day of school. Pure.

A countdown shows from `show_days` before its day until the day itself. A
yearly one (a birthday) comes round again: its next day is this year's, or
next year's once this year's has passed; 29 February falls on the 28th in
other years. Screens word it ("Mia's birthday in 4 days", "Today: Mia's
birthday") from `days`, so the words translate.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from homeframe.standalone.model import Countdown


def next_day(countdown: Countdown, today: date) -> date | None:
    day = date.fromisoformat(countdown.date)
    if not countdown.yearly:
        return day if day >= today else None
    for year in (today.year, today.year + 1):
        try:
            candidate = day.replace(year=year)
        except ValueError:  # 29 February in a common year
            candidate = date(year, 2, 28)
        if candidate >= today:
            return candidate
    return None


def showing(countdowns: list[Countdown], today: date, *, limit: int = 3) -> list[dict[str, Any]]:
    """The countdowns to show today, soonest first."""
    out: list[dict[str, Any]] = []
    for countdown in countdowns:
        day = next_day(countdown, today)
        if day is None:
            continue
        days = (day - today).days
        if days > countdown.show_days:
            continue
        item: dict[str, Any] = {
            "id": countdown.id,
            "title": countdown.title,
            "emoji": countdown.emoji,
            "date": day.isoformat(),
            "days": days,
            "yearly": countdown.yearly,
            "person": countdown.person,
        }
        if countdown.yearly:
            first = date.fromisoformat(countdown.date)
            # "turns 8": only when the first date looks like a birth year.
            if first.year > 1900 and first.year < day.year:
                item["years"] = day.year - first.year
        out.append(item)
    out.sort(key=lambda c: (c["days"], c["title"]))
    return out[:limit]
