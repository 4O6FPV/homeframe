"""Starter boards: a sensible first board for a room, from what Home Assistant knows.

A new screen in a room with no board came up blank, or the admin had to pick
tiles before anything showed. Here a room (an HA area) gets the board its kind
of room wants, made through the window path every board takes
(api/window.py `compose_board`, then the ordinary publish), so a starter board
is an ordinary window board the household can change like any other:

  - its tiles are the room's own (lights and their scenes, blinds, the
    thermostat, the room's speaker or TV, its camera), picked by the board
    template the room's name suggests (core/board_templates.py);
  - every window carries the house: the weather, the next events, who is
    home, the doors;
  - the doors are shown, never commanded: `locks.read_only`, which the server
    enforces (models/dashboard.py `control_scope`), and no garage door tile;
  - and the room's kind adds its own: a kitchen leads with timers and keeps
    recipes when Mealie is connected; a bedroom is the bedside clock with the
    next alarm, deep red at night; a living room turns into what is playing,
    with Watch in its menu.

**Never over a board somebody made or changed.** The ledger keeps, for every
board made here, the draft revision and the published version it was left at.
A board without an entry is the household's own; a board whose draft or
published copy has moved since is edited. Neither is ever replaced: making a
starter board again is allowed only while it is exactly as it was made, so
asking twice is harmless (idempotent) and an existing install's boards are
never touched (tests/integration/test_starter_boards.py proves both).

The house board (`house-window`) is the same for a screen in no room.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Literal

from homeframe.core import board_templates
from homeframe.core.errors import Conflict, NotFound
from homeframe.core.logging import get_logger
from homeframe.core.window_plan import VEHICLE_PLATFORMS, Candidate, house_context
from homeframe.models.dashboard import utcnow_iso
from homeframe.models.panel import Room
from homeframe.storage.json_store import RecordNotFound, StorageError

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext
    from homeframe.models.dashboard import Dashboard

log = get_logger(__name__)

LEDGER_COLLECTION = "starter_boards"
#: The house's scope: not a room id (room ids never hold a colon), so a room
#: called "house" stays a room.
HOUSE = ":house"
HOUSE_BOARD = "house-window"

Choice = Literal["starter", "blank"]
State = Literal["none", "starter", "edited", "own"]

#: Words that make a room an office (board_templates.suggest leaves offices to
#: the household; a starter needs a kind for every room it can name).
_OFFICE = ("office", "study", "workroom")


def room_kind(name: str, room_id: str = "") -> str | None:
    """The kind of room its name says: a board template's id, or None."""
    found = board_templates.suggest(name, room_id)
    if found:
        return found
    text = f"{name} {room_id}".lower().replace("_", " ").replace("-", " ")
    if any(re.search(rf"\b{word}", text) for word in _OFFICE):
        return "office"
    return None


# --- the ledger ---------------------------------------------------------------


def _ledger(ctx: AppContext) -> Any:
    return ctx.store.collection(LEDGER_COLLECTION, current_version=1)


def entry(ctx: AppContext, board_id: str) -> dict[str, Any] | None:
    try:
        return dict(_ledger(ctx).get(board_id))
    except (RecordNotFound, StorageError):
        return None


def state_of(ctx: AppContext, board_id: str | None) -> State:
    """none: no such board; starter: made here and untouched since; edited: made
    here and changed since; own: the household's own board."""
    if not board_id or not ctx.dashboards.exists(board_id):
        return "none"
    made = entry(ctx, board_id)
    if made is None:
        return "own"
    draft = ctx.dashboards.get_draft(board_id)
    published = ctx.dashboards.get_published(board_id)
    if draft is None or published is None or _fingerprint(published) != made.get("fingerprint"):
        return "edited"
    # Arranged since (#121): saved and published again, so the counters moved,
    # but the board is what was made under its arrangement. It stays a starter,
    # and bringing it up to date keeps the arrangement (compose_board carries
    # the board's own settings, `arrange` with them).
    if draft.revision != made.get("draft_revision") and _fingerprint(draft) != made.get(
        "fingerprint"
    ):
        return "edited"
    if published.version != made.get("published_version") and not _arranged(published):
        return "edited"
    return "starter"


