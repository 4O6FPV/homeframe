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

Nothing here talks to anything the household did not paste in, and not to
everything that could be pasted: `checked_calendar_target` keeps every fetch
off loopback, link-local and metadata addresses (and ICS links off the
private network), on every redirect. A failed
refresh keeps the last good copy (and says when it was), so a feed that is
down for an hour does not empty the kitchen screen.
"""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import Any, BinaryIO
from xml.etree import ElementTree as ET

import httpx

from homeframe.core.logging import get_logger
from homeframe.core.redirects import redirect_allowed, resolve_location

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
    *,
    repeats: bool = False,
) -> list[dict[str, Any]]:
    """Every occurrence of every event in `data` that overlaps [start, end).

    `repeats`: for a calendar that can be written to (standalone/caldav.py),
    an occurrence of a repeating event also says which one it is
    (`recurrence_id`, its original start) and the series' `rrule`, the two
    things a change to "this event only" needs. Left out otherwise, so every
    other reader's events stay as they were.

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

    # The expansion hands back each occurrence without its series' rule (an
    # occurrence is one moment), so the rule is read from the series itself:
    # for the screens to say how it repeats (#129), and, with `repeats`, for a
    # change to one occurrence to be written back to it (caldav.py, #138).
    series = _series(calendar)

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
        found = {
            "summary": _text(event, "SUMMARY") or "Busy",
            "start": _as_iso(first, zone),
            "end": _as_iso(last, zone),
            "description": _text(event, "DESCRIPTION"),
            "location": _text(event, "LOCATION"),
            "uid": _text(event, "UID"),
        }
        uid = found["uid"]
        # How it repeats ("Every week on Monday"): the series' own rule, the
        # same text a write-back keeps on the series when one day is changed.
        rule = series.get(uid, "")
        if rule:
            found["rrule"] = rule
        if repeats and uid in series:
            # Which occurrence this is (its original start, even when moved),
            # so a change or a delete touches that day only.
            original = event.get("RECURRENCE-ID")
            found["recurrence_id"] = _occurrence_id(
                original.dt if original is not None else first, zone
            )
        events.append(found)
    events.sort(key=lambda e: (_sort_key(e["start"], zone), e["summary"]))
    return events


def _rule_text(event: Any) -> str:
    rule = event.get("RRULE")
    if isinstance(rule, list):
        rule = rule[0] if rule else None
    if rule is None:
        return ""
    try:
        text = rule.to_ical()
    except Exception:  # noqa: BLE001 - an odd rule is just not described
        return ""
    return (text.decode() if isinstance(text, bytes) else str(text))[:255]


def _series(calendar: Any) -> dict[str, str]:
    """The repeating events in a calendar: UID -> its series' RRULE ("" when it
    repeats by a list of dates, its rule cannot be printed, or only its moved
    occurrences are here)."""
    found: dict[str, str] = {}
    for event in calendar.walk("VEVENT"):
        uid = _text(event, "UID")
        if not uid:
            continue
        if event.get("RRULE") is not None and event.get("RECURRENCE-ID") is None:
            found[uid] = _rule_text(event) or found.get(uid, "")
        elif event.get("RDATE") is not None or event.get("RECURRENCE-ID") is not None:
            found.setdefault(uid, "")
    return found


def _occurrence_id(value: date | datetime, zone: tzinfo) -> str:
    """An occurrence's original start: `YYYYMMDD` or `YYYYMMDDTHHMMSSZ`."""
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=zone)
        return aware.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return value.strftime("%Y%m%d")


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


