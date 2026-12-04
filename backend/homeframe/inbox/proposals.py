"""The reader's answer, made into proposals a person approves, edits or rejects.

Everything the reader says is checked here before anyone sees it: dates are
dates, a time becomes a moment with the right UTC offset (the house's zone, or
the one the document names, daylight saving included), "every Tuesday" becomes
a repeat rule, names become household members and calendars. Each proposal has
a confidence (the reader's own, lowered when a name or a date was a guess) and
the words it came from, so whoever approves it can see why.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from homeframe.inbox import prompt
from homeframe.inbox.household import (
    Household,
    calendar_for,
    list_for,
    match_people,
    zone_info,
)

MAX_PROPOSALS = 30
TITLE_MAX = 200
SOURCE_MAX = 240
DEFAULT_CONFIDENCE = 0.6
#: Abbreviations a flyer uses, as tz-database zones (DST is the zone's to say).
ZONES = {
    "et": "America/New_York", "est": "America/New_York", "edt": "America/New_York",
    "eastern": "America/New_York",
    "ct": "America/Chicago", "cst": "America/Chicago", "cdt": "America/Chicago",
    "central": "America/Chicago",
    "mt": "America/Denver", "mst": "America/Denver", "mdt": "America/Denver",
    "mountain": "America/Denver",
    "pt": "America/Los_Angeles", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
    "pacific": "America/Los_Angeles",
    "utc": "UTC", "gmt": "UTC", "z": "UTC",
}
DAY_NAMES = {"MO": "Monday", "TU": "Tuesday", "WE": "Wednesday", "TH": "Thursday",
             "FR": "Friday", "SA": "Saturday", "SU": "Sunday"}
_TIME = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?\s*m?\.?\s*$", re.I)


def _str(value: Any, limit: int = TITLE_MAX) -> str:
    return " ".join(str(value or "").split())[:limit]


def _names(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [part for part in re.split(r",| and ", value) if part.strip()]
    if not isinstance(value, list):
        return []
    return [_str(v, 64) for v in value[:8] if _str(v, 64)]


def _confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_CONFIDENCE
    if number > 1:  # a percentage
        number /= 100
    return max(0.0, min(1.0, number))


def parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def parse_time(value: Any) -> time | None:
    """"14:30", "2:30 pm", "9am"; None for empty or nonsense."""
    match = _TIME.match(str(value or ""))
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    half = (match.group(3) or "").lower()
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "p" else 0)
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def document_zone(value: Any, house: Household) -> tuple[tzinfo, str | None]:
    """The zone the document's times are in: the one it names, else the house's.
    The second item says which zone was used when it was not the house's."""
    name = _str(value, 64)
    if not name:
        return house.tz, None
    zone = ZONES.get(name.casefold().replace(".", ""), name)
    found = zone_info(zone)
    if str(found) == "UTC" and zone.upper() not in ("UTC", "GMT", "Z"):
        return house.tz, None  # a zone nobody knows: the house's
    return found, (None if zone == house.zone else zone)


def repeat_rule(kind: str, days: list[str], until: date | None, start: datetime | date,
                tz: tzinfo) -> tuple[str, str]:
    """(RRULE, the words for it) for the reader's repeat hint; ("", "") for none."""
    kind = (kind or "none").casefold()
    if kind not in prompt.REPEATS or kind == "none":
        return "", ""
    parts = [f"FREQ={kind.upper()}"]
    words = {"daily": "every day", "weekly": "every week", "monthly": "every month",
             "yearly": "every year"}[kind]
    days = [d for d in dict.fromkeys(d.upper()[:2] for d in days) if d in DAY_NAMES]
    if kind == "weekly" and days:
        parts.append("BYDAY=" + ",".join(days))
        words = "every " + " and ".join(DAY_NAMES[d] for d in days)
    if until is not None:
        if isinstance(start, datetime):
            last = datetime.combine(until, time(23, 59, 59), tz).astimezone(UTC)
            parts.append("UNTIL=" + last.strftime("%Y%m%dT%H%M%SZ"))
        else:
            parts.append("UNTIL=" + until.strftime("%Y%m%d"))
        words += f" until {until.strftime('%b')} {until.day}"
    return ";".join(parts), words