def _arranged(board: Any) -> bool:
    return getattr(board, "arrange", None) is not None


def _fingerprint(board: Any) -> str:
    """What the board is, not how many times it was saved: a board deleted and
    made again by hand to the same counters is not the starter that was made.
    Its arrangement (#121) is not what it is: a layer on top, kept when the
    starter is made again."""
    import hashlib
    import json

    body = board.model_dump(mode="json", exclude={"version", "revision", "updated_at", "arrange"})
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _remember(
    ctx: AppContext,
    board_id: str,
    scope: str,
    choice: Choice,
    kind: str | None,
    *,
    accepted: bool,
) -> None:
    draft = ctx.dashboards.get_draft(board_id)
    published = ctx.dashboards.get_published(board_id)
    _ledger(ctx).put(
        board_id,
        {
            "id": board_id,
            "scope": scope,
            "choice": choice,
            "kind": kind,
            # Not `revision`: the collection keeps its own under that name.
            "draft_revision": draft.revision if draft else None,
            "published_version": published.version if published else None,
            "fingerprint": _fingerprint(published) if published else None,
            "made_at": utcnow_iso(),
            "accepted": accepted,
        },
    )


# --- what goes on it ------------------------------------------------------------


def _configured(ctx: AppContext, record: str) -> bool:
    from homeframe.features import detect

    try:
        return bool(detect.service_record(detect.Probe(ctx=ctx), {"record": record}))
    except Exception:  # noqa: BLE001 - unknown is not configured
        return False


_DOOR_CLASSES = ("garage", "gate", "door")


def _a_door(entity_id: str, states: dict[str, Any], registry: dict[str, Any]) -> bool:
    """A cover that is a door (a garage, a gate, a door), by its class wherever HA
    keeps it, or a garage by its name: never a button on a starter board."""
    if not entity_id.startswith("cover."):
        return False
    info = registry.get(entity_id)
    cls = (getattr(info, "device_class", None) if info else None) or (
        (states.get(entity_id) or {}).get("attributes") or {}
    ).get("device_class")
    return cls in _DOOR_CLASSES or (not cls and "garage" in entity_id)


