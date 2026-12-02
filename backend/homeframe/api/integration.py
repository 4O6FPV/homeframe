"""The Home Assistant integration's API — `/api/integration/v1/...` — and its tokens.

Home Assistant used to reach the screens through hand-written YAML scripts:
`script.house_alert` fired a `house_alert` event (and a `homeframe_command`
for the TVs), `script.display` fired `display_request`, and announcements and
notes went through the TV hub. The Homeframe integration for Home Assistant
(custom_components/homeframe) replaces those scripts with services, and they
land here. Nothing below is a second implementation: every call goes into the
code path the HA events already use —

- `alert`    → `HouseContracts.on_house_alert` (the `house_alert` event) for
               the walls, and the `show_alert` / `clear_alert` TV command the
               script sent the TVs (`homeframe_command`), over the same hub;
- `display`  → `HouseContracts.display` (the `display_request` event) for the
               walls, and the matching TV command (`show_camera`,
               `show_message`, `close_overlay`), as the voice bridge sends it;
- `announce` → `tv.notes.announce` (the admin's and the bridge's);
- `note`     → `tv.notes.add` + `tv.notes.changed`;
- `notify_person` → `messages.service` (a message for a person or a room,
               routed to the screen nearest them: docs/MESSAGES.md);
- `tv_command` → one of the TV app's commands over the same hub, as the
               `homeframe_command` event (`script.homeframe_command`) sent it.
- `plex/feed/{name}` → the TVs' Plex rows and search results from a house
               publisher (seasons/feeds.py), which used to be files in Home
               Assistant's public `www/` folder.

What goes the other way — a TV's activity, an alert dismissed on a screen —
Home Assistant hears as events on its bus (`homeframe_tv_activity`,
`homeframe_alert_dismissed`), fired over the server's own HA connection.

Authentication is a machine API token (models/api_token.py) as
`Authorization: Bearer`, accepted here and nowhere else. Admins make and
revoke tokens at `/api/integration/tokens`, and every make, revoke and refused
token is in the audit trail.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe import __version__
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.api_token import ApiToken
from homeframe.seasons.feeds import MAX_FEED_BYTES as MAX_PLEX_FEED_BYTES

log = get_logger(__name__)

API_VERSION = 1

router = APIRouter(tags=["integration"])

# What the TVs are sent for each `display` kind (tv/tv_api.py's bridge
# commands; `_to_panels` there is the same map the other way round).
_TV_ACTION = {"camera": "show_camera", "message": "show_message", "clear": "close_overlay"}
# The TV's own screens a `page` can name.
_TV_PAGES = {
    "home": "go_home",
    "weather": "show_weather",
    "morning": "show_morning",
    "night": "show_night",
    "cameras": "show_cameras",
}


# --- tokens (the admin) ------------------------------------------------------


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=64)


@router.get("/api/integration/tokens")
def list_tokens(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"tokens": [token.public() for token in ctx.api_tokens.list()]}


@router.post("/api/integration/tokens", status_code=status.HTTP_201_CREATED)
def create_token(
    body: NewToken,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give the token a name.")
    token, plaintext = ctx.api_tokens.create(name, created_by=admin.id)
    ctx.audit.record(
        actor=admin.id,
        action="api_token.create",
        target=token.id,
        detail={"name": token.name, "scope": token.scope},
        request=request,
    )
    # The only time the token is ever sent: it is not stored, only its digest.
    return {**token.public(), "token": plaintext}


@router.delete("/api/integration/tokens/{token_id}")
def revoke_token(
    token_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    token = ctx.api_tokens.revoke(token_id)
    if token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such token")
    ctx.audit.record(
        actor=admin.id,
        action="api_token.revoke",
        target=token.id,
        detail={"name": token.name},
        request=request,
    )
    return {"ok": True}


# --- the integration's sign-in ---------------------------------------------


def require_integration_token(
    request: Request, ctx: AppContext = Depends(get_context)
) -> ApiToken:
    """A live integration token as `Authorization: Bearer`, or 401.

    A refusal is audited, once per address per minute's worth of failures:
    past that the client is told to wait (429) without another line, so a
    junk-token storm cannot roll the trail over.
    """
    header = request.headers.get("authorization") or ""
    scheme, _, presented = header.partition(" ")
    token = (
        ctx.api_tokens.authenticate(presented.strip()) if scheme.lower() == "bearer" else None
    )
    if token is not None:
        return token
    client = request.client.host if request.client else "unknown"
    if not ctx.api_tokens.failures.check(client):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many refused tokens; wait a minute.",
            headers={"Retry-After": str(ctx.api_tokens.failures.retry_after(client))},
        )
    ctx.audit.record(
        actor="integration",
        action="api_token.refused",
        target=request.url.path,
        detail={"reason": "missing" if not header else "invalid"},
        request=request,
        outcome="failed 401",
    )
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "A valid Homeframe API token is needed (Authorization: Bearer).",
        headers={"WWW-Authenticate": "Bearer"},
    )


v1 = APIRouter(prefix=f"/api/integration/v{API_VERSION}", tags=["integration"])


# --- info ---------------------------------------------------------------------


@v1.get("/info")
def info(
    ctx: AppContext = Depends(get_context), _token: ApiToken = Depends(require_integration_token)
) -> dict[str, Any]:
    """Who this server is: Home Assistant's config entry is keyed on `unique_id`."""
    return {
        "name": "Homeframe",
        "version": __version__,
        "api": API_VERSION,
        "unique_id": ctx.api_tokens.server_id(),
        # Whether each wall screen is already published to Home Assistant over
        # MQTT discovery, so the integration does not make the same entities.
        "mqtt_entities": bool(getattr(ctx.mqtt, "connected", False)),
    }


