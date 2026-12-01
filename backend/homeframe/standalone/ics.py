"""Calendars from a link: iCalendar (ICS) feeds and CalDAV, without Home Assistant.

Most families already have a calendar that can hand out a read-only link:

- Google Calendar: Settings → the calendar → "Secret address in iCal format"
- iCloud: the calendar's share button → Public Calendar → copy link (webcal://)
- Outlook.com / Microsoft 365: Settings → Calendar → Shared calendars →
  Publish a calendar → the ICS link
- Nextcloud, Fastmail, Proton (share link), school and sports-club feeds

A feed is fetched by the server on the refresh interval the household chose,
expanded for the window asked for (recurrence through `recurring_ical_events`,
which handles RRULE/RDATE/EXDATE, moved occurrences (RECURRENCE-ID) and time
zones), and turned into the same event shape Home Assistant's
`calendar.get_events` returns, so every reader of calendars (the screens'
calendar tile, the morning brief, the trip countdown, e-ink, the TVs) takes
these unchanged:

    {"summary", "start", "end", "description", "location"}

`start`/`end` are ISO strings: a date ("2026-12-01") for an all-day event, a
zone-aware date-time otherwise. All-day `end` is exclusive, as in iCalendar
and Home Assistant.

CalDAV is optional: a calendar collection URL plus a user name and an *app
password* (iCloud, Fastmail and Google all issue one), queried with a
`calendar-query` REPORT for the window. The same parser reads what it returns.

Nothing here talks to anything the household did not paste in. A failed
refresh keeps the last good copy (and says when it was), so a feed that is
down for an hour does not empty the kitchen screen.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any
from xml.etree import ElementTree as ET

import httpx

from homeframe.core.logging import get_logger

log = get_logger(__name__)

# A family calendar is tens of kilobytes; a school's whole-year feed a few
# hundred. Anything past this is not a calendar a screen should be parsing.
MAX_FEED_BYTES = 8 * 1024 * 1024
FETCH_TIMEOUT = 20.0
# How many occurrences one window may expand to: a malformed RRULE (every
# minute, forever) must not hang the server.
MAX_OCCURRENCES = 2000
USER_AGENT = "Homeframe calendar reader"


class FeedError(Exception):
    """The feed could not be fetched or read; `code` is a stable reason."""

    def __init__(self, message: str, *, code: str = "unreachable") -> None:
        super().__init__(message)
        self.code = code


def normalise_url(url: str) -> str:
    """`webcal://` (what iCloud and Outlook hand out) is just https."""
    url = (url or "").strip()
    lower = url.lower()
    if lower.startswith("webcal://"):
        return "https://" + url[len("webcal://") :]
    if lower.startswith("webcals://"):
        return "https://" + url[len("webcals://") :]
    return url


def valid_url(url: str) -> bool:
    url = normalise_url(url)
    return url.lower().startswith(("http://", "https://")) and len(url) <= 2048 and " " not in url


def redact_url(url: str) -> str:
    """A feed URL is a secret (Google's "secret address"): show only its host."""
    try:
        parsed = httpx.URL(normalise_url(url))
        return f"{parsed.scheme}://{parsed.host}/…" if parsed.host else "…"
    except Exception:  # noqa: BLE001 - any malformed URL is just hidden
        return "…"


# --- parsing ---------------------------------------------------------------


def _as_iso(value: date | datetime, zone: tzinfo) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            # A "floating" time: wall-clock time wherever the screen is.
            value = value.replace(tzinfo=zone)
        return value.isoformat()
    return value.isoformat()


def _instant(value: date | datetime, zone: tzinfo) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=zone)
    return datetime(value.year, value.month, value.day, tzinfo=zone)


def _text(component: Any, key: str) -> str:
    value = component.get(key)
    if value is None:
        return ""
    return str(value).strip()


def parse_calendar(
    data: bytes | str,
    start: datetime,
    end: datetime,
    zone: tzinfo,
) -> list[dict[str, Any]]:
    """Every occurrence of every event in `data` that overlaps [start, end).

    Raises FeedError("not_a_calendar") when `data` is not iCalendar at all
    (an HTML sign-in page is the usual culprit: a private link pasted instead
    of the secret one).
    """
    import icalendar  # noqa: PLC0415 - heavy import, only when a feed is read
    import recurring_ical_events  # noqa: PLC0415

    raw = data.encode() if isinstance(data, str) else data
    head = raw[:2048].lstrip().upper()
    if b"BEGIN:VCALENDAR" not in head:
        raise FeedError("That link did not return a calendar.", code="not_a_calendar")
    try:
        calendar = icalendar.Calendar.from_ical(raw)
    except Exception as exc:  # noqa: BLE001 - malformed feeds come in every shape
        raise FeedError(f"The calendar could not be read: {exc}", code="unreadable") from exc
    try:
        query = recurring_ical_events.of(calendar, skip_bad_series=True)
        occurrences = []
        # `after` is lazy and in start order, so a runaway rule (every minute,
        # forever) stops at the window's end or the cap instead of expanding whole.
        for index, event in enumerate(query.after(start)):
            first = event.get("DTSTART")
            if first is not None and _instant(first.dt, zone) >= end:
                break
            if index >= MAX_OCCURRENCES:
                log.warning("ics_occurrences_capped", cap=MAX_OCCURRENCES)
                break
            occurrences.append(event)
    except Exception as exc:  # noqa: BLE001
        raise FeedError(
            f"The calendar's repeats could not be worked out: {exc}", code="unreadable"
        ) from exc

    events: list[dict[str, Any]] = []
    for event in occurrences:
        if _text(event, "STATUS").upper() == "CANCELLED":
            continue
        dtstart = event.get("DTSTART")
        if dtstart is None:
            continue
        first = dtstart.dt
        dtend = event.get("DTEND")
        if dtend is not None:
            last = dtend.dt
        elif event.get("DURATION") is not None:
            last = first + event.get("DURATION").dt
        elif isinstance(first, datetime):
            last = first
        else:
            last = first + timedelta(days=1)
        # An all-day event whose end is a date-time (some exporters) is still all day.
        if not isinstance(first, datetime) and isinstance(last, datetime):
            last = last.date()
        events.append(
            {
                "summary": _text(event, "SUMMARY") or "Busy",
                "start": _as_iso(first, zone),
                "end": _as_iso(last, zone),
                "description": _text(event, "DESCRIPTION"),
                "location": _text(event, "LOCATION"),
                "uid": _text(event, "UID"),
            }
        )
    events.sort(key=lambda e: (_sort_key(e["start"], zone), e["summary"]))
    return events