def _starter_pick(
    template: board_templates.BoardTemplate | None,
    plan: dict[str, Any],
    doors: set[str] = frozenset(),  # type: ignore[assignment]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The tiles and scenes: the template's pick, else the planner's defaults;
    never a door (a garage door, a gate, a lock: status on a starter board, never
    a button). A tile with a door among its covers (a garage HA files as a blind)
    is left out whole."""
    if template is not None:
        chosen = board_templates.pick(template, plan["candidates"], plan["scenes"])
        tiles, scenes = chosen["tiles"], chosen["scenes"] or plan["default_scenes"]
    else:
        tiles = [
            {"key": c["key"], "label": c["label"]}
            for c in plan["candidates"]
            if c.get("default", True)
        ]
        scenes = plan["default_scenes"]
    by_key = {c["key"]: c for c in plan["candidates"]}

    def has_door(key: str) -> bool:
        c = by_key.get(key) or {}
        return bool({c.get("entity"), *(c.get("entities") or [])} & doors)

    tiles = [
        t
        for t in tiles
        if not str(t["key"]).startswith(("garage:", "kept:")) and not has_door(t["key"])
    ]
    return tiles[: board_templates.MAX_TILES], scenes[: board_templates.MAX_SCENES]


def _extras(ctx: AppContext, kind: str | None, config: dict[str, Any]) -> dict[str, Any]:
    """The room's kind's own settings, over the window's, and the doors read-only."""
    out = dict(config)
    locks = dict(out.get("locks") or {})
    locks["read_only"] = True
    out["locks"] = locks
    if kind == "kitchen" and not _configured(ctx, "mealie"):
        hidden = set(out.get("menu_hide") or [])
        out["menu_hide"] = sorted(hidden | {"recipes", "meals"})
    if kind == "bedroom":
        # The bedside clock: the time large, this screen's next alarm, deep red at night.
        out["face"] = "bedside"
        out["rest"] = "dark"
    if kind == "living":
        tiles = out.get("tiles") or []
        player = next((t for t in tiles if t.get("kind") == "media" and not t.get("tv_room")), None)
        tv = next((t for t in tiles if t.get("kind") == "media" and t.get("tv_room")), None)
        lead = player or tv or next((t for t in tiles if t.get("kind") == "media"), None)
        if lead and lead.get("entity"):
            media: dict[str, Any] = {"entity": lead["entity"]}
            if tv and tv.get("tv_room"):
                media["tv_room"] = tv["tv_room"]
            out["media"] = media
    return out


def _notes(
    kind: str | None,
    config: dict[str, Any],
    plan: dict[str, Any],
    doors: set[str] = frozenset(),  # type: ignore[assignment]
) -> list[str]:
    """What the board does beyond its tiles, as ids the admin words (admin/starter.json
    `admin.starter.note.*`)."""
    notes: list[str] = []
    tiles = config.get("tiles") or []
    if any(t.get("kind") == "timer" for t in tiles):
        notes.append("timers")
    if kind == "kitchen":
        notes.append("recipes_off" if "recipes" in (config.get("menu_hide") or []) else "recipes")
    if config.get("glance") == "full":
        notes.append("calendar_full")
    if config.get("face") == "bedside":
        notes.append("bedside")
    if config.get("night") or config.get("face") == "bedside":
        notes.append("night")
    if config.get("media"):
        notes.append("media_mode")
    if kind == "living":
        notes.append("watch")
    if (config.get("locks") or {}).get("entities"):
        notes.append("doors_status")
    if doors or any(str(c["key"]).startswith("garage:") for c in plan["candidates"]):
        notes.append("garage_not_added")
    return notes


def _house_facts(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "weather": bool((config.get("weather") or {}).get("entity")),
        "calendars": len(config.get("calendars") or []),
        "people": len((config.get("people") or {}).get("entities") or []),
        "doors": len((config.get("locks") or {}).get("entities") or []),
        "cameras": len(config.get("cameras") or []),
    }


# --- the house's inputs -----------------------------------------------------------


async def _house_inputs(ctx: AppContext) -> dict[str, Any]:
    """The window inputs for a screen in no room: the house's thermostat and
    its cameras as tiles (the first camera on), the house context as for any room."""
    from fastapi import HTTPException, status

    from homeframe.ha import vehicles

    try:
        raw = await ctx.ha.send_command("get_states")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Home Assistant is not reachable"
        ) from exc
    states = {s["entity_id"]: s for s in raw if isinstance(s, dict) and "entity_id" in s}
    try:
        cameras = [c.name for c in await ctx.frigate.cameras() if c.enabled]
    except Exception:  # noqa: BLE001
        cameras = []
    registry = dict(ctx.registry.snapshot.entities)
    names = ctx.frigate_config.camera_names()
    from homeframe.frigate.config import camera_label

    candidates: list[Candidate] = []
    climates = sorted(
        k
        for k, v in states.items()
        if k.startswith("climate.")
        and not (registry.get(k) and registry[k].platform in VEHICLE_PLATFORMS)
        and (v or {}).get("state") not in ("unavailable", "unknown")
    )
    for index, k in enumerate(climates):
        candidates.append(
            Candidate(f"climate:{k}", "climate", "Heat", entity=k, default=index == 0)
        )
    for index, cam in enumerate(cameras):
        candidates.append(
            Candidate(
                f"camera:{cam}", "camera", camera_label(cam, names), camera=cam, default=index == 0
            )
        )
    look = ctx.appearance.get()
    return {
        "name": "Home",
        "plan": {
            "candidates": [c.to_dict() for c in candidates],
            "_objects": candidates,
            "scenes": [],
            "default_scenes": [],
        },
        "context": house_context(
            states,
            cameras,
            registry,
            {a.area_id: a.name for a in ctx.registry.list_areas()},
            camera_names=names,
            sleep_entity=look.sleep_entity,
            asleep_states=look.asleep_states,
            drowsy_states=look.drowsy_states,
            car=vehicles.house_car(ctx.registry),
        ),
    }