# --- alert ---------------------------------------------------------------------


class AlertAction(BaseModel):
    """A button on the TV's alert chip: a Home Assistant service call."""

    label: str = Field(min_length=1, max_length=40)
    service: str = Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")
    data: dict[str, Any] = Field(default_factory=dict)


class AlertBody(BaseModel):
    """The `house_alert` event's data, as `script.house_alert` sent it."""

    key: str = Field(min_length=1, max_length=120)
    title: str = Field(default="", max_length=200)
    message: str = Field(default="", max_length=500)
    severity: Literal["info", "warn", "alert", "critical"] = "info"
    kind: str = Field(default="info", max_length=32)
    rooms: list[str] = Field(default_factory=list, max_length=64)
    camera: str = Field(default="", max_length=64)
    seconds: int = Field(default=0, ge=0, le=7 * 24 * 3600)
    actions: list[AlertAction] = Field(default_factory=list, max_length=4)
    clear: bool = False


def _rooms(rooms: list[str]) -> list[str]:
    cleaned = [r.strip().lower() for r in rooms if r and r.strip()]
    return cleaned or ["all"]


async def _to_tvs(
    ctx: AppContext, action: str, data: dict[str, Any], targets: list[str] | None
) -> list[str]:
    """One command to the TVs in `targets` (rooms or TV ids; None is every TV),
    over the hub HA's `homeframe_command` events reach them by (tv/server.py)."""
    from homeframe.tv.pubsub import hub

    message = {"type": "command", "id": uuid.uuid4().hex[:12], "action": action, "data": data}
    try:
        return await hub.broadcast(message, targets)
    except Exception:  # noqa: BLE001 - the walls already have it; a TV miss is logged
        log.exception("integration_tv_command_failed", action=action)
        return []


def _tv_rows() -> list[dict[str, Any]]:
    from homeframe.tv import store as tv_store

    try:
        return tv_store.q("select * from tvs")
    except Exception:  # noqa: BLE001 - no TV store on this server is no TVs
        return []


@v1.post("/alert")
async def alert(
    body: AlertBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Raise (or, with `clear`, clear) a house alert by `key`, on every screen."""
    rooms = _rooms(body.rooms)
    data = body.model_dump(mode="json")
    data["rooms"] = rooms
    # The walls: exactly the `house_alert` event, as HA would have fired it.
    ctx.house.on_house_alert({"event_type": "house_alert", "data": data})
    targets = None if "all" in rooms else rooms
    if body.clear:
        tvs = await _to_tvs(ctx, "clear_alert", {"key": body.key}, None)
    else:
        tvs = await _to_tvs(ctx, "show_alert", {
            "key": body.key, "kind": body.kind, "title": body.title or body.key,
            "message": body.message, "camera": body.camera, "seconds": body.seconds,
            "actions": [a.model_dump(mode="json") for a in body.actions],
        }, targets)
    log.info("integration_alert", key=body.key, clear=body.clear, rooms=rooms)
    return {"ok": True, "key": body.key, "active": body.key in ctx.house.alerts, "tvs": tvs}


# --- display ---------------------------------------------------------------------


class DisplayBody(BaseModel):
    """The `display_request` event's data, plus screens by id and a page."""

    what: Literal["camera", "message", "page", "clear"]
    camera: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=60)
    message: str = Field(default="", max_length=300)
    page: str = Field(default="", max_length=64)
    seconds: int = Field(default=60, ge=5, le=3600)
    rooms: list[str] = Field(default_factory=list, max_length=64)
    screens: list[str] = Field(default_factory=list, max_length=64)


