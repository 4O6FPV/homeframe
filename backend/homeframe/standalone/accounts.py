"""Calendars by signing in to Google or Microsoft 365: read, and written when allowed.

The link way (standalone/ics.py) asks a family to find a calendar's secret
address, which many find confusing. This is the other way: sign in once and
pick calendars from the account's own list.

Signing in without a web address Google will redirect to
-------------------------------------------------------------
Homeframe usually lives at a home address (`http://homeframe.local:8080`), and
Google refuses to send a sign-in back to a private address. So Homeframe uses
the *device authorization flow* (RFC 8628), the one TVs use: the admin shows a
short code and a web address, the person signs in on their phone or computer,
and Homeframe polls the provider until the sign-in is done. Nothing ever has
to reach Homeframe from outside.

- Google: an OAuth client of type "TVs and Limited Input devices", the scope
  `calendar.readonly`. Google's device flow is documented for a short list of
  scopes; should Google refuse the calendar scope for a client (`invalid_scope`),
  the admin offers the second way Google allows for an app on a computer: a
  "Desktop app" client, signed in through a link, after which the browser
  lands on a page on the loopback address that does not load, whose address
  the person pastes back into Homeframe (`paste_*`, PKCE-protected).
- Microsoft: an app registration with "Allow public client flows" on, the
  delegated scopes `Calendars.Read` and `offline_access`; no secret.

The household brings its own client (the project cannot ship a shared
secret): docs/help/calendar-sign-in.md has the steps for both.

Writing (#239)
--------------
Off unless the admin asks for it when signing in (`writes`): only then is the
wider permission asked for, Google's `calendar.events` beside
`calendar.readonly`, Microsoft's `Calendars.ReadWrite` instead of
`Calendars.Read`. An account signed in read-only signs in again for it (the
admin's "Allow changes" re-consent), and keeps its calendars. Each calendar
is then switched to writable on its own, and only one the account may
change (Google's access role owner or writer, Graph's `canEdit`).

`create_event`, `change_event` and `delete_event` speak each API's own
event: a new one carries a key of Homeframe's (Google's client-chosen event
`id`, Graph's `transactionId`), so a create tried again after its answer
was lost is never made twice. A repeating event's occurrence is changed or
deleted alone (its instance id) and a whole series deleted; "this and the
following ones" is refused in words, and so is a new repeat on Microsoft
(Graph takes no RRULE): those are done in the calendar's own app.

What is kept, and where
-----------------------
The client id is in the standalone record (it is not a secret). The refresh
token, and Google's client secret, are in the encrypted secret store and
never leave the server; the access token lives only in memory and is renewed
from the refresh token when it runs out (Microsoft hands out a new refresh
token each time, which is kept). Disconnecting revokes the token at Google
(Microsoft has no revocation endpoint for an app's tokens: the help says
where to remove the app's access) and forgets everything.

Every request (sign-in, token, calendar list, events, revoke) goes through
`ics.fetch_api`: the calendar SSRF guard (`checked_calendar_target`), internet
only, every redirect checked and none followed off its host.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets as pysecrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone import ics

log = get_logger(__name__)

GOOGLE_DEVICE = "https://oauth2.googleapis.com/device/code"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105 - an endpoint
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_API = "https://www.googleapis.com/calendar/v3"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
#: Asked for only when the household lets Homeframe change its calendars:
#: events, read and written; the calendars' list stays read-only.
GOOGLE_WRITE_SCOPE = GOOGLE_SCOPE + " https://www.googleapis.com/auth/calendar.events"
#: Where Google sends the browser after a "Desktop app" sign-in: a loopback
#: address, which loads nothing on the phone; its address is pasted back.
PASTE_REDIRECT = "http://127.0.0.1:53682/"

MICROSOFT_LOGIN = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
MICROSOFT_SCOPE = "offline_access https://graph.microsoft.com/Calendars.Read"
#: Asked for as well when the household wants its Microsoft To Do lists
#: (standalone/tasks.py): reading and changing tasks, nothing else.
MICROSOFT_TASKS_SCOPE = MICROSOFT_SCOPE + " https://graph.microsoft.com/Tasks.ReadWrite"
MICROSOFT_WRITE_SCOPE = "offline_access https://graph.microsoft.com/Calendars.ReadWrite"


def scope(provider: str, *, tasks: bool = False, writes: bool = False) -> str:
    """The permissions asked for: reading calendars, and only what the
    household turned on besides (writing them, Microsoft To Do)."""
    if provider == "google":
        return GOOGLE_WRITE_SCOPE if writes else GOOGLE_SCOPE
    out = MICROSOFT_WRITE_SCOPE if writes else MICROSOFT_SCOPE
    return out + (" https://graph.microsoft.com/Tasks.ReadWrite" if tasks else "")

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
#: Renew an access token this long before it runs out.
RENEW_EARLY = 120.0
#: At most this many events per calendar and read (pages of the API's answer).
MAX_EVENTS = 2500
MAX_PAGES = 10

_TENANT_RE = re.compile(
    r"^(common|organizations|consumers|[0-9a-fA-F-]{36}|[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+)$"
)
_CLIENT_RE = re.compile(r"^[A-Za-z0-9._-]{8,300}$")


class AccountError(ics.FeedError):
    """A sign-in or a read through an account failed; `code` says why:

    pending, slow_down (still waiting for the person), denied (they said no),
    expired (the code ran out), signed_out (the refresh token no longer
    works: sign in again), scope_refused (Google will not give the calendar
    scope to this kind of client), bad_client, unreachable, unreadable."""


@dataclass(frozen=True)
class Tokens:
    access_token: str
    expires_in: float
    refresh_token: str = ""


@dataclass(frozen=True)
class DeviceCode:
    device_code: str
    user_code: str
    verification_url: str
    expires_in: int
    interval: int


def valid_client_id(client_id: str) -> bool:
    return bool(_CLIENT_RE.match(client_id or ""))


def valid_tenant(tenant: str) -> bool:
    return bool(_TENANT_RE.match(tenant or ""))


def _microsoft(tenant: str, path: str) -> str:
    if not valid_tenant(tenant):
        raise AccountError("That is not a Microsoft tenant.", code="bad_client")
    return MICROSOFT_LOGIN.format(tenant=quote(tenant, safe="")) + path


def _form(data: dict[str, str]) -> bytes:
    return urlencode(data).encode()


_FORM = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}


async def _call(
    method: str,
    url: str,
    *,
    data: dict[str, str] | None = None,
    token: str = "",
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[int, dict[str, Any]]:
    sent = dict(headers or {})
    content = None
    if data is not None:
        sent.update(_FORM)
        content = _form(data)
    else:
        sent.setdefault("Accept", "application/json")
    if token:
        sent["Authorization"] = f"Bearer {token}"
    status, body = await ics.fetch_api(method, url, headers=sent, content=content,
                                       transport=transport)
    if not body:
        return status, {}
    try:
        parsed = json.loads(body)
    except ValueError as exc:
        if status >= 400:
            return status, {}
        raise AccountError("The answer could not be read.", code="unreadable") from exc
    return status, parsed if isinstance(parsed, dict) else {}


def _said(answer: dict[str, Any]) -> str:
    error = answer.get("error")
    if isinstance(error, dict):  # Graph: {"error": {"code", "message"}}
        return str(error.get("code") or "")
    return str(error or "")


# --- signing in: the device flow ----------------------------------------------------


async def start_device(
    provider: str,
    client_id: str,
    *,
    tenant: str = "common",
    tasks: bool = False,
    writes: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DeviceCode:
    """Ask for a code to show; the person enters it at the address given."""
    if not valid_client_id(client_id):
        raise AccountError("That does not look like a client ID.", code="bad_client")
    if provider == "google":
        url = GOOGLE_DEVICE
    elif provider == "microsoft":
        url = _microsoft(tenant, "/devicecode")
    else:
        raise AccountError("Unknown provider.", code="bad_client")
    asked = scope(provider, tasks=tasks, writes=writes)
    status, answer = await _call("POST", url, data={"client_id": client_id, "scope": asked},
                                 transport=transport)
    if status != 200:
        said = _said(answer)
        if said == "invalid_scope":
            raise AccountError(
                "Google will not give the calendar to this kind of client: use the "
                "Desktop app way instead.",
                code="scope_refused",
            )
        if said in ("invalid_client", "unauthorized_client", "invalid_request"):
            raise AccountError(
                "The provider did not accept that client ID. Check it, and its type "
                "(see the help).",
                code="bad_client",
            )
        raise AccountError(f"The sign-in service answered {status}.", code="unreachable")
    try:
        return DeviceCode(
            device_code=str(answer["device_code"]),
            user_code=str(answer["user_code"]),
            # Google says verification_url, Microsoft (and RFC 8628) verification_uri.
            verification_url=str(answer.get("verification_url")
                                 or answer.get("verification_uri") or ""),
            expires_in=int(answer.get("expires_in") or 900),
            interval=max(5, int(answer.get("interval") or 5)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AccountError("The sign-in service's answer could not be read.",
                           code="unreadable") from exc


def _tokens(answer: dict[str, Any]) -> Tokens:
    try:
        return Tokens(
            access_token=str(answer["access_token"]),
            expires_in=float(answer.get("expires_in") or 3600),
            refresh_token=str(answer.get("refresh_token") or ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AccountError("The sign-in service's answer could not be read.",
                           code="unreadable") from exc


def _token_url(provider: str, tenant: str) -> str:
    return GOOGLE_TOKEN if provider == "google" else _microsoft(tenant, "/token")


async def poll_device(
    provider: str,
    client_id: str,
    device_code: str,
    *,
    client_secret: str = "",
    tenant: str = "common",
    transport: httpx.AsyncBaseTransport | None = None,
) -> Tokens:
    """One poll: the tokens once the person has signed in, else AccountError
    with `pending`, `slow_down`, `denied` or `expired`."""
    data = {"client_id": client_id, "device_code": device_code, "grant_type": DEVICE_GRANT}
    if provider == "google":
        # Google's "TVs and Limited Input devices" clients have a secret, sent here.
        data["client_secret"] = client_secret
    status, answer = await _call("POST", _token_url(provider, tenant), data=data,
                                 transport=transport)
    if status == 200:
        tokens = _tokens(answer)
        if not tokens.refresh_token:
            raise AccountError("The sign-in gave no lasting access: try again.",
                               code="unreadable")
        return tokens
    said = _said(answer)
    if said == "authorization_pending":
        raise AccountError("Waiting for the sign-in.", code="pending")
    if said == "slow_down":
        raise AccountError("Waiting for the sign-in.", code="slow_down")
    if said in ("access_denied", "authorization_declined"):
        raise AccountError("The sign-in was declined.", code="denied")
    if said in ("expired_token", "code_expired", "bad_verification_code"):
        raise AccountError("The code ran out. Start again for a new one.", code="expired")
    if said in ("invalid_client", "unauthorized_client"):
        raise AccountError("The provider did not accept the client ID or secret.",
                           code="bad_client")
    if said == "invalid_scope":
        raise AccountError("Google will not give the calendar to this kind of client.",
                           code="scope_refused")
    raise AccountError(f"The sign-in service answered {status}.", code="unreachable")


# --- signing in: Google's Desktop-app way (paste the address back) -------------------


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def paste_start(client_id: str, *, writes: bool = False) -> tuple[str, str, str]:
    """(the sign-in link, the PKCE verifier, the state) for a Desktop-app client."""
    if not valid_client_id(client_id):
        raise AccountError("That does not look like a client ID.", code="bad_client")
    verifier = pysecrets.token_urlsafe(48)
    state = pysecrets.token_urlsafe(16)
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": PASTE_REDIRECT,
        "response_type": "code",
        "scope": scope("google", writes=writes),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
    })
    return f"{GOOGLE_AUTHORIZE}?{query}", verifier, state


def code_from_pasted(pasted: str, state: str) -> str:
    """The code in the address the browser landed on (or the bare code)."""
    text = (pasted or "").strip()
    if not text:
        raise AccountError("Paste the address the browser landed on.", code="bad_paste")
    if "://" not in text and "=" not in text:
        return text[:1000]
    query = parse_qs(urlsplit(text).query if "://" in text else text.lstrip("?"))
    if query.get("error"):
        raise AccountError("The sign-in was declined.", code="denied")
    code = (query.get("code") or [""])[0]
    if not code:
        raise AccountError("That address has no sign-in code in it.", code="bad_paste")
    if (query.get("state") or [""])[0] not in ("", state):
        raise AccountError("That address is from another sign-in. Start again.",
                           code="bad_paste")
    return code


async def paste_finish(
    client_id: str,
    client_secret: str,
    code: str,
    verifier: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Tokens:
    status, answer = await _call(
        "POST",
        GOOGLE_TOKEN,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": PASTE_REDIRECT,
        },
        transport=transport,
    )
    if status == 200:
        tokens = _tokens(answer)
        if not tokens.refresh_token:
            raise AccountError("The sign-in gave no lasting access: try again.",
                               code="unreadable")
        return tokens
    said = _said(answer)
    if said == "invalid_grant":
        raise AccountError("That code was already used or ran out. Start again.",
                           code="expired")
    if said in ("invalid_client", "unauthorized_client"):
        raise AccountError("Google did not accept the client ID or secret.",
                           code="bad_client")
    raise AccountError(f"Google answered {status}.", code="unreachable")


# --- tokens after signing in ---------------------------------------------------------


async def refresh(
    provider: str,
    client_id: str,
    refresh_token: str,
    *,
    client_secret: str = "",
    tenant: str = "common",
    tasks: bool = False,
    writes: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Tokens:
    """A new access token (and, from Microsoft, a new refresh token)."""
    if not refresh_token:
        raise AccountError("Sign in again.", code="signed_out")
    data = {"client_id": client_id, "refresh_token": refresh_token,
            "grant_type": "refresh_token"}
    if provider == "google":
        data["client_secret"] = client_secret
    else:
        data["scope"] = scope(provider, tasks=tasks, writes=writes)
    status, answer = await _call("POST", _token_url(provider, tenant), data=data,
                                 transport=transport)
    if status == 200:
        return _tokens(answer)
    if _said(answer) in ("invalid_grant", "interaction_required", "invalid_client",
                         "unauthorized_client"):
        raise AccountError(
            "The account's sign-in has ended. Sign in again under Calendars.",
            code="signed_out",
        )
    raise AccountError(f"The sign-in service answered {status}.", code="unreachable")


async def revoke(
    provider: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> bool:
    """Revoke at the provider where it can be (Google); False where it cannot."""
    if provider != "google" or not token:
        return False
    try:
        status, _ = await _call("POST", GOOGLE_REVOKE, data={"token": token},
                                transport=transport)
    except ics.FeedError:
        return False
    return status == 200


# --- reading ---------------------------------------------------------------------------


def _denied(status: int) -> AccountError | None:
    if status == 401:
        return AccountError("The account's sign-in has ended. Sign in again under Calendars.",
                            code="signed_out")
    if status == 403:
        return AccountError("The account does not allow reading that calendar.",
                            code="denied")
    if status == 404:
        return AccountError("That calendar is no longer in the account.", code="not_found")
    if status >= 300:
        return AccountError(f"The calendar service answered {status}.", code="unreachable")
    return None


async def list_calendars(
    provider: str, access_token: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> list[dict[str, Any]]:
    """The account's calendars, each with its id, name, color and whether it is the main one."""
    out: list[dict[str, Any]] = []
    if provider == "google":
        url: str | None = f"{GOOGLE_API}/users/me/calendarList?minAccessRole=reader"
    else:
        url = f"{GRAPH}/me/calendars?$top=100&$select=id,name,hexColor,isDefaultCalendar,canEdit"
    for _ in range(MAX_PAGES):
        if not url:
            break
        status, answer = await _call("GET", url, token=access_token, transport=transport)
        problem = _denied(status)
        if problem:
            raise problem
        if provider == "google":
            for item in answer.get("items") or []:
                out.append({
                    "remote_id": str(item.get("id") or ""),
                    "name": str(item.get("summaryOverride") or item.get("summary") or "")[:60],
                    "colour": _colour(item.get("backgroundColor")),
                    "primary": bool(item.get("primary")),
                    # Whether the account may change it (a holiday calendar may not).
                    "writable": item.get("accessRole") in ("owner", "writer"),
                })
            token = answer.get("nextPageToken")
            url = (f"{GOOGLE_API}/users/me/calendarList?minAccessRole=reader&pageToken="
                   f"{quote(str(token))}") if token else None
        else:
            for item in answer.get("value") or []:
                out.append({
                    "remote_id": str(item.get("id") or ""),
                    "name": str(item.get("name") or "")[:60],
                    "colour": _colour(item.get("hexColor")),
                    "primary": bool(item.get("isDefaultCalendar")),
                    "writable": bool(item.get("canEdit")),
                })
            url = _graph_next(answer.get("@odata.nextLink"))
    return [c for c in out if c["remote_id"]]


