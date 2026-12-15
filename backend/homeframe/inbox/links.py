"""A photo by its link: an inbox item that points at a picture instead of holding it.

Someone pastes the link of a photo the house can already reach (an Immich
photo, a picture on the web) and the inbox keeps the link, not a copy. The
picture is fetched when it is read, and when an admin opens it, and never
written to disk.

Every fetch goes through the calendar's SSRF guard (standalone/ics.py
`checked_calendar_target`), on every redirect, pinned to the checked address:

- **On the internet**: any https or http link, but never this server
  (loopback), link-local, cloud metadata or carrier-grade NAT addresses, and
  never the private network (10/8, 172.16/12, 192.168/16, fc00::/7).
- **On the private network**: only the host of an integration the household
  set up, today Immich (Connections). Its links are read through its API with
  its key: `/photos/<id>` and `/share/<key>/photos/<id>` become the asset's
  preview. The key is sent to that host only, and a redirect to another host
  is refused.

What comes back must be a photo by its own bytes (panels/inbox.py `sniff`) and
at most `MAX_BYTES`; anything else is refused with words for people.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

import httpx

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.core.redirects import redirect_allowed, resolve_location
from homeframe.panels.inbox import MAX_BYTES, sniff
from homeframe.standalone import ics

log = get_logger(__name__)

LINK_MAX = 2048
TIMEOUT = 20.0
DEADLINE = 45.0
MAX_REDIRECTS = 5
USER_AGENT = "Homeframe household inbox"
_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_IMMICH_PHOTO = re.compile(rf"^/photos/({_UUID})/?$")
_IMMICH_SHARED = re.compile(rf"^/share/([A-Za-z0-9_-]{{1,128}})/photos/({_UUID})/?$")
_IMMICH_ASSET = re.compile(rf"^/api/assets/({_UUID})/(thumbnail|original)$")

NOT_A_LINK = "That is not a web link. Paste one that starts with https://."
BLOCKED = ("That link points at this server or a private network. Homeframe fetches "
           "photos there only from a service you connected, like Immich.")


@dataclass(frozen=True)
class Photo:
    data: bytes
    content_type: str
    ext: str


@dataclass(frozen=True)
class _Plan:
    url: str
    lan: bool
    headers: dict[str, str]


def _origin(url: httpx.URL) -> tuple[str, str, int]:
    port = url.port or (443 if url.scheme == "https" else 80)
    return url.scheme, url.host.lower(), port


def _immich(ctx: Any) -> tuple[httpx.URL, str] | None:
    store = getattr(ctx, "immich_config", None)
    if store is None:
        return None
    try:
        base = store.url()
        return (httpx.URL(base), store.api_key()) if base else None
    except (httpx.InvalidURL, ValueError):
        return None


def clean(url: str) -> str:
    """The link as kept, or Invalid. No fetch: `fetch` checks where it goes."""
    url = (url or "").strip()
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, ValueError):
        raise Invalid(NOT_A_LINK) from None
    if parsed.scheme not in ("http", "https") or not parsed.host or len(url) > LINK_MAX:
        raise Invalid(NOT_A_LINK)
    if parsed.userinfo:
        raise Invalid("Leave the user name and password out of the link.")
    return str(parsed)


def _plan(ctx: Any, url: str) -> _Plan:
    """Where to fetch `url` from: a connected Immich's API with its key, or the
    link as it is, on the internet only."""
    parsed = httpx.URL(clean(url))
    headers = {"User-Agent": USER_AGENT, "Accept": "image/*"}
    immich = _immich(ctx)
    if immich is None or _origin(parsed) != _origin(immich[0]):
        return _Plan(str(parsed), lan=False, headers=headers)
    base, key = immich
    root = str(base).rstrip("/")
    path = parsed.path
    if prefix := base.path.rstrip("/"):  # Immich under a path ("https://host/immich")
        path = path.removeprefix(prefix)
    if found := _IMMICH_SHARED.match(path):
        # A shared link's key is the permission: the house's API key is not sent.
        share, asset = found.groups()
        return _Plan(f"{root}/api/assets/{asset}/thumbnail?size=preview&key={share}",
                     lan=True, headers=headers)
    if found := _IMMICH_PHOTO.match(path) or _IMMICH_ASSET.match(path):
        if not key:
            raise Invalid("Immich is connected without an API key. Add one under Connections.")
        asset = found.group(1)
        return _Plan(f"{root}/api/assets/{asset}/thumbnail?size=preview",
                     lan=True, headers={**headers, "x-api-key": key})
    raise Invalid("That Immich link is not one photo. Open the photo in Immich and copy "
                  "its link.")


async def _read_limited(response: httpx.Response) -> bytes:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES:
        raise Invalid(f"That photo is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_BYTES:
            raise Invalid(f"That photo is larger than {MAX_BYTES // (1024 * 1024)} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


async def _hop(target: ics.CheckedTarget, headers: dict[str, str],
               transport: httpx.AsyncBaseTransport | None) -> tuple[int, bytes, str | None]:
    """One GET to one checked target, its checked addresses in turn."""
    extensions = {"sni_hostname": target.tls_name} if target.url.scheme == "https" else {}
    for address in target.addresses:
        try:
            async with (
                httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, trust_env=False,
                                  transport=transport) as client,
                client.stream("GET", target.pinned(address),
                              headers={**headers, "Host": target.host_header},
                              extensions=extensions) as response,
            ):
                if response.has_redirect_location:
                    return response.status_code, b"", response.headers["location"]
                if response.status_code >= 300:
                    return response.status_code, b"", None
                return response.status_code, await _read_limited(response), None
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    raise Invalid("The photo's server did not answer.")


async def _get(plan: _Plan, transport: httpx.AsyncBaseTransport | None) -> bytes:
    current: str | httpx.URL = plan.url
    keyed = "x-api-key" in plan.headers
    for _ in range(MAX_REDIRECTS + 1):
        try:
            target = await ics.checked_calendar_target(current, lan=plan.lan)
        except ics.FeedError as exc:
            if exc.code == "blocked":
                raise Invalid(BLOCKED) from None
            if exc.code == "unreachable":
                raise Invalid("No website answers to that name.") from None
            raise Invalid(NOT_A_LINK) from None
        status, body, location = await _hop(target, plan.headers, transport)
        if location is None:
            if status in (401, 403):
                raise Invalid("The photo's server asked for a password. Use a shared or "
                              "public link.")
            if status == 404:
                raise Invalid("Nothing is at that link any more.")
            if status >= 300:
                raise Invalid(f"The photo's server answered {status}.")
            return body
        try:
            following = resolve_location(target.url, location)
        except (httpx.InvalidURL, ValueError):
            raise Invalid("The photo's server redirected to an unreadable address.") from None
        if keyed and not redirect_allowed(target.url, following):
            raise Invalid("The photo's server sent the request on to another server, "
                          "which would get its key.")
        current = following
    raise Invalid("The link redirected too many times.")


async def fetch(ctx: Any, url: str, *,
                transport: httpx.AsyncBaseTransport | None = None) -> Photo:
    """The photo at `url`, within the rules above, or Invalid in words for people."""
    plan = _plan(ctx, url)
    transport = transport or getattr(ctx, "inbox_link_transport", None)  # the tests' fake
    try:
        async with asyncio.timeout(DEADLINE):
            data = await _get(plan, transport)
    except TimeoutError:
        raise Invalid("The photo's server took too long to answer.") from None
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
        log.info("inbox_link_failed", error=type(exc).__name__)
        raise Invalid("The photo's server did not answer.") from None
    found = sniff(data)
    if found is None or found[0] != "photo":
        raise Invalid("That link is not a photo. Paste the link of the picture itself.")
    return Photo(data, found[1], found[2])


def single_link(text: str) -> str | None:
    """The link, when a message is just one link (and nothing else)."""
    words = (text or "").strip().split()
    if len(words) != 1 or not words[0].lower().startswith(("https://", "http://")):
        return None
    try:
        return clean(words[0])
    except Invalid:
        return None


async def photo_in(ctx: Any, text: str) -> tuple[str, Photo] | None:
    """When a shared message is one link to a photo (fetched through the rules
    above): the link and the photo. None for anything else, a link to a page
    included: the words are kept as they are."""
    url = single_link(text)
    if url is None:
        return None
    try:
        return url, await fetch(ctx, url)
    except Invalid:
        return None