@v1.post("/display")
async def display(
    body: DisplayBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A camera, a message or a page on the screens in some rooms (or named
    screens, or every screen), or take it down."""
    if body.what == "camera" and not body.camera:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Which camera?")
    if body.what == "page" and not body.page:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Which page?")
    rooms = [r.strip().lower() for r in body.rooms if r.strip()]
    screens = [s.strip() for s in body.screens if s.strip()]
    panel_ids, tv_named = _split_screens(ctx, screens)
    data = body.model_dump(mode="json")
    data["rooms"] = rooms or ([] if screens else ["all"])
    data["screens"] = panel_ids
    # The walls: `display_request`'s own handler.
    walls = ctx.house.display(data) if rooms or panel_ids or not screens else []

    # The TVs: the command the voice bridge sends for the same thing.
    if rooms or screens:
        targets: list[str] | None = rooms + tv_named
    else:
        targets = None
    action = _TV_PAGES.get(body.page) if body.what == "page" else _TV_ACTION[body.what]
    tvs: list[str] = []
    if action and (targets is None or targets):
        tv_data: dict[str, Any] = {"seconds": body.seconds}
        if body.what == "camera":
            tv_data["camera"] = body.camera
        elif body.what == "message":
            tv_data.update(title=body.title, message=body.message)
        tvs = await _to_tvs(ctx, action, tv_data, targets)
    return {"ok": True, "walls": walls, "tvs": tvs}


# --- announce and note ---------------------------------------------------------


class AnnounceBody(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    title: str = Field(default="", max_length=60)
    seconds: int = Field(default=60, ge=10, le=600)
    rooms: list[str] = Field(default_factory=list, max_length=64)
    chime: bool = True


@v1.post("/announce")
async def announce(
    body: AnnounceBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Over whatever is on, on every screen in `rooms` (all when empty)."""
    from homeframe.tv import notes

    out = await notes.announce(
        ctx, body.message.strip(), title=body.title, seconds=body.seconds,
        rooms=_rooms(body.rooms), chime=body.chime,
    )
    return {"ok": True, "walls": out["walls"], "tvs": out["sent"]}


class NoteBody(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    rooms: list[str] = Field(default_factory=list, max_length=64)
    hours: float = Field(default=24, ge=0, le=24 * 30)


@v1.post("/note")
async def note(
    body: NoteBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A family note, shown quietly by every screen in its rooms until it expires."""
    from homeframe.tv import notes

    note_id = notes.add(body.text.strip(), _rooms(body.rooms), body.hours)
    await notes.changed(ctx)
    return {"ok": True, "id": note_id}


# --- a message for a person or a room ----------------------------------------------


class NotifyPersonBody(BaseModel):
    """`homeframe.notify_person`: one of `person` (a `person.*`, its object id or
    its name) or `room` (a room id or name)."""

    person: str | None = Field(default=None, max_length=128)
    room: str | None = Field(default=None, max_length=128)
    message: str = Field(min_length=1, max_length=300)
    urgent: bool = False
    hours: float | None = Field(default=None, ge=0, le=7 * 24)


@v1.post("/notify_person")
async def notify_person(
    body: NotifyPersonBody,
    ctx: AppContext = Depends(get_context),
    token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """A message to a person (the screen nearest them, else their phone, else
    it waits until they are home) or to a room's screens (messages/route.py)."""
    from homeframe.messages.service import messages_of

    message = messages_of(ctx).send(
        text=body.message, person=body.person, room=body.room, urgent=body.urgent,
        hours=body.hours, sender=token.name,
    )
    log.info("integration_notify_person", id=message.id, to_kind=message.to_kind,
             status=message.status)
    return {"ok": True, "id": message.id, "status": message.status, "reason": message.reason}


# --- TV commands -------------------------------------------------------------------

#: What Home Assistant may tell a TV to do (the TV app's commands, HubService.kt)
#: beyond `display`, `announce` and `alert`, which have their own services.
TV_COMMANDS = (
    "go_home",
    "show_weather",
    "show_morning",
    "show_night",
    "show_cameras",
    "show_camera",
    "start_screensaver",
    "next_wallpaper",
    "open_app",
    "search",
    "play_plex",
)


class TvCommandBody(BaseModel):
    command: Literal[TV_COMMANDS]  # type: ignore[valid-type]
    data: dict[str, Any] = Field(default_factory=dict)
    rooms: list[str] = Field(default_factory=list, max_length=64)
    screens: list[str] = Field(default_factory=list, max_length=64)


@v1.post("/tv_command")
async def tv_command(
    body: TvCommandBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """One of the TV app's commands, on the TVs in `rooms` / `screens` (all when
    neither): what `script.homeframe_command`'s `homeframe_command` event did."""
    if len(json.dumps(body.data)) > 2000:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "data is too big")
    rooms = [r.strip().lower() for r in body.rooms if r.strip()]
    _walls, tv_named = _split_screens(ctx, [s.strip() for s in body.screens if s.strip()])
    targets = (rooms + tv_named) or None
    if body.screens and not tv_named and not rooms:
        return {"ok": True, "tvs": []}
    tvs = await _to_tvs(ctx, body.command, body.data, targets)
    log.info("integration_tv_command", command=body.command, targets=targets, tvs=tvs)
    return {"ok": True, "tvs": tvs}


# --- music mode volume ----------------------------------------------------------


class MusicVolumeBody(BaseModel):
    """A remote's button as one step of music mode's volume: the whole home's level (every
    room keeps its balance, the Rooms panel's "All") or one room's speaker. A remote hub's
    channel buttons reach here through Home Assistant (a webhook automation)."""

    scope: Literal["home", "room"] = "home"
    room: str | None = Field(default=None, min_length=1, max_length=64)
    direction: Literal["up", "down"]
    # 3: the TV app's whole-home step (MusicModeLogic.VOLUME_STEP), so a hub's button and
    # a TV's key move the house alike
    step: int = Field(default=3, ge=1, le=10)
    # The room whose remote was pressed: its TV shows the same volume chip a TV's own key
    # shows ("Whole home · music 30%"), so every room's remote reads back alike.
    from_room: str | None = Field(default=None, min_length=1, max_length=64)


@v1.post("/music_volume")
async def music_volume(
    body: MusicVolumeBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """One step of music mode's volume. Music mode off (or the room not in it): nothing
    changes, and the answer says so; a button pressed then is the TV's business, not ours."""
    from homeframe.music.client import MusicError
    from homeframe.music.mode import ModeError
    from homeframe.music.mode_link import music_mode_of

    if body.scope == "room" and not body.room:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "a room step names the room")
    mode = music_mode_of(ctx)
    state = mode.state()
    if not state.get("active"):
        return {"ok": True, "changed": False, "reason": "music mode is off"}
    room = None
    current = state.get("volume") or 0
    if body.scope == "room":
        room = next((r for r in state.get("rooms", []) if r.get("id") == body.room), None)
        if room is None or not room.get("in"):
            return {"ok": True, "changed": False, "reason": f"{body.room} is not in music mode"}
        current = room.get("volume") if isinstance(room.get("volume"), int | float) else current
    level = max(0, min(100, int(current) + (body.step if body.direction == "up" else -body.step)))
    try:
        await mode.volume(level, room["id"] if room else None)
    except (ModeError, MusicError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    log.info("integration_music_volume", scope=body.scope, room=body.room, level=level)
    if body.from_room:
        title = (f"This room · {room.get('name') or room['id']}  {level}%" if room
                 else f"Whole home · music  {level}%")
        await _to_tvs(ctx, "show_alert", {
            "key": "volume", "kind": "music", "title": title, "seconds": 2, "actions": [],
        }, [body.from_room])
    return {"ok": True, "changed": True, "scope": body.scope, "level": level}


class MusicTransportBody(BaseModel):
    """A remote's button as music mode's next / previous track (the living room
    Sofabaton's long press on ⏩ / ⏪, through a Home Assistant webhook)."""

    action: Literal["next", "previous"]


@v1.post("/music_transport")
async def music_transport(
    body: MusicTransportBody,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Next or previous track in music mode; with music mode off nothing happens."""
    from homeframe.music.client import MusicError
    from homeframe.music.mode import ModeError
    from homeframe.music.mode_link import music_mode_of

    mode = music_mode_of(ctx)
    if not mode.state().get("active"):
        return {"ok": True, "changed": False, "reason": "music mode is off"}
    try:
        await mode.transport(body.action)
    except (ModeError, MusicError) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    log.info("integration_music_transport", action=body.action)
    return {"ok": True, "changed": True, "action": body.action}


# --- screens -------------------------------------------------------------------

# A TV's screen id here: walls and TVs keep separate stores, and a room's wall
# and its TV are often both named after the room.
TV_SCREEN = "tv:"


def _split_screens(ctx: AppContext, screens: list[str]) -> tuple[list[str], list[str]]:
    """Screen ids → (wall/tablet ids, TV ids). `tv:<id>` is a TV; a bare id is
    a wall or tablet, else a TV of that id (an id typed in YAML)."""
    tv_ids = {row["id"] for row in _tv_rows()}
    panel_ids = {panel.id for panel in ctx.panels.list()}
    walls: list[str] = []
    tvs: list[str] = []
    for screen in screens:
        if screen.startswith(TV_SCREEN):
            tvs.append(screen[len(TV_SCREEN):])
        elif screen in panel_ids or screen not in tv_ids:
            walls.append(screen)
        else:
            tvs.append(screen)
    return walls, tvs



def _panel_kind(panel: Any) -> str:
    if panel.kind == "fully" or panel.platform == "android":
        return "tablet"
    return "wall"


@v1.get("/screens")
def screens(
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """Every screen — walls, tablets and TVs — with its room and whether it is up,
    and the house's rooms, for Home Assistant's devices and pickers."""
    rooms = {room.id: room.name for room in ctx.panels.list_rooms()}
    mqtt = bool(getattr(ctx.mqtt, "connected", False))
    out: list[dict[str, Any]] = []
    for panel in ctx.panels.list():
        out.append({
            "id": panel.id,
            "name": panel.name,
            "kind": _panel_kind(panel),
            "room": panel.room_id,
            "room_name": rooms.get(panel.room_id or ""),
            "online": panel.is_online,
            "screen": panel.screen_state,
            # Its entities are already in Home Assistant over MQTT discovery.
            "mqtt": mqtt,
        })
    from homeframe.tv import activity, screen_watch
    from homeframe.tv.pubsub import hub

    for tv in _tv_rows():
        try:
            state = json.loads(tv.get("state") or "{}") or {}
        except ValueError:
            state = {}
        tv_on = screen_watch.current.get(tv["id"])
        screen = (
            "off" if tv_on is False
            else "screensaver" if state.get("screensaver_active")
            else "on" if tv_on else None
        )
        out.append({
            "id": f"{TV_SCREEN}{tv['id']}",
            "name": tv["name"],
            "kind": "tv",
            "room": tv["room"],
            "room_name": rooms.get(tv["room"]),
            "online": hub.online(tv["id"]),
            "screen": screen,
            "version": tv.get("app_version") or None,
            # Only the TV set's power is published over MQTT, never the app.
            "mqtt": False,
            # What it is doing (tv/activity.py); the `homeframe_tv_activity`
            # event carries each change as it happens.
            "activity": {
                k: v for k, v in (activity.for_tv(tv["id"]) or {}).items() if k != "updated"
            } or None,
        })
    return {
        "screens": out,
        "rooms": [{"id": room_id, "name": name} for room_id, name in sorted(rooms.items())],
    }


# --- the TVs' Plex rows -------------------------------------------------------------


@v1.put("/plex/feed/{name}")
async def plex_feed(
    name: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _token: ApiToken = Depends(require_integration_token),
) -> dict[str, Any]:
    """The TVs' Plex rows (`rows`, `new`) or one search's results (`search-<id>`), as
    a JSON object the TVs read back from `/api/tv/plex/feed/{name}` (seasons/feeds.py)."""
    feeds = ctx.plex_feeds
    if feeds is None or not feeds.valid_name(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such feed")
    raw = await request.body()
    if len(raw) > MAX_PLEX_FEED_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Feed too large")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Send a JSON object.") from exc
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Send a JSON object.")
    # Homeframe set to build the rows itself (Connections → Plex): a publisher's rows
    # and New are noted and not kept (seasons/rows_source.py).
    source = getattr(ctx, "plex_rows", None)
    if name in ("rows", "new") and source is not None and not source.takes_publisher():
        feeds.saw_publisher()
        return {"ok": True, "bytes": 0, "kept": False}
    try:
        size = feeds.put(name, body)
    except ValueError as exc:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(exc)) from exc
    return {"ok": True, "bytes": size}
