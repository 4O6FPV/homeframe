"""Calendars by link (standalone/ics.py): parsing, recurrence, fetching. No network."""

from __future__ import annotations

import asyncio
from datetime import datetime
from ipaddress import ip_address
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from homeframe.standalone import ics

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "standalone"
NY = ZoneInfo("America/New_York")
FEED = (FIXTURES / "family.ics").read_bytes()

# What each test host resolves to: no DNS in a unit test. A public address for
# the ordinary hosts; the rest name what the guard must refuse or allow.
PUBLIC = "93.184.215.14"
PUBLIC_V6 = "2606:2800:21f:cb07:6820:80da:af6b:8b2c"
ADDRESSES = {
    "cal.example.test": [PUBLIC],
    "dav.example.test": [PUBLIC],
    "other.example.test": ["93.184.215.15"],
    "dual.example.test": [PUBLIC_V6, PUBLIC],
    "metadata.example.test": ["169.254.169.254"],
    "home.example.test": ["192.168.77.20"],
    "split.example.test": [PUBLIC, "10.0.0.5"],
}


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, port: int) -> list[str]:
        try:
            return [str(ip_address(host))]  # an address literal resolves to itself
        except ValueError:
            pass
        if any(not label or len(label) > 63 for label in host.split(".")):
            raise UnicodeError("label empty or too long")  # what getaddrinfo's idna codec does
        if host not in ADDRESSES:
            raise OSError("no such name")
        return list(ADDRESSES[host])

    monkeypatch.setattr(ics, "_resolve", resolve)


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


# --- the SSRF guard (checked_calendar_target) ------------------------------------


@pytest.mark.parametrize(
    ("address", "ics_ok", "caldav_ok"),
    [
        (PUBLIC, True, True),
        (PUBLIC_V6, True, True),
        ("127.0.0.1", False, False),
        ("::1", False, False),
        ("0.0.0.0", False, False),
        ("169.254.169.254", False, False),
        ("fe80::1", False, False),
        ("fd00:ec2::254", False, False),
        ("100.100.100.200", False, False),
        ("168.63.129.16", False, False),
        ("224.0.0.1", False, False),
        ("::ffff:127.0.0.1", False, False),
        ("::ffff:169.254.169.254", False, False),
        ("2002:7f00:1::", False, False),  # 6to4 of 127.0.0.1
        ("64:ff9b::a9fe:a9fe", False, False),  # NAT64 of 169.254.169.254
        ("2001:0:4136:e378:8000:63bf:3fff:fdd2", False, False),  # Teredo
        ("192.168.77.20", False, True),
        ("10.0.0.5", False, True),
        ("172.16.4.4", False, True),
        ("fd12:3456::1", False, True),
        ("::ffff:192.168.77.20", False, True),
        ("192.0.2.1", False, False),  # documentation: neither public nor a home network
    ],
)
def test_which_addresses_a_calendar_may_be_read_from(
    address: str, ics_ok: bool, caldav_ok: bool
) -> None:
    assert ics.address_allowed(ip_address(address), lan=False) is ics_ok
    assert ics.address_allowed(ip_address(address), lan=True) is caldav_ok


def _never(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"no request should be sent: {request.url}")


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://127.0.0.1:8080/api/x.ics", "blocked"),
        ("http://[::1]/x.ics", "blocked"),
        ("http://169.254.169.254/latest/meta-data/", "blocked"),
        ("http://[fd00:ec2::254]/latest/meta-data/", "blocked"),
        ("https://metadata.example.test/x.ics", "blocked"),
        ("https://home.example.test/x.ics", "blocked"),
        ("https://split.example.test/x.ics", "blocked"),
        ("https://user:pass@cal.example.test/x.ics", "bad_url"),
        ("https://nowhere.example.test/x.ics", "unreachable"),
        ("https://a..example.test/x.ics", "unreachable"),
        ("https://" + "a" * 64 + ".example.test/x.ics", "unreachable"),
    ],
)
async def test_an_ics_link_is_only_read_from_the_internet(url: str, code: str) -> None:
    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_ics(url, transport=httpx.MockTransport(_never))
    assert caught.value.code == code


