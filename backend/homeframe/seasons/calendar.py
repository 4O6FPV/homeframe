"""When a season is on: a window of days each year.

Three kinds of window, as a season stores them (`window`):

    {"kind": "fixed", "start": "10-01", "end": "10-31"}
        the same dates every year; a start after the end wraps the new year
        ("12-26" to "01-02")
    {"kind": "easter", "before": 14, "after": 1}
        days around Western (Gregorian) Easter Sunday
    {"kind": "nth_weekday", "month": 11, "weekday": 3, "nth": 4, "before": 10, "after": 1}
        days around e.g. the 4th Thursday of November (weekday 0 = Monday,
        nth -1 = the last one in the month)

Everything here is a pure function of a date, so the tests pin any day.
"""

from __future__ import annotations

import calendar as _cal
import re
from datetime import date, timedelta
from typing import Any

MONTH_DAY = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")
KINDS = ("fixed", "easter", "nth_weekday")
MAX_DAYS_AROUND = 90


def easter(year: int) -> date:
    """Western Easter Sunday (the anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    """The `nth` `weekday` (0 = Monday) of the month; nth -1 is the last one."""
    days = _cal.monthrange(year, month)[1]
    if nth < 0:
        last = date(year, month, days)
        return last - timedelta(days=(last.weekday() - weekday) % 7)
    first = date(year, month, 1)
    day = first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (nth - 1))
    # A 5th that the month does not have is its last.
    return day if day.month == month else day - timedelta(days=7)


def month_day(year: int, text: str) -> date:
    """"MM-DD" in `year`; 29 February in a common year is the 28th."""
    month, day = int(text[:2]), int(text[3:])
    return date(year, month, min(day, _cal.monthrange(year, month)[1]))


def occurrence(window: dict[str, Any], year: int) -> tuple[date, date]:
    """The window that starts in `year` (its end can be in the next one)."""
    kind = window.get("kind")
    if kind == "fixed":
        start = month_day(year, window["start"])
        end = month_day(year, window["end"])
        if end < start:
            end = month_day(year + 1, window["end"])
        return start, end
    if kind == "easter":
        anchor = easter(year)
    elif kind == "nth_weekday":
        anchor = nth_weekday(year, int(window["month"]), int(window["weekday"]), int(window["nth"]))
    else:
        raise ValueError(f"unknown window kind {kind!r}")
    return (anchor - timedelta(days=int(window.get("before", 0))),
            anchor + timedelta(days=int(window.get("after", 0))))


def current(window: dict[str, Any], today: date) -> tuple[date, date] | None:
    """The occurrence `today` is in, if any (last year's for a window wrapping into this one)."""
    for year in (today.year - 1, today.year):
        start, end = occurrence(window, year)
        if start <= today <= end:
            return start, end
    return None


def is_active(window: dict[str, Any], today: date) -> bool:
    return current(window, today) is not None


def upcoming(window: dict[str, Any], today: date) -> tuple[date, date]:
    """The occurrence on now, else the next one: what the admin shows beside a season."""
    now = current(window, today)
    if now is not None:
        return now
    start, end = occurrence(window, today.year)
    return (start, end) if start > today else occurrence(window, today.year + 1)


def check_window(raw: Any) -> dict[str, Any]:
    """A window from an edit, in shape, or ValueError saying what is wrong."""
    if not isinstance(raw, dict):
        raise ValueError("a season needs a window")
    kind = raw.get("kind")
    if kind == "fixed":
        start, end = str(raw.get("start") or ""), str(raw.get("end") or "")
        if not (MONTH_DAY.match(start) and MONTH_DAY.match(end)):
            raise ValueError("dates are month-day, like 10-01")
        for text in (start, end):
            month, day = int(text[:2]), int(text[3:])
            if day > _cal.monthrange(2024, month)[1]:  # a leap year: 02-29 is allowed
                raise ValueError(f"{text} is not a date")
        return {"kind": "fixed", "start": start, "end": end}

    def days(key: str) -> int:
        value = raw.get(key, 0)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 0 <= value <= MAX_DAYS_AROUND
        ):
            raise ValueError(f"days {key} are 0 to {MAX_DAYS_AROUND}")
        return value

    if kind == "easter":
        return {"kind": "easter", "before": days("before"), "after": days("after")}
    if kind == "nth_weekday":
        month, weekday, nth = raw.get("month"), raw.get("weekday"), raw.get("nth")
        if not (isinstance(month, int) and 1 <= month <= 12):
            raise ValueError("month is 1 to 12")
        if not (isinstance(weekday, int) and 0 <= weekday <= 6):
            raise ValueError("weekday is 0 (Monday) to 6 (Sunday)")
        if not (isinstance(nth, int) and (1 <= nth <= 5 or nth == -1)):
            raise ValueError("which one is 1 to 5, or -1 for the last")
        return {"kind": "nth_weekday", "month": month, "weekday": weekday, "nth": nth,
                "before": days("before"), "after": days("after")}
    raise ValueError(f"a window is one of {', '.join(KINDS)}")
