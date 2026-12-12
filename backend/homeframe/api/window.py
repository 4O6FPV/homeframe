"""A room's window board, worked out from Home Assistant and published from the admin.

  GET /api/window/templates         the board templates (core/board_templates.py)
  GET /api/window/rooms/{room_id}   the candidates (core/window_plan.py), the current
                                    pick (from the room's window board, if any; with
                                    `?template=` the template's pick instead), the
                                    room's panels and the template its name suggests
  PUT /api/window/rooms/{room_id}   build the board from a pick, publish it through the
                                    same validation and reload path as any board, and
                                    optionally put the room's wall panels on it

Rooms are HA areas (core/rooms.py), so a new area in Home Assistant is a new
room here, and its window is a few taps in the admin rather than a script.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api.dashboards import _live_entity_ids, _validate, publish_dashboard, refuse_grid
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import board_templates
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.window_plan import Candidate, build_config, house_context, plan_room
from homeframe.ha import vehicles
from homeframe.models.dashboard import MAX_TILES, Background, Dashboard, Page, WidgetInstance
from homeframe.models.panel import Room
from homeframe.tv import store as tv_db

log = get_logger(__name__)

router = APIRouter(prefix="/api/window", tags=["window"])


def _has_pets(ctx: AppContext) -> bool:
    """Whether the house has a pet (a People record; chores/service.py moves
    one written into the chores setup before that)."""
    from homeframe.chores.service import chores_of

    try:
        return bool(chores_of(ctx).pets())
    except Exception:  # noqa: BLE001 - the room's tiles do not wait on the chores
        return False


async def _inputs(ctx: AppContext, room_id: str) -> dict[str, Any]:
    room = ctx.panels.get_room(room_id)
    area = ctx.registry.get_area(room_id)
    if room is None and area is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown room")
    name = (area.name if area else None) or room.name
    try:
        raw = await ctx.ha.send_command("get_states")
    except Exception as exc:  # noqa: BLE001 - the plan needs HA; say so
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Home Assistant is not reachable"
        ) from exc
    states = {s["entity_id"]: s for s in raw if isinstance(s, dict) and "entity_id" in s}
    try:
        cameras = [c.name for c in await ctx.frigate.cameras() if c.enabled]
    except Exception:  # noqa: BLE001 - no Frigate is no cameras, not an error
        cameras = []
    try:
        tv_rooms = {row["room"] for row in tv_db.q("select room from tvs")}
    except Exception:  # noqa: BLE001
        tv_rooms = set()
    registry = dict(ctx.registry.snapshot.entities)
    names = ctx.frigate_config.camera_names()
    panel_rooms = {p.room_id for p in ctx.panels.list() if p.room_id}
    plan = plan_room(
        area_id=room_id,
        area_name=name,
        area_entities=ctx.registry.entities_in_area(room_id) if area else [],
        states=states,
        frigate_cameras=cameras,
        tv_rooms=tv_rooms,
        registry=registry,
        panel_rooms=panel_rooms,
        camera_names=names,
        # The room's screens' own relays and readings (#148).
        own_entities=[
            entity
            for panel in ctx.panels.list()
            if (panel.room_id or "") == room_id
            for entity in panel.own_entities
        ],
    )
    if _has_pets(ctx):
        # The house's pets (#157): one "Pets fed" tile, offered once there is
        # a pet, and never picked for anybody.
        pets = Candidate("pets", "pets", "Pets fed", default=False)
        plan["_objects"].append(pets)
        plan["candidates"].append(pets.to_dict())
    return {
        "name": name,
        "plan": plan,
        "context": house_context(
            states,
            cameras,
            registry,
            {a.area_id: a.name for a in ctx.registry.list_areas()},
            camera_names=names,
            sleep_entity=ctx.appearance.get().sleep_entity,
            asleep_states=ctx.appearance.get().asleep_states,
            drowsy_states=ctx.appearance.get().drowsy_states,
            car=vehicles.house_car(ctx.registry),
        ),
    }


def _window_of(dashboard: Dashboard | None) -> dict[str, Any] | None:
    if dashboard is None:
        return None
    for page in dashboard.pages:
        for widget in page.widgets:
            if widget.type == "window":
                return widget.config or {}
    return None


def _room_panels(ctx: AppContext, room_id: str) -> list:
    # Walls and the tablet; a phone is a user, not a panel of a room.
    return [p for p in ctx.panels.list() if (p.room_id or "") == room_id]


def _board_for(ctx: AppContext, room_id: str) -> str:
    """The room's board; before it had one, the window board its panels use;
    else `<room>-window`."""
    room = ctx.panels.get_room(room_id)
    if room is not None and room.board_id:
        return room.board_id
    for panel in _room_panels(ctx, room_id):
        if (
            panel.dashboard_id
            and _window_of(ctx.dashboards.get_published(panel.dashboard_id)) is not None
        ):
            return panel.dashboard_id
    return f"{room_id.replace('_', '')}-window"


def _room_board(ctx: AppContext, room_id: str) -> Dashboard | None:
    """The published board a panel of this room shows now, the settings a new window starts from."""
    for panel in _room_panels(ctx, room_id):
        entry = ctx.presence.choose_for_panel(panel).entry_id
        board = ctx.dashboards.get_published(entry) if entry else None
        if board is not None:
            return board
    return None


def _keep_unmatched(plan: dict[str, Any], current: dict[str, Any] | None) -> None:
    """A tile the current board has and HA's area does not explain (the kitchen's
    blinds are the living room's in HA) stays offered as it is: hand-tuned
    choices are never dropped silently. Keys are the tile's place on the board."""
    if not current:
        return
    for index, tile in enumerate(current.get("tiles") or []):
        if any(_matches(c, tile) for c in plan["candidates"]):
            continue
        kept = Candidate(
            key=f"kept:{index}",
            kind=str(tile.get("kind") or "entity"),
            label=str(tile.get("label") or tile.get("entity") or "Tile"),
            entity=tile.get("entity"),
            entities=list(tile.get("entities") or []),
            camera=tile.get("camera"),
            tv_room=tile.get("tv_room"),
        )
        plan["_objects"].append(kept)
        plan["candidates"].append(kept.to_dict())