async def test_caldav_may_be_at_home_but_never_on_this_machine_or_metadata() -> None:
    start, end = datetime(2026, 12, 1, tzinfo=NY), datetime(2026, 12, 8, tzinfo=NY)
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(207, content=CALDAV_ANSWER)

    transport = httpx.MockTransport(answer)
    chunks = await ics.fetch_caldav(
        "http://home.example.test:5232/sam/cal/", "sam", "pw", start, end, transport=transport
    )
    assert chunks and seen[0].url.host == "192.168.77.20" and seen[0].url.port == 5232
    for url in ("http://127.0.0.1:5232/", "http://169.254.169.254/", "http://[::1]/"):
        with pytest.raises(ics.FeedError) as caught:
            await ics.fetch_caldav(url, "sam", "pw", start, end, transport=transport)
        assert caught.value.code == "blocked"
    assert len(seen) == 1


async def test_the_request_goes_to_the_checked_address_under_the_links_name() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=FEED)

    transport = httpx.MockTransport(answer)
    await ics.fetch_ics("https://dual.example.test:8443/a/b.ics?k=v", transport=transport)
    sent = seen[0]
    # IPv4 first, the address that was checked: a second lookup is never made.
    assert (sent.url.scheme, sent.url.host, sent.url.port) == ("https", PUBLIC, 8443)
    assert (sent.url.path, sent.url.query) == ("/a/b.ics", b"k=v")
    assert sent.headers["host"] == "dual.example.test:8443"
    assert sent.extensions["sni_hostname"] == "dual.example.test"


async def test_every_redirect_is_checked_again() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/moved.ics":
            return httpx.Response(302, headers={"location": "https://other.example.test/ok.ics"})
        if request.url.path == "/relative.ics":
            return httpx.Response(301, headers={"location": "/ok.ics"})
        if request.url.path == "/inside.ics":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:8080/x"})
        if request.url.path == "/metadata.ics":
            return httpx.Response(307, headers={"location": "http://169.254.169.254/"})
        if request.url.path == "/home.ics":
            return httpx.Response(302, headers={"location": "https://home.example.test/x"})
        if request.url.path == "/loop.ics":
            return httpx.Response(302, headers={"location": "/loop.ics"})
        if request.url.path == "/ok.ics":
            return httpx.Response(200, content=FEED)
        return httpx.Response(404)

    transport = httpx.MockTransport(answer)
    assert await ics.fetch_ics("https://cal.example.test/moved.ics", transport=transport) == FEED
    assert await ics.fetch_ics("https://cal.example.test/relative.ics", transport=transport) == FEED
    for path, code in (
        ("/inside.ics", "blocked"),
        ("/metadata.ics", "blocked"),
        ("/home.ics", "blocked"),
        ("/loop.ics", "unreachable"),
    ):
        with pytest.raises(ics.FeedError) as caught:
            await ics.fetch_ics(f"https://cal.example.test{path}", transport=transport)
        assert caught.value.code == code, path


async def test_the_app_password_follows_a_redirect_only_on_its_own_host() -> None:
    start, end = datetime(2026, 12, 1, tzinfo=NY), datetime(2026, 12, 8, tzinfo=NY)
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/cal":
            return httpx.Response(301, headers={"location": "/cal/"})
        if request.url.path == "/away/":
            return httpx.Response(301, headers={"location": "https://other.example.test/cal/"})
        return httpx.Response(207, content=CALDAV_ANSWER)

    transport = httpx.MockTransport(answer)
    chunks = await ics.fetch_caldav(
        "https://dav.example.test/cal", "sam", "pw", start, end, transport=transport
    )
    assert chunks
    assert [r.url.path for r in seen] == ["/cal", "/cal/"]
    assert all(r.method == "REPORT" and r.headers["host"] == "dav.example.test" for r in seen)
    seen.clear()
    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_caldav(
            "https://dav.example.test/away/", "sam", "pw", start, end, transport=transport
        )
    assert caught.value.code == "redirected"
    assert [r.headers["host"] for r in seen] == ["dav.example.test"]


async def test_a_feed_too_large_by_its_length_is_not_read() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-length": str(ics.MAX_FEED_BYTES + 1)},
            content=b"",
        )

    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_ics("https://cal.example.test/x.ics", transport=httpx.MockTransport(answer))
    assert caught.value.code == "too_large"


async def test_a_fetch_that_drags_on_stops_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ics, "FETCH_DEADLINE", 0.2)

    async def answer(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, content=FEED)

    with pytest.raises(ics.FeedError) as caught:
        await ics.fetch_ics("https://cal.example.test/x.ics", transport=httpx.MockTransport(answer))
    assert caught.value.code == "unreachable"


# --- daylight saving and other zones (#129) ---------------------------------

