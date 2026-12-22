"""CalDAV beyond reading one calendar: finding an account's calendars, and writing.

`standalone/ics.py` reads a calendar collection whose address the household
pasted. That asks a family to find a CalDAV address, which iCloud never shows.
This module is the rest of CalDAV (RFC 4791), for Apple iCloud, Nextcloud,
Fastmail, Radicale, Baikal and anything else that speaks it:

- **Discovery** (`discover`): from a server address, a user name and an app
  password to the account's calendars and task lists. The usual three steps:
  the principal (`current-user-principal`), its calendar home
  (`calendar-home-set`), then the collections in it with their name, color,
  what they hold (events, tasks) and whether this account may write to them.
  A bare host is tried at `/.well-known/caldav` too (RFC 6764), and an
  address that is already one calendar answers with just that calendar.
- **Writing** (`create_event`, `change_event`, `delete_event`): an event is one
  resource in the collection, `PUT` and `DELETE`d with its ETag (`If-Match`),
  so a change made on a phone a moment earlier is never overwritten: the
  server answers 412 and the screen is told to try again.
- **Tasks** (`fetch_todos`, `save_todo`, `delete_todo`): VTODOs in a task list,
  the same way (Nextcloud Tasks, iCloud Reminders' CalDAV lists).

Repeating events
----------------
Kept here and nowhere else until the screens have a recurrence model of their
own. A screen changes or deletes **one occurrence**, never the series (the rule
core/calendar_edit.py states): a change adds an override to the event's
resource (a second VEVENT with `RECURRENCE-ID`), a delete adds an `EXDATE` to
the series and drops any override for that day. The series' own rule
(`RRULE`) is never rewritten. An occurrence is named by its
`recurrence_id` as `ics.parse_calendar(..., repeats=True)` gives it: the
occurrence's original start, `YYYYMMDD` for an all-day one and
`YYYYMMDDTHHMMSSZ` otherwise.

Where a request may go
----------------------
Every request goes through `ics._fetch`: the calendar SSRF guard on every hop,
the household's own network allowed (a Nextcloud at home), and the app
password never following a redirect to another host. Discovery adds one rule:
the server may name its calendars on another host (iCloud answers on
`caldav.icloud.com` and keeps calendars on `p42-caldav.icloud.com`). That is
followed only inside iCloud; anywhere else the calendars must be on the host
that was typed, or the password would go wherever an answer pointed.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from typing import Any, BinaryIO
from urllib.parse import quote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import httpx

from homeframe.core.logging import get_logger
from homeframe.core.redirects import redirect_allowed, resolve_location
from homeframe.standalone import ics
from homeframe.standalone.ics import FeedError

log = get_logger(__name__)

ICLOUD = "https://caldav.icloud.com/"
#: Where Nextcloud serves DAV, under its own address.
NEXTCLOUD_DAV = "/remote.php/dav/"
PRODID = "-//Homeframe//Calendar//EN"
MAX_COLLECTIONS = 100
MAX_TODOS = 500

_D = "{DAV:}"
_C = "{urn:ietf:params:xml:ns:caldav}"
_A = "{http://apple.com/ns/ical/}"

_FIND = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"
            xmlns:a="http://apple.com/ns/ical/">
  <d:prop>
    <d:current-user-principal/>
    <c:calendar-home-set/>
    <d:resourcetype/>
    <d:displayname/>
    <a:calendar-color/>
    <c:supported-calendar-component-set/>
    <d:current-user-privilege-set/>
  </d:prop>
</d:propfind>"""

_BY_UID = """<?xml version="1.0" encoding="utf-8"?>
<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop><d:getetag/><c:calendar-data/></d:prop>
  <c:filter>
    <c:comp-filter name="VCALENDAR">
      <c:comp-filter name="{component}">
        <c:prop-filter name="UID">
          <c:text-match collation="i;octet">{uid}</c:text-match>
        </c:prop-filter>
      </c:comp-filter>
    </c:comp-filter>
  </c:filter>
</c:calendar-query>"""

_ALL_TODOS = """<?xml version="1.0" encoding="utf-8"?>
<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
  <d:prop><d:getetag/><c:calendar-data/></d:prop>
  <c:filter>
    <c:comp-filter name="VCALENDAR">
      <c:comp-filter name="VTODO"/>
    </c:comp-filter>
  </c:filter>
</c:calendar-query>"""

_UID_RE = re.compile(r"^[A-Za-z0-9._@+-]{1,200}$")


@dataclass(frozen=True)
class Collection:
    """One calendar or task list of an account."""

    url: str
    name: str
    colour: str = ""
    events: bool = True
    tasks: bool = False
    writable: bool = True

    def public(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "name": self.name,
            "colour": self.colour,
            "events": self.events,
            "tasks": self.tasks,
            "writable": self.writable,
        }


