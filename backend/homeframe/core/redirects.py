"""Redirects for a client that carries a credential: followed only on the same host.

httpx drops `Authorization` when a redirect leaves the origin, but not a custom
header such as Plex's `X-Plex-Token` or Overseerr's `X-Api-Key`: those go to
wherever a `Location` points. A client that sends one and follows redirects
adds `event_hooks=same_host_redirects()`, and a redirect to another host is
refused before httpx builds the next request (`CrossHostRedirect`, an
`httpx.RequestError`, so a caller's `except httpx.HTTPError` already turns it
into "could not reach").

Allowed: the same scheme, host and port (a trailing slash, a moved path), and
an http -> https upgrade on the same host, either on the same port (Plex's
32400 answers both) or from the default 80 to the default 443. The token stays
with the server it was given for and only gains encryption. Refused: another
host, another port, and https -> http (it would send the token in clear).

The hook runs on every 3xx, followed or not: a client built with it that is
asked not to follow gets a cross-host redirect as an error, not a response.

Home Assistant and Music Assistant send their token inside a WebSocket once it
is open, so a redirected handshake would hand it to the other server too, and
websockets follows cross-origin redirects (stripping only Authorization and
Cookie). `same_host_connect` is websockets' `connect` held to the same rule.
"""

from __future__ import annotations

from typing import Any

import httpx
from websockets.asyncio.client import connect as _ws_connect
from websockets.exceptions import SecurityError

_DEFAULT_PORTS = {"http": 80, "https": 443}


class CrossHostRedirect(httpx.RequestError):
    """A redirect that would carry the credential to another server."""


def _port(url: httpx.URL) -> int | None:
    return url.port if url.port is not None else _DEFAULT_PORTS.get(url.scheme)


def redirect_allowed(source: httpx.URL, target: httpx.URL) -> bool:
    """Whether a credential sent to `source` may follow a redirect to `target`."""
    if target.host.lower() != source.host.lower():
        return False
    if target.scheme == source.scheme:
        return _port(target) == _port(source)
    if (source.scheme, target.scheme) != ("http", "https"):
        return False
    return _port(target) == _port(source) or (_port(source), _port(target)) == (80, 443)


def resolve_location(source: httpx.URL, location: str) -> httpx.URL:
    """A `Location` header read against the URL that answered it, in httpx's
    own order (`Client._redirect_url`): a scheme without a host ("http:/x")
    takes the source's host but not its port, which a plain join would keep.

    For a caller that follows redirects by hand and asked for a URL other
    than the one it means (standalone/ics.py connects to a checked address)."""
    target = httpx.URL(location)
    if target.scheme and not target.host:
        target = target.copy_with(host=source.host)
    if target.is_relative_url:
        target = source.join(target)
    return target


def redirect_target(response: httpx.Response) -> httpx.URL:
    """Where `response`'s `Location` points (`resolve_location` against the
    request's own URL)."""
    return resolve_location(response.request.url, response.headers["location"])


async def _refuse_cross_host(response: httpx.Response) -> None:
    if not response.has_redirect_location:
        return
    source = response.request.url
    try:
        target = redirect_target(response)
        allowed = redirect_allowed(source, target)
    except (httpx.InvalidURL, ValueError) as exc:  # ValueError: a bad IDNA host
        raise CrossHostRedirect(
            "refused a redirect to an unreadable address", request=response.request
        ) from exc
    if not allowed:
        raise CrossHostRedirect(
            f"refused a redirect from {source.scheme}://{source.netloc.decode()} "
            f"to {target.scheme}://{target.netloc.decode()}: the credential stays on its host",
            request=response.request,
        )


def same_host_redirects() -> dict[str, list[Any]]:
    """`event_hooks` for an `httpx.AsyncClient` that sends a credential."""
    return {"response": [_refuse_cross_host]}


_WS_AS_HTTP = {"ws": "http", "wss": "https"}


class same_host_connect(_ws_connect):  # noqa: N801 - used as websockets' `connect`
    """websockets' `connect` (await it, or `async with` it) that follows a
    redirect only under `redirect_allowed`, ws/wss read as http/https."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        outcome = super().process_redirect(exc)
        if not isinstance(outcome, str):
            return outcome
        try:
            source, target = httpx.URL(self.uri), httpx.URL(outcome)
            allowed = redirect_allowed(
                source.copy_with(scheme=_WS_AS_HTTP.get(source.scheme, source.scheme)),
                target.copy_with(scheme=_WS_AS_HTTP.get(target.scheme, target.scheme)),
            )
        except (httpx.InvalidURL, ValueError):
            allowed = False
        if allowed:
            return outcome
        return SecurityError(
            f"refused a redirect from {source.netloc.decode()} to another server: "
            "the token stays on its host"
        )