DST_FEED = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VTIMEZONE
TZID:America/New_York
BEGIN:STANDARD
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:practice@example.com
SUMMARY:Practice
DTSTART;TZID=America/New_York:20261026T090000
DTEND;TZID=America/New_York:20261026T100000
RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=4
END:VEVENT
BEGIN:VEVENT
UID:call@example.com
SUMMARY:Call with London
DTSTART;TZID=Europe/London:20261029T170000
DTEND;TZID=Europe/London:20261029T173000
RRULE:FREQ=DAILY;COUNT=5
END:VEVENT
END:VCALENDAR
"""


def test_a_weekly_event_keeps_its_wall_time_across_the_clock_change() -> None:
    events = ics.parse_calendar(
        DST_FEED, datetime(2026, 10, 20, tzinfo=NY), datetime(2026, 12, 1, tzinfo=NY), NY
    )
    practice = [e["start"] for e in events if e["summary"] == "Practice"]
    # 9:00 every Monday: daylight time before November 1st, standard after.
    assert practice == [
        "2026-10-26T09:00:00-04:00",
        "2026-11-02T09:00:00-05:00",
        "2026-11-09T09:00:00-05:00",
        "2026-11-16T09:00:00-05:00",
    ]
    assert "FREQ=WEEKLY" in next(e for e in events if e["summary"] == "Practice")["rrule"]


def test_an_event_in_another_zone_keeps_its_own_clock_change() -> None:
    """London has fallen back a week before New York does: 17:00 there is
    13:00 here until New York falls back too, then noon (the moment is
    London's wall time, never a fixed offset)."""
    events = ics.parse_calendar(
        DST_FEED, datetime(2026, 10, 20, tzinfo=NY), datetime(2026, 12, 1, tzinfo=NY), NY
    )
    calls = [datetime.fromisoformat(e["start"]).astimezone(NY).strftime("%m-%d %H:%M")
             for e in events if e["summary"] == "Call with London"]
    assert calls == ["10-29 13:00", "10-30 13:00", "10-31 13:00", "11-01 12:00", "11-02 12:00"]


def test_a_feed_says_how_an_event_repeats() -> None:
    swim = next(e for e in _december() if e["summary"] == "Swim lessons")
    assert "FREQ=WEEKLY" in swim["rrule"] and "BYDAY=MO,WE" in swim["rrule"]
    visit = next(e for e in _december() if e["summary"] == "Grandma visiting")
    assert "rrule" not in visit


async def test_a_large_body_streams_into_a_sink_within_its_limit(tmp_path: Path) -> None:
    """#239: a document is written as it comes, never held whole, and a body
    with no length is still cut off at the limit."""
    pieces = [b"%PDF-" + b"a" * 100_000] + [b"b" * 100_000] * 9

    class Chunks(httpx.AsyncByteStream):
        def __init__(self, parts: list[bytes]) -> None:
            self.parts = parts

        async def __aiter__(self):
            for part in self.parts:
                yield part

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/nope":
            return httpx.Response(403, content=b"denied")
        return httpx.Response(200, stream=Chunks(pieces))  # no Content-Length

    transport = httpx.MockTransport(answer)
    with (tmp_path / "doc").open("wb") as sink:
        got = await ics._fetch("GET", "https://cal.example.test/doc", lan=False, headers={},
                               transport=transport, limit=2_000_000, sink=sink)
    assert got.status == 200 and got.body == b""
    assert (tmp_path / "doc").read_bytes() == b"".join(pieces)

    with (tmp_path / "small").open("wb") as sink, pytest.raises(ics.FeedError) as caught:
        await ics._fetch("GET", "https://cal.example.test/doc", lan=False, headers={},
                         transport=transport, limit=250_000, sink=sink)
    assert caught.value.code == "too_large"
    assert (tmp_path / "small").stat().st_size <= 250_000

    # An error's body is never written to the sink.
    with (tmp_path / "err").open("wb") as sink:
        got = await ics._fetch("GET", "https://cal.example.test/nope", lan=False, headers={},
                               transport=transport, credentials=True, sink=sink)
    assert got.status == 403 and got.body == b"denied"
    assert (tmp_path / "err").read_bytes() == b""


async def test_a_streamed_upload_is_made_again_for_each_send() -> None:
    sent: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        if request.url.path == "/first":
            return httpx.Response(307, headers={"location": "/second"})
        return httpx.Response(201)

    async def body():
        yield b"one "
        yield b"two"

    got = await ics._fetch("PUT", "https://cal.example.test/first", lan=False, headers={},
                           content=body, transport=httpx.MockTransport(answer))
    assert got.status == 201 and sent == [b"one two", b"one two"]