def _graph_next(link: Any) -> str | None:
    """Graph's next page, only on Graph itself."""
    text = str(link or "")
    return text if text.startswith(GRAPH + "/") else None


def _colour(value: Any) -> str:
    text = str(value or "")
    return text.lower() if re.match(r"^#[0-9a-fA-F]{6}$", text) else ""


def account_label(calendars: list[dict[str, Any]], provider: str) -> str:
    """What the admin calls the account: its main calendar (usually its address)."""
    main = next((c for c in calendars if c.get("primary")), None)
    if provider == "google" and main:
        return str(main["remote_id"])[:200]
    return "Microsoft 365" if provider == "microsoft" else "Google"


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def fetch_events(
    provider: str,
    access_token: str,
    remote_id: str,
    start: datetime,
    end: datetime,
    zone: tzinfo,
    *,
    ids: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Every occurrence in [start, end), in Home Assistant's event shape.

    `ids` (a calendar Homeframe may change): each event's `uid` is the
    provider's id of the event (of the series, for an occurrence) and an
    occurrence's `recurrence_id` its own id, which is what a change names."""
    events: list[dict[str, Any]] = []
    if provider == "google":
        query = urlencode({
            "timeMin": _stamp(start), "timeMax": _stamp(end), "singleEvents": "true",
            "orderBy": "startTime", "maxResults": "250",
        })
        base = f"{GOOGLE_API}/calendars/{quote(remote_id, safe='')}/events?{query}"
        url: str | None = base
        headers: dict[str, str] = {}
    else:
        query = urlencode({
            "startDateTime": _stamp(start), "endDateTime": _stamp(end), "$top": "250",
            "$select": "subject,start,end,isAllDay,location,bodyPreview,isCancelled,"
                       "showAs,iCalUId,id,type,seriesMasterId",
        })
        url = f"{GRAPH}/me/calendars/{quote(remote_id, safe='')}/calendarView?{query}"
        # Times in UTC, read here into the house's zone.
        headers = {"Prefer": 'outlook.timezone="UTC"'}
    for _ in range(MAX_PAGES):
        if not url or len(events) >= MAX_EVENTS:
            break
        status, answer = await _call("GET", url, token=access_token, headers=headers,
                                     transport=transport)
        problem = _denied(status)
        if problem:
            raise problem
        if provider == "google":
            events.extend(e for e in map(lambda i: google_event(i, zone, ids=ids),
                                         answer.get("items") or []) if e)
            token = answer.get("nextPageToken")
            url = f"{base}&pageToken={quote(str(token))}" if token else None
        else:
            events.extend(e for e in map(lambda i: graph_event(i, zone, ids=ids),
                                         answer.get("value") or []) if e)
            url = _graph_next(answer.get("@odata.nextLink"))
    events = events[:MAX_EVENTS]
    events.sort(key=lambda e: (ics._sort_key(e["start"], zone), e["summary"]))
    return events


def google_event(
    item: dict[str, Any], zone: tzinfo, *, ids: bool = False
) -> dict[str, Any] | None:
    if item.get("status") == "cancelled":
        return None
    start, end = item.get("start") or {}, item.get("end") or {}
    if start.get("date"):
        first, last = str(start["date"]), str(end.get("date") or start["date"])
    elif start.get("dateTime"):
        first = _aware(start["dateTime"], zone)
        last = _aware(end.get("dateTime") or start["dateTime"], zone)
    else:
        return None
    event = {
        "summary": str(item.get("summary") or "Busy"),
        "start": first,
        "end": last,
        "description": str(item.get("description") or ""),
        "location": str(item.get("location") or ""),
        "uid": str(item.get("iCalUID") or item.get("id") or ""),
    }
    if ids and item.get("id"):
        series = str(item.get("recurringEventId") or "")
        event["uid"] = series or str(item["id"])
        if series:
            event["recurrence_id"] = str(item["id"])
    return event


def graph_event(
    item: dict[str, Any], zone: tzinfo, *, ids: bool = False
) -> dict[str, Any] | None:
    if item.get("isCancelled"):
        return None
    start, end = item.get("start") or {}, item.get("end") or {}
    if not start.get("dateTime"):
        return None
    if item.get("isAllDay"):
        # All day: midnight to midnight, a floating date in any zone asked for;
        # the dates as they are, the end exclusive.
        first = str(start["dateTime"])[:10]
        last = str((end or start).get("dateTime") or start["dateTime"])[:10]
        if last <= first:
            last = (date.fromisoformat(first) + timedelta(days=1)).isoformat()
    else:
        first = _graph_time(start, zone)
        last = _graph_time(end or start, zone)
    event = {
        "summary": str(item.get("subject") or "Busy"),
        "start": first,
        "end": last,
        "description": str(item.get("bodyPreview") or ""),
        "location": str((item.get("location") or {}).get("displayName") or ""),
        "uid": str(item.get("iCalUId") or item.get("id") or ""),
    }
    if ids and item.get("id"):
        series = str(item.get("seriesMasterId") or "")
        if series and item.get("type") in ("occurrence", "exception"):
            event["uid"], event["recurrence_id"] = series, str(item["id"])
        else:
            event["uid"] = str(item["id"])
    return event


def _graph_time(value: dict[str, Any], zone: tzinfo) -> str:
    """Graph's {"dateTime": "2026-12-01T15:00:00.0000000", "timeZone": "UTC"}."""
    text = str(value.get("dateTime") or "")
    main = text.partition(".")[0]
    try:
        moment = datetime.fromisoformat(main)
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)  # asked for in UTC (the Prefer header)
    return moment.astimezone(zone).isoformat()