# --- preview and make ---------------------------------------------------------------


async def _build(
    ctx: AppContext, scope: str, choice: Choice
) -> tuple[Dashboard, dict[str, Any], dict[str, Any]]:
    """The board a starter would publish (checked, not saved), its config and the
    facts the admin shows."""
    from homeframe.api import window

    if scope == HOUSE:
        inputs = await _house_inputs(ctx)
        board_id, kind, template = HOUSE_BOARD, None, None
        name = "House board"
    else:
        inputs = await window._inputs(ctx, scope)
        kind = room_kind(inputs["name"], scope)
        template = board_templates.get(kind)
        board_id = window._board_for(ctx, scope)
        name = None
    plan = inputs["plan"]
    doors = await _doors(ctx, plan)
    if choice == "starter":
        _strip_doors(plan, doors)
    tiles, scenes = ([], []) if choice == "blank" else _starter_pick(template, plan, doors)
    if scenes:
        scenes = await _safe_scenes(ctx, scenes)
    dashboard, config = await window.compose_board(
        ctx,
        scope,
        inputs,
        board_id=board_id,
        tiles=[window.TilePick(**t) for t in tiles],
        scenes=scenes,
        chosen=template if choice == "starter" else None,
        name=name,
    )
    if scope == HOUSE and choice == "starter":
        config = {**config, "rest": "photo", "glance": "full"}
    config = _extras(ctx, kind if choice == "starter" else None, config)
    dashboard.pages[0].widgets[0].config = config
    facts = {
        "scope": "house" if scope == HOUSE else "room",
        "room": None if scope == HOUSE else {"id": scope, "name": inputs["name"]},
        "board_id": board_id,
        "kind": kind,
        "template": template.id if template else None,
        "tiles": [{"kind": t.get("kind"), "label": t.get("label")} for t in config["tiles"]],
        "scenes": [s.get("label") for s in config.get("scenes") or []],
        "notes": _notes(kind if choice == "starter" else None, config, plan, doors),
        "house": _house_facts(config),
    }
    if choice == "starter" and scope != HOUSE and not config["tiles"]:
        # Nothing of the room's own to put on it: Home Assistant has nothing in
        # this area yet. Say where its buttons come from.
        facts["notes"].insert(0, "room_empty")
    return dashboard, config, facts


async def _doors(ctx: AppContext, plan: dict[str, Any]) -> set[str]:
    """The covers among the room's candidates that are doors (`_a_door`)."""
    covers = {
        e
        for c in plan["candidates"]
        for e in [c.get("entity"), *(c.get("entities") or [])]
        if isinstance(e, str) and e.startswith("cover.")
    }
    if not covers:
        return set()
    try:
        raw = await ctx.ha.send_command("get_states")
    except Exception:  # noqa: BLE001 - no states: every cover counts as a door
        return covers
    states = {s["entity_id"]: s for s in raw if isinstance(s, dict) and "entity_id" in s}
    registry = dict(ctx.registry.snapshot.entities)
    return {e for e in covers if _a_door(e, states, registry)}


#: Domains a starter board's scene or script must never reach: a scene that
#: unlocks the door, opens the garage or disarms the alarm is a lock button by
#: another name.
_GUARDED_DOMAINS = ("lock", "alarm_control_panel")
#: Integrations whose scenes only ever set lights, and which do not list their
#: members in the scene's state (a Hue scene names its room, not its lights).
_LIGHT_SCENE_PLATFORMS = frozenset({"hue", "lifx", "nanoleaf", "wled"})


