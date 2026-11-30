"""The read-only demo's guard (docs/DEMO.md): changes are refused, looking is not.

With `demo_readonly` on, every request that would change something (any method
but GET, HEAD and OPTIONS) under /api is answered 403 with a sentence saying
why, except signing in and out, so a visitor can open the admin and look at
everything. The demo's own seeder sets the house up by presenting the per-start
`demo_seed_key` in `X-Homeframe-Demo-Key`; nothing else can.

Only HTTP is guarded: a screen's taps travel over its WebSocket to the demo's
mock Home Assistant, which is harmless and is half the fun of a demo.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

READ_ONLY_MESSAGE = (
    "This is a read-only demo, so changes are switched off. Run the demo on your "
    "own computer to try them (docs/DEMO.md)."
)
SEED_HEADER = b"x-homeframe-demo-key"
_SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
#: Signing in and out change nothing in the house.
_ALLOWED = frozenset({"/api/auth/login", "/api/auth/logout"})


class DemoReadOnlyMiddleware:
    def __init__(self, app: Any, *, seed_key: str = "") -> None:
        self.app = app
        self.seed_key = seed_key.encode()

    def _seeder(self, scope: dict[str, Any]) -> bool:
        if not self.seed_key:
            return False
        for name, value in scope.get("headers") or ():
            if name == SEED_HEADER:
                return hmac.compare_digest(value, self.seed_key)
        return False

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] in _SAFE
            or not scope["path"].startswith("/api/")
            or scope["path"] in _ALLOWED
            or self._seeder(scope)
        ):
            await self.app(scope, receive, send)
            return
        body = json.dumps({"detail": READ_ONLY_MESSAGE, "demo": "read-only"}).encode()
        await send({
            "type": "http.response.start",
            "status": 403,
            "headers": [(b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
