"""Panel registry API — FR-SEC-2, FR-P-6.

The provisioning flow is deliberately one-way: creating or rotating returns the
token exactly once, and no endpoint can read it back. The goal is "QR/token
panel provisioning — add a new screen without a keyboard", and the
kiosk URL returned here is what a QR code would encode.

Heartbeat is the one endpoint a panel itself calls, so it authenticates with a
device token rather than an admin session.

The routes translate HTTP; what each one does is in homeframe/panels/.
"""

from __future__ import annotations

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, status

from homeframe.api.panel_requests import (
    CreateFullyRequest,
    CreatePanelRequest,
    FullyTestRequest,
    HeartbeatRequest,
    KeyboardRequest,
    RemoteTap,
    RoomRequest,
    ScreenRequest,
    UpdatePanelRequest,
)
from homeframe.api.revision import admin_edit
from homeframe.auth.deps import (
    _client_ip,
    current_panel,
    get_context,
    require_admin,
    require_viewer,
)
from homeframe.auth.users import User
from homeframe.core import asked_restarts
from homeframe.core.context import AppContext
from homeframe.core.screen_url import screen_base
from homeframe.fully.client import FullyClient
from homeframe.models.panel import HEARTBEAT_INTERVAL_SECONDS, Panel, Room
from homeframe.panels import auth, registry, remote, rooms
from homeframe.storage.json_store import Edit

router = APIRouter(prefix="/api", tags=["panels"])


# --- panels (admin) --------------------------------------------------------


@router.get("/panels")
def list_panels(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"panels": registry.listing(ctx)}


