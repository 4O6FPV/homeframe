"""Forwarded headers, applied inside the app so the socket's own peer survives.

uvicorn can rewrite `client` and `scheme` from X-Forwarded-For/-Proto itself
(`--proxy-headers`), but it does so outside the app, and afterwards nothing
says who actually opened the connection. Proxy sign-in (auth/proxy_signin.py)
needs exactly that: an identity header is believed only from the proxy's own
socket, never from whatever address a forwarded header names.

So `__main__` starts uvicorn with `proxy_headers=False`, and `create_app` puts
this middleware outermost instead. It writes the connection's real peer to
``scope["homeframe.peer"]`` and then hands the request to uvicorn's own
`ProxyHeadersMiddleware` with the configured proxies — the same, tested code
as before, so every handler still sees the phone's address and https scheme.
With no proxy named the second half is skipped: forwarded headers are noise.

It also remembers what it saw (`ProxyEvidence`): when a request last arrived
through a trusted proxy, over https, and signed in by the proxy. That is the
only way the server can know remote access works: the admin page asking may
well be open on the home Wi-Fi, straight to the port, and a proxy's identity
header never reaches a handler (auth/proxy_signin.py strips it). The feature
detection (features/detect.py) reads it.
"""

from __future__ import annotations

import time
from typing import Any

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

PEER_SCOPE_KEY = "homeframe.peer"


def peer_host(scope: dict[str, Any]) -> str | None:
    """The address that opened this connection — never a forwarded one."""
    peer = scope.get(PEER_SCOPE_KEY) or scope.get("client")
    return peer[0] if peer else None


def _header(scope: dict[str, Any], name: bytes) -> str:
    for key, value in scope.get("headers") or []:
        if key == name:
            return value.decode("latin1").strip().lower()
    return ""


class ProxyEvidence:
    """When the server last saw each sign that remote access works.

    In memory: after a restart nothing is known until the next request from
    outside, and "not known" is what the admin then says (never "not working").
    Only requests whose real socket peer is a trusted proxy count, so a LAN
    client sending its own X-Forwarded-Proto proves nothing.
    """

    def __init__(self) -> None:
        self.proxied: float | None = None  # a request came through a trusted proxy
        self.https: float | None = None  # ...and the proxy said the phone used https
        self.signed_in: float | None = None  # ...and the proxy said who it was

    def note_proxied(self, scope: dict[str, Any]) -> None:
        now = time.time()
        self.proxied = now
        if _header(scope, b"x-forwarded-proto") in ("https", "wss"):
            self.https = now

    def note_signed_in(self) -> None:
        self.signed_in = time.time()

    def seen(self, what: str, within_s: float) -> bool:
        at = getattr(self, what, None)
        return at is not None and time.time() - at <= within_s


class ForwardedMiddleware:
    def __init__(
        self, app, trusted_proxies: list[str], evidence: ProxyEvidence | None = None
    ) -> None:
        self.app = app
        self.evidence = evidence
        self._inner = (
            ProxyHeadersMiddleware(app, trusted_hosts=trusted_proxies) if trusted_proxies else app
        )

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            scope[PEER_SCOPE_KEY] = tuple(client) if client else None
            if (
                self.evidence is not None
                and isinstance(self._inner, ProxyHeadersMiddleware)
                and client
                and client[0] in self._inner.trusted_hosts
            ):
                self.evidence.note_proxied(scope)
        await self._inner(scope, receive, send)
