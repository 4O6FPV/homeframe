"""A TV slideshow photo's caption, as facts the TV words itself (#240, from #161).

A TV's screensaver says a line under some pictures: a memory ("On this day ·
2021", "Oct 26, 2024 · 2 years ago", "This week in 2021", "Sam's birthday")
or whose drawing it is ("Mia · March 2024"). The server used to send those
lines in English only (tv/tv_api.py `screensaver_captions`). It now also sends
what each line says as facts (`screensaver_caption_parts`), and the TV app
writes them in its own language with its own date formats (Captions.kt):

- `{"kind": "this_day", "year": 2021}`
- `{"kind": "near", "date": "2024-10-26", "years": 2}`
- `{"kind": "week", "year": 2021}`
- `{"kind": "birthday", "name": "Sam"}`
- `{"kind": "drawing", "by": "Mia", "month": "2024-03"}` (`month` may be "")

The English line (`words`) stays for an app too old to know the facts.
"""

from __future__ import annotations

import datetime
from typing import Any

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


def memory(taken: datetime.datetime | datetime.date, today: datetime.date) -> dict[str, Any]:
    """A photo from around today's date in a past year: the same day, or near it."""
    if (taken.month, taken.day) == (today.month, today.day):
        return {"kind": "this_day", "year": taken.year}
    day = taken.date() if isinstance(taken, datetime.datetime) else taken
    return {"kind": "near", "date": day.isoformat(), "years": today.year - taken.year}


def rule_memory(found: dict[str, Any]) -> dict[str, Any]:
    """A memory the photo rules found (pictures/rules.py `with_memories`)."""
    if found.get("kind") == "birthday":
        return {"kind": "birthday", "name": str(found.get("name") or "")}
    kind = "this_day" if found.get("kind") == "this_day" else "week"
    try:
        year = int(found.get("year") or 0)
    except (TypeError, ValueError):
        year = 0
    return {"kind": kind, "year": year}


def drawing(by: str, month: str) -> dict[str, Any]:
    """Whose drawing it is, and the month it was drawn ("2024-03"; "" unknown)."""
    return {"kind": "drawing", "by": by, "month": month}


def words(parts: dict[str, Any]) -> str:
    """The line in English, as a TV said it before it worded the facts itself."""
    kind = parts.get("kind")
    if kind == "this_day":
        return f"On this day · {parts.get('year')}"
    if kind == "week":
        return f"This week in {parts.get('year')}"
    if kind == "birthday":
        return f"{parts.get('name')}’s birthday"
    if kind == "near":
        day = datetime.date.fromisoformat(str(parts.get("date")))
        years = int(parts.get("years") or 0)
        ago = "last year" if years == 1 else f"{years} years ago"
        return f"{_MONTHS[day.month - 1][:3]} {day.day}, {day.year} · {ago}"
    if kind == "drawing":
        by, month = str(parts.get("by") or ""), str(parts.get("month") or "")
        if not month:
            return by
        year, _, number = month.partition("-")
        return f"{by} · {_MONTHS[int(number) - 1]} {year}"
    return ""