@dataclass(frozen=True)
class Resource:
    """One event or task as the server keeps it: where, which version, what."""

    url: str
    etag: str
    data: bytes


@dataclass(frozen=True)
class EventFields:
    summary: str
    start: date | datetime
    end: date | datetime
    description: str = ""
    location: str = ""

    @property
    def all_day(self) -> bool:
        return not isinstance(self.start, datetime)


def server_url(provider: str, url: str) -> str:
    """The address discovery starts from: iCloud's own, Nextcloud's DAV path
    under the address the household typed, or the address as typed."""
    if provider == "icloud":
        return ICLOUD
    url = ics.normalise_url(url).strip()
    if provider == "nextcloud" and url:
        try:
            parsed = httpx.URL(url)
        except (httpx.InvalidURL, ValueError):
            return url
        if "/remote.php/" not in parsed.path:
            return str(parsed.copy_with(path=parsed.path.rstrip("/") + NEXTCLOUD_DAV, query=None))
    return url


def same_service(origin: httpx.URL, target: httpx.URL) -> bool:
    """Whether the app password typed for `origin` may be sent to `target`."""
    if redirect_allowed(origin, target):
        return True
    hosts = (origin.host.lower(), target.host.lower())
    return (
        origin.scheme == target.scheme == "https"
        and all(host == "icloud.com" or host.endswith(".icloud.com") for host in hosts)
    )


# --- requests ------------------------------------------------------------------


