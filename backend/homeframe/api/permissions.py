"""Who may do what, for the admin (docs/PERMISSIONS.md). Admin only.

  GET /api/permissions    the record, the catalogs, the screens, people and
                          rooms to assign, and the last refusals
  PUT /api/permissions    save the record (refused when another admin saved
                          since this copy was read: 409; refused when a newly
                          approved scene or script touches a lock: 422, #65).
                          `overrides` allows or denies one person one kind
                          of thing over their profile (#150): 422 for anything
                          but the catalog's `override_capabilities`
  POST /api/permissions/matrix
                          who can do what (#126) for an unsaved copy of the
                          record: the page's preview of a change
  POST /api/permissions/grants
                          give a person or a screen something until a time
                          (#126); a lock, the alarm or a garage door answers
                          428 with a `confirm` token first, and is given only
                          when the same request comes back with it
  DELETE /api/permissions/grants/{id}
                          end a grant now

The answer's `scenes` is each approved scene's and script's last check against
Home Assistant (permissions/scenes.py): `ok`, and `why`, `touches` and `via`
when it is refused.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import ValidationError

from homeframe.api.people import list_people
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.person import person_id_for
from homeframe.permissions.grants import CAPABILITIES as GRANT_CAPABILITIES
from homeframe.permissions.grants import Grant, GrantRefused
from homeframe.permissions.matrix import CAPABILITIES as MATRIX_CAPABILITIES
from homeframe.permissions.model import (
    PermissionsConfig,
    kinds_catalog,
    overrides_catalog,
    profiles_catalog,
    voice_catalog,
)
from homeframe.permissions.policy import is_sensitive
from homeframe.permissions.service import OVERRIDE, VISITORS, Conflict

log = get_logger(__name__)

router = APIRouter(prefix="/api/permissions", tags=["permissions"])


def _screens(ctx: AppContext) -> list[dict[str, Any]]:
    """Every screen a profile can be given: the walls and tablets, the TVs, and
    the visitors on the Wi-Fi (the guest board)."""
    out: list[dict[str, Any]] = []
    for panel in sorted(ctx.panels.list(), key=lambda p: p.name.casefold()):
        board = None
        try:
            board = ctx.presence.choose_for_panel(panel).entry_id
        except Exception:  # noqa: BLE001 - a screen with no board is still a screen
            board = panel.dashboard_id
        out.append({"key": f"panel:{panel.id}", "name": panel.name, "kind": "panel",
                    "room": panel.room_id, "board_id": board})
    try:
        from homeframe.tv import tvs

        for tv in tvs.listing():
            out.append({"key": f"tv:{tv['id']}", "name": tv.get("name") or tv["id"],
                        "kind": "tv", "room": tv.get("room"), "board_id": None})
    except Exception:  # noqa: BLE001 - no TVs is no TVs
        log.debug("permissions_no_tvs")
    guest_board = ctx.access.get().guest_dashboard_id
    out.append({"key": VISITORS, "name": "Visitors on your Wi-Fi", "kind": "visitors",
                "room": None, "board_id": guest_board})
    return out


def _rooms(ctx: AppContext) -> list[dict[str, str]]:
    return [{"id": room.id, "name": room.name}
            for room in sorted(ctx.panels.list_rooms(), key=lambda r: r.name.casefold())]


def _people(ctx: AppContext) -> list[dict[str, Any]]:
    try:
        people = list_people(ctx)["people"]
    except Exception:  # noqa: BLE001 - without Home Assistant, the stored people
        people = [{"id": p.id, "name": p.display_name or p.entity_id or p.id, "kid": p.kid}
                  for p in ctx.people.list()]
    # Which accounts each person signs in with, so the page can say "Sam's phone".
    accounts: dict[str, list[str]] = {}
    admins: set[str] = set()
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None and user.person_entity_id:
            person = person_id_for(user.person_entity_id)
            accounts.setdefault(person, []).append(user.name)
            if user.role == "admin":
                admins.add(person)
    return [{"id": p["id"], "name": p.get("name") or p["id"], "kid": bool(p.get("kid")),
             "accounts": accounts.get(p["id"], []), "admin": p["id"] in admins}
            for p in people]


def _door_things(ctx: AppContext) -> list[dict[str, str]]:
    """The locks, alarm panels, garage doors, gates and doors Home Assistant
    knows: what a sensitive grant can name (#126)."""
    permissions = ctx.permissions
    ids: set[str] = set()
    registry = getattr(ctx, "registry", None)
    if registry is not None:
        ids |= set(registry.snapshot.entities)
    out = []
    for entity_id in sorted(ids):
        domain = entity_id.partition(".")[0]
        if domain in ("scene", "script", "automation"):
            continue
        fact = permissions.facts(entity_id)
        if fact is None or not is_sensitive(entity_id, fact):
            continue
        out.append({"id": entity_id, "name": fact.name or entity_id,
                    "kind": "alarm" if domain == "alarm_control_panel" else "locks",
                    "room": fact.area_id or ""})
    return out[:200]


def _grant_view(grant: Grant) -> dict[str, Any]:
    return grant.model_dump(mode="json")


def _matrix(ctx: AppContext, permissions: Any) -> list[dict[str, Any]]:
    return permissions.matrix(_people(ctx), _screens(ctx))


def _voice_modes(ctx: AppContext) -> dict[str, tuple[str, str | None]]:
    """Each tablet's voice: the house's own, scoped to a profile, or off (#68)."""
    out: dict[str, tuple[str, str | None]] = {}
    for panel in ctx.panels.list():
        if panel.platform == "android":
            state = ctx.permissions.voice_state(panel.id)
            out[panel.id] = (state["mode"], state["profile"])
    return out


def _voice(ctx: AppContext) -> dict[str, Any]:
    """The voice catalog, and how each Kid or Guest tablet's voice works now:
    the integration's routing as it last reported it (#68)."""
    from homeframe.voice.scoped import scoped_voice_of

    scoped = scoped_voice_of(ctx)
    tablets = []
    for row in scoped.scopes():
        state = ctx.permissions.voice_state(row["panel"])
        if state["profile"] is None:
            continue
        tablets.append({"key": f"panel:{row['panel']}", "name": row["name"],
                        "esphome": row["esphome"], **state})
    return {**voice_catalog(), "integration": scoped.integration(), "tablets": tablets,
            # Automations Home Assistant runs before the scoped voice is asked (#109).
            "sentence_automations": ctx.permissions.sentences.status()}


def _look_for_sentences(ctx: AppContext, *, wait: bool) -> None:
    """A tablet's voice is scoped and the sentence automations were never
    looked for (#109): now, when the admin just saved (`wait`); soon, otherwise."""
    import anyio.from_thread

    sentences = ctx.permissions.sentences
    if not sentences.stale():
        return
    try:
        if wait:
            anyio.from_thread.run(sentences.scan)
        else:
            anyio.from_thread.run_sync(ctx.permissions.scenes.schedule)
    except Exception as exc:  # noqa: BLE001 - the page is drawn without the warning
        log.warning("permissions: sentence automations not looked for: %s", exc)


def _read_scenes(ctx: AppContext) -> None:
    import anyio.from_thread

    try:
        anyio.from_thread.run_sync(ctx.permissions.scenes.schedule)
    except Exception as exc:  # noqa: BLE001 - the periodic read still comes
        log.warning("permissions: scenes not read again: %s", exc)


def _body(ctx: AppContext) -> dict[str, Any]:
    permissions = ctx.permissions
    return {
        "config": permissions.get().model_dump(mode="json"),
        "profiles": profiles_catalog(),
        "kinds": kinds_catalog(),
        "voice": _voice(ctx),
        "screens": _screens(ctx),
        "people": _people(ctx),
        "rooms": _rooms(ctx),
        # Each approved scene and script, as last checked (#65).
        "scenes": permissions.scenes.status(),
        "refusals": [
            {"at": entry.get("at"), "sentence": entry.get("sentence"),
             "profile": (entry.get("detail") or {}).get("profile")}
            for entry in permissions.refusals(20)
        ],
        "today": date.today().isoformat(),
        # Who can do what (#126): every person and screen, as the check decides now.
        "matrix": {"capabilities": list(MATRIX_CAPABILITIES), "rows": _matrix(ctx, permissions)},
        "grants": [_grant_view(g) for g in permissions.grants()],
        "grant_capabilities": list(GRANT_CAPABILITIES),
        "door_things": _door_things(ctx),
        # What one person can be allowed or denied over their profile (#150).
        "override_capabilities": overrides_catalog(),
    }


def _tv_music(ctx: AppContext) -> dict[str, Any]:
    """What each TV's config says of its profile: its music level and
    play_next (#106), and the policies behind what it may switch (#66)."""
    from homeframe.tv import store as tv_store

    out: dict[str, Any] = {}
    try:
        rows = tv_store.q("select id from tvs")
    except Exception as exc:  # noqa: BLE001 - no TV store: no TV to tell
        log.warning("permissions: the TVs could not be read: %s", exc)
        return out
    for row in rows:
        said = ctx.permissions.music_access(f"tv:{row['id']}")
        out[row["id"]] = (said["level"], bool(said["play_next"]),
                          ctx.permissions.policies_for(f"tv:{row['id']}"))
    return out


async def _push_tvs(tv_ids: list[str]) -> None:
    """Send these TVs their config again; one that can't be reached gets it as it connects."""
    from homeframe.tv import tvs

    for tv_id in tv_ids:
        try:
            await tvs.push_config(tv_id)
        except Exception as exc:  # noqa: BLE001 - a TV's push must not fail the save
            log.warning("permissions: TV %s config push failed: %s", tv_id, exc)


def _refuse_unsafe_scenes(ctx: AppContext, config: PermissionsConfig) -> None:
    """Check every approved scene and script against Home Assistant now, and
    refuse the save when one an admin is approving touches a lock, the alarm,
    a garage door, a gate or a door (#65): refused, not saved, so nobody
    believes a kid's screen was given the front door. One that can't be read
    yet (Home Assistant away) is saved and stays refused until it can be."""
    guard = ctx.permissions.scenes
    before = {(profile, scene) for profile, options in ctx.permissions.get().options.items()
              for scene in options.scenes}
    wanted = {(profile, scene) for profile, options in config.options.items()
              for scene in options.scenes}
    if not wanted:
        return
    import anyio.from_thread

    results = anyio.from_thread.run(guard.inspect, {scene for _profile, scene in wanted})
    for profile, scene in sorted(wanted - before):
        result = results.get(scene)
        if result is not None and result.why == "sensitive":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=_unsafe_words(ctx, profile, result))


