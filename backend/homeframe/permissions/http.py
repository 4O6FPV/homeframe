"""The screens' routes that are not a service call, checked against the
caller's profile (docs/PERMISSIONS.md, "Enforced on the server").

Music mode, Play on the TV and the TV's remote talk to Music Assistant and the
TV box directly; deleting an event or a meal plan, a screen's volume levels and
the camera feeds are routes of their own. Each is named here by what it does
(policy.py CATEGORIES), so one table, not every route, carries the rule.

Free when nothing is restricted: the record is read from memory, and a house
whose every screen and person is Adult never resolves a caller here at all.
"""

from __future__ import annotations

import json
import re
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

_WRITE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_ANY = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})

#: (methods, path, category). Every row that matches applies.
ROUTES: tuple[tuple[frozenset[str], re.Pattern[str], str], ...] = (
    # Adding to a queue is "queue only"'s (#67); every other music command
    # needs the music in full. The routes look closer at what is added.
    (_WRITE, re.compile(r"^/api/music/(mode/)?play$"), "music_add"),
    (_WRITE, re.compile(r"^/api/music/(?!(mode/)?play$)"), "music"),
    # "Play here" on a wall screen (#234) is "Watch on <room>" with the room being this one.
    (_WRITE, re.compile(r"^/api/media/(watch|request|here/play)$"), "media"),
    # YouTube on a wall screen (#265) is the same watching: its search and
    # its "recently played" row with it. The key's own routes are the admin's.
    (_ANY, re.compile(r"^/api/media/youtube(?!/config)(/|$)"), "media"),
    # Asking Seerr for a title is an adult's, as on the TVs (#103).
    (_WRITE, re.compile(r"^/api/media/request$"), "media_request"),
    (_WRITE, re.compile(r"^/api/rooms/[^/]+/tv(/|$)"), "media"),
    (_WRITE, re.compile(r"^/api/alarms/sleep/"), "media"),
    (frozenset({"POST"}), re.compile(r"^/api/ha/calendar/event/delete$"), "destructive"),
    (frozenset({"POST"}), re.compile(r"^/api/mealie/mealplan/clear$"), "destructive"),
    # Any delete a screen sends, but stopping the sleep sounds.
    (frozenset({"DELETE"}), re.compile(r"^/api/(?!alarms/sleep/)"), "destructive"),
    (_WRITE, re.compile(r"^/api/panels/[^/]+/android/volume$"), "settings"),
    (_ANY, re.compile(r"^/api/frigate/"), "cameras"),
)


def categories(method: str, path: str) -> list[str]:
    return [category for methods, pattern, category in ROUTES
            if method in methods and pattern.search(path)]


def _caller(scope: dict[str, Any], ctx: Any) -> str | None:
    from starlette.requests import Request

    from homeframe.auth.deps import current_panel, current_user

    request = Request(scope)
    try:
        user = current_user(request, ctx)
    except Exception:  # noqa: BLE001 - no session is no caller
        user = None
    if user is not None:
        return f"user:{user.id}"
    try:
        panel = current_panel(request, ctx)
    except Exception:  # noqa: BLE001
        panel = None
    if panel is not None:
        return f"panel:{panel.id}"
    return None


class PermissionsMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        root = scope.get("root_path") or ""
        if root and path.startswith(root):
            path = path[len(root):]
        wanted = categories(scope.get("method", "GET"), path)
        ctx = getattr(getattr(scope.get("app"), "state", None), "ctx", None)
        permissions = getattr(ctx, "permissions", None)
        if not wanted or permissions is None or not permissions.get().restricts_anything:
            await self.app(scope, receive, send)
            return
        caller = _caller(scope, ctx)
        refusal = permissions.check_route(caller, wanted, path) if caller else None
        if refusal is None:
            await self.app(scope, receive, send)
            return
        body = json.dumps({"detail": {"error": refusal.words, "code": "not_permitted",
                                      "reason": refusal.reason}}).encode()
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