def _event(raw: dict[str, Any], house: Household) -> dict[str, Any] | None:
    title = _str(raw.get("title"))
    day = parse_date(raw.get("date"))
    if not title or day is None:
        return None
    tz, named_zone = document_zone(raw.get("timezone"), house)
    starts, ends = parse_time(raw.get("start_time")), parse_time(raw.get("end_time"))
    last_day = parse_date(raw.get("end_date")) or day
    warnings: list[str] = []
    out: dict[str, Any] = {"kind": "event", "title": title}
    if starts is None:
        out["all_day"] = True
        last_day = max(last_day, day)
        out["start"], out["end"] = day.isoformat(), (last_day + timedelta(days=1)).isoformat()
        first: datetime | date = day
    else:
        out["all_day"] = False
        begin = datetime.combine(day, starts, tz)
        if ends is not None:
            finish = datetime.combine(last_day, ends, tz)
            if finish <= begin:  # "7 pm to 1 am"
                finish += timedelta(days=1)
        else:
            finish = begin + timedelta(hours=1)
            warnings.append("No end time was given: one hour.")
        # Shown and written in the house's zone; the instant is the document's.
        out["start"] = begin.astimezone(house.tz).isoformat()
        out["end"] = finish.astimezone(house.tz).isoformat()
        first = begin
        if named_zone:
            warnings.append(f"The document's times are {named_zone}: changed to the house's.")
    rrule, words = repeat_rule(str(raw.get("repeat") or ""), list(raw.get("repeat_days") or []),
                               parse_date(raw.get("repeat_until")), first, tz)
    out["rrule"], out["repeat"] = rrule, words
    out["location"] = _str(raw.get("location"), 255)
    out["notes"] = _str(raw.get("notes"), 500)
    if day < house.today and not rrule:
        warnings.append("This date has passed.")
    out["warnings"] = warnings
    return out


def _task(raw: dict[str, Any], house: Household) -> dict[str, Any] | None:
    title = _str(raw.get("title"))
    if not title:
        return None
    due = parse_date(raw.get("due"))
    return {"kind": "todo", "title": title, "due": due.isoformat() if due else "",
            "list": list_for(_str(raw.get("list"), 80), house) or "", "warnings": []}


def _meal(raw: dict[str, Any], house: Household) -> dict[str, Any] | None:
    title = _str(raw.get("title"))
    day = parse_date(raw.get("date"))
    if not title or day is None:
        return None
    slot = _str(raw.get("slot"), 16).casefold()
    warnings = [] if house.meals else ["Meal planning is not set up (Mealie, under Connections)."]
    return {"kind": "meal", "title": title, "date": day.isoformat(),
            "slot": slot if slot in prompt.SLOTS else "dinner", "warnings": warnings}


def build(answer: dict[str, Any], house: Household) -> tuple[str, list[dict[str, Any]]]:
    """(the document's short name, its proposals) from the reader's answer."""
    out: list[dict[str, Any]] = []
    makers = (("events", _event), ("tasks", _task), ("meals", _meal))
    for key, make in makers:
        entries = answer.get(key)
        if not isinstance(entries, list):
            continue
        for raw in entries:
            if len(out) >= MAX_PROPOSALS:
                break
            if not isinstance(raw, dict):
                continue
            proposal = make(raw, house)
            if proposal is None:
                continue
            said = _names(raw.get("who"))
            people, sure = match_people(said, house.members)
            confidence = min(_confidence(raw.get("confidence")), sure)
            if "This date has passed." in proposal["warnings"]:
                confidence = min(confidence, 0.5)
            if proposal["kind"] == "event":
                proposal["calendar"] = calendar_for(people, house) or ""
            proposal.update({
                "id": secrets.token_hex(4),
                "status": "proposed",
                "confidence": round(confidence, 2),
                "source": _str(raw.get("source"), SOURCE_MAX),
                "who": [{"id": m.id, "name": m.name} for m in people],
                "who_said": said,
            })
            out.append(proposal)
    return _str(answer.get("title"), 80), out


def headline(count: int, title: str, fallback: str) -> str:
    """"3 things from the school flyer": what the phone's notification says."""
    what = title or fallback
    if count == 1:
        return f"1 thing from {what}"
    return f"{count} things from {what}"