def _unsafe_words(ctx: AppContext, profile: str, result: Any) -> str:
    def name(entity_id: str) -> str:
        fact = ctx.permissions.facts(entity_id)
        return fact.name if fact is not None and fact.name else entity_id

    touches = result.touches or ""
    what = f"{name(touches)} ({touches})" if "." in touches and name(touches) != touches \
        else touches or "a lock, the alarm, a garage door or a door"
    through = f" through {', '.join(result.via)}" if result.via else ""
    return (f"“{name(result.entity_id)}” can’t be approved for {profile.title()}: it reaches "
            f"{what}{through}. Kid and Guest screens never control locks, the alarm, "
            "garage doors, gates or doors.")


@router.get("")
def get_permissions(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    _look_for_sentences(ctx, wait=False)
    return _body(ctx)


@router.put("")
def put_permissions(
    body: dict[str, Any],
    request: Request,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    revision = body.get("revision")
    held_before = _voice_modes(ctx)
    music_before = _tv_music(ctx)
    try:
        config = PermissionsConfig.model_validate({**body, "revision": 0})
    except ValidationError as exc:
        # The first problem, in words (the hard rule's refusal is one of them).
        first = exc.errors()[0]
        message = str(first.get("msg") or "That is not a valid setting").removeprefix(
            "Value error, ")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message) from None
    _refuse_unsafe_scenes(ctx, config)
    overrides_before = ctx.permissions.get().overrides
    try:
        saved = ctx.permissions.save(
            config, revision=revision if isinstance(revision, int) else None)
    except Conflict:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Somebody else changed these since you opened them. Reload to see theirs.",
        ) from None
    # A tablet whose voice assistant a profile now holds off (or lets go of)
    # reads its config again at once, not at its next restart.
    held_after = _voice_modes(ctx)
    for panel_id in sorted(set(held_before) | set(held_after)):
        if held_before.get(panel_id) != held_after.get(panel_id):
            ctx.directives.send(panel_id, {"type": "agent_config"})
    # A TV whose music or profile changed (a Guest TV, #106, #66) is sent its
    # config at once, so it stops drawing the controls it may no longer use.
    music_after = _tv_music(ctx)
    changed = sorted(i for i in music_after if music_before.get(i) != music_after[i])
    if changed:
        background.add_task(_push_tvs, changed)
    ctx.audit.record(
        actor=admin.id,
        action="permissions.update",
        detail={"screens": saved.model_dump(mode="json")["screens"],
                "people": saved.model_dump(mode="json")["people"]},
        request=request,
    )
    # Each override added, changed or cleared is a line of its own (#150).
    for person in sorted(set(overrides_before) | set(saved.overrides)):
        was, now = overrides_before.get(person) or {}, saved.overrides.get(person) or {}
        for capability in sorted(set(was) | set(now)):
            if was.get(capability) != now.get(capability):
                ctx.audit.record(
                    actor=admin.id, action=OVERRIDE, target=f"person:{person}",
                    detail={"person": person, "capability": capability,
                            "effect": now.get(capability), "was": was.get(capability)},
                    request=request,
                )
    if overrides_before != saved.overrides:
        # A "Never allowed" reaches inside scenes and scripts (#150): what each
        # one acts on is read again (or forgotten, with none left).
        _read_scenes(ctx)
    _look_for_sentences(ctx, wait=True)
    return _body(ctx)