def _scene_is_safe(entity_id: str, states: dict[str, Any], registry: dict[str, Any]) -> bool:
    """A scene (or script) a starter board may offer: it names what it sets and
    none of that is a lock, an alarm panel, a door (garage, gate, door), or a
    scene, script or automation that could reach one; or it comes from an
    integration whose scenes only set lights. Anything else, left out: when in
    doubt, a starter board does without it."""
    domain = entity_id.split(".", 1)[0]
    if domain != "scene":
        # A script's steps are not in its state, and a starter board needs no
        # script: left out (the household adds one under Tiles & scenes).
        return False
    attrs = (states.get(entity_id) or {}).get("attributes") or {}
    members = attrs.get("entity_id")
    if isinstance(members, list) and members:
        for member in members:
            if not isinstance(member, str):
                return False
            member_domain = member.split(".", 1)[0]
            if member_domain in _GUARDED_DOMAINS or member_domain in (
                "scene",
                "script",
                "automation",
            ):
                return False
            if member_domain == "cover" and _a_door(member, states, registry):
                return False
        return True
    info = registry.get(entity_id)
    return bool(info and getattr(info, "platform", None) in _LIGHT_SCENE_PLATFORMS)


async def _safe_scenes(ctx: AppContext, scenes: list[str]) -> list[str]:
    try:
        raw = await ctx.ha.send_command("get_states")
    except Exception:  # noqa: BLE001 - nothing to check them against: none
        return []
    states = {s["entity_id"]: s for s in raw if isinstance(s, dict) and "entity_id" in s}
    registry = dict(ctx.registry.snapshot.entities)
    return [s for s in scenes if _scene_is_safe(s, states, registry)]


def _strip_doors(plan: dict[str, Any], doors: set[str]) -> None:
    """Doors out of the room's tiles: a blinds tile keeps its blinds and loses the
    garage HA filed with them; a tile that was only doors goes."""
    if not doors:
        return
    kept = []
    for c in plan["_objects"]:
        members = [e for e in c.entities if e not in doors]
        if c.entity in doors or len(members) != len(c.entities):
            if not members:
                continue
            c.entities = members
            c.entity = members[0] if c.entity in doors else c.entity
        kept.append(c)
    plan["_objects"] = kept
    plan["candidates"] = [c.to_dict() for c in kept]


def _scope_board(ctx: AppContext, scope: str) -> str | None:
    """The board a starter for this scope would be written to: the one that is
    judged (own, edited, starter), never only the room's own `board_id` (a room
    whose screens show a window board of their own, or whose `<room>-window`
    was never made the room's, has one too)."""
    from homeframe.api import window

    if scope == HOUSE:
        return HOUSE_BOARD
    room = ctx.panels.get_room(scope)
    if room is None and ctx.registry.get_area(scope) is None:
        raise NotFound("Unknown room")
    return window._board_for(ctx, scope)


async def preview(ctx: AppContext, scope: str, choice: Choice = "starter") -> dict[str, Any]:
    """What a starter board for this room (or the house) would be, and whether
    one may be made: never over a board somebody made or changed."""
    current = _scope_board(ctx, scope)
    state = state_of(ctx, current)
    _dashboard, _config, facts = await _build(ctx, scope, choice)
    made = entry(ctx, current) if current else None
    return {
        **facts,
        "state": state,
        "current_board": current if state != "none" else None,
        "choice": (made or {}).get("choice"),
        "accepted": bool((made or {}).get("accepted")),
        "can_make": state in ("none", "starter"),
    }