def _aware(text: str, zone: tzinfo) -> str:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return str(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=zone)
    return moment.isoformat()


# --- writing (#239) ---------------------------------------------------------------------


@dataclass(frozen=True)
class EventWrite:
    """An event as Homeframe sends it: the dates (all day, the end exclusive)
    or the times (with their offset), and a repeat rule when it repeats."""

    summary: str
    start: date | datetime
    end: date | datetime
    description: str = ""
    location: str = ""
    rrule: str = ""

    @property
    def all_day(self) -> bool:
        return not isinstance(self.start, datetime)


#: "This and the following ones" and the like: what the calendar's own app does.
NOT_HERE = "not_supported"
NO_NEW_REPEAT = ("Microsoft calendars take repeating events in Outlook: add it there, "
                 "or add it here without repeating.")


def _zone_name(zone: tzinfo) -> str:
    """The house's zone by its IANA name, which both APIs read ("UTC" when it has none)."""
    return str(getattr(zone, "key", "") or "UTC")


def _written(status: int, *, creating: bool = False) -> AccountError | None:
    """A write's answer: what went wrong, if anything."""
    if status == 401:
        return AccountError("The account's sign-in has ended. Sign in again under Calendars.",
                            code="signed_out")
    if status == 403:
        return AccountError(
            "The account does not allow changing that calendar. Sign in again with "
            "changes allowed, or check that it is yours to change.",
            code="read_only",
        )
    if status in (404, 410):
        return AccountError("That event is no longer in the calendar.", code="not_found")
    if status == 409 and creating:
        return None  # made already, by a try whose answer was lost
    if status == 412:
        return AccountError("It was changed somewhere else a moment ago. Try again.",
                            code="conflict")
    if status == 429 or status >= 500:
        return AccountError(f"The calendar service answered {status}. Try again later.",
                            code="unreachable")
    if status >= 300:
        return AccountError(f"The calendar service did not take it ({status}).",
                            code="refused")
    return None


