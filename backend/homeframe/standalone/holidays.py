"""Trash-day holidays looked up, not typed in (#136). Pure, offline, no dependency.

Haulers skip a handful of days, not every public holiday: a US hauler works
Columbus Day and Veterans Day but not Thanksgiving. So this is not a public
holiday calendar but the days haulers commonly take off, by country, worked
out from the rule for each (fixed date, "last Monday in May", Easter), with
the day off moved off a weekend the way that country does it:

- US: Saturday to the Friday before, Sunday to the Monday after (federal
  observance);
- Canada and the UK (England and Wales): to the next weekday that is not
  already a day off (so Christmas and Boxing Day on a weekend become Monday
  and Tuesday).

A household whose hauler works one of these days turns it off by its key
(`TrashDay.skip_holidays`); the days it types in itself always count.
One-off days (a coronation, a state funeral) are not here: type them in.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, timedelta

MONDAY, THURSDAY, FRIDAY, SATURDAY = 0, 3, 4, 5


def easter(year: int) -> date:
    """Easter Sunday (Gregorian; the anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def nth(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th `weekday` of the month (n=-1: the last)."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _fixed(month: int, day: int) -> Callable[[int], date]:
    return lambda year: date(year, month, day)


def _nth(month: int, weekday: int, n: int) -> Callable[[int], date]:
    return lambda year: nth(year, month, weekday, n)


def _victoria_day(year: int) -> date:
    """The Monday before May 25."""
    may24 = date(year, 5, 24)
    return may24 - timedelta(days=may24.weekday())


#: country -> [(key, rule)], in the year's order. Keys are stable: the admin
#: names each one and a household's skips are saved by key.
RULES: dict[str, list[tuple[str, Callable[[int], date]]]] = {
    "US": [
        ("new_year", _fixed(1, 1)),
        ("memorial_day", _nth(5, MONDAY, -1)),
        ("independence_day", _fixed(7, 4)),
        ("labor_day", _nth(9, MONDAY, 1)),
        ("thanksgiving", _nth(11, THURSDAY, 4)),
        ("christmas", _fixed(12, 25)),
    ],
    "CA": [
        ("new_year", _fixed(1, 1)),
        ("good_friday", lambda year: easter(year) - timedelta(days=2)),
        ("victoria_day", _victoria_day),
        ("canada_day", _fixed(7, 1)),
        ("labor_day", _nth(9, MONDAY, 1)),
        ("thanksgiving_ca", _nth(10, MONDAY, 2)),
        ("christmas", _fixed(12, 25)),
        ("boxing_day", _fixed(12, 26)),
    ],
    "GB": [
        ("new_year", _fixed(1, 1)),
        ("good_friday", lambda year: easter(year) - timedelta(days=2)),
        ("easter_monday", lambda year: easter(year) + timedelta(days=1)),
        ("early_may", _nth(5, MONDAY, 1)),
        ("spring_bank", _nth(5, MONDAY, -1)),
        ("summer_bank", _nth(8, MONDAY, -1)),
        ("christmas", _fixed(12, 25)),
        ("boxing_day", _fixed(12, 26)),
    ],
}

COUNTRIES = tuple(RULES)


def for_year(country: str, year: int) -> list[tuple[str, date]]:
    """(key, the day off) for each of the country's hauler holidays in `year`,
    moved off a weekend; empty for a country not known here."""
    rules = RULES.get(country.upper(), [])
    days = [(key, rule(year)) for key, rule in rules]
    out: list[tuple[str, date]] = []
    taken = {day for _key, day in days if day.weekday() < SATURDAY}
    for key, day in days:
        if day.weekday() >= SATURDAY:
            if country.upper() == "US":
                day += timedelta(days=-1 if day.weekday() == SATURDAY else 1)
            else:
                day += timedelta(days=7 - day.weekday())
                while day in taken:
                    day += timedelta(days=1)
                taken.add(day)
        out.append((key, day))
    return out


def looked_up(country: str | None, years: Iterable[int],
              skip: Iterable[str] = ()) -> list[tuple[str, date]]:
    """Every looked-up day off in `years`, less the ones the household skips."""
    if not country:
        return []
    skipped = set(skip)
    return sorted(((key, day) for year in sorted(set(years))
                   for key, day in for_year(country, year) if key not in skipped),
                  key=lambda pair: pair[1])


def upcoming(country: str | None, today: date, days: int = 365) -> list[tuple[str, date]]:
    """The looked-up days off from `today` for about a year, none skipped: what
    the admin lists, each with its own switch."""
    end = today + timedelta(days=days)
    return [(key, day) for key, day in looked_up(country, range(today.year, end.year + 2))
            if today <= day <= end]