async def make(
    ctx: AppContext,
    scope: str,
    choice: Choice,
    *,
    admin: Any,
    request: Any = None,
    assign: bool = True,
    accepted: bool = True,
) -> dict[str, Any]:
    """Make (or make again, while untouched) the room's starter or blank board,
    publish it and make it the room's. Refused over the household's own board."""
    from homeframe.api.dashboards import publish_dashboard

    current = _scope_board(ctx, scope)
    state = state_of(ctx, current)
    if state in ("own", "edited"):
        raise Conflict(
            "This room's board was made or changed by someone here, so it is kept as it is. "
            "Change it under Rooms → Tiles & scenes."
        )
    dashboard, config, facts = await _build(ctx, scope, choice)
    board_id = dashboard.id
    made_before = entry(ctx, board_id) if state == "starter" else None
    published_now = ctx.dashboards.get_published(board_id) if made_before else None
    if (
        made_before is not None
        and published_now is not None
        and made_before.get("choice") == choice
        and published_now.pages[0].widgets[0].config == config
    ):
        # Asked again for the same board: nothing to publish (idempotent).
        if accepted and not made_before.get("accepted"):
            _ledger(ctx).put(board_id, {**made_before, "accepted": True})
        assigned = (
            _assign_room(ctx, scope, facts["room"]["name"], board_id)
            if assign and scope != HOUSE
            else []
        )
        return {
            **facts,
            "ok": True,
            "state": "starter",
            "choice": choice,
            "version": published_now.version,
            "assigned": assigned,
            "unchanged": True,
            "tiles_count": len(config["tiles"]),
        }
    ctx.dashboards.save_draft(dashboard)
    published = await publish_dashboard(board_id, ctx=ctx, _admin=admin, force=False)
    assigned: list[str] = []
    if assign and scope != HOUSE:
        assigned = _assign_room(ctx, scope, facts["room"]["name"], board_id)
    _remember(ctx, board_id, scope, choice, facts["kind"], accepted=accepted)
    ctx.audit.record(
        actor=getattr(admin, "id", "system"),
        action="starter.board",
        target=board_id,
        detail={"scope": scope, "choice": choice, "kind": facts["kind"], "assigned": assigned},
        request=request,
    )
    log.info("starter_board", scope=scope, board=board_id, choice=choice, assigned=assigned)
    return {
        **facts,
        "ok": True,
        "state": "starter",
        "choice": choice,
        "version": published["version"],
        "assigned": assigned,
        "tiles_count": len(config["tiles"]),
    }


def _assign_room(ctx: AppContext, room_id: str, name: str, board_id: str) -> list[str]:
    """The board becomes the room's, and the room's screens without one of their
    own follow it (api/window.py put_room_window, the same rule)."""
    room = ctx.panels.get_room(room_id) or Room(id=room_id, name=name)
    if room.board_id != board_id:
        ctx.panels.save_room(room.model_copy(update={"board_id": board_id}))
    moved = []
    for panel in ctx.panels.list():
        if (panel.room_id or "") != room_id or panel.dashboard_id:
            continue
        resolved = ctx.presence.resolve(board_id)
        if ctx.presence.currently_shown().get(panel.id) != resolved:
            ctx.presence.note_shown(panel.id, resolved)
            ctx.directives.reassign(panel.id, resolved)
            moved.append(panel.id)
    return moved


async def ensure_for_panel(
    ctx: AppContext, panel_id: str, *, admin: Any, request: Any = None, house: bool = False
) -> dict[str, Any] | None:
    """A screen just adopted that would show nothing: its room's starter board
    (or, with `house`, the house board for a screen in no room). Nothing when it
    already has a board, when Home Assistant is not connected, or when the
    board cannot be made; a failure never fails the adoption."""
    panel = ctx.panels.get(panel_id)
    # Without Home Assistant (standalone) the board is the house's own sources:
    # calendars, weather and lists (standalone/hub.py answers get_states). A
    # house that has not answered yet ("Set up later") gets none: the board
    # made now would be pinned, and Home Assistant's would never follow.
    if panel is None or not (ctx.ha.is_connected or ctx.mode() == "standalone"):
        return None
    if ctx.presence.choose_for_panel(panel).board_id:
        return None
    try:
        if panel.room_id:
            if ctx.panels.get_room(panel.room_id) is None:
                return None
            return await make(
                ctx, panel.room_id, "starter", admin=admin, request=request, accepted=False
            )
        if not house:
            return None
        if state_of(ctx, HOUSE_BOARD) in ("own", "edited"):
            made = {"board_id": HOUSE_BOARD, "scope": "house", "state": state_of(ctx, HOUSE_BOARD)}
        else:
            made = await make(ctx, HOUSE, "starter", admin=admin, request=request, accepted=False)
        if ctx.dashboards.get_published(HOUSE_BOARD) is None:
            return None
        ctx.panels.update(panel_id, {"dashboard_id": HOUSE_BOARD})
        resolved = ctx.presence.resolve(HOUSE_BOARD)
        ctx.presence.note_shown(panel_id, resolved)
        ctx.directives.reassign(panel_id, resolved)
        return made
    except Exception as exc:  # noqa: BLE001 - the screen is adopted either way
        log.warning("starter_board_failed", panel=panel_id, error=str(exc)[:200])
        return None
