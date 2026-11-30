"""Static files compressed on the way out (the runtime bundle, its stylesheet,
the shell's own scripts, the fonts' CSS).

The runtime was served as it lies on disk: 650 KB of JavaScript and 307 KB of
CSS to a phone that opens the board away from home, uncompressed by the server
and by the proxy in front of it. On a slow mobile link (DevTools' 3G, 400
kbit/s) the bundle alone took 20 s before the board drew (UI sign-off,
2026-11-28). Gzip makes it about a quarter of that.

Only these paths: camera streams and stills are already compressed (and a
stream must not wait on a compressor's buffer), and the API's answers are small.
"""
from __future__ import annotations

from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

COMPRESSED_PREFIXES = ("/assets/", "/pages/", "/fonts/", "/admin/assets/")


class StaticGZipMiddleware:
    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith(COMPRESSED_PREFIXES):
            await self.gzip(scope, receive, send)
            return
        await self.app(scope, receive, send)