# --- where a calendar may be fetched from ------------------------------------
#
# A link is pasted by an admin, but it is still a URL the server fetches for
# them, and the answer's first events are shown back: without a bound it would
# read this machine's own ports, the router's pages or a cloud's metadata
# service. `checked_calendar_target` is the one gate, run on every hop:
#
# - http or https, a host, no user name or password in the link, at most 2048
#   characters;
# - the host is resolved here and every address it gives must be allowed: never
#   loopback, link-local (169.254.0.0/16, fe80::/10: every cloud's metadata
#   service, and AWS's fd00:ec2::254), carrier-grade NAT (100.64.0.0/10, where
#   Alibaba's metadata is), multicast, reserved and protocol ranges, nor Azure's
#   public-looking wire server; an IPv4 address wrapped in IPv6 (mapped, 6to4,
#   NAT64) is judged as the IPv4 address, and Teredo is refused;
# - a calendar link (ICS) must be on the internet. The household's own network
#   (10/8, 172.16/12, 192.168/16, fc00::/7) is allowed for CalDAV only: a
#   Nextcloud or Radicale at home, which is what CalDAV is offered for;
# - the request goes to the address that was checked (the Host header and TLS
#   still name the link's host, so the certificate is checked as usual), so a
#   name that resolves differently a moment later (DNS rebinding) changes
#   nothing;
# - redirects are followed here, at most MAX_REDIRECTS, each through the same
#   gate; a CalDAV request, which carries the app password, follows only on its
#   own host (core/redirects.py's rule);
# - FETCH_TIMEOUT for each read or connect, FETCH_DEADLINE for the whole fetch,
#   MAX_FEED_BYTES read in chunks (a larger Content-Length is refused unread);
# - no proxy or .netrc from the environment.

MAX_REDIRECTS = 5
FETCH_DEADLINE = 60.0
# A name with many addresses is tried on its first few.
MAX_ADDRESSES = 4

_NEVER = tuple(
    ip_network(n)
    for n in (
        "0.0.0.0/8",
        "127.0.0.0/8",
        "100.64.0.0/10",
        "169.254.0.0/16",
        "192.0.0.0/24",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "168.63.129.16/32",
        "::/8",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
        "fd00:ec2::254/128",
    )
)
_LAN = tuple(ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
_NAT64 = ip_network("64:ff9b::/96")

BLOCKED_ICS = (
    "That link points at this server or a private network, which Homeframe does not "
    "fetch. A calendar on your own network can be added as CalDAV."
)
BLOCKED = (
    "That address points at this server or a reserved network, which Homeframe does not fetch."
)


def _as_ipv4(ip: IPv4Address | IPv6Address) -> IPv4Address | IPv6Address | None:
    """An IPv4 address carried inside IPv6 as the IPv4 address; None for Teredo
    (whose IPv4 address is hidden)."""
    if isinstance(ip, IPv4Address):
        return ip
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return None
    if ip in _NAT64:
        return IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def address_allowed(ip: IPv4Address | IPv6Address, *, lan: bool) -> bool:
    """Whether a calendar request may go to `ip`; `lan` allows the household's
    own private ranges (CalDAV)."""
    plain = _as_ipv4(ip)
    if plain is None or any(plain in net for net in _NEVER):
        return False
    if lan and any(plain in net for net in _LAN):
        return True
    return plain.is_global


async def _resolve(host: str, port: int) -> list[str]:
    """Every address `host` resolves to (the tests replace this)."""
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, flags=socket.AI_ADDRCONFIG
    )
    return [str(info[4][0]) for info in infos]


@dataclass(frozen=True)
class CheckedTarget:
    """One request's destination, past `checked_calendar_target`: the link as
    meant (for the Host header, TLS and redirects) and the checked addresses
    the request may be sent to."""

    url: httpx.URL
    addresses: tuple[str, ...]

    @property
    def host_header(self) -> str:
        return self.url.netloc.decode("ascii")

    @property
    def tls_name(self) -> str:
        return self.url.raw_host.decode("ascii")

    def pinned(self, address: str) -> str:
        """The request URL: the link's path and query on a checked address."""
        scheme = "https" if self.url.scheme == "https" else "http"
        name = f"[{address}]" if ":" in address else address
        port = f":{self.url.port}" if self.url.port is not None else ""
        return f"{scheme}://{name}{port}{self.url.raw_path.decode('ascii')}"