async def _dav(
    method: str,
    url: str,
    username: str,
    password: str,
    *,
    body: str | bytes | None = None,
    depth: str | None = None,
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[int, bytes]:
    sent = {"User-Agent": ics.USER_AGENT, **(headers or {})}
    if depth is not None:
        sent["Depth"] = depth
    content = body.encode() if isinstance(body, str) else body
    if content is not None:
        sent.setdefault("Content-Type", "application/xml; charset=utf-8")
    answer = await ics._fetch(
        method,
        url,
        lan=True,
        headers=sent,
        content=content,
        auth=httpx.BasicAuth(username, password),
        transport=transport,
    )
    return answer.status, answer.body


def _refused(status: int, *, writing: bool = False) -> FeedError | None:
    if status == 401:
        return FeedError("The server refused the user name or app password.", code="denied")
    if status == 403:
        return FeedError(
            "The account is not allowed to change that." if writing
            else "The server refused the user name or app password.",
            code="read_only" if writing else "denied",
        )
    if status == 404:
        return FeedError("Nothing is at that address.", code="not_found")
    if status == 412:
        return FeedError(
            "It was changed somewhere else a moment ago. Try again.", code="conflict"
        )
    if status == 429 or status >= 500:
        return FeedError(f"The server answered {status}. Try again later.", code="unreachable")
    return None


def _multistatus(body: bytes) -> list[ET.Element]:
    try:
        root = ET.fromstring(body)  # noqa: S314 - answer from a server the household named
    except ET.ParseError as exc:
        raise FeedError("The server's answer could not be read.", code="unreadable") from exc
    return list(root.iter(f"{_D}response"))


def _props(response: ET.Element) -> dict[str, ET.Element]:
    """The properties a response gives with a 2xx status, by tag."""
    found: dict[str, ET.Element] = {}
    for propstat in response.findall(f"{_D}propstat"):
        status = (propstat.findtext(f"{_D}status") or "200").split()
        if len(status) > 1 and not status[1].startswith("2"):
            continue
        prop = propstat.find(f"{_D}prop")
        for child in prop if prop is not None else []:
            found[child.tag] = child
    return found


def _href(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return (element.findtext(f"{_D}href") or "").strip()


def _join(base: str, href: str) -> str:
    """An answer's href as a full address, held to `same_service`."""
    origin = httpx.URL(base)
    try:
        target = resolve_location(origin, href)
    except (httpx.InvalidURL, ValueError) as exc:
        raise FeedError("The server's answer could not be read.", code="unreadable") from exc
    if not same_service(origin, target):
        raise FeedError(
            "The server keeps its calendars at another address, which would get the app "
            "password: use that address instead.",
            code="redirected",
        )
    return str(target)


def _colour(value: str) -> str:
    value = (value or "").strip()
    return value[:7].lower() if re.match(r"^#[0-9a-fA-F]{6}", value) else ""


def _collection(base: str, response: ET.Element) -> Collection | None:
    props = _props(response)
    kind = props.get(f"{_D}resourcetype")
    if kind is None or kind.find(f"{_C}calendar") is None:
        return None
    href = (response.findtext(f"{_D}href") or "").strip()
    if not href:
        return None
    components = {
        (comp.get("name") or "").upper()
        for comp in props.get(f"{_C}supported-calendar-component-set", ET.Element("x"))
    }
    privileges = props.get(f"{_D}current-user-privilege-set")
    writable = True
    if privileges is not None:
        granted = {child.tag for privilege in privileges for child in privilege}
        writable = bool(granted & {f"{_D}write", f"{_D}write-content", f"{_D}all", f"{_D}bind"})
    name = (props[f"{_D}displayname"].text or "").strip() if f"{_D}displayname" in props else ""
    colour = props.get(f"{_A}calendar-color")
    return Collection(
        url=_join(base, href),
        name=name[:80] or "Calendar",
        colour=_colour(colour.text or "") if colour is not None else "",
        # A server that does not say holds events (the oldest ones).
        events=not components or "VEVENT" in components,
        tasks="VTODO" in components,
        writable=writable,
    )


async def _propfind(
    url: str, username: str, password: str, depth: str,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[int, list[ET.Element]]:
    status, body = await _dav(
        "PROPFIND", url, username, password, body=_FIND, depth=depth, transport=transport
    )
    if status != 207:
        return status, []
    return status, _multistatus(body)


async def discover(
    url: str,
    username: str,
    password: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[Collection]:
    """The account's calendars and task lists (see the module docstring).

    Raises FeedError: `bad_url`, `blocked`, `denied` (the user name or app
    password), `redirected` (calendars on another host), `not_found` (no
    CalDAV at that address), `unreachable`, `unreadable`."""
    url = ics.normalise_url(url)
    if not ics.valid_url(url):
        raise FeedError("That is not a web address.", code="bad_url")
    status, found = await _propfind(url, username, password, "0", transport)
    if status != 207 and httpx.URL(url).path in ("", "/"):
        # A bare host: where the server says its CalDAV is (RFC 6764).
        known = str(httpx.URL(url).copy_with(path="/.well-known/caldav"))
        again, found = await _propfind(known, username, password, "0", transport)
        status = again if again == 207 else status
    if status != 207:
        raise _refused(status) or FeedError(
            "No CalDAV server answers at that address.", code="not_found"
        )
    if not found:
        raise FeedError("The server's answer could not be read.", code="unreadable")
    first = found[0]
    alone = _collection(url, first)
    if alone is not None:
        return [alone]
    props = _props(first)
    home = _href(props.get(f"{_C}calendar-home-set"))
    if not home:
        principal = _href(props.get(f"{_D}current-user-principal"))
        if principal:
            status, again = await _propfind(
                _join(url, principal), username, password, "0", transport
            )
            if status != 207:
                raise _refused(status) or FeedError(
                    "The server did not say where the calendars are.", code="not_found"
                )
            home = _href(_props(again[0]).get(f"{_C}calendar-home-set")) if again else ""
    # No home named: the address itself is where the calendars are (Radicale's
    # own user folder, pasted).
    home_url = _join(url, home) if home else url
    status, listed = await _propfind(home_url, username, password, "1", transport)
    if status != 207:
        raise _refused(status) or FeedError(
            "The server did not list the calendars.", code="not_found"
        )
    out: list[Collection] = []
    for response in listed:
        collection = _collection(home_url, response)
        if collection is not None:
            out.append(collection)
        if len(out) >= MAX_COLLECTIONS:
            break
    if not out:
        raise FeedError("That account has no calendars.", code="not_found")
    return sorted(out, key=lambda c: c.name.lower())


# --- one event's resource -----------------------------------------------------------


def _resources(base: str, body: bytes) -> list[Resource]:
    out: list[Resource] = []
    for response in _multistatus(body):
        props = _props(response)
        data = props.get(f"{_C}calendar-data")
        href = (response.findtext(f"{_D}href") or "").strip()
        if data is None or not data.text or not href:
            continue
        etag = props.get(f"{_D}getetag")
        out.append(
            Resource(
                url=_join(base, href),
                etag=(etag.text or "").strip() if etag is not None else "",
                data=data.text.encode(),
            )
        )
    return out


def _uids(data: bytes, component: str) -> set[str]:
    import icalendar  # noqa: PLC0415 - heavy import, only when something is written

    try:
        calendar = icalendar.Calendar.from_ical(data)
    except Exception:  # noqa: BLE001 - not ours to change
        return set()
    return {str(item.get("UID") or "") for item in calendar.walk(component)}


async def find(
    collection: str,
    username: str,
    password: str,
    uid: str,
    *,
    component: str = "VEVENT",
    transport: httpx.AsyncBaseTransport | None = None,
) -> Resource:
    """The resource that holds the event (or task) with this UID."""
    query = _BY_UID.format(component=component, uid=escape(uid))
    status, body = await _dav(
        "REPORT", collection, username, password, body=query, depth="1", transport=transport
    )
    if status not in (200, 207):
        raise _refused(status) or FeedError(
            f"The server answered {status}.", code="unreachable"
        )
    for resource in _resources(collection, body):
        # Checked here too: not every server honors the filter.
        if uid in _uids(resource.data, component):
            return resource
    raise FeedError("That is no longer on the calendar.", code="not_found")


async def _put(
    url: str, username: str, password: str, data: bytes, *,
    etag: str = "", new: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    headers = {"Content-Type": "text/calendar; charset=utf-8"}
    if new:
        headers["If-None-Match"] = "*"
    elif etag:
        headers["If-Match"] = etag
    status, _body = await _dav(
        "PUT", url, username, password, body=data, headers=headers, transport=transport
    )
    if status not in (200, 201, 204):
        raise _refused(status, writing=True) or FeedError(
            f"The server would not save it ({status}).", code="refused"
        )


async def _delete(
    url: str, username: str, password: str, *, etag: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    headers = {"If-Match": etag} if etag else {}
    status, _body = await _dav(
        "DELETE", url, username, password, headers=headers, transport=transport
    )
    if status not in (200, 204, 404):
        raise _refused(status, writing=True) or FeedError(
            f"The server would not delete it ({status}).", code="refused"
        )


def _resource_url(collection: str, uid: str) -> str:
    return collection.rstrip("/") + f"/{uid}.ics"


async def create_event(
    collection: str, username: str, password: str, fields: EventFields, *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """A new event in the collection; answers its UID."""
    uid = uuid.uuid4().hex
    await _put(
        _resource_url(collection, uid), username, password, new_event(uid, fields),
        new=True, transport=transport,
    )
    return uid


async def change_event(
    collection: str, username: str, password: str, uid: str, recurrence_id: str | None,
    fields: EventFields, *, zone: tzinfo,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """The event changed, or one occurrence of a repeating one."""
    resource = await find(collection, username, password, uid, transport=transport)
    data = changed_event(resource.data, uid, recurrence_id, fields, zone)
    await _put(resource.url, username, password, data, etag=resource.etag, transport=transport)


async def delete_event(
    collection: str, username: str, password: str, uid: str, recurrence_id: str | None, *,
    zone: tzinfo, transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """The event deleted, or one occurrence of a repeating one."""
    resource = await find(collection, username, password, uid, transport=transport)
    data = without_event(resource.data, uid, recurrence_id, zone)
    if data is None:
        await _delete(resource.url, username, password, etag=resource.etag, transport=transport)
    else:
        await _put(
            resource.url, username, password, data, etag=resource.etag, transport=transport
        )


# --- iCalendar: building and changing an event --------------------------------------
#
# Pure functions on the resource's bytes, so the recurrence rules above are
# tested without a server.


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _when(value: date | datetime) -> date | datetime:
    """A time as it is written: UTC (every server and phone reads it the same
    way, with no time zone definition to send along); a date as it is."""
    return _utc(value) if isinstance(value, datetime) else value


def _set(component: Any, name: str, value: Any) -> None:
    if name in component:
        del component[name]
    if value is not None and value != "":
        component.add(name, value)


def _stamp(component: Any) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    _set(component, "DTSTAMP", now)
    _set(component, "LAST-MODIFIED", now)
    try:
        sequence = int(component.get("SEQUENCE", 0)) + 1
    except (TypeError, ValueError):
        sequence = 1
    _set(component, "SEQUENCE", sequence)


def _fill(component: Any, fields: EventFields) -> None:
    _set(component, "SUMMARY", fields.summary.strip() or "Busy")
    _set(component, "DTSTART", _when(fields.start))
    if "DURATION" in component:
        del component["DURATION"]
    _set(component, "DTEND", _when(fields.end))
    _set(component, "DESCRIPTION", fields.description.strip())
    _set(component, "LOCATION", fields.location.strip())


def new_event(uid: str, fields: EventFields) -> bytes:
    import icalendar  # noqa: PLC0415

    calendar = icalendar.Calendar()
    calendar.add("PRODID", PRODID)
    calendar.add("VERSION", "2.0")
    event = icalendar.Event()
    event.add("UID", uid)
    _fill(event, fields)
    now = datetime.now(UTC).replace(microsecond=0)
    event.add("DTSTAMP", now)
    event.add("CREATED", now)
    calendar.add_component(event)
    return calendar.to_ical()


def recurrence_id(value: date | datetime, zone: tzinfo) -> str:
    """How an occurrence is named between a read and a write (module docstring)."""
    return ics._occurrence_id(value, zone)


def _parse_recurrence_id(text: str) -> date | datetime:
    try:
        if len(text) == 8:
            return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        return datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError as exc:
        raise FeedError("That occurrence could not be found.", code="not_found") from exc


def _like(pattern: date | datetime, value: date | datetime, zone: tzinfo) -> date | datetime:
    """`value` written the way the series writes its own start (`pattern`): a
    date, a time in the series' zone, or a floating time. An EXDATE or
    RECURRENCE-ID in another form is not matched by every server."""
    if not isinstance(pattern, datetime):
        return value.date() if isinstance(value, datetime) else value
    if not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=pattern.tzinfo)
    if pattern.tzinfo is None:
        return value.astimezone(zone).replace(tzinfo=None)
    return value.astimezone(pattern.tzinfo)


def _load(data: bytes, uid: str) -> tuple[Any, Any, list[Any]]:
    """(the calendar, the event or its series, the series' overrides)."""
    import icalendar  # noqa: PLC0415

    try:
        calendar = icalendar.Calendar.from_ical(data)
    except Exception as exc:  # noqa: BLE001 - whatever the server kept
        raise FeedError("The event as the server keeps it could not be read.",
                        code="unreadable") from exc
    ours = [e for e in calendar.walk("VEVENT") if str(e.get("UID") or "") == uid]
    main = next((e for e in ours if e.get("RECURRENCE-ID") is None), None)
    overrides = [e for e in ours if e.get("RECURRENCE-ID") is not None]
    if main is None and not overrides:
        raise FeedError("That is no longer on the calendar.", code="not_found")
    return calendar, main, overrides


def _override_for(overrides: list[Any], rid: str, zone: tzinfo) -> Any:
    for event in overrides:
        if recurrence_id(event.get("RECURRENCE-ID").dt, zone) == rid:
            return event
    return None


def changed_event(
    data: bytes, uid: str, rid: str | None, fields: EventFields, zone: tzinfo
) -> bytes:
    """The resource with the event changed: the event itself, or (with `rid`)
    that one occurrence, as an override beside the series."""
    import icalendar  # noqa: PLC0415

    calendar, main, overrides = _load(data, uid)
    if not rid:
        target = main if main is not None else overrides[0]
        _fill(target, fields)
        _stamp(target)
        return calendar.to_ical()
    override = _override_for(overrides, rid, zone)
    if override is None:
        if main is None:
            raise FeedError("That occurrence could not be found.", code="not_found")
        override = icalendar.Event()
        override.add("UID", uid)
        first = main.get("DTSTART")
        pattern = first.dt if first is not None else fields.start
        override.add("RECURRENCE-ID", _like(pattern, _parse_recurrence_id(rid), zone))
        calendar.add_component(override)
    _fill(override, fields)
    _stamp(override)
    return calendar.to_ical()


def without_event(data: bytes, uid: str, rid: str | None, zone: tzinfo) -> bytes | None:
    """The resource with the event gone; None when nothing would be left (the
    resource itself is deleted). With `rid`, only that occurrence goes."""
    calendar, main, overrides = _load(data, uid)
    repeating = main is not None and (
        main.get("RRULE") is not None or main.get("RDATE") is not None
    )
    if not rid or not repeating:
        gone = {id(e) for e in ([main] if main is not None else []) + overrides}
        calendar.subcomponents = [c for c in calendar.subcomponents if id(c) not in gone]
        return calendar.to_ical() if calendar.walk("VEVENT") else None
    override = _override_for(overrides, rid, zone)
    if override is not None:
        calendar.subcomponents = [c for c in calendar.subcomponents if c is not override]
    main.add("EXDATE", _like(main.get("DTSTART").dt, _parse_recurrence_id(rid), zone))
    _stamp(main)
    return calendar.to_ical()


def fields_from(data: dict[str, Any]) -> EventFields:
    """An event as Home Assistant's calendar writes carry it: `create_event`'s
    service data (start_date / start_date_time) or an update's `event`
    (dtstart / dtend), both made by core/calendar_edit.py."""
    start = data.get("start_date") or data.get("start_date_time") or data.get("dtstart")
    end = data.get("end_date") or data.get("end_date_time") or data.get("dtend")

    def read(value: Any) -> date | datetime:
        text = str(value or "")
        try:
            if len(text) == 10:
                return date.fromisoformat(text)
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("The event needs a start and an end.") from exc
        if parsed.tzinfo is None:
            raise ValueError("Times need their UTC offset.")
        return parsed

    first, last = read(start), read(end)
    if isinstance(first, datetime) != isinstance(last, datetime):
        raise ValueError("The start and the end must both be dates or both be times.")
    if last <= first:
        raise ValueError("The event must end after it starts.")
    return EventFields(
        summary=str(data.get("summary") or "")[:255],
        start=first,
        end=last,
        description=str(data.get("description") or "")[:4000],
        location=str(data.get("location") or "")[:500],
    )


# --- tasks (VTODO) --------------------------------------------------------------------


@dataclass(frozen=True)
class Todo:
    uid: str
    summary: str
    done: bool = False
    due: str = ""
    #: "high", "medium", "low" or "" (RFC 5545 PRIORITY: 1-4, 5, 6-9; 0 is none).
    priority: str = ""
    #: The UID of the task this one is a sub-task of (RELATED-TO, RELTYPE=PARENT).
    parent: str = ""


def ical_priority(value: Any) -> str:
    """RFC 5545's PRIORITY as a word: 1-4 high, 5 medium, 6-9 low, else none."""
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return ""
    if 1 <= number <= 4:
        return "high"
    if number == 5:
        return "medium"
    if 6 <= number <= 9:
        return "low"
    return ""


def _parent_of(item: Any) -> str:
    """The parent's UID: a RELATED-TO whose RELTYPE is PARENT (the default)."""
    related = item.get("RELATED-TO")
    for value in related if isinstance(related, list) else [related] if related else []:
        reltype = str(getattr(value, "params", {}).get("RELTYPE") or "PARENT").upper()
        if reltype == "PARENT":
            return str(value).strip()[:512]
    return ""


def parse_todos(data: bytes) -> list[Todo]:
    import icalendar  # noqa: PLC0415

    try:
        calendar = icalendar.Calendar.from_ical(data)
    except Exception:  # noqa: BLE001 - one unreadable task is skipped
        return []
    out: list[Todo] = []
    for item in calendar.walk("VTODO"):
        uid = str(item.get("UID") or "")
        status = str(item.get("STATUS") or "").upper()
        if not uid or status == "CANCELLED":
            continue
        due = item.get("DUE")
        out.append(
            Todo(
                uid=uid,
                summary=str(item.get("SUMMARY") or "").strip()[:255] or "Task",
                done=status == "COMPLETED" or item.get("COMPLETED") is not None,
                due=due.dt.isoformat() if due is not None else "",
                priority=ical_priority(item.get("PRIORITY")),
                parent=_parent_of(item),
            )
        )
    return out


async def fetch_todos(
    collection: str, username: str, password: str, *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[Todo]:
    status, body = await _dav(
        "REPORT", collection, username, password, body=_ALL_TODOS, depth="1",
        transport=transport,
    )
    if status not in (200, 207):
        raise _refused(status) or FeedError(f"The server answered {status}.", code="unreachable")
    out: list[Todo] = []
    for resource in _resources(collection, body):
        out.extend(parse_todos(resource.data))
        if len(out) >= MAX_TODOS:
            break
    return out[:MAX_TODOS]


#: A priority word as RFC 5545 writes it (Nextcloud Tasks and Apple Reminders
#: read 1 as high, 5 as medium, 9 as low).
ICAL_PRIORITY = {"high": 1, "medium": 5, "low": 9}


def _due_value(due: str) -> date | datetime:
    """"YYYY-MM-DD" as a date, an ISO time (with its offset) as a time."""
    if len(due) == 10:
        return date.fromisoformat(due)
    parsed = datetime.fromisoformat(due.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _details(
    todo: Any, *, due: str | None, priority: str | None, parent: str | None
) -> None:
    """A task's due date, priority and parent (None: left as it is; "": cleared)."""
    if due is not None:
        _set(todo, "DUE", _due_value(due) if due else None)
    if priority is not None:
        _set(todo, "PRIORITY", ICAL_PRIORITY.get(priority))
    if parent is not None:
        _set(todo, "RELATED-TO", None)
        if parent:
            todo.add("RELATED-TO", parent, parameters={"RELTYPE": "PARENT"})


def new_todo(
    uid: str, summary: str, *, due: str = "", priority: str = "", parent: str = ""
) -> bytes:
    import icalendar  # noqa: PLC0415

    calendar = icalendar.Calendar()
    calendar.add("PRODID", PRODID)
    calendar.add("VERSION", "2.0")
    todo = icalendar.Todo()
    todo.add("UID", uid)
    todo.add("SUMMARY", summary.strip()[:255] or "Task")
    todo.add("STATUS", "NEEDS-ACTION")
    now = datetime.now(UTC).replace(microsecond=0)
    todo.add("DTSTAMP", now)
    todo.add("CREATED", now)
    _details(todo, due=due or None, priority=priority or None, parent=parent or None)
    calendar.add_component(todo)
    return calendar.to_ical()


def changed_todo(
    data: bytes, uid: str, *, summary: str | None = None, done: bool | None = None,
    due: str | None = None, priority: str | None = None, parent: str | None = None,
) -> bytes:
    import icalendar  # noqa: PLC0415

    try:
        calendar = icalendar.Calendar.from_ical(data)
    except Exception as exc:  # noqa: BLE001
        raise FeedError("The task as the server keeps it could not be read.",
                        code="unreadable") from exc
    todo = next((t for t in calendar.walk("VTODO") if str(t.get("UID") or "") == uid), None)
    if todo is None:
        raise FeedError("That is no longer on the list.", code="not_found")
    if summary is not None and summary.strip():
        _set(todo, "SUMMARY", summary.strip()[:255])
    if done is not None:
        _set(todo, "STATUS", "COMPLETED" if done else "NEEDS-ACTION")
        _set(todo, "PERCENT-COMPLETE", 100 if done else None)
        _set(todo, "COMPLETED", datetime.now(UTC).replace(microsecond=0) if done else None)
    _details(todo, due=due, priority=priority, parent=parent)
    _stamp(todo)
    return calendar.to_ical()


async def add_todo(
    collection: str, username: str, password: str, summary: str, *,
    uid: str = "", due: str = "", priority: str = "", parent: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """A new task; answers its UID. With `uid` (one Homeframe made) the task is
    stored under it, so sending the same task again finds it already there
    instead of making a second one."""
    chosen = uid if uid and valid_uid(uid) else uuid.uuid4().hex
    try:
        await _put(
            _resource_url(collection, chosen), username, password,
            new_todo(chosen, summary, due=due, priority=priority, parent=parent),
            new=True, transport=transport,
        )
    except FeedError as exc:
        # 412: one is already stored under that UID: an earlier try that went through.
        if exc.code == "conflict" and chosen == uid:
            return chosen
        raise
    return chosen


async def change_todo(
    collection: str, username: str, password: str, uid: str, *,
    summary: str | None = None, done: bool | None = None,
    due: str | None = None, priority: str | None = None, parent: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    resource = await find(
        collection, username, password, uid, component="VTODO", transport=transport
    )
    data = changed_todo(resource.data, uid, summary=summary, done=done, due=due,
                        priority=priority, parent=parent)
    await _put(resource.url, username, password, data, etag=resource.etag, transport=transport)


async def delete_todo(
    collection: str, username: str, password: str, uid: str, *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    try:
        resource = await find(
            collection, username, password, uid, component="VTODO", transport=transport
        )
    except FeedError as exc:
        if exc.code == "not_found":
            return
        raise
    await _delete(resource.url, username, password, etag=resource.etag, transport=transport)


def valid_uid(uid: str) -> bool:
    """A UID Homeframe makes itself, safe as a file name on the server."""
    return bool(_UID_RE.match(uid or ""))



# --- files (Nextcloud) ----------------------------------------------------------------
#
# A Nextcloud's DAV address also serves the user's files (`files/<user>/`):
# one more place a document from the household inbox can be stored.


def valid_folder(folder: str) -> bool:
    parts = [p for p in folder.strip("/").split("/") if p]
    return bool(parts) and len(folder) <= 300 and not any(
        p in (".", "..") or "\\" in p or any(ord(ch) < 32 for ch in p) for p in parts
    )


def files_url(server: str, username: str, folder: str, filename: str = "") -> str:
    """Where a file in the user's Nextcloud folder is, from the account's DAV address."""
    base = server.split("/remote.php/")[0] + "/remote.php/dav/files/" if (
        "/remote.php/" in server
    ) else server.rstrip("/") + "/files/"
    parts = [username, *[p for p in folder.strip("/").split("/") if p]]
    if filename:
        parts.append(filename)
    return base + "/".join(quote(p, safe="") for p in parts) + ("" if filename else "/")


async def put_file(
    server: str, username: str, password: str, folder: str, filename: str, data: bytes, *,
    content_type: str = "application/octet-stream",
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Store a file in the folder (made when missing, one level at a time);
    answers the name it was stored under. An existing file is never replaced:
    a number is added to the name."""
    if not valid_folder(folder):
        raise FeedError("Name a folder for the documents first.", code="bad_url")
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._- ").strip() or "document"
    made: list[str] = []
    for part in [p for p in folder.strip("/").split("/") if p]:
        made.append(part)
        status, _body = await _dav(
            "MKCOL", files_url(server, username, "/".join(made)), username, password,
            transport=transport,
        )
        # 405: it is there already.
        if status not in (201, 405):
            raise _refused(status, writing=True) or FeedError(
                f"Nextcloud would not make the folder ({status}).", code="refused"
            )
    stem, dot, ext = safe.rpartition(".")
    for attempt in range(1, 20):
        name = safe if attempt == 1 else (f"{stem} ({attempt}){dot}{ext}" if dot else
                                          f"{safe} ({attempt})")
        status, _body = await _dav(
            "PUT", files_url(server, username, folder, name), username, password,
            body=data, headers={"Content-Type": content_type, "If-None-Match": "*"},
            transport=transport,
        )
        if status in (200, 201, 204):
            return name
        if status != 412:
            raise _refused(status, writing=True) or FeedError(
                f"Nextcloud would not store the file ({status}).", code="refused"
            )
    raise FeedError("Too many files with that name are in the folder.", code="conflict")


# --- photos from a Nextcloud folder (#239, pictures/remote.py) -----------------------

_LIST = """<?xml version="1.0" encoding="utf-8"?>
<d:propfind xmlns:d="DAV:">
  <d:prop><d:resourcetype/><d:getcontenttype/><d:getetag/><d:getcontentlength/></d:prop>
</d:propfind>"""

#: The pictures a photo folder may hold, by type and by name.
PICTURE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif")
PICTURE_NAMES = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")


@dataclass(frozen=True)
class RemoteFile:
    url: str
    name: str
    etag: str
    size: int


#: Subfolders an album may read (`subfolders=True`): this many levels below the
#: folder named, at most this many folders in all.
SUBFOLDER_LEVELS = 3
MAX_FOLDERS = 50


async def list_pictures(
    server: str, username: str, password: str, folder: str, *,
    limit: int = 500, subfolders: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[RemoteFile]:
    """The pictures in one folder of the user's Nextcloud files, by name, at
    most `limit`. With `subfolders`, the folders inside it too, up to
    `SUBFOLDER_LEVELS` deep and `MAX_FOLDERS` folders (Nextcloud answers one
    level at a time, so each is its own PROPFIND); their pictures sort by
    their path below the folder. Each answer is held to the folder: a file or
    folder named anywhere else, or on another host, is dropped and never asked
    for, so the password stays home. A subfolder that can't be read is skipped."""
    if not valid_folder(folder):
        raise FeedError("Name the Nextcloud folder the photos are in.", code="bad_url")
    top = files_url(server, username, folder)
    top_path = httpx.URL(top).path
    found: list[tuple[str, RemoteFile]] = []
    queue: list[tuple[str, int]] = [(top, 0)]
    seen = {top_path.rstrip("/")}
    while queue and len(found) < limit:
        url, level = queue.pop(0)
        try:
            files, folders = await _list_folder(url, username, password, transport)
        except FeedError:
            if level == 0:
                raise
            log.info("nextcloud_subfolder_unread", level=level)
            continue
        for item in files:
            found.append((httpx.URL(item.url).path[len(top_path):].lower(), item))
        if not subfolders or level >= SUBFOLDER_LEVELS:
            continue
        for sub in sorted(folders, key=str.lower):
            key = httpx.URL(sub).path.rstrip("/")
            if key in seen or len(seen) >= MAX_FOLDERS:
                continue
            seen.add(key)
            queue.append((sub, level + 1))
    found.sort(key=lambda item: item[0])
    return [item for _, item in found[:limit]]


async def _list_folder(
    url: str, username: str, password: str,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[list[RemoteFile], list[str]]:
    """One folder's own pictures, and the folders directly inside it."""
    status, body = await _dav("PROPFIND", url, username, password, body=_LIST, depth="1",
                              transport=transport)
    if status != 207:
        raise _refused(status) or FeedError(
            f"Nextcloud would not list the folder ({status}).", code="unreachable")
    inside_path = httpx.URL(url).path
    files: list[RemoteFile] = []
    folders: list[str] = []
    for response in _multistatus(body):
        href = (response.findtext(f"{_D}href") or "").strip()
        if not href:
            continue
        try:
            target = _join(url, href)
        except FeedError:
            continue  # on another host: never asked for, the password stays home
        path = httpx.URL(target).path
        # Only what is directly in the folder: not the folder itself, nothing deeper or outside.
        if not path.startswith(inside_path) or "/" in path[len(inside_path):].strip("/") \
                or path.rstrip("/") == inside_path.rstrip("/"):
            continue
        props = _props(response)
        name = path.rstrip("/").rsplit("/", 1)[-1]  # httpx gives the path decoded
        kind = props.get(f"{_D}resourcetype")
        if kind is not None and kind.find(f"{_D}collection") is not None:
            if not name.startswith(".") and valid_folder(name):
                folders.append(target if target.endswith("/") else target + "/")
            continue
        content_type = (props[f"{_D}getcontenttype"].text or "").split(";")[0].strip().lower() \
            if f"{_D}getcontenttype" in props else ""
        if content_type not in PICTURE_TYPES and not name.lower().endswith(PICTURE_NAMES):
            continue
        etag = (props[f"{_D}getetag"].text or "").strip('"') if f"{_D}getetag" in props else ""
        try:
            size = int(props[f"{_D}getcontentlength"].text or 0) \
                if f"{_D}getcontentlength" in props else 0
        except ValueError:
            size = 0
        files.append(RemoteFile(url=target, name=name, etag=etag, size=size))
    return files, folders


async def fetch_file(
    url: str, username: str, password: str, sink: BinaryIO, *, limit: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """One file written to `sink` as it streams in, at most `limit` bytes
    (`too_large` past it). The app password goes to the account's own host only."""
    answer = await ics._fetch(
        "GET", url, lan=True, headers={"User-Agent": ics.USER_AGENT},
        auth=httpx.BasicAuth(username, password), transport=transport, limit=limit, sink=sink,
    )
    if answer.status != 200:
        raise _refused(answer.status) or FeedError(
            f"Nextcloud answered {answer.status}.", code="unreachable")