def _google_when(value: date | datetime, zone: tzinfo, repeats: bool) -> dict[str, str]:
    if isinstance(value, datetime):
        out = {"dateTime": value.isoformat()}
    else:
        out = {"date": value.isoformat()}
    if repeats:
        out["timeZone"] = _zone_name(zone)  # Google needs it for a repeating event
    return out


def _google_body(fields: EventWrite, zone: tzinfo) -> dict[str, Any]:
    repeats = bool(fields.rrule)
    body: dict[str, Any] = {
        "summary": fields.summary,
        "description": fields.description,
        "location": fields.location,
        "start": _google_when(fields.start, zone, repeats),
        "end": _google_when(fields.end, zone, repeats),
    }
    if repeats:
        body["recurrence"] = [f"RRULE:{fields.rrule}"]
    return body


def _graph_when(value: date | datetime, zone: tzinfo) -> dict[str, str]:
    if isinstance(value, datetime):
        moment = value.astimezone(UTC).replace(tzinfo=None)
        return {"dateTime": moment.isoformat(timespec="seconds"), "timeZone": "UTC"}
    # All day: midnight, in the zone the house is in.
    return {"dateTime": f"{value.isoformat()}T00:00:00", "timeZone": _zone_name(zone)}


def _graph_body(fields: EventWrite, zone: tzinfo) -> dict[str, Any]:
    if fields.rrule:
        raise AccountError(NO_NEW_REPEAT, code=NOT_HERE)
    return {
        "subject": fields.summary,
        "body": {"contentType": "text", "content": fields.description},
        "location": {"displayName": fields.location},
        "isAllDay": fields.all_day,
        "start": _graph_when(fields.start, zone),
        "end": _graph_when(fields.end, zone),
    }


