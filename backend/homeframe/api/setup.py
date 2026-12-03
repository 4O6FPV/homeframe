"""First-run setup wizard — NFR-8, FR-HA-1, M0 exit gate.

Two phases, with different auth rules:

1. **Create the admin account.** Necessarily unauthenticated — there is nobody
   to authenticate as yet. Guarded by the first-run check instead: the moment a
   user exists this endpoint returns 409 forever. That window is the only
   unauthenticated mutation in the system, and it closes permanently on first
   use rather than being reopenable.

2. **Everything else** (HA URL/token, test connection) requires an admin
   session, because by then one exists.

The token is accepted here, encrypted immediately, and never echoed back —
`to_public()` reports only whether one is set (FR-SEC-3, and the M0 gate's
"no token in any client payload").
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from datetime import UTC, datetime

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from homeframe.api.revision import admin_edit
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.passwords import PasswordError
from homeframe.auth.router import set_session_cookies
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha import oauth
from homeframe.ha.client import check_connection
from homeframe.ha.discovery import discover
from homeframe.ha.errors import HAInvalidURL
from homeframe.ha.urls import normalize_base_url
from homeframe.models.panel import ID_PATTERN, Room
from homeframe.provision.sweep import NetworkError, parse_extra
from homeframe.storage.json_store import Edit
from homeframe.storage.network import NetworkSettings
from homeframe.storage.setup_progress import STEP_IDS, StepMark, StepState
from homeframe.tv import store as tv_db

log = get_logger(__name__)

router = APIRouter(prefix="/api/setup", tags=["setup"])


class CreateAdminRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
    display_name: str = Field(default="", max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class HAConnectionRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    token: str = Field(min_length=1, max_length=8192)


class HATestRequest(HAConnectionRequest):
    # Count the areas and people too: the guided setup's "found 14 areas,
    # 2 people", which is the evidence the token reaches *this* house.
    summary: bool = False


# As an add-on the Supervisor's connection is the right one: a pasted address
# would bypass it, and forgetting it would leave the add-on with nothing.
ADDON_HA_REFUSAL = (
    "Homeframe is running as a Home Assistant add-on and is already connected "
    "to this Home Assistant through it. There is nothing to change here."
)


def _refuse_if_addon(ctx: AppContext) -> None:
    if ctx.ha_config.via == "addon":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ADDON_HA_REFUSAL)


@router.get("/status")
def setup_status(ctx: AppContext = Depends(get_context)) -> dict:
    """Unauthenticated: the SPA must know whether to show the wizard at all.

    Reports only booleans — no hostnames, no usernames.
    """
    return {
        "setup_complete": not ctx.is_first_run,
        "ha_configured": ctx.ha_config.is_configured,
    }


@router.post("/admin", status_code=status.HTTP_201_CREATED)
def create_admin(
    body: CreateAdminRequest,
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
) -> dict:
    if not ctx.is_first_run:
        # Closed permanently once an admin exists. Not "denied for now".
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Setup has already been completed",
        )
    try:
        user = ctx.users.create(
            body.username, body.display_name or body.username, body.password
        )
    except PasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    # Log them straight in — the wizard continues to the HA step, which needs
    # an admin session.
    csrf_token = set_session_cookies(response, ctx, user, request=request)
    # A new install starts with only the core features on, even as an add-on
    # that is connected to Home Assistant already (features/gates.py).
    from homeframe.api.features import gates_of
    from homeframe.features import registry as feature_registry

    gates_of(request, ctx).start_fresh(feature_registry.load())
    log.info("setup_admin_created", user_id=user.id)
    return {"user": user.public(), "csrf_token": csrf_token}


@router.get("/ha/discover")
async def discover_ha(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Look for Home Assistant on the LAN (FR-HA-8).

    Advisory, always. A container on a bridge network, a switch that drops
    multicast, or an HA that is not advertising all come back empty, and the
    wizard falls through to the address field it was always going to show —
    which is the manual fallback the requirement pairs with discovery, and the
    only path that works everywhere.

    Admin-only despite being read-only: it reports hostnames and versions of
    machines on the operator's network, which is not something an unauthenticated
    endpoint should hand out.
    """
    # Multicast, a socket, and a two-second wait — all blocking. On the event
    # loop that stalls every panel's socket for the duration.
    instances = await to_thread.run_sync(discover)
    return {"instances": [instance.to_dict() for instance in instances]}


