"""The admin's one event stream (ADMIN-UX-PLAN §9.5): it replaces the 30 s polls.

  WS /ws/admin   an admin's session only

On connect it sends the house's status (the same document as GET /api/status),
then again whenever it changes, looked at every STATUS_TICK seconds, so the band,
the Screens badge and Home read one answer that is never more than a tick old.
It says `activity` when the admin's Activity has something new (a change in
the audit trail or the trash), so an open Activity list reloads instead of
polling.

Messages:
  {"type": "status", "status": {...}}
  {"type": "activity"}
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from homeframe.api import status as status_api
from homeframe.api.panel_ws import _authenticate, _is_admin
from homeframe.auth.deps import ws_origin_allowed
from homeframe.core.logging import get_logger
from homeframe.storage.trash import trash_of

log = get_logger(__name__)

router = APIRouter(tags=["admin"])

STATUS_TICK = 3.0


def _activity_mark(ctx: Any) -> str:
    """Moves whenever Activity would read differently."""
    try:
        trail = list(ctx.audit.mark())
        kept = trash_of(ctx).mark()
    except Exception:  # noqa: BLE001 - no mark is no news
        return ""
    return json.dumps([trail, kept])


@router.websocket("/ws/admin")
async def admin_events(websocket: WebSocket) -> None:
    ctx = websocket.app.state.ctx
    if not ws_origin_allowed(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Origin not allowed")
        return
    user = _authenticate(websocket, ctx)
    if user is None or not _is_admin(ctx, user):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Admin required")
        return
    await websocket.accept()
    last_status = last_mark = None
    try:
        while True:
            # Signed out, a new password, no longer an admin: the stream ends.
            user = _authenticate(websocket, ctx)
            if user is None or not _is_admin(ctx, user):
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Admin required")
                return
            try:
                document = await asyncio.to_thread(status_api.document, websocket, ctx)
                encoded = json.dumps(document, sort_keys=True, default=str)
                if encoded != last_status:
                    await websocket.send_json({"type": "status", "status": document})
                    last_status = encoded
                mark = await asyncio.to_thread(_activity_mark, ctx)
                if last_mark is not None and mark != last_mark:
                    await websocket.send_json({"type": "activity"})
                last_mark = mark
            except (WebSocketDisconnect, RuntimeError):
                raise
            except Exception:  # noqa: BLE001 - one bad tick; the next may read fine
                log.exception("admin_events_tick_failed")
            # A message from the page (a ping) or the tick, whichever is first.
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=STATUS_TICK)
            except TimeoutError:
                pass
    except (WebSocketDisconnect, RuntimeError):
        pass  # the page went away
