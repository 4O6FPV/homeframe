"""Repeating calendar events (#129): the rule a screen may send, checked here.

A screen's event sheet says how an event repeats as an iCalendar RRULE
(RFC 5545 §3.3.10), the form Home Assistant's calendar commands take and
pass to the calendar unchanged (`calendar/event/create` and `/update`; the
`calendar.create_event` service has no rule). Home Assistant checks only that
the rule parses and that its FREQ is one of four; this checks what the sheet
can make, so a hand-made request cannot ask a calendar for a rule every
minute, forever, or one no family calendar app reads back:

- FREQ: DAILY, WEEKLY, MONTHLY or YEARLY (Home Assistant's own four);
- INTERVAL: every 1 to 99 of them;
- BYDAY: weekdays (MO…SU), with an ordinal for "the second Tuesday" (2TU,
  -1FR) on a monthly or yearly rule; BYMONTHDAY 1–31 or -1; BYMONTH 1–12;
- the end: COUNT (1–730 occurrences) or UNTIL, never both. UNTIL is a date
  (20270630) for an all-day event and a UTC time (20270630T235959Z) for a
  timed one: RFC 5545 asks a zoned DTSTART's UNTIL to be UTC, and Google and
  the `ical` library behind Home Assistant's local calendar refuse a mix.

Time zones and daylight saving are not this file's to work out: Home
Assistant turns the event's start into its own zone (a named zone, not an
offset) before the calendar stores it, so a 9:00 weekly event stays 9:00 on
both sides of a clock change. The screen sends the wall time it meant with
its offset (pages/window-event.js `localIso`).
"""

from __future__ import annotations

import re

FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
MAX_INTERVAL = 99
#: Two years of a daily event: more is a slip, not a plan.
MAX_COUNT = 730
MAX_LENGTH = 255

_DAY = re.compile(r"^([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)$")
_UNTIL_DATE = re.compile(r"^\d{8}$")
_UNTIL_UTC = re.compile(r"^\d{8}T\d{6}Z$")
_ALLOWED = {
    "FREQ", "INTERVAL", "BYDAY", "BYMONTHDAY", "BYMONTH", "BYSETPOS", "COUNT", "UNTIL", "WKST",
}

#: `recurrence_range` values Home Assistant takes: this occurrence and every later one.
THIS_AND_FUTURE = "THISANDFUTURE"


class RuleInvalid(ValueError):
    """The rule as sent is not one a screen makes."""


def _number(value: str, low: int, high: int, what: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise RuleInvalid(f"{what} must be a number") from None
    if not low <= number <= high:
        raise RuleInvalid(f"{what} must be from {low} to {high}")
    return number


def clean_rule(text: str, *, all_day: bool) -> str:
    """The rule, checked and in a stable order; raises RuleInvalid."""
    said = (text or "").strip()
    if said.upper().startswith("RRULE:"):
        said = said[len("RRULE:"):]
    if not said or len(said) > MAX_LENGTH:
        raise RuleInvalid("A repeat must say how often")
    parts: dict[str, str] = {}
    for piece in said.upper().split(";"):
        if not piece:
            continue
        key, sep, value = piece.partition("=")
        if not sep or not value or key not in _ALLOWED:
            raise RuleInvalid(f"Not part of a repeat: {piece[:40]}")
        if key in parts:
            raise RuleInvalid(f"{key} is given twice")
        parts[key] = value
    if parts.get("FREQ") not in FREQS:
        raise RuleInvalid("A repeat is daily, weekly, monthly or yearly")
    if "INTERVAL" in parts:
        _number(parts["INTERVAL"], 1, MAX_INTERVAL, "How often")
    if "COUNT" in parts and "UNTIL" in parts:
        raise RuleInvalid("A repeat ends after a number of times or on a date, not both")
    if "COUNT" in parts:
        _number(parts["COUNT"], 1, MAX_COUNT, "The number of times")
    if "UNTIL" in parts:
        pattern = _UNTIL_DATE if all_day else _UNTIL_UTC
        if not pattern.match(parts["UNTIL"]):
            raise RuleInvalid(
                "An all-day repeat ends on a date" if all_day
                else "A timed repeat ends at a UTC time"
            )
    if "BYDAY" in parts:
        for day in parts["BYDAY"].split(","):
            found = _DAY.match(day)
            if not found:
                raise RuleInvalid(f"Not a weekday: {day[:10]}")
            if found.group(1) and parts["FREQ"] not in ("MONTHLY", "YEARLY"):
                raise RuleInvalid("Only a monthly or yearly repeat has a 'second Tuesday'")
    if "BYMONTHDAY" in parts:
        for day in parts["BYMONTHDAY"].split(","):
            if _number(day, -1, 31, "A day of the month") == 0:
                raise RuleInvalid("A day of the month must be from 1 to 31, or -1")
    if "BYMONTH" in parts:
        for month in parts["BYMONTH"].split(","):
            _number(month, 1, 12, "A month")
    if "BYSETPOS" in parts:
        for pos in parts["BYSETPOS"].split(","):
            _number(pos, -5, 5, "Which one")
    if "WKST" in parts and not _DAY.match(parts["WKST"]):
        raise RuleInvalid("The week must start on a weekday")
    # FREQ first: Home Assistant (dateutil) reads any order, some calendars do not.
    order = ["FREQ", *[key for key in parts if key != "FREQ"]]
    return ";".join(f"{key}={parts[key]}" for key in order)