def _matches(candidate: dict[str, Any], tile: dict[str, Any]) -> bool:
    """Is this board tile that candidate? Lights by kind (a room has one lights
    tile, whichever light leads it); blinds by their members; cameras by
    camera; everything else by entity."""
    kind = tile.get("kind")
    if candidate["kind"] != kind:
        return False
    if kind == "camera":
        return candidate.get("camera") == tile.get("camera")
    if candidate["key"] == "lights":
        return True
    if candidate["key"] == "blinds":
        return bool(
            set(candidate.get("entities", [])) & set(tile.get("entities") or [tile.get("entity")])
        )
    return candidate.get("entity") == tile.get("entity")


def _pick_from(
    config: dict[str, Any] | None, candidates: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The current board's tiles as candidate keys, in its order (and the labels of
    any it has that no candidate matches); else the defaults."""
    if config and config.get("tiles"):
        picks, unmatched = [], []
        for tile in config["tiles"]:
            match = next(
                (
                    c
                    for c in candidates
                    if _matches(c, tile) and not any(p["key"] == c["key"] for p in picks)
                ),
                None,
            )
            if match:
                picks.append({"key": match["key"], "label": tile.get("label")})
            else:
                unmatched.append(tile.get("label") or tile.get("entity") or tile.get("kind"))
        if picks:
            return picks, unmatched
    defaults = [
        {"key": c["key"], "label": c["label"]} for c in candidates if c.get("default", True)
    ]
    return defaults[:MAX_TILES], []


@router.get("/templates")
def list_templates(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict:
    """The starting points a room's window can be made from: the built-in ones,
    then the ones installed from shared files (packages/store.py)."""
    from homeframe.packages.store import installed_of

    return {
        "templates": [template.public() for template in board_templates.TEMPLATES]
        + [template.public() for template in installed_of(ctx).templates()]
    }


def _template(ctx: AppContext, template_id: str | None) -> board_templates.BoardTemplate | None:
    if not template_id:
        return None
    from homeframe.packages.store import installed_of

    template = board_templates.get(template_id) or installed_of(ctx).template(template_id)
    if template is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"No board template {template_id!r}"
        )
    return template


def _template_pick(template: board_templates.BoardTemplate, plan: dict[str, Any]) -> dict[str, Any]:
    chosen = board_templates.pick(template, plan["candidates"], plan["scenes"])
    # A room with none of the template's scene words keeps the planner's own.
    return {"tiles": chosen["tiles"], "scenes": chosen["scenes"] or plan["default_scenes"]}


@router.get("/rooms/{room_id}")
async def get_room_window(
    room_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    template: str | None = None,
) -> dict:
    chosen = _template(ctx, template)
    inputs = await _inputs(ctx, room_id)
    plan = inputs["plan"]
    board_id = _board_for(ctx, room_id)
    current = _window_of(ctx.dashboards.get_published(board_id))
    _keep_unmatched(plan, current)
    picks, unmatched = _pick_from(current, plan["candidates"])
    scenes = (
        [s["entity"] for s in (current or {}).get("scenes", [])]
        if current
        else plan["default_scenes"]
    )
    if chosen is not None:
        from_template = _template_pick(chosen, plan)
        picks, scenes, unmatched = from_template["tiles"], from_template["scenes"], []
    return {
        "room": {"id": room_id, "name": inputs["name"]},
        "board_id": board_id,
        "exists": current is not None,
        "candidates": plan["candidates"],
        "scenes": plan["scenes"],
        "pick": {"tiles": picks, "scenes": scenes},
        "template": chosen.id if chosen else None,
        # The job the board was last given (board_templates.apply_settings), if any.
        "job": (current or {}).get("job"),
        # What the room's name suggests, for the admin to offer first.
        "suggested_template": board_templates.suggest(inputs["name"], room_id),
        # On the board now and matched by nothing HA offers: publishing drops them.
        "unmatched": unmatched,
        "panels": [
            {
                "id": p.id,
                "name": p.name,
                "dashboard_id": p.dashboard_id,
                # What it shows and why, by the one rule (rules/presence.py).
                "board": (choice := ctx.presence.choose_for_panel(p)).entry_id,
                "reason": choice.reason(),
            }
            for p in _room_panels(ctx, room_id)
        ],
    }


class TilePick(BaseModel):
    key: str = Field(max_length=200)
    label: str | None = Field(default=None, max_length=64)


class WindowPick(BaseModel):
    tiles: list[TilePick] = Field(default_factory=list, max_length=MAX_TILES)
    scenes: list[str] = Field(default_factory=list, max_length=12)
    assign: bool = False
    # A board template (core/board_templates.py): its window settings are
    # applied, and with no tiles given its pick is used.
    template: str | None = Field(default=None, max_length=32)


@router.put("/rooms/{room_id}")
async def put_room_window(
    room_id: str,
    body: WindowPick,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    chosen = _template(ctx, body.template)
    inputs = await _inputs(ctx, room_id)
    plan = inputs["plan"]
    board_id = _board_for(ctx, room_id)
    if chosen is not None and not body.tiles:
        from_template = _template_pick(chosen, plan)
        body = body.model_copy(
            update={
                "tiles": [TilePick(**tile) for tile in from_template["tiles"]],
                "scenes": from_template["scenes"],
            }
        )
    dashboard, config = await compose_board(
        ctx, room_id, inputs, board_id=board_id, tiles=body.tiles, scenes=body.scenes, chosen=chosen
    )
    dashboard = _arranged_as(chosen, dashboard, config, body.tiles)
    ctx.dashboards.save_draft(dashboard)
    published = await publish_dashboard(board_id, ctx=ctx, _admin=admin, force=False)
    if any(tile.get("kind") == "pets" for tile in config["tiles"]):
        # Putting the Pets fed tile on a board is turning the feature on (#157):
        # a house whose pets were set up under Chores never added one under People.
        from homeframe.features.gates import switch_on_use

        switch_on_use(ctx, "pets_fed")
    assigned = []
    if body.assign:
        # The board becomes the room's, and the room's screens follow it: a
        # screen's own pick is cleared rather than set, so the next window
        # publish or a new screen in the room needs nothing more.
        room = ctx.panels.get_room(room_id) or Room(id=room_id, name=inputs["name"])
        if room.board_id != board_id:
            ctx.panels.save_room(room.model_copy(update={"board_id": board_id}))
        for panel in _room_panels(ctx, room_id):
            if panel.dashboard_id:
                ctx.panels.update(panel.id, {"dashboard_id": None})
            resolved = ctx.presence.resolve(board_id)
            if ctx.presence.currently_shown().get(panel.id) != resolved:
                ctx.presence.note_shown(panel.id, resolved)
                ctx.directives.reassign(panel.id, resolved)
                assigned.append(panel.id)
    ctx.audit.record(
        actor=admin.id,
        action="window.publish",
        target=board_id,
        detail={
            "room": room_id,
            "tiles": len(config["tiles"]),
            "assigned": assigned,
            "template": chosen.id if chosen else None,
        },
        request=request,
    )
    log.info("window_published", room=room_id, board=board_id, assigned=assigned)
    return {
        "ok": True,
        "board_id": board_id,
        "version": published["version"],
        "panels_reloaded": published.get("panels_reloaded"),
        "assigned": assigned,
        "warnings": published.get("warnings", []),
    }



def _arranged_as(
    chosen: board_templates.BoardTemplate | None,
    dashboard: Dashboard,
    config: dict[str, Any],
    picks: list[TilePick],
) -> Dashboard:
    """The board with the arrangement of the shared board it was made from
    (#200), on the room's own tiles. A board the household arranged already
    keeps its own: a template is where a room starts, it never undoes work."""
    if chosen is None or not chosen.arrange or dashboard.arrange is not None:
        return dashboard
    if len(config.get("tiles") or []) != len(picks):
        return dashboard
    from homeframe.packages import arrangement

    role_of = arrangement.roles_by_kind(
        list(zip(chosen.roles, chosen.tiles, strict=False)),
        [pick.key for pick in picks],
        board_templates.KIND_ALIASES,
    )
    arranged = arrangement.adopt(chosen.arrange, config["tiles"], role_of)
    return dashboard if arranged is None else dashboard.model_copy(update={"arrange": arranged})


async def compose_board(
    ctx: AppContext,
    room_id: str,
    inputs: dict[str, Any],
    *,
    board_id: str,
    tiles: list[TilePick],
    scenes: list[str],
    chosen: board_templates.BoardTemplate | None,
    name: str | None = None,
) -> tuple[Dashboard, dict[str, Any]]:
    """The room's window board from a pick, checked and not yet saved: the
    room's own window (put_room_window), and a board installed from a shared
    file beside it (api/packages.py), are the same build."""
    plan = inputs["plan"]
    # The draft first: it is the newest word on the board's other settings, and
    # starting from the published copy threw unpublished edits away.
    previous = ctx.dashboards.get_draft(board_id) or ctx.dashboards.get_published(board_id)
    keep = _window_of(previous)
    _keep_unmatched(plan, keep)
    # A pick that is a tile the board already has keeps that tile's own make-up
    # (its hand-chosen member lights, its camera): the generator proposes, it
    # does not overwrite. Re-publishing the office replaced its three lamps with
    # every light in the area, the presence sensor's LED among them.
    current_tiles = (keep or {}).get("tiles") or []
    for candidate in plan["_objects"]:
        tile = next((t for t in current_tiles if _matches(candidate.to_dict(), t)), None)
        if tile:
            candidate.entity = tile.get("entity") or candidate.entity
            candidate.entities = list(tile.get("entities") or candidate.entities)
            candidate.camera = tile.get("camera") or candidate.camera
            candidate.tv_room = tile.get("tv_room") or candidate.tv_room
    scenes_by_id = {s["entity"]: s for s in plan["scenes"]}
    # When it is night here (a bedroom: from drowsy on): the template chosen, else the one
    # the room's name suggests ("Bedroom", "Primary suite").
    template = chosen or board_templates.get(board_templates.suggest(inputs["name"], room_id))
    config = build_config(
        candidates=plan["_objects"],
        picks=[p.model_dump() for p in tiles],
        scenes=[scenes_by_id[s] for s in scenes if s in scenes_by_id],
        context=inputs["context"],
        keep=keep,
        night_states=template.night_states if template else None,
    )
    if chosen is not None:
        config = board_templates.apply_settings(chosen, config)
    if keep and "calendars" in keep:
        config["calendars"] = keep["calendars"]
    background = (
        previous.background
        if previous and previous.background.kind == "album"
        else Background(kind="album", value=_household_albums())
    )
    # The generator owns the window page and nothing else. Built from scratch, a
    # republish wiped the board's idle screen (weather, calendars, people, the
    # bedroom's night buttons), its night phase, speakers, theme and light sensor
    # (2026-10-28). So the board starts from what it was, or for a new one from
    # the board the room's panels are on now.
    base = previous or _room_board(ctx, room_id)
    settings = (
        base.model_dump(exclude={"id", "name", "pages", "background", "version", "revision",
                                 "updated_at"})
        if base
        else {"profile_id": _profile_for(ctx, room_id)}
    )
    dashboard = Dashboard(
        **settings,
        id=board_id,
        name=name or f"{inputs['name']} (window)",
        background=background,
        pages=[
            Page(
                id="home",
                name="Home",
                layout="grid",
                grid_columns=1,
                grid_rows=1,
                widgets=[
                    WidgetInstance(id="window", type="window", x=0, y=0, w=1, h=1, config=config)
                ],
            )
        ],
    )
    # Checked before it replaces anything: a refused publish must leave the
    # draft somebody was working on where it was.
    refuse_grid(dashboard)
    validation = _validate(ctx, board_id, dashboard, await _live_entity_ids(ctx))
    if not validation.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "This window has errors; fix them before publishing",
                "issues": [issue.model_dump() for issue in validation.issues],
            },
        )
    return dashboard, config

def _profile_for(ctx: AppContext, room_id: str) -> str:
    for panel in _room_panels(ctx, room_id):
        entry = ctx.presence.choose_for_panel(panel).entry_id
        board = ctx.dashboards.get_published(entry) if entry else None
        if board is not None:
            return board.profile_id
    profiles = ctx.profiles.list()
    if not profiles:
        raise HTTPException(status.HTTP_409_CONFLICT, "No device profile exists")
    return profiles[0].id


def _household_albums() -> str:
    """The household's own albums (uploads, Immich): the built-in set is the TVs'
    abstract gradients, which on a panel read as a blank blue screen."""
    try:
        rows = tv_db.q("select id from albums where kind != 'bundled' order by created")
    except Exception:  # noqa: BLE001
        rows = []
    return ",".join(r["id"] for r in rows) or "bundled"