@router.post("/panels", status_code=status.HTTP_201_CREATED)
def create_panel(
    body: CreatePanelRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Create a panel and return its token — the only time it is ever shown."""
    panel, token = registry.create(
        ctx,
        panel_id=body.id,
        name=body.name,
        room_id=body.room_id,
        dashboard_id=body.dashboard_id,
        performance_tier=body.performance_tier,
        screen=body.screen,
        actor=admin.id,
        request=request,
    )
    made = _starter_for(ctx, panel.id, admin, request) if body.room_id else None
    return {
        "panel": panel.public(),
        "token": token,
        "kiosk_url": _kiosk_url(request, panel, token),
        "note": "This token is shown once. Store it now — it cannot be retrieved later.",
        **({"starter": made} if made else {}),
    }


def _starter_for(ctx: AppContext, panel_id: str, admin: User, request: Request) -> dict | None:
    """A screen put in a room with no board: the room's starter board
    (core/starter.py), so it never comes up blank. From a sync handler (a
    worker thread), on the event loop; a failure never fails the change."""
    from functools import partial

    from anyio import from_thread

    from homeframe.core import starter

    try:
        return from_thread.run(
            partial(starter.ensure_for_panel, ctx, panel_id, admin=admin, request=request)
        )
    except RuntimeError:  # not on a worker thread (a direct call in a test)
        return None


# --- Fully Kiosk devices (#114) --------------------------------------------
#
# An Android tablet running Fully Kiosk registers here instead of via the
# installer. The record it gets is an ordinary panel — same list, same health,
# same screen policy — with `kind: "fully"` and the device's address on it.
# The admin password goes to the encrypted secret store and is never readable
# again through any endpoint; the response never echoes it.


@router.post("/panels/fully/test")
async def test_fully_device(
    body: FullyTestRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Reach the tablet with the offered credentials, saving nothing.

    Same contract as the Frigate test button: never raises, always a message,
    and a summary of what answered (device name, app version) so "it worked"
    is evidence rather than a status code.
    """
    return await FullyClient(body.host, body.password).test()


@router.post("/panels/fully", status_code=status.HTTP_201_CREATED)
async def create_fully_panel(
    body: CreateFullyRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Register a Fully Kiosk tablet (panels/registry.py `create_fully`). The
    response says whether the device itself could be configured yet."""
    panel, token, kiosk_url, device_error = await registry.create_fully(
        ctx,
        panel_id=body.id,
        name=body.name,
        host=body.host,
        password=body.password,
        room_id=body.room_id,
        dashboard_id=body.dashboard_id,
        screen=body.screen,
        base_url=screen_base(request, ctx),
        actor=admin.id,
        request=request,
    )
    from homeframe.core import starter

    made = (
        await starter.ensure_for_panel(ctx, panel.id, admin=admin, request=request)
        if body.room_id
        else None
    )
    return {
        **({"starter": made} if made else {}),
        "panel": panel.public(),
        "token": token,
        "kiosk_url": kiosk_url,
        "device_configured": device_error is None,
        "device_error": device_error,
        "note": (
            "The tablet has been pointed at its kiosk URL."
            if device_error is None
            else "The device could not be configured yet; it will be retried, or "
            "open the kiosk URL on the tablet by hand."
        ),
    }


@router.get("/panels/{panel_id}")
def get_panel(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return registry.public(ctx, registry.get(ctx, panel_id))


@router.patch("/panels/{panel_id}")
def update_panel(
    panel_id: str,
    body: UpdatePanelRequest,
    request: Request,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """FR-P-6: reassign a panel's dashboard without touching the Pi."""
    # What was sent, not what defaulted (panels/registry.py `update`).
    sent = body.model_dump(include=body.model_fields_set)
    updated = registry.update(ctx, panel_id, sent, actor=admin.id, request=request, edit=edit)
    if sent.get("room_id") and _starter_for(ctx, panel_id, admin, request):
        updated = registry.get(ctx, panel_id)
    return updated.public()


@router.get("/panels/{panel_id}/events")
def panel_events(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    limit: int = 100,
) -> dict:
    """What happened to this panel, newest first (core/panel_events.py)."""
    return {"events": registry.events(ctx, panel_id, limit)}


@router.post("/panels/{panel_id}/screenshot")
async def request_screenshot(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """See the glass. A Pi's agent captures it over DevTools and uploads it
    (directive `screenshot`); a Fully tablet is asked directly. Poll
    `GET .../screenshot` for the result."""
    ready = await remote.request_screenshot(ctx, panel_id, actor=admin.id, request=request)
    return {"ready": ready}


@router.get("/panels/{panel_id}/screenshot")
def get_screenshot(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> Response:
    shot = ctx.screenshots.get(panel_id)
    if shot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No screenshot yet")
    body, media_type, taken_at = shot
    return Response(body, media_type=media_type,
                    headers={"Cache-Control": "no-store", "X-Taken-At": taken_at})


@router.post("/panels/{panel_id}/remote/tap")
def remote_tap(
    panel_id: str,
    tap: RemoteTap,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """The admin's finger on a Pi panel, in CSS pixels of its page."""
    remote.tap(ctx, panel_id, tap.x, tap.y, actor=admin.id, request=request)
    return {"ok": True}


@router.post("/panels/{panel_id}/leave-safe-mode")
def leave_safe_mode(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Tell the panel's agent the fault behind its safe mode is fixed (panels/remote.py)."""
    return remote.leave_safe_mode(ctx, panel_id, actor=admin.id, request=request)


@router.post("/panels/{panel_id}/restart-screen")
def restart_screen(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Power-cycle the panel's screen from its USB port (panels/remote.py)."""
    return remote.restart_screen(ctx, panel_id, actor=admin.id, request=request)


@router.get("/panels/{panel_id}/screen")
def screen_now(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """What the screen scheduler has the screen doing, whether it is night for
    it, and a person's "on" holding it through the night (#104)."""
    return remote.screen_now(ctx, panel_id)


@router.post("/panels/{panel_id}/screen")
def set_screen(
    panel_id: str,
    body: ScreenRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Turn the screen on or off, as the Home Assistant screen switch does: an
    "on" during the night window holds for an hour or until the window closes,
    and an "off" holds until the next night boundary (#104)."""
    return remote.set_screen(ctx, panel_id, body.on, actor=admin.id, request=request)


@router.delete("/panels/{panel_id}/screen/hold")
def end_screen_hold(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """End now: the night schedule takes the screen back at once (#104)."""
    return remote.end_screen_hold(ctx, panel_id, actor=admin.id, request=request)


@router.post("/panels/{panel_id}/identify")
def identify_panel(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Identify (ADMIN-UX-PLAN §9.4): the screen shows a full-screen card with
    its name and room for five seconds, so somebody holding a phone in a room
    with three screens knows which one this page is. `delivered` is how many
    of its pages got it: 0 means it is not connected right now."""
    panel = registry.get(ctx, panel_id)
    room = ctx.panels.get_room(panel.room_id) if panel.room_id else None
    # Only a page draws the card: an agent alone (its browser down) shows nothing.
    if not ctx.directives.has_browser(panel_id):
        return {"delivered": 0}
    delivered = ctx.directives.send(
        panel_id,
        {"type": "identify", "name": panel.name, "room": room.name if room else "", "seconds": 5},
    )
    return {"delivered": delivered}


@router.post("/panels/{panel_id}/reload")
def reload_panel(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Reload the screen's page, as a publish does, for a screen that looks
    stuck or stale. `delivered` is how many of its pages got it: 0 means it
    is not connected right now (Identify's answer)."""
    registry.get(ctx, panel_id)
    if not ctx.directives.has_browser(panel_id):
        return {"delivered": 0}
    # Asked for: whatever the screen restarts to do it is not its own (#213).
    asked_restarts.ask("panel", panel_id, "reload")
    return {"delivered": ctx.directives.reload(panel_id, by="person")}


@router.get("/panels/{panel_id}/live")
def panel_live(
    panel_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """What the screen says it is doing right now, for the admin's apply
    status ("Applied on Kitchen screen"): whether it is connected, and the
    boards its pages report showing (core/directives.py `showing`)."""
    registry.get(ctx, panel_id)
    return {
        "connected": ctx.directives.is_connected(panel_id),
        "showing": sorted(ctx.directives.showing(panel_id)),
    }


@router.post("/panels/{panel_id}/token")
async def rotate_panel_token(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    panel, token, kiosk_url, note = await registry.rotate_token(
        ctx, panel_id, base_url=screen_base(request, ctx), actor=admin.id, request=request
    )
    return {"panel": panel.public(), "token": token, "kiosk_url": kiosk_url, "note": note}


@router.delete("/panels/{panel_id}/token")
def revoke_panel_token(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    return registry.revoke_token(ctx, panel_id, actor=admin.id, request=request).public()


@router.delete("/panels/{panel_id}/home-icon")
def forget_panel_home_icon(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """The basic view's Home Screen icon loses its key; the screen keeps its own."""
    return registry.forget_home_icon(ctx, panel_id, actor=admin.id, request=request).public()


@router.delete("/panels/{panel_id}")
def delete_panel(
    panel_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    undo = registry.delete(ctx, panel_id, actor=admin.id, request=request)
    return {"ok": True, "undo": undo}


# --- heartbeat (panel-authenticated) ---------------------------------------


@router.post("/panels/{panel_id}/heartbeat")
def panel_heartbeat(
    panel_id: str,
    body: HeartbeatRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> dict:
    """Called by the panel itself, so it authenticates with its device token.

    A panel may only report for *itself*: presenting panel A's token while
    posting to panel B's heartbeat is refused, or one compromised panel could
    forge the health of every other.
    """
    panel = _authenticate_panel(request, ctx)
    if panel is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="A valid device token is required"
        )
    if panel.id != panel_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Token does not match this panel"
        )
    return {
        "ok": True,
        "interval_seconds": HEARTBEAT_INTERVAL_SECONDS,
        "dashboard_id": registry.heartbeat(ctx, panel_id, body.screen_state),
    }


# --- family notes, as a screen shows them ---------------------------------


@router.get("/notes/here")
def notes_here(
    _viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict:
    """The notes for the screen asking: its room's and the house's (tv/notes.py).
    A phone, which has no room, gets the house's. The cold-start path; changes
    are pushed as a `notes` directive."""
    from homeframe.tv import notes

    return {"notes": notes.for_room(panel.room_id if panel is not None else None)}


# --- on-screen keyboard ----------------------------------------------------


@router.post("/panels/keyboard")
def panel_keyboard(
    body: KeyboardRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> dict:
    """Relay a keystroke from a panel to its own agent (FR-P-1, panels/remote.py).

    Authenticated by the panel's own device token, and routed to *that* panel.
    There is deliberately no panel id in the path: a panel may only type into
    itself, and an endpoint that took a target would be one bad check away from
    letting a compromised panel type into the one in the bedroom.
    """
    panel = _authenticate_panel(request, ctx)
    if panel is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="A valid device token is required"
        )
    delivered = remote.type_keys(ctx, panel, body.text, body.key)
    # A panel whose agent is not running gets an honest answer rather than a
    # silent success: the keyboard tells the user why nothing is appearing.
    return {"ok": delivered > 0, "delivered": delivered}


# --- rooms -----------------------------------------------------------------


@router.get("/rooms")
def list_rooms(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"rooms": [_room_out(ctx, room) for room in ctx.panels.list_rooms()]}


def _room_out(ctx: AppContext, room: Room) -> dict:
    """A room as the admin reads it, with the screens its main screen is
    picked from (#241)."""
    return {**room.model_dump(mode="json"), "screens": rooms.screens_in(ctx, room.id)}


@router.put("/rooms/{room_id}")
def save_room(
    room_id: str,
    body: RoomRequest,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if body.id != room_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Room id must match the URL"
        )
    sent = body.model_fields_set
    board_id = body.board_id if "board_id" in sent else rooms.KEEP
    saved = rooms.save(
        ctx, room_id, body.name, body.occupancy_sources, board_id,
        floor=body.floor if "floor" in sent else rooms.KEEP,
        cameras=body.cameras if "cameras" in sent and body.cameras is not None else rooms.KEEP,
        photos=body.photos if "photos" in sent else rooms.KEEP,
        main_screen=body.main_screen if "main_screen" in sent else rooms.KEEP,
        edit=edit,
    )
    return _room_out(ctx, saved)


@router.delete("/rooms/{room_id}")
def delete_room(
    room_id: str,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    return {"ok": True, "undo": rooms.delete(ctx, room_id, actor=admin.id)}


# --- helpers ---------------------------------------------------------------

PANEL_TOKEN_HEADER = "X-Panel-Token"  # noqa: S105 - header name, not a credential
PANEL_TOKEN_COOKIE = "hadash_panel"  # noqa: S105 - cookie name, not a credential


def _authenticate_panel(request: Request | WebSocket, ctx: AppContext) -> Panel | None:
    """Resolve a device token from header, cookie, or query.

    Three sources because a kiosk browser reaches us three ways: the initial
    navigation can only carry a query parameter (it is a URL typed into a kiosk
    config), subsequent fetches carry the cookie the runtime sets, and the
    screen agent — which is not a browser — uses the header. Which of them
    wins — the first that *authenticates*, not the first that exists — is
    panels/auth.py's.
    """
    presented = (
        request.headers.get(PANEL_TOKEN_HEADER),
        request.cookies.get(PANEL_TOKEN_COOKIE),
        request.query_params.get("token"),
    )
    return auth.authenticate(ctx, presented, _client_ip(request))


async def authenticate_panel_async(request: Request | WebSocket, ctx: AppContext) -> Panel | None:
    """`_authenticate_panel` off the event loop — for the async handlers and
    every WebSocket. A sync handler already runs on the threadpool and calls
    the sync form directly; nothing that can reach Argon2 runs on the loop."""
    return await to_thread.run_sync(_authenticate_panel, request, ctx)


def _kiosk_url(request: Request, panel: Panel, token: str) -> str:
    """The URL to point a kiosk browser at — what a provisioning QR encodes
    (panels/auth.py `kiosk_url`), on the address this request came in on."""
    return auth.kiosk_url(screen_base(request, request.app.state.ctx), token)