async def checked_calendar_target(url: str | httpx.URL, *, lan: bool) -> CheckedTarget:
    """The SSRF guard for calendar fetches (the rules above), run on every hop.

    Raises FeedError: `bad_url` for a link that is not one to fetch,
    `blocked` for an address that is not allowed, `unreachable` for a name
    that does not resolve.
    """
    try:
        parsed = httpx.URL(normalise_url(str(url)))
    except (httpx.InvalidURL, ValueError) as exc:  # ValueError: a bad IDNA host
        raise FeedError("That is not a web link.", code="bad_url") from exc
    if parsed.scheme not in ("http", "https") or not parsed.host or len(str(parsed)) > 2048:
        raise FeedError("That is not a web link.", code="bad_url")
    if parsed.userinfo:
        raise FeedError("Leave the user name and password out of the link.", code="bad_url")
    host = parsed.raw_host.decode("ascii")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        found = await _resolve(host, port)
    except (OSError, UnicodeError) as exc:  # gaierror; an empty or 64+ character label
        raise FeedError("No website answers to that name.", code="unreachable") from exc
    addresses: list[IPv4Address | IPv6Address] = []
    for text in found:
        try:
            ip = ip_address(text.partition("%")[0])  # an IPv6 zone is not part of it
        except ValueError:
            ip = None
        if ip is None or not address_allowed(ip, lan=lan):
            raise FeedError(BLOCKED if lan else BLOCKED_ICS, code="blocked")
        if ip not in addresses:
            addresses.append(ip)
    if not addresses:
        raise FeedError("No website answers to that name.", code="unreachable")
    # IPv4 first: a container often has no IPv6 route even when the name has one.
    addresses.sort(key=lambda a: a.version)
    return CheckedTarget(parsed, tuple(str(a) for a in addresses[:MAX_ADDRESSES]))


# --- fetching --------------------------------------------------------------