@router.post("/matrix")
def preview_matrix(
    body: dict[str, Any],
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Who can do what with an unsaved copy of the record (#126): nothing is
    saved, and nothing is written down."""
    try:
        config = PermissionsConfig.model_validate({**body, "revision": 0})
    except ValidationError as exc:
        first = exc.errors()[0]
        message = str(first.get("msg") or "That is not a valid setting").removeprefix(
            "Value error, ")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message) from None
    shadow = ctx.permissions.shadow(config)
    return {"capabilities": list(MATRIX_CAPABILITIES), "rows": _matrix(ctx, shadow)}


@router.post("/grants", status_code=status.HTTP_201_CREATED)
def create_grant(
    body: dict[str, Any],
    request: Request,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Give a person or a screen something until a time (#126). A lock, the
    alarm or a garage door: 428 with `confirm` until the same request comes
    back with that token."""
    confirm = body.get("confirm")
    wanted = {k: v for k, v in body.items()
              if k in ("to", "capability", "rooms", "entities", "until", "note")}
    try:
        grant = Grant.model_validate(wanted)
    except ValidationError as exc:
        first = exc.errors()[0]
        message = str(first.get("msg") or "That is not a valid grant").removeprefix(
            "Value error, ")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message) from None
    _known_target(ctx, grant.to)
    try:
        saved = ctx.permissions.grant(grant, actor=admin.id,
                                      confirm=confirm if isinstance(confirm, str) else None,
                                      request=request)
    except GrantRefused as refused:
        if refused.code == "confirm":
            things = [str(e) for e in refused.extra.get("sensitive") or []]
            names = []
            for entity in things:
                fact = ctx.permissions.facts(entity)
                names.append({"id": entity, "name": fact.name if fact and fact.name else entity})
            raise HTTPException(status.HTTP_428_PRECONDITION_REQUIRED, detail={
                "code": "confirm", "message": str(refused),
                "confirm": refused.extra.get("confirm"), "things": names,
            }) from None
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail={"code": refused.code, "message": str(refused)}) from None
    if saved.to.startswith("tv:"):
        background.add_task(_push_tvs, [saved.to.removeprefix("tv:")])
    return {"grant": _grant_view(saved), **_body(ctx)}


@router.delete("/grants/{grant_id}")
def revoke_grant(
    grant_id: str,
    request: Request,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    ended = ctx.permissions.revoke(grant_id, actor=admin.id, request=request)
    if ended is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such grant, or it has ended")
    if ended.to.startswith("tv:"):
        background.add_task(_push_tvs, [ended.to.removeprefix("tv:")])
    return {"grant": _grant_view(ended), **_body(ctx)}


def _known_target(ctx: AppContext, to: str) -> None:
    """A grant goes to a person or a screen this house has."""
    if to.startswith("person:"):
        known = {p["id"] for p in _people(ctx)}
        if to.removeprefix("person:") not in known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail={"code": "unknown", "message": "No such person"})
        return
    if to not in {screen["key"] for screen in _screens(ctx)}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail={"code": "unknown", "message": "No such screen"})