@router.post("/ha/test")
async def test_ha_connection(
    body: HATestRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Validate a candidate URL+token without persisting or disturbing the
    live connection (FR-HA-1 "Test connection returns success")."""
    result = await check_connection(
        body.base_url,
        body.token,
        timeout=ctx.settings.ha_request_timeout_seconds,
        summary=body.summary,
    )
    log.info("ha_test_connection", ok=result.get("ok"), reason=result.get("reason"))
    return result


class HAOAuthStart(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    # Where the admin comes back to: the guided setup or Settings, nothing else.
    back: str = Field(default="settings", pattern="^(guide|settings)$")


_BACK = {"guide": "#/settings/guide", "settings": "#/settings"}


@router.post("/ha/oauth/start")
def start_ha_oauth(
    body: HAOAuthStart,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Sign in with Home Assistant, step 1: where to send the browser.

    The client id is this server's own address, as the browser reached it, so
    Home Assistant can show whom it is signing in to and accept the redirect
    back to the same host (its IndieAuth rule)."""
    _refuse_if_addon(ctx)
    try:
        base_url = normalize_base_url(body.base_url)
    except HAInvalidURL as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    origin = str(request.base_url).rstrip("/")
    state = oauth.PENDING.start(base_url, origin, _BACK[body.back])
    return {
        "authorize_url": oauth.authorize_url(
            base_url,
            client_id=oauth.client_id_for(origin),
            redirect_uri=oauth.redirect_uri_for(origin),
            state=state,
        )
    }


@router.get("/ha/oauth/callback")
async def finish_ha_oauth(
    request: Request,
    state: str = "",
    code: str = "",
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> RedirectResponse:
    """Sign in with Home Assistant, step 2: Home Assistant sends the browser
    back with a code. Only a state we handed out is accepted; the code becomes
    a refresh token (kept encrypted) and an access token, which is tested like
    a pasted token before anything is saved. Back to the admin either way,
    with the outcome in the address for the page to say."""
    pending = oauth.PENDING.take(state)
    if pending is None:
        return RedirectResponse(
            "/admin?ha=expired#/settings", status_code=status.HTTP_303_SEE_OTHER
        )
    base_url, origin, back = pending
    client_id = oauth.client_id_for(origin)
    timeout = ctx.settings.ha_request_timeout_seconds
    try:
        if not code:
            raise oauth.OAuthError("Home Assistant did not sign in")
        tokens = await oauth.exchange_code(base_url, code, client_id=client_id, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - every failure goes back to the page as words
        log.warning("ha_oauth_exchange_failed", error=str(exc))
        return RedirectResponse(f"/admin?ha=refused{back}", status_code=status.HTTP_303_SEE_OTHER)
    result = await check_connection(base_url, tokens.access_token, timeout=timeout)
    if not result.get("ok") or not tokens.refresh_token:
        reason = result.get("reason") or "refused"
        return RedirectResponse(f"/admin?ha={reason}{back}", status_code=status.HTTP_303_SEE_OTHER)
    ctx.ha_config.save_oauth(base_url, tokens.refresh_token, client_id=client_id)
    oauth.ACCESS.set(tokens)
    ctx.ha.configure(base_url, tokens.access_token)
    await ctx.ha.restart()
    oauth.ACCESS.keep_fresh(ctx)
    await ctx.ha.wait_ready(timeout=timeout)
    log.info("ha_signed_in", base_url=base_url)
    return RedirectResponse(f"/admin?ha=signed-in{back}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/ha")
async def save_ha_connection(
    body: HAConnectionRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Persist the HA connection (token encrypted) and reconnect."""
    _refuse_if_addon(ctx)
    try:
        base_url = normalize_base_url(body.base_url)
    except HAInvalidURL as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    result = await check_connection(
        base_url, body.token, timeout=ctx.settings.ha_request_timeout_seconds
    )
    if not result.get("ok"):
        # Refuse to store a credential we just proved does not work — otherwise
        # the operator leaves the wizard believing they are set up.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.get("error", "Could not connect to Home Assistant"),
        )

    ctx.ha_config.save(base_url, body.token, verified=True)
    ctx.ha.configure(base_url, body.token)
    await ctx.ha.restart()
    # Wait for the registry to land too, so the wizard's next step (the entity
    # picker) doesn't open onto an empty list.
    ready = await ctx.ha.wait_ready(timeout=ctx.settings.ha_request_timeout_seconds)
    log.info("ha_connection_saved", base_url=base_url, ready=ready)

    return {
        "ok": True,
        "ha_version": result.get("ha_version"),
        "connected": ctx.ha.is_connected,
        "registry_synced": ctx.registry.is_synced,
        "connection": ctx.ha_config.to_public(),
    }


@router.get("/ha")
def get_ha_connection(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return ctx.ha_config.to_public()


@router.delete("/ha")
async def clear_ha_connection(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    _refuse_if_addon(ctx)
    ctx.ha_config.clear()
    await ctx.ha.stop()
    log.info("ha_connection_cleared")
    return {"ok": True}


# --- MQTT (FR-P-1) ---------------------------------------------


class MqttRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=1883, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=256)
    # Left out, the stored value stands: a save that only meant to change the
    # host must not turn TLS off or move every panel's topics.
    prefix: str | None = Field(default=None, max_length=64)
    tls: bool | None = None
    # Frigate's topic prefix on this broker (who's looking); kept when left out.
    frigate_prefix: str | None = Field(default=None, min_length=1, max_length=64)


@router.post("/mqtt")
async def save_mqtt(
    body: MqttRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Configure the one broker connection the whole system uses.

    One connection for every panel, rather than one per Pi: a per-panel broker
    account is a second credential system with none of the isolation, since a
    broker without ACLs lets any of them read everything. Panels authenticate
    to *us* with their device token instead.
    """
    from homeframe.mqtt.config import MqttConnection

    stored = ctx.mqtt_config.get()
    connection = MqttConnection(
        host=body.host,
        port=body.port,
        username=body.username,
        # A new broker connection's topics are homeframe/<panel>/...; one set up
        # before the rename keeps the prefix its Home Assistant already listens to.
        prefix=body.prefix if body.prefix is not None else (
            stored.prefix if stored else NEW_TOPIC_PREFIX),
        tls=body.tls if body.tls is not None else (stored.tls if stored else False),
        frigate_prefix=body.frigate_prefix
        if body.frigate_prefix is not None
        else (stored.frigate_prefix if stored else "frigate"),
    )
    ctx.mqtt_config.save(connection, body.password)
    ctx.audit.record(actor=admin.id, action="mqtt.configure", request=request,
                     detail={"host": body.host, "port": body.port})
    await ctx.start_mqtt()
    # The connect is asynchronous (paho's own thread), so the answer straight
    # after it was always "not connected", even for a broker that took the
    # login a moment later. Wait briefly for the real result; a broker slower
    # than that is reported as "connecting", and GET says how it ended.
    deadline = asyncio.get_running_loop().time() + MQTT_CONNECT_WAIT_SECONDS
    while asyncio.get_running_loop().time() < deadline:
        if ctx.mqtt.connected or _mqtt_error(ctx):
            break
        await asyncio.sleep(0.1)
    return {"ok": True, "connection": connection.public(), **_mqtt_state(ctx)}


#: A new broker connection's topic prefix ("hadash", the project's old name, was
#: the default before 2026-11-29 and stays on every connection that has it).
NEW_TOPIC_PREFIX = "homeframe"

#: How long Save waits for the broker to answer before saying "connecting".
MQTT_CONNECT_WAIT_SECONDS = 3.0


def _mqtt_error(ctx: AppContext) -> str | None:
    transport = getattr(ctx.mqtt, "_transport", None)
    return getattr(transport, "last_error", None) or getattr(ctx.mqtt, "connect_error", None)


def _mqtt_state(ctx: AppContext) -> dict:
    """`connected`, and `state`: connected, connecting, failed (with `error`) or off."""
    if ctx.mqtt_config.get() is None:
        return {"connected": False, "state": "off"}
    if ctx.mqtt.connected:
        return {"connected": True, "state": "connected"}
    error = _mqtt_error(ctx)
    if error:
        return {"connected": False, "state": "failed",
                "error": f"The broker did not accept the connection: {error}"}
    return {"connected": False, "state": "connecting"}


class MqttPatch(BaseModel):
    """The broker settings that can change without retyping the broker's login."""

    prefix: str | None = Field(default=None, min_length=1, max_length=64)
    tls: bool | None = None
    # Frigate's own `mqtt.topic_prefix` (Frigate's default is "frigate"): where
    # camera rules, face greetings and room presence hear its events.
    frigate_prefix: str | None = Field(default=None, min_length=1, max_length=64)


@router.patch("/mqtt")
async def patch_mqtt(
    body: MqttPatch,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Change the prefixes or TLS of the stored broker connection; the password stays."""
    from homeframe.mqtt.config import MqttConnection

    stored = ctx.mqtt_config.get()
    if stored is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect an MQTT broker first")
    changes = body.model_dump(exclude_none=True)
    try:
        connection = MqttConnection.model_validate({**stored.model_dump(), **changes})
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "A prefix must not contain + or #") from exc
    ctx.mqtt_config.save(connection, None)
    ctx.audit.record(actor=admin.id, action="mqtt.configure", request=request,
                     detail={"changed": sorted(changes)})
    # Every listener subscribes at connect, under the prefixes it was given.
    await ctx.start_mqtt()
    return {"ok": True, "connection": connection.public(), **_mqtt_state(ctx)}


@router.get("/mqtt")
def get_mqtt(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    connection = ctx.mqtt_config.get()
    return {
        "configured": connection is not None,
        "connection": connection.public() if connection else None,
        **_mqtt_state(ctx),
    }


@router.delete("/mqtt")
async def clear_mqtt(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    ctx.mqtt_config.clear()
    await ctx.stop_mqtt()
    ctx.audit.record(actor=admin.id, action="mqtt.clear", request=request)
    return {"ok": True}


# --- the guided setup's progress ---------------------------------------------
#
# What the person chose at each step, kept here so the wizard resumes on any
# browser. Never what is *connected*: the wizard reads that from each
# connection's own record, so clearing this (start over) loses nothing saved.


class ProgressRequest(BaseModel):
    current_step: str | None = None
    # step id → "done" | "skipped", or null to clear the mark.
    steps: dict[str, StepState | None] = Field(default_factory=dict)
    finished: bool | None = None


def _progress_out(ctx: AppContext) -> dict:
    progress = ctx.setup_progress.get()
    # The one exception to "never what is connected": as an add-on nobody
    # chooses anything at the Home Assistant step, so it is done from the
    # start — and stays done after "start over".
    if ctx.ha_config.via == "addon" and "ha" not in progress.steps:
        stamp = progress.started_at or datetime.now(UTC).isoformat(timespec="seconds")
        progress.steps["ha"] = StepMark(state="done", at=stamp)
    return {**progress.model_dump(mode="json"), "step_ids": list(STEP_IDS)}


def _known_step(step: str) -> None:
    if step not in STEP_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"There is no setup step called {step!r}",
        )


@router.get("/progress")
def get_progress(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return _progress_out(ctx)


@router.put("/progress")
def put_progress(
    body: ProgressRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Merge: only the fields sent change, so two tabs marking different
    steps do not undo each other."""
    if body.current_step is not None:
        _known_step(body.current_step)
    for step in body.steps:
        _known_step(step)
    ctx.setup_progress.update(
        current_step=body.current_step, marks=body.steps, finished=body.finished
    )
    return _progress_out(ctx)


@router.delete("/progress")
def reset_progress(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Start setup over. Progress only: every saved connection, room, person
    and account stays exactly as it is."""
    ctx.setup_progress.reset()
    ctx.audit.record(actor=admin.id, action="setup.restart", request=request)
    return _progress_out(ctx)


# --- the Rooms step: which HA areas are rooms ---------------------------------


class RoomImportRequest(BaseModel):
    # The areas to have as rooms; every other area is left out (and stays out
    # through later syncs) until it is ticked again.
    areas: list[str] = Field(default_factory=list, max_length=512)


def _room_areas(ctx: AppContext) -> list[dict]:
    rooms = {room.id for room in ctx.panels.list_rooms()}
    skipped = ctx.setup_progress.skipped_areas()
    return [
        {
            "id": area.area_id,
            "name": area.name,
            "is_room": area.area_id in rooms,
            "skipped": area.area_id in skipped,
        }
        for area in sorted(ctx.registry.list_areas(), key=lambda a: a.name.lower())
    ]


@router.get("/rooms")
def get_room_import(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"areas": _room_areas(ctx), "registry_synced": ctx.registry.is_synced}


@router.put("/rooms")
def put_room_import(
    body: RoomImportRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Make the ticked areas rooms and leave the rest out.

    An unticked area that is already a room is removed only when nothing sits
    in it — the same refusal the Rooms page makes — and is otherwise kept and
    named in `kept`, so the answer says why it is still there.
    """
    areas = {area.area_id: area for area in ctx.registry.list_areas()}
    wanted = {area_id for area_id in body.areas if area_id in areas}
    have = {room.id for room in ctx.panels.list_rooms()}
    added: list[str] = []
    removed: list[str] = []
    kept: list[dict] = []
    for area_id, area in areas.items():
        if not re.fullmatch(ID_PATTERN, area_id):
            continue
        if area_id in wanted and area_id not in have:
            ctx.panels.save_room(Room(id=area_id, name=area.name))
            added.append(area_id)
        elif area_id not in wanted and area_id in have:
            using = [panel.name for panel in ctx.panels.panels_in_room(area_id)]
            using += [
                row["name"] for row in tv_db.q("select name from tvs where room = ?", area_id)
            ]
            if using:
                kept.append({"id": area_id, "name": area.name, "screens": using})
                continue
            ctx.panels.delete_room(area_id)
            removed.append(area_id)
    # A kept room is a room: it is not skipped, or the list would contradict
    # the page that shows it.
    kept_ids = {entry["id"] for entry in kept}
    ctx.setup_progress.set_skipped_areas(set(areas) - wanted - kept_ids)
    ctx.audit.record(
        actor=admin.id, action="setup.rooms", request=request,
        detail={"added": added, "removed": removed},
    )
    return {"areas": _room_areas(ctx), "added": added, "removed": removed, "kept": kept}


# --- network and sign-in ----------------------------------------------------


def _network_out(ctx: AppContext) -> dict:
    return {
        **ctx.network.current().model_dump(),
        "needs_restart": ctx.network.needs_restart(),
        "revision": ctx.network.revision(),
    }


@router.get("/network")
def get_network(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return _network_out(ctx)


def _list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


@router.put("/network")
def put_network(
    body: NetworkSettings,
    request: Request,
    edit: Edit = Depends(admin_edit),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Checked before it is kept: a typo here can lock everybody out."""
    for cidr in _list(body.trusted_local_cidrs):
        try:
            ipaddress.ip_network(cidr, strict=False)
        except ValueError as exc:
            raise HTTPException(
                422, f"{cidr!r} is not a network (for example 192.168.1.0/24)"
            ) from exc
    try:
        parse_extra(body.scan_cidrs)
    except NetworkError as exc:
        raise HTTPException(422, str(exc)) from exc
    for ip in _list(body.trusted_proxy_ips):
        try:
            ipaddress.ip_address(ip)
        except ValueError as exc:
            raise HTTPException(422, f"{ip!r} is not an IP address") from exc
    hosts = [host.lower() for host in _list(body.allowed_hosts)]
    here = (request.url.hostname or "").lower()
    names = {here, request.url.netloc.lower()}
    def admits(host: str) -> bool:
        return host in names or (host.startswith("*.") and here.endswith(host[1:]))

    if hosts and not any(admits(host) for host in hosts):
        raise HTTPException(
            422,
            f"Add {here!r} to the names: it is the one you are using, and the list would refuse it",
        )
    ctx.network.save(body, edit=edit)
    return _network_out(ctx)


# --- starter boards -----------------------------------------------------------


@router.post("/starter-boards")
async def make_starter_boards(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """A board for every room that has none, from the room's own suggestions.

    A new install had rooms and no boards, so the first screen set up came up
    "has no board" at the end of its own guide. Each room gets what its
    Window page would propose (Rooms & people → Rooms → Window), published and
    made the room's board; a room whose suggestion cannot publish is skipped
    and said. Rooms with a board are left alone, so this is safe to repeat.
    """
    from homeframe.api.window import WindowPick, get_room_window, put_room_window
    from homeframe.core import board_templates

    made, skipped = [], []
    for room in ctx.panels.list_rooms():
        if room.board_id:
            continue
        try:
            # A room whose name suggests a template starts from it (a
            # "Kitchen" gets the kitchen's); any other from the room's own.
            template = board_templates.suggest(room.name, room.id)
            window = await get_room_window(room.id, ctx, admin, template=template)
            pick = WindowPick(
                tiles=window["pick"]["tiles"],
                scenes=window["pick"]["scenes"],
                assign=True,
                template=template,
            )
            await put_room_window(room.id, pick, request, ctx, admin)
            made.append({"id": room.id, "name": room.name})
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else exc.detail.get("message", "")
            skipped.append({"id": room.id, "name": room.name, "why": detail})
    log.info("starter_boards", made=[r["id"] for r in made], skipped=[r["id"] for r in skipped])
    return {"made": made, "skipped": skipped}