async def _read_limited(response: httpx.Response, *, limit: int = MAX_FEED_BYTES,
                        sink: BinaryIO | None = None) -> bytes:
    """The body, at most `limit` bytes (a larger Content-Length is refused
    unread). With `sink` it is written there as it comes, chunk by chunk, and
    b"" is answered: a large document never sits in memory whole."""
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise FeedError("The calendar is too large to show.", code="too_large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise FeedError("The calendar is too large to show.", code="too_large")
        if sink is not None:
            sink.write(chunk)
        else:
            chunks.append(chunk)
    return b"".join(chunks)


#: A request body: bytes, or a function making a fresh stream of them each
#: time it is sent (another address, a redirect), so a large upload is read
#: from its file as it goes rather than held in memory.
Body = bytes | Callable[[], AsyncIterator[bytes]] | None


@dataclass
class _Answer:
    status: int
    body: bytes = b""
    location: str | None = None


async def _hop(
    method: str,
    target: CheckedTarget,
    *,
    headers: dict[str, str],
    content: Body,
    auth: httpx.Auth | None,
    transport: httpx.AsyncBaseTransport | None,
    read_errors: bool = False,
    limit: int = MAX_FEED_BYTES,
    sink: BinaryIO | None = None,
) -> _Answer:
    """One request to one checked target, its checked addresses in turn (an
    error's body is read too when `read_errors`: a sign-in service says why)."""
    failed: Exception | None = None
    extensions = {"sni_hostname": target.tls_name} if target.url.scheme == "https" else {}
    for address in target.addresses:
        try:
            # A client per address: a pooled connection made for one host is
            # never reused for another that shares its address.
            async with (
                httpx.AsyncClient(
                    timeout=FETCH_TIMEOUT,
                    follow_redirects=False,
                    trust_env=False,
                    auth=auth,
                    transport=transport,
                ) as client,
                client.stream(
                    method,
                    target.pinned(address),
                    headers={**headers, "Host": target.host_header},
                    content=content() if callable(content) else content,
                    extensions=extensions,
                ) as response,
            ):
                if response.has_redirect_location:
                    return _Answer(response.status_code, location=response.headers["location"])
                if response.status_code >= 300 and not read_errors:
                    return _Answer(response.status_code)
                ok = response.status_code < 300
                return _Answer(response.status_code, await _read_limited(
                    response, limit=limit, sink=sink if ok else None))
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            failed = exc
    raise FeedError(
        f"Could not reach the calendar: {failed.__class__.__name__}", code="unreachable"
    )


async def _fetch(
    method: str,
    url: str,
    *,
    lan: bool,
    headers: dict[str, str],
    content: Body = None,
    auth: httpx.BasicAuth | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    credentials: bool = False,
    limit: int = MAX_FEED_BYTES,
    sink: BinaryIO | None = None,
) -> _Answer:
    """`url` fetched within the bounds above, redirects followed by hand.

    `credentials`: the request carries a secret other than `auth` (a bearer
    token, a client secret or a device code in the body), so, like the app
    password, it follows a redirect only on its own host. `limit`: the most
    a body may be (a calendar's by default); `sink`: a successful answer's
    body is written there as it streams in, never held whole."""
    try:
        async with asyncio.timeout(FETCH_DEADLINE):
            current: str | httpx.URL = url
            for _ in range(MAX_REDIRECTS + 1):
                target = await checked_calendar_target(current, lan=lan)
                answer = await _hop(
                    method, target, headers=headers, content=content, auth=auth,
                    transport=transport, read_errors=credentials, limit=limit, sink=sink,
                )
                if answer.location is None:
                    return answer
                try:
                    following = resolve_location(target.url, answer.location)
                except (httpx.InvalidURL, ValueError) as exc:
                    raise FeedError(
                        "The calendar's server redirected to an unreadable address.",
                        code="unreachable",
                    ) from exc
                if (auth is not None or credentials) and not redirect_allowed(
                    target.url, following
                ):
                    raise FeedError(
                        "The server sent the request on to another server, which would "
                        "get the app password: use the calendar's own address.",
                        code="redirected",
                    )
                current = following
    except TimeoutError as exc:
        raise FeedError("The calendar took too long to answer.", code="unreachable") from exc
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
        raise FeedError(
            f"Could not reach the calendar: {exc.__class__.__name__}", code="unreachable"
        ) from exc
    raise FeedError("The link redirected too many times.", code="unreachable")


async def fetch_api(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    content: bytes | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[int, bytes]:
    """A request to a calendar account's sign-in service or API
    (standalone/accounts.py), through the same gate as every calendar fetch:
    on the internet only, every hop checked, and never sent on to another host
    (it carries a token or a client secret). Answers (status, body), an
    error's body included."""
    answer = await _fetch(
        method,
        url,
        lan=False,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        content=content,
        transport=transport,
        credentials=True,
    )
    return answer.status, answer.body


async def fetch_ics(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> bytes:
    url = normalise_url(url)
    if not valid_url(url):
        raise FeedError("That is not a web link.", code="bad_url")
    answer = await _fetch(
        "GET",
        url,
        lan=False,
        headers={"User-Agent": USER_AGENT, "Accept": "text/calendar, */*;q=0.5"},
        transport=transport,
    )
    if answer.status in (401, 403):
        raise FeedError(
            "The calendar asked for a password: use its secret or public link.",
            code="denied",
        )
    if answer.status == 404:
        raise FeedError("Nothing is at that link any more.", code="not_found")
    if answer.status >= 300:
        raise FeedError(f"The calendar's server answered {answer.status}.", code="unreachable")
    return answer.body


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
    answer = await _fetch(
        "REPORT",
        normalise_url(url),
        # CalDAV is how a calendar at home (Nextcloud, Radicale) is added.
        lan=True,
        headers={
            "User-Agent": USER_AGENT,
            "Depth": "1",
            "Content-Type": "application/xml; charset=utf-8",
        },
        content=body.encode(),
        auth=httpx.BasicAuth(username, password),
        transport=transport,
    )
    if answer.status in (401, 403):
        raise FeedError("The CalDAV server refused the user name or app password.", code="denied")
    if answer.status == 404:
        raise FeedError("No calendar at that address.", code="not_found")
    if answer.status not in (200, 207):
        raise FeedError(f"The CalDAV server answered {answer.status}.", code="unreachable")
    return caldav_payloads(answer.body)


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