def _sort_key(value: str, zone: tzinfo) -> float:
    try:
        if len(value) == 10:
            d = date.fromisoformat(value)
            return datetime(d.year, d.month, d.day, tzinfo=zone).timestamp()
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def calendar_name(data: bytes | str) -> str:
    """The feed's own name (X-WR-CALNAME), for a sensible default label."""
    raw = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    for line in raw.splitlines()[:200]:
        if line.upper().startswith("X-WR-CALNAME"):
            _, _, name = line.partition(":")
            return name.strip()[:80]
    return ""


# --- fetching --------------------------------------------------------------


async def _read_limited(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_FEED_BYTES:
            raise FeedError("The calendar is too large to show.", code="too_large")
        chunks.append(chunk)
    return b"".join(chunks)


async def fetch_ics(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    url = normalise_url(url)
    if not valid_url(url):
        raise FeedError("That is not a web link.", code="bad_url")
    try:
        async with httpx.AsyncClient(
            timeout=FETCH_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "text/calendar, */*;q=0.5"},
            transport=transport,
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code in (401, 403):
                    raise FeedError(
                        "The calendar asked for a password: use its secret or public link.",
                        code="denied",
                    )
                if response.status_code == 404:
                    raise FeedError("Nothing is at that link any more.", code="not_found")
                if response.status_code >= 400:
                    raise FeedError(
                        f"The calendar's server answered {response.status_code}.",
                        code="unreachable",
                    )
                return await _read_limited(response)
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
        raise FeedError(
            f"Could not reach the calendar: {exc.__class__.__name__}", code="unreachable"
        ) from exc


_CALDAV_QUERY = """<?xml version="1.0" encoding="utf-8"?>
<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop><c:calendar-data/></d:prop>
  <c:filter>
    <c:comp-filter name="VCALENDAR">
      <c:comp-filter name="VEVENT">
        <c:time-range start="{start}" end="{end}"/>
      </c:comp-filter>
    </c:comp-filter>
  </c:filter>
</c:calendar-query>"""


def _caldav_stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def caldav_payloads(xml_body: bytes) -> list[bytes]:
    """The calendar-data of each response in a multistatus answer."""
    try:
        root = ET.fromstring(xml_body)  # noqa: S314 - answer from a server the household named
    except ET.ParseError as exc:
        raise FeedError("The CalDAV server's answer could not be read.", code="unreadable") from exc
    out: list[bytes] = []
    for element in root.iter("{urn:ietf:params:xml:ns:caldav}calendar-data"):
        if element.text and "BEGIN:VCALENDAR" in element.text:
            out.append(element.text.encode())
    return out


async def fetch_caldav(
    url: str,
    username: str,
    password: str,
    start: datetime,
    end: datetime,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[bytes]:
    if not valid_url(url):
        raise FeedError("That is not a web link.", code="bad_url")
    body = _CALDAV_QUERY.format(start=_caldav_stamp(start), end=_caldav_stamp(end))
    try:
        async with httpx.AsyncClient(
            timeout=FETCH_TIMEOUT,
            follow_redirects=True,
            auth=httpx.BasicAuth(username, password),
            headers={
                "User-Agent": USER_AGENT,
                "Depth": "1",
                "Content-Type": "application/xml; charset=utf-8",
            },
            transport=transport,
        ) as client:
            response = await client.request("REPORT", normalise_url(url), content=body.encode())
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
        raise FeedError(
            f"Could not reach the CalDAV server: {exc.__class__.__name__}", code="unreachable"
        ) from exc
    if response.status_code in (401, 403):
        raise FeedError("The CalDAV server refused the user name or app password.", code="denied")
    if response.status_code == 404:
        raise FeedError("No calendar at that address.", code="not_found")
    if response.status_code not in (200, 207):
        raise FeedError(f"The CalDAV server answered {response.status_code}.", code="unreachable")
    if len(response.content) > MAX_FEED_BYTES:
        raise FeedError("The calendar is too large to show.", code="too_large")
    return caldav_payloads(response.content)


# --- a cached feed -----------------------------------------------------------


@dataclass
class FeedCache:
    """The last good copy of one feed and when it was fetched."""

    data: list[bytes] = field(default_factory=list)
    fetched_at: float = 0.0
    window: tuple[datetime, datetime] | None = None
    error: str = ""
    error_code: str = ""
    error_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def fresh(self, max_age: float, now: float | None = None) -> bool:
        return bool(self.fetched_at) and (now or time.time()) - self.fetched_at < max_age


def merge(events: Iterable[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for batch in events:
        out.extend(batch)
    return out
