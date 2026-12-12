"""Response security headers, applied in one place — WAN hardening behind NPM.

This exists because the app now fronts two audiences at once: wall panels on
bare LAN HTTP, and phones arriving through the TLS proxy from anywhere. The
headers are decided per *response*, not per route list, so a page added next
month cannot ship without them by being forgotten here.

What each response gets:

- ``X-Content-Type-Options: nosniff`` — everything. There is no response on
  this server whose type a browser should be second-guessing.
- ``Strict-Transport-Security`` — anything that arrived over HTTPS. The scheme
  is trustworthy exactly when it is real: TLS terminated here, or a proxy
  named in HOMEFRAME_TRUSTED_PROXY_IPS said so via X-Forwarded-Proto. Never sent
  on plain HTTP, so the LAN panels cannot poison a browser into refusing the
  bare-HTTP address they boot from.
- HTML responses additionally get a Content-Security-Policy and a Referrer-
  Policy. Keyed on the Content-Type rather than the path for the same reason
  as above; JSON error bodies on an HTML route correctly get neither.

The CSP restricts *scripts*, not styles or media: every page here loads its
JavaScript from same-origin bundles (the admin and runtime are hash-named Vite
outputs, plugins are served from ``/plugins``), and the one inline script — the
login form's — carries the per-request nonce this middleware mints into
``request.state.csp_nonce``. No page needs ``'unsafe-inline'`` and none may
reintroduce it; React's ``onclick`` wiring is a JS property assignment, which
CSP does not gate, and the runtime's injected ``#hd-config`` blob is a
``type="application/json"`` data block, which never executes.

``frame-ancestors`` is ``'none'`` everywhere except ``/dashboards/*`` (and every
page opened inside Home Assistant's ingress frame), which
allows ``'self'``: the builder's "view as panel" is a same-origin iframe of
the real runtime, and ``'none'`` there would break the one legitimate framing
in the product while ``'self'`` still shuts out every cross-origin embed.

One thing is decided per *request*: a request for ``/api/`` that says it is a
prefetch (``Sec-Purpose: prefetch``) is refused. A browser sends those for a
page's ``<link rel="prerender">``, with the visitor's cookies, whatever the
page's Content-Security-Policy says and from inside any sandbox: it is how a
custom tile (docs/CUSTOM-TILES.md), which has no other way to make a request,
could have had a screen's browser call this API as the screen. Nothing of
Homeframe's prefetches its API.

Plain ASGI rather than ``BaseHTTPMiddleware``: the MJPEG relay is an unbounded
``StreamingResponse``, and a wrapping middleware that buffers or re-drives the
body is exactly the thing that breaks it. This one only touches
``http.response.start``.
"""

from __future__ import annotations

import secrets

from starlette.datastructures import MutableHeaders

from homeframe.auth.ingress import INGRESS_SCOPE_KEY

_HSTS = "max-age=31536000"


def _csp(nonce: str, path: str, ingress: bool = False) -> str:
    # Inside Home Assistant (its ingress, auth/ingress.py) every page is shown
    # in Home Assistant's own frame, on Home Assistant's origin: 'self' again.
    framed = ingress or path.startswith("/dashboards/")
    frame_ancestors = "'self'" if framed else "'none'"
    return (
        f"script-src 'self' 'nonce-{nonce}'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        f"frame-ancestors {frame_ancestors}"
    )


def _is_prefetch(scope) -> bool:
    for name, value in scope.get("headers") or ():
        if name in (b"sec-purpose", b"purpose") and b"prefetch" in value.lower():
            return True
    return False


async def _refuse_prefetch(send) -> None:
    body = b'{"detail":"Prefetch requests are not answered"}'
    await send({
        "type": "http.response.start",
        "status": 403,
        "headers": [(b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff")],
    })
    await send({"type": "http.response.body", "body": body})


class SecurityHeadersMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Minted whether or not the handler wants it, because the handler runs
        # before the header is written: the login page reads it from
        # `request.state` and this middleware must emit the matching CSP.
        nonce = secrets.token_urlsafe(16)
        scope.setdefault("state", {})["csp_nonce"] = nonce
        path = scope.get("path", "")
        is_https = scope.get("scheme") == "https"
        if path.startswith("/api/") and _is_prefetch(scope):
            await _refuse_prefetch(send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                if is_https:
                    headers.setdefault("Strict-Transport-Security", _HSTS)
                content_type = headers.get("Content-Type", "")
                if content_type.startswith("text/html"):
                    # `setdefault`, so a handler with a narrower policy of its
                    # own would win — none has one today.
                    ingress = bool(scope.get(INGRESS_SCOPE_KEY))
                    headers.setdefault("Content-Security-Policy", _csp(nonce, path, ingress))
                    headers.setdefault("Referrer-Policy", "same-origin")
            await send(message)

        await self.app(scope, receive, send_with_headers)
