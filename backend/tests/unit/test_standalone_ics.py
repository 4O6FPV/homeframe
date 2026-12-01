"""Calendars by link (standalone/ics.py): parsing, recurrence, fetching. No network."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from homeframe.standalone import ics

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
NY = ZoneInfo("America/New_York")
FEED = (FIXTURES / "family.ics").read_bytes()


def _december() -> list[dict]:
    return ics.parse_calendar(
        FEED, datetime(2026, 12, 1, tzinfo=NY), datetime(2027, 1, 1, tzinfo=NY), NY
    )


def test_a_weekly_series_skips_its_exception_and_moves_its_override() -> None:
    swims = [e for e in _december() if e["summary"].startswith("Swim")]
    starts = [e["start"][:16] for e in swims]
    # Mondays and Wednesdays at 16:00 in New York ...
    assert "2026-12-02T16:00" in starts
    # ... minus the 9th (EXDATE) ...
    assert not any(s.startswith("2026-12-09") for s in starts)
    # ... and the 7th moved to 17:30 with its own words (RECURRENCE-ID).
    moved = [e for e in swims if e["start"].startswith("2026-12-07")]
    assert [(e["start"][:16], e["summary"]) for e in moved] == [
        ("2026-12-07T17:30", "Swim lessons (late)")
    ]
    assert all(e["start"].endswith("-05:00") for e in swims)
    assert swims[0]["location"] == "Community pool"


def test_all_day_events_keep_dates_and_an_exclusive_end() -> None:
    visit = next(e for e in _december() if e["summary"] == "Grandma visiting")
    assert (visit["start"], visit["end"]) == ("2026-12-24", "2026-12-27")


def test_cancelled_events_are_left_out_and_floating_times_are_local() -> None:
    events = _december()
    assert not any(e["summary"] == "Book club" for e in events)
    market = next(e for e in events if e["summary"] == "Farmers market")
    assert market["start"] == "2026-12-05T10:00:00-05:00"
    assert market["end"] == "2026-12-05T12:00:00-05:00"


def test_a_yearly_birthday_comes_round_and_events_are_in_order() -> None:
    events = ics.parse_calendar(
        FEED, datetime(2027, 3, 1, tzinfo=NY), datetime(2027, 4, 1, tzinfo=NY), NY
    )
    assert [(e["summary"], e["start"]) for e in events if "birthday" in e["summary"]] == [
        ("Mia's birthday", "2027-03-15")
    ]
    december = _december()
    assert december == sorted(december, key=lambda e: ics._sort_key(e["start"], NY))


def test_a_page_that_is_not_a_calendar_says_so() -> None:
    with pytest.raises(ics.FeedError) as caught:
        ics.parse_calendar(
            b"<html><body>Sign in</body></html>",
            datetime(2026, 1, 1, tzinfo=NY),
            datetime(2026, 2, 1, tzinfo=NY),
            NY,
        )
    assert caught.value.code == "not_a_calendar"


def test_links_are_normalised_and_never_shown_whole() -> None:
    assert ics.normalise_url("webcal://p01-caldav.icloud.com/published/2/abc") == (
        "https://p01-caldav.icloud.com/published/2/abc"
    )
    assert ics.valid_url("https://calendar.google.com/calendar/ical/x/private-secret/basic.ics")
    assert not ics.valid_url("file:///etc/passwd")
    assert not ics.valid_url("javascript:alert(1)")
    redacted = ics.redact_url(
        "https://calendar.google.com/calendar/ical/x/private-secret/basic.ics"
    )
    assert redacted == "https://calendar.google.com/…"
    assert "secret" not in redacted
    assert ics.calendar_name(FEED) == "Family"


async def test_fetch_reads_a_feed_and_refuses_what_is_not_one() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok.ics":
            return httpx.Response(200, content=FEED)
        if request.url.path == "/private.ics":
            return httpx.Response(401)
        if request.url.path == "/gone.ics":
            return httpx.Response(404)
        return httpx.Response(200, content=b"x" * (ics.MAX_FEED_BYTES + 10))

    transport = httpx.MockTransport(answer)
    assert await ics.fetch_ics("webcal://cal.example.test/ok.ics", transport=transport) == FEED
    for path, code in (
        ("/private.ics", "denied"),
        ("/gone.ics", "not_found"),
        ("/huge.ics", "too_large"),
    ):
        with pytest.raises(ics.FeedError) as caught:
            await ics.fetch_ics(f"https://cal.example.test{path}", transport=transport)
        assert caught.value.code == code
    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_ics("ftp://cal.example.test/x", transport=transport)
    assert caught.value.code == "bad_url"


CALDAV_ANSWER = b"""<?xml version="1.0" encoding="utf-8"?>
<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
 <d:response><d:href>/cal/a.ics</d:href><d:propstat><d:prop>
  <c:calendar-data>BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:a@x
DTSTART:20261202T150000Z
DTEND:20261202T160000Z
SUMMARY:Dentist
END:VEVENT
END:VCALENDAR
</c:calendar-data></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
</d:multistatus>"""


async def test_caldav_asks_for_the_window_with_the_app_password() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("authorization") != httpx.BasicAuth("sam", "app-pass")._auth_header:
            return httpx.Response(401)
        return httpx.Response(207, content=CALDAV_ANSWER)

    transport = httpx.MockTransport(answer)
    start, end = datetime(2026, 12, 1, tzinfo=NY), datetime(2026, 12, 8, tzinfo=NY)
    chunks = await ics.fetch_caldav(
        "https://dav.example.test/cal/", "sam", "app-pass", start, end, transport=transport
    )
    assert seen[0].method == "REPORT"
    assert b'start="20261201T050000Z"' in seen[0].content
    events = ics.parse_calendar(chunks[0], start, end, NY)
    assert [e["summary"] for e in events] == ["Dentist"]
    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_caldav(
            "https://dav.example.test/cal/", "sam", "wrong", start, end, transport=transport
        )
    assert caught.value.code == "denied"
