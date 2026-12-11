"""Panel WebSocket — FR-HA-3, FR-HA-4, FR-HA-6, NFR-4, NFR-7.

One socket per panel, carrying live state down and service calls up. The panel
never talks to Home Assistant and never holds a credential: it
talks only to us, and we fan out from the single upstream connection.

Two behaviors worth stating because they are what the phase gate measures:

- **Scope.** On connect we register interest in exactly the entities the loaded
  dashboard page references, and release them on disconnect. Nothing subscribes
  to all 2,199 (FR-HA-6).
- **Batching.** State changes are coalesced into one frame per tick rather than
  one frame per change. During a state storm that is the difference between a
  panel rendering smoothly and a Pi 5 drowning in websocket frames — while
  staying far inside the 500 ms budget (NFR-4).
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from homeframe.api.panel_ws.connection import (
    FLUSH_INTERVAL_SECONDS,
    MAX_PENDING_FRAMES,
    PanelConnection,
)
from homeframe.api.panel_ws.preview import PreviewConnection
from homeframe.api.panel_ws.report import browser_report
from homeframe.api.panel_ws.scope import (
    CHROME_DOMAINS,
    HOMEASSISTANT_VERBS,
    MEDIA_VERBS,
    MUSIC_ASSISTANT_VERBS,
    _chrome_ids,
)
from homeframe.api.panels import authenticate_panel_async
from homeframe.auth.deps import current_user, ws_origin_allowed
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.fully.follow import follow_address
from homeframe.packages.staging import staging_of
from homeframe.panels.personal import owner as personal_owner
from homeframe.rules.presence import classify_network, guest_reach, viewer_key

log = get_logger(__name__)

router = APIRouter(tags=["panel"])

# A preview is one dashboard's worth of entities, not the whole house.
MAX_PREVIEW_ENTITIES = 500


@router.websocket("/ws/preview")
async def preview_websocket(
    websocket: WebSocket,
    entity_ids: str = Query(default="", max_length=8192),
) -> None:
    """Live state for the builder's 1:1 preview — FR-B-3, FR-B-4.

    The builder needs state for a *draft*, which by definition is not published
    and so cannot be addressed as a dashboard. Rather than adding a second
    state path, this reuses the panel machinery with an explicit entity list:
    the same reference-counted subscription, the same batching, the same
    guarantee that only what is on screen is subscribed (FR-HA-6).

    Admin-only, because an explicit entity list is a broader capability than a
    panel's — a panel may only ever see its own dashboard's entities.
    """
    ctx: AppContext = websocket.app.state.ctx

    # Before any credential is even looked at: a cross-origin page carries the
    # browser's cookies whether we like it or not (see `ws_origin_allowed`).
    if not ws_origin_allowed(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Origin not allowed")
        return

    user = _authenticate(websocket, ctx)
    if user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unauthorized")
        return
    account = ctx.users.get(user)
    if account is None or account.role != "admin":
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Admin required")
        return

    requested = {e.strip() for e in entity_ids.split(",") if e.strip()}
    if len(requested) > MAX_PREVIEW_ENTITIES:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION, reason="Too many entities"
        )
        return

    await websocket.accept()
    connection = PreviewConnection(websocket, ctx, requested, caller=f"preview:{user}")
    try:
        await connection.run()
    except WebSocketDisconnect:
        pass


@router.websocket("/ws/panel")
async def panel_websocket(
    websocket: WebSocket,
    dashboard_id: str = Query(..., max_length=64),
    page_id: str | None = Query(default=None, max_length=64),
    draft: bool = Query(default=False),
) -> None:
    ctx: AppContext = websocket.app.state.ctx

    # Origin first, identity second — same order and same reason as the
    # preview socket above.
    if not ws_origin_allowed(websocket):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Origin not allowed")
        return

    # FR-SEC-2: a provisioned panel presents its device token; a session also
    # works — the operator checking a board, or a signed-in viewer's phone
    # (#75). The one anonymous exception mirrors the shell's: the trusted LAN
    # may open the guest board's reach set, nothing else, and only when a
    # guest board is configured at all.
    panel = await authenticate_panel_async(websocket, ctx)
    user = None if panel else _authenticate(websocket, ctx)
    network = classify_network(
        websocket.client.host if websocket.client else None,
        ctx.settings.trusted_local_networks,
    )
    if panel is None and user is None:
        if not (network == "local" and dashboard_id in guest_reach(ctx.access, ctx.dashboards)):
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unauthorized")
            return
    identity = f"panel:{panel.id}" if panel else (f"user:{user}" if user else "guest")
    if panel is not None:
        # A tablet's page is the one place its new address shows up (fully/follow.py).
        follow_address(ctx, panel, websocket.client.host if websocket.client else None)

    # The board editor's draft preview (`?draft=1`): an admin's session only,
    # never a panel's token, and nothing about it is a screen showing a board —
    # no presence note, no viewer key for reroutes, no cache on the page.
    previewing = draft and panel is None and user is not None and _is_admin(ctx, user)
    # Preview as (docs/PERMISSIONS.md): an admin's session drawing the board as
    # a kid's or a guest's screen would, refused what they would be refused.
    # Never a panel's token, never anybody else's session.
    seen_as = websocket.query_params.get("as") or ""
    if (seen_as and panel is None and user is not None and _is_admin(ctx, user)
            and _AS.match(seen_as)):
        identity = f"as:{seen_as}/user:{user}"
    dashboard = (
        (
            ctx.dashboards.get_draft(dashboard_id)
            or ctx.dashboards.get_published(dashboard_id)
            # An import's preview (packages/staging.py): never stored, never a screen's.
            or staging_of(ctx).preview_board(dashboard_id)
        )
        if previewing
        else ctx.dashboards.get_published(dashboard_id)
    )
    # Groups are stored as references and resolved on the way out, so a panel
    # reconnecting picks up a membership change without anybody republishing.
    dashboard = ctx.groups.expand_dashboard(dashboard)
    if dashboard is None:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION, reason="No published dashboard"
        )
        return

    if page_id is not None and not any(p.id == page_id for p in dashboard.pages):
        # A page the board no longer has — removed or renamed while a panel was
        # showing it, or restored from the panel's own memory. Refusing the
        # socket left the kitchen retrying forever behind "Offline since…"
        # after a republish dropped the page it was on. The board is still
        # this panel's: serve all of it, and the page lands on its first.
        log.info("panel_page_unknown", dashboard_id=dashboard_id, page_id=page_id)
        page_id = None

    # What this screen is now showing, so a presence change can tell "needs to
    # move" from "already there" (#75) — the same bookkeeping `/panel` does.
    if panel is not None:
        ctx.presence.note_shown(panel.id, dashboard_id)
    elif user is not None and not previewing:
        ctx.presence.note_viewer(user, network)
        ctx.presence.note_shown(viewer_key(user), dashboard_id)

    await websocket.accept()
    connection = PanelConnection(
        websocket,
        ctx,
        dashboard,
        page_id,
        caller=identity,
        panel_id=panel.id if panel else None,
        viewer_key=viewer_key(user) if user and not previewing else None,
        # Someone's own app (#90) is theirs as a signed-in phone is: their
        # language, their text size, and it stays where they left it.
        viewer_user=(
            user if panel is None and not previewing
            else (panel.user_id if personal_owner(ctx, panel) is not None else None)
        ),
        previewing=bool(previewing),
        # A browser on a phone-sized glass (#240): the phones' arrangement.
        # A paired screen is what it paired as, whatever its page says.
        glass="phone" if panel is None and websocket.query_params.get("glass") == "phone" else None,
    )
    log.info(
        "panel_connected",
        dashboard_id=dashboard_id,
        page_id=page_id,
        caller=identity,
        draft=previewing,
    )
    if panel is not None:
        ctx.events.record(panel.id, "page_connected", dashboard_id=dashboard_id, page_id=page_id)
    try:
        await connection.run()
    except WebSocketDisconnect:
        pass
    finally:
        # Only when no *other* socket holds the key: a reassign navigation
        # tears the old page down around the new one, and the order of the
        # two events must not wipe the survivor's registration.
        if (
            user is not None
            and not previewing
            and not ctx.directives.is_connected(viewer_key(user))
        ):
            ctx.presence.forget_viewer(user)
        log.info("panel_disconnected", dashboard_id=dashboard_id, caller=identity)
        if panel is not None:
            ctx.events.record(panel.id, "page_disconnected", dashboard_id=dashboard_id)


_AS = re.compile(r"^(kid|guest|simple|visitors|(panel|tv):[a-z0-9][a-z0-9_-]{0,63})$")


def _is_admin(ctx: AppContext, user_id: str) -> bool:
    account = ctx.users.get(user_id)
    return account is not None and account.role == "admin"


def _authenticate(websocket: WebSocket, ctx: AppContext) -> str | None:
    """Resolve the connecting client to an identity, or None."""
    cookie = websocket.cookies.get(ctx.settings.session_cookie_name)
    if not cookie:
        return None
    session = ctx.sessions.verify(cookie)
    if session is None:
        return None
    user = ctx.users.get(session.user_id)
    if user is None or user.token_version != session.token_version:
        return None
    return user.id


# Re-exported so the dependency is visible to readers of this module even
# though the WS path resolves the session directly (WebSocket routes cannot
# use HTTP-only dependencies). The rest lived here before the split into
# submodules, so `from homeframe.api.panel_ws import X` keeps working — and
# `log` and `MAX_PENDING_FRAMES` stay patchable here (see `_package`).
__all__ = [
    "CHROME_DOMAINS",
    "FLUSH_INTERVAL_SECONDS",
    "HOMEASSISTANT_VERBS",
    "MAX_PENDING_FRAMES",
    "MAX_PREVIEW_ENTITIES",
    "MEDIA_VERBS",
    "MUSIC_ASSISTANT_VERBS",
    "PanelConnection",
    "PreviewConnection",
    "_chrome_ids",
    "browser_report",
    "current_user",
    "router",
]