def _event_url(provider: str, remote_id: str, event_id: str = "") -> str:
    calendar = quote(remote_id, safe="")
    if provider == "google":
        base = f"{GOOGLE_API}/calendars/{calendar}/events"
    else:
        base = f"{GRAPH}/me/calendars/{calendar}/events"
    return f"{base}/{quote(event_id, safe='')}" if event_id else base


def new_key() -> str:
    """A new event's own key: Google takes it as the event's id (base32hex,
    which hex digits are), Graph as its `transactionId`."""
    return uuid.uuid4().hex


async def _send(
    method: str, url: str, token: str, body: dict[str, Any] | None,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[int, dict[str, Any]]:
    headers = {"Content-Type": "application/json"} if body is not None else {}
    sent = dict(headers, Accept="application/json", Authorization=f"Bearer {token}")
    status, raw = await ics.fetch_api(
        method, url, headers=sent,
        content=json.dumps(body).encode() if body is not None else None,
        transport=transport,
    )
    try:
        answer = json.loads(raw) if raw else {}
    except ValueError:
        answer = {}
    return status, answer if isinstance(answer, dict) else {}


async def create_event(
    provider: str, token: str, remote_id: str, fields: EventWrite, zone: tzinfo, *,
    key: str, transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Add an event; its id in the calendar. Sent again with the same `key`
    after a lost answer, the event is not made twice."""
    if provider == "google":
        body = {**_google_body(fields, zone), "id": key}
    else:
        body = {**_graph_body(fields, zone), "transactionId": key}
    status, answer = await _send("POST", _event_url(provider, remote_id), token, body,
                                 transport)
    problem = _written(status, creating=True)
    if problem:
        raise problem
    return str(answer.get("id") or key)


def not_following(recurrence_range: str | None) -> None:
    if recurrence_range:
        raise AccountError(
            "Google and Microsoft calendars change \"this and the following\" events in "
            "their own app: change this one here, or the whole series there.",
            code=NOT_HERE,
        )


async def change_event(
    provider: str, token: str, remote_id: str, uid: str, recurrence_id: str | None,
    fields: EventWrite, zone: tzinfo, *, recurrence_range: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Change one event: a single one, or one occurrence of a repeating one
    (its `recurrence_id`, the occurrence's own id)."""
    not_following(recurrence_range)
    if recurrence_id and fields.rrule:
        raise AccountError("One occurrence cannot repeat on its own.", code=NOT_HERE)
    body = _google_body(fields, zone) if provider == "google" else _graph_body(fields, zone)
    status, _ = await _send("PATCH", _event_url(provider, remote_id, recurrence_id or uid),
                            token, body, transport)
    problem = _written(status)
    if problem:
        raise problem


async def delete_event(
    provider: str, token: str, remote_id: str, uid: str, recurrence_id: str | None, *,
    recurrence_range: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Delete one occurrence (its `recurrence_id`), or with none the event and
    every repeat of it. One already gone is not an error."""
    not_following(recurrence_range)
    status, _ = await _send("DELETE", _event_url(provider, remote_id, recurrence_id or uid),
                            token, None, transport)
    problem = _written(status)
    if problem and problem.code != "not_found":
        raise problem


# --- an account's access token, kept in memory -------------------------------------------


class AccessTokens:
    """Access tokens by account id, renewed from the stored refresh token."""

    def __init__(self) -> None:
        self._tokens: dict[str, tuple[str, float]] = {}

    def put(self, account_id: str, tokens: Tokens) -> None:
        self._tokens[account_id] = (tokens.access_token, time.time() + tokens.expires_in)

    def get(self, account_id: str) -> str:
        kept = self._tokens.get(account_id)
        if kept and kept[1] - RENEW_EARLY > time.time():
            return kept[0]
        return ""

    def forget(self, account_id: str) -> None:
        self._tokens.pop(account_id, None)
