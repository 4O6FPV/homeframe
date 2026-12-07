"""Calendars by signing in to Google or Microsoft 365, read-only.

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
#: Where Google sends the browser after a "Desktop app" sign-in: a loopback
#: address, which loads nothing on the phone; its address is pasted back.
PASTE_REDIRECT = "http://127.0.0.1:53682/"

MICROSOFT_LOGIN = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
MICROSOFT_SCOPE = "offline_access https://graph.microsoft.com/Calendars.Read"
#: Asked for as well when the household wants its Microsoft To Do lists
#: (standalone/tasks.py): reading and changing tasks, nothing else.
MICROSOFT_TASKS_SCOPE = MICROSOFT_SCOPE + " https://graph.microsoft.com/Tasks.ReadWrite"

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
    transport: httpx.AsyncBaseTransport | None = None,
) -> DeviceCode:
    """Ask for a code to show; the person enters it at the address given."""
    if not valid_client_id(client_id):
        raise AccountError("That does not look like a client ID.", code="bad_client")
    if provider == "google":
        url, scope = GOOGLE_DEVICE, GOOGLE_SCOPE
    elif provider == "microsoft":
        url = _microsoft(tenant, "/devicecode")
        scope = MICROSOFT_TASKS_SCOPE if tasks else MICROSOFT_SCOPE
    else:
        raise AccountError("Unknown provider.", code="bad_client")
    status, answer = await _call("POST", url, data={"client_id": client_id, "scope": scope},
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


def paste_start(client_id: str) -> tuple[str, str, str]:
    """(the sign-in link, the PKCE verifier, the state) for a Desktop-app client."""
    if not valid_client_id(client_id):
        raise AccountError("That does not look like a client ID.", code="bad_client")
    verifier = pysecrets.token_urlsafe(48)
    state = pysecrets.token_urlsafe(16)
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": PASTE_REDIRECT,
        "response_type": "code",
        "scope": GOOGLE_SCOPE,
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
        data["scope"] = MICROSOFT_TASKS_SCOPE if tasks else MICROSOFT_SCOPE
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
        url = f"{GRAPH}/me/calendars?$top=100&$select=id,name,hexColor,isDefaultCalendar"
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
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Every occurrence in [start, end), in Home Assistant's event shape."""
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
                       "showAs,iCalUId,id",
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
            events.extend(e for e in map(lambda i: google_event(i, zone),
                                         answer.get("items") or []) if e)
            token = answer.get("nextPageToken")
            url = f"{base}&pageToken={quote(str(token))}" if token else None
        else:
            events.extend(e for e in map(lambda i: graph_event(i, zone),
                                         answer.get("value") or []) if e)
            url = _graph_next(answer.get("@odata.nextLink"))
    events = events[:MAX_EVENTS]
    events.sort(key=lambda e: (ics._sort_key(e["start"], zone), e["summary"]))
    return events


def google_event(item: dict[str, Any], zone: tzinfo) -> dict[str, Any] | None:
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
    return {
        "summary": str(item.get("summary") or "Busy"),
        "start": first,
        "end": last,
        "description": str(item.get("description") or ""),
        "location": str(item.get("location") or ""),
        "uid": str(item.get("iCalUID") or item.get("id") or ""),
    }


def graph_event(item: dict[str, Any], zone: tzinfo) -> dict[str, Any] | None:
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
    return {
        "summary": str(item.get("subject") or "Busy"),
        "start": first,
        "end": last,
        "description": str(item.get("bodyPreview") or ""),
        "location": str((item.get("location") or {}).get("displayName") or ""),
        "uid": str(item.get("iCalUId") or item.get("id") or ""),
    }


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
