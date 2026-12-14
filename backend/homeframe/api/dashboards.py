"""Dashboard and profile CRUD — FR-B-5, FR-B-6, FR-B-10, NFR-10.

Admin-only. The runtime's read path is deliberately *not* here: panels fetch
their dashboard through the per-panel authenticated route (M4/FR-SEC-2), and
they read the published collection only.

`/validate` backs FR-B-10's "flags dead-entity references before publish" and
FR-HA-9's "surfaced in validate dashboard".
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ValidationError

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.models.dashboard import (
    GRID_RETIRED,
    Dashboard,
    collect_entity_ids,
    is_window_board,
)
from homeframe.models.frame import FRAME_BOARD_ID
from homeframe.models.profile import DeviceProfile
from homeframe.storage.dashboards import ConcurrentEditError
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["dashboards"])


class ValidationIssue(BaseModel):
    severity: str  # "error" | "warning"
    code: str
    message: str
    widget_id: str | None = None
    entity_id: str | None = None


def refuse_grid(dashboard: Dashboard) -> None:
    """Grid boards are retired (models/dashboard.py): a 422 that says so."""
    if not is_window_board(dashboard):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=GRID_RETIRED)


def require_window_board(ctx: AppContext, dashboard_id: str | None) -> None:
    """The guard on every assignment — a panel, a person, the guest board, a
    rule: the board a screen is pointed at must be a window board. A board
    that does not exist is the caller's own question, not this one's."""
    if not dashboard_id:
        return
    if dashboard_id == FRAME_BOARD_ID:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The frame board is for Frames: make the screen a Frame instead.",
        )
    board = ctx.dashboards.get_published(dashboard_id) or ctx.dashboards.get_draft(dashboard_id)
    if board is not None:
        refuse_grid(board)


def _push_reload(ctx: AppContext, dashboard_ids: set[str], *, by: str | None = None) -> int:
    """Tell every connected panel showing one of these dashboards to reload.

    `DirectiveEngine.reload` has always carried the docstring "sent on publish so
    panels pick up a new dashboard version" — and nothing ever sent it. Saving in
    the admin changed the store and left the wall showing the previous version
    until somebody power-cycled the panel, which is indistinguishable from the
    save not having worked.

    A full reload rather than re-sending `hello`: a publish is also how a new
    frontend bundle reaches a panel, and re-mounting from the same page would
    keep serving the old one. Reloading costs a second of blank and restarts the
    camera streams, which is why this fires on publish and not on every keystroke
    in the builder.

    `by="person"` when a signed-in person's publish, rollback or profile save
    caused it; the publish watch's own rollback is automatic and stays unmarked.

    Panels are matched on the board the one rule gives them (their own or
    their room's), before presence rules.
    """
    if not dashboard_ids:
        return 0
    reloaded = 0
    told: set[str] = set()
    for panel in ctx.panels.list():
        showing = ctx.presence.choose_for_panel(panel).entry_id
        if showing in dashboard_ids:
            told.add(panel.id)
            reloaded += ctx.directives.reload(panel.id, by=by)
    # Presence resolution (#75) means what a screen is showing may be a rule's
    # *target* rather than its assignment — a wall assigned `kitchen` showing
    # `kitchen-away` still needs the reload when `kitchen-away` is published.
    # Viewers' phones are in the same map under their own keys.
    for key, showing in ctx.presence.currently_shown().items():
        if key not in told and showing in dashboard_ids:
            told.add(key)
            reloaded += ctx.directives.reload(key, by=by)
    log.info(
        "panels_reloaded",
        dashboards=sorted(dashboard_ids),
        panels=reloaded,
    )
    return reloaded


class DashboardValidation(BaseModel):
    ok: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    # FR-B-10 cost telemetry: surfaced in the builder so a dashboard cannot
    # quietly become too heavy for a weak panel.
    widget_count: int = 0
    entity_count: int = 0
    stream_count: int = 0


# --- profiles --------------------------------------------------------------


def _profile_public(profile: DeviceProfile) -> dict:
    """The record plus the one number the record only implies.

    `touch_min_px` is a property — 9mm of glass at the profile's density, or
    `44 * scale` where nothing is known — and the admin's types have declared
    it since the builder's tab-strip layout started reading it, while only the
    panel's hello ever carried it. So the builder was quietly using the
    stand-in and the wall the fact, and the two disagreed about where a board
    starts. Served read-only: a PUT that echoes it back is ignored, because
    the model derives it and never stores it.
    """
    return {**profile.model_dump(mode="json"), "touch_min_px": profile.touch_min_px}


@router.get("/profiles")
def list_profiles(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"profiles": [_profile_public(p) for p in ctx.profiles.list()]}


@router.get("/profiles/{profile_id}")
def get_profile(
    profile_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    profile = ctx.profiles.get(profile_id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found")
    return _profile_public(profile)


@router.put("/profiles/{profile_id}")
def save_profile(
    profile_id: str,
    profile: DeviceProfile,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if profile.id != profile_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Profile id in body must match the URL",
        )
    saved = ctx.profiles.save(profile)

    # A profile decides the grid, the scale and whether the device scrolls, so
    # editing one relays out every dashboard that targets it — on panels that
    # are not being republished and would otherwise keep the old geometry. Same
    # reasoning as publish; a save the wall ignores looks like a broken save.
    reloaded = _push_reload(
        ctx,
        {d.id for d in ctx.dashboards.list_drafts() if d.profile_id == profile_id},
        by="person",
    )
    return {**_profile_public(saved), "panels_reloaded": reloaded}


@router.delete("/profiles/{profile_id}")
def delete_profile(
    profile_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    # Refuse to orphan dashboards that target this profile.
    using = [d.id for d in ctx.dashboards.list_drafts() if d.profile_id == profile_id]
    if using:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Profile is in use by: {', '.join(sorted(using))}",
        )
    try:
        ctx.profiles.delete(profile_id)
    except RecordNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found"
        ) from exc
    return {"ok": True}


# --- dashboards ------------------------------------------------------------


# What a board's draft may differ from its published copy by without that
# counting as an unpublished change. `version` and `revision` are bookkeeping
# (publish itself re-saves the draft one version ahead), and `updated_at`
# moves on every write.
_PUBLISH_BOOKKEEPING = {"version", "revision", "updated_at"}


def _summary(ctx: AppContext, draft: Dashboard, proposed: set[str] | frozenset[str]) -> dict:
    """One row of the dashboards list.

    Beside the draft's own facts, the row says what the *wall* is showing:
    which version is live, and whether the draft has moved on since. That
    second fact is the one the list is scanned for — "did I publish that?" —
    and it is derived by comparing the two documents rather than by trusting a
    flag, because publish re-saves the draft (one version ahead) and a
    timestamp or revision comparison would call every board dirty the moment
    it went live.
    """
    published = ctx.dashboards.get_published(draft.id)
    has_unpublished_changes = published is not None and (
        draft.model_dump(exclude=_PUBLISH_BOOKKEEPING)
        != published.model_dump(exclude=_PUBLISH_BOOKKEEPING)
    )
    return {
        "id": draft.id,
        "name": draft.name,
        "profile_id": draft.profile_id,
        "type": draft.type,
        "version": draft.version,
        "updated_at": draft.updated_at,
        "published": published is not None,
        "published_version": published.version if published is not None else None,
        "has_unpublished_changes": has_unpublished_changes,
        "revision": draft.revision,
        "widget_count": draft.widget_count,
        "pages": [{"id": page.id, "name": page.name} for page in draft.pages],
        # An assistant's proposed change is waiting for a person (#71).
        "proposal": draft.id in proposed,
        # "grid" is a retired board still on disk: listed so nobody's work
        # vanishes, never offered to a screen.
        "kind": draft.kind,
    }


@router.get("/dashboards")
def list_dashboards(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    # The built-in frame board is the Frames' vessel, not a board anyone
    # edits or assigns (core/frames.py): it is not listed.
    proposed = ctx.dashboards.proposal_ids()
    return {"dashboards": [_summary(ctx, d, proposed) for d in ctx.dashboards.list_drafts()
                           if d.id != FRAME_BOARD_ID]}


@router.get("/dashboards/{dashboard_id}")
def get_dashboard(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    dashboard = ctx.dashboards.get_draft(dashboard_id)
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    return dashboard.to_record()


@router.put("/dashboards/{dashboard_id}")
def save_dashboard(
    dashboard_id: str,
    dashboard: Dashboard,
    if_revision: int | None = Query(
        default=None,
        description="Revision the editor loaded; the save is refused if it has moved on.",
    ),
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if dashboard.id != dashboard_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dashboard id in body must match the URL",
        )
    if not ctx.profiles.exists(dashboard.profile_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown device profile: {dashboard.profile_id!r}",
        )
    refuse_grid(dashboard)

    try:
        saved = ctx.dashboards.save_draft(dashboard, expected_revision=if_revision)
    except ConcurrentEditError as exc:
        # 409 rather than 200: the caller must know its write did not happen,
        # so it can offer to reload rather than silently losing the other
        # editor's work ("no lost updates").
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            headers={"X-Current-Revision": str(exc.actual)},
        ) from exc
    return saved.to_record()


@router.delete("/dashboards/{dashboard_id}")
def delete_dashboard(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if not ctx.dashboards.exists(dashboard_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    # Refuse rather than leave a screen, a phone or a rule pointing at nothing.
    using = board_users(ctx, dashboard_id)
    if using:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Still used by {', '.join(using)}. Move those first.",
        )
    from homeframe.storage.trash import trash_of

    board = ctx.dashboards.get_draft(dashboard_id) or ctx.dashboards.get_published(dashboard_id)
    name = board.name if board else dashboard_id
    kept = trash_of(ctx).keep("board", dashboard_id, name, by=_admin.id)
    ctx.dashboards.delete(dashboard_id)
    return {"ok": True, "undo": kept["id"] if kept else None}


@router.get("/boards/who-sees-what")
def who_sees_what(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Every screen and person, the board the one rule gives them, and why.

    `showing` is what a screen was last served; `matches` is False when that
    is not what the rule says now (a passing `switch_dashboard`, or a screen
    that has not reloaded since its board changed) and None when it has not
    been served since the server started.
    """
    shown = ctx.presence.currently_shown()
    screens = []
    for panel in ctx.panels.list():
        choice = ctx.presence.choose_for_panel(panel)
        showing = shown.get(panel.id)
        screens.append({
            "id": panel.id, "name": panel.name, "room_id": panel.room_id,
            "board_id": choice.board_id, "entry_id": choice.entry_id, "source": choice.source,
            "reason": choice.reason(), "showing": showing,
            "matches": None if showing is None else showing == choice.board_id,
        })
    people = []
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is None:
            continue
        choice = ctx.presence.choose_for_user(user)
        people.append({
            "id": user.id, "name": user.name, "board_id": choice.board_id,
            "entry_id": choice.entry_id,
            "home_board_id": user.dashboard_id,
            "away_board_id": getattr(user, "away_dashboard_id", None),
            "source": choice.source, "reason": choice.reason() if choice.board_id else "no board",
        })
    guest = ctx.presence.choose_for_guest(ctx.access.get().guest_dashboard_id, "local")
    return {"screens": screens, "people": people, "guest_board_id": guest.board_id}


def board_users(ctx: AppContext, dashboard_id: str) -> list[str]:
    """Everything that names this board, said the way the admin says it."""
    using = [
        f"the screen {panel.name}"
        for panel in ctx.panels.list()
        if panel.dashboard_id == dashboard_id
    ]
    using += [
        f"the {room.name} room" for room in ctx.panels.list_rooms() if room.board_id == dashboard_id
    ]
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None and user.dashboard_id == dashboard_id:
            using.append(f"{user.name}'s phone")
        if user is not None and getattr(user, "away_dashboard_id", None) == dashboard_id:
            using.append(f"{user.name}'s phone while away")
    if ctx.access.get().guest_dashboard_id == dashboard_id:
        using.append("guests")
    using += [
        f"the rule {rule.name}"
        for rule in ctx.rules.list()
        if rule.action.dashboard_id == dashboard_id
    ]
    using += [
        f"{board.name}'s presence rules"
        for board in ctx.dashboards.list_drafts()
        if board.id != dashboard_id
        and any(rule.dashboard_id == dashboard_id for rule in board.presence_rules)
    ]
    return using


@router.post("/dashboards/{dashboard_id}/publish")
async def publish_dashboard(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
    force: bool = False,
) -> dict:
    # Validated before it can reach a wall. A board naming an entity that does
    # not exist, or a profile that is gone, used to publish and then render
    # broken tiles on the glass; now it is refused with the reasons, and
    # `force=true` is the deliberate "publish it anyway".
    draft = ctx.dashboards.get_draft(dashboard_id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    # Not even with `force`: a grid board reaching a wall is a blank wall.
    refuse_grid(draft)
    validation = _validate(ctx, dashboard_id, draft, await _live_entity_ids(ctx))
    if not validation.ok and not force:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "This board has errors; fix them or publish with force",
                "issues": [issue.model_dump() for issue in validation.issues],
            },
        )
    previous = ctx.dashboards.get_published(dashboard_id)
    try:
        published = ctx.dashboards.publish(dashboard_id)
    except RecordNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found"
        ) from exc
    # Publishing is the moment presence rules take effect (they live on the
    # published record), so the resolver re-derives which person entities it
    # watches — and re-resolves anyone the new rules move (#75). The live
    # switch subscribes from the same rules, so it re-derives on the same edge.
    await ctx.presence.refresh()
    await ctx.presence_switch.refresh()
    # An assistant's proposal this publish carried is done (#71): a person
    # published it, and the trail says so. Any other publish leaves it waiting.
    from homeframe.core.board_proposals import close_if_published

    close_if_published(ctx, published, actor=getattr(_admin, "id", None))
    baseline = ctx.publish_watch.baseline(dashboard_id)
    reloaded = _push_reload(ctx, {dashboard_id}, by="person")
    # Watched, and rolled back if the walls showing it start failing to render
    # it (rules/publish_watch.py). Nothing to roll back to on a first publish.
    if previous is not None:
        ctx.publish_watch.watch(
            dashboard_id, published.version, previous.version, baseline=baseline
        )
    return {
        "ok": True,
        "version": published.version,
        "dashboard": published.to_record(),
        # Reported so the admin can say "3 panels updated" rather than leaving
        # the user to walk to a wall and check.
        "panels_reloaded": reloaded,
        "warnings": [i.model_dump() for i in validation.issues if i.severity != "error"],
        "watching": previous is not None,
    }


@router.get("/dashboards/{dashboard_id}/versions")
def list_versions(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {
        "versions": [
            {"version": d.version, "updated_at": d.updated_at, "name": d.name}
            for d in ctx.dashboards.list_versions(dashboard_id)
        ]
    }


@router.post("/dashboards/{dashboard_id}/rollback/{version}")
async def rollback_dashboard(
    dashboard_id: str,
    version: int,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    snapshot = ctx.dashboards.get_version(dashboard_id, version)
    if snapshot is not None:
        refuse_grid(snapshot)
    try:
        restored = ctx.dashboards.rollback(dashboard_id, version)
    except RecordNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    # A rollback is a publish in the other direction, so panels have to hear
    # about it too — otherwise undoing a bad layout leaves the bad layout up.
    await ctx.presence.refresh()
    await ctx.presence_switch.refresh()
    reloaded = _push_reload(ctx, {dashboard_id}, by="person")
    return {
        "ok": True,
        "version": restored.version,
        "dashboard": restored.to_record(),
        "panels_reloaded": reloaded,
    }


@router.get("/dashboards/{dashboard_id}/validate", response_model=DashboardValidation)
async def validate_dashboard(
    dashboard_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> DashboardValidation:
    """Flag dead entity references and report cost (FR-B-10, FR-HA-9)."""
    dashboard = ctx.dashboards.get_draft(dashboard_id)
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    return _validate(ctx, dashboard_id, dashboard, await _live_entity_ids(ctx))


async def _live_entity_ids(ctx: AppContext) -> set[str] | None:
    """Every entity Home Assistant has a state for, or None if it cannot say.

    The registry alone is not the list of entities: anything defined in YAML
    without a `unique_id` — input helpers, template sensors, many scripts —
    has a state and no registry entry, and was reported as dead.
    """
    try:
        states = await ctx.ha.send_command("get_states")
    except Exception:  # noqa: BLE001 - HA down: fall back to the registry alone
        return None
    if not isinstance(states, list):
        return None
    return {s.get("entity_id") for s in states if isinstance(s, dict) and s.get("entity_id")}


def _validate(
    ctx: AppContext, dashboard_id: str, dashboard: Any, live: set[str] | None = None
) -> DashboardValidation:
    """The checks behind both the builder's validate button and publish."""
    issues: list[ValidationIssue] = []
    entity_ids = collect_entity_ids(dashboard)

    if ctx.registry.is_synced:
        for entity_id in sorted(entity_ids):
            if ctx.registry.get_entity(entity_id) is None and (
                live is None or entity_id not in live
            ):
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="dead_entity",
                        message=f"{entity_id} does not exist in Home Assistant",
                        entity_id=entity_id,
                    )
                )
    else:
        issues.append(
            ValidationIssue(
                severity="warning",
                code="registry_unavailable",
                message="Home Assistant registry not synced; entity checks skipped",
            )
        )

    if not ctx.profiles.exists(dashboard.profile_id):
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_profile",
                message=f"Device profile {dashboard.profile_id!r} does not exist",
            )
        )

    # Custom tiles (#42): each one held to its installed manifest, and to the
    # house's hard rule, before the board can reach a screen (tiles/grants.py).
    if getattr(dashboard, "custom_tiles", None):
        from homeframe.tiles import grants
        from homeframe.tiles.store import tiles_of

        permissions = getattr(ctx, "permissions", None)
        facts = permissions.facts if permissions is not None else (lambda _entity: None)
        store = tiles_of(ctx)
        members = grants.members_from(getattr(ctx, "states", None))
        for placement in dashboard.custom_tiles:
            tile_package = store.get(placement.tile, placement.hash)
            for message in grants.placement_issues(
                placement, tile_package, facts, members,
                revoked=store.revoked(placement.hash) is not None,
            ):
                issues.append(
                    ValidationIssue(severity="error", code="custom_tile", message=message)
                )

    # A rule that sends a viewer to a retired grid board sends them nowhere.
    for rule in dashboard.presence_rules:
        target = ctx.dashboards.get_published(rule.dashboard_id)
        if rule.enabled and target is not None and not is_window_board(target):
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="retired_target",
                    message=(
                        f"A presence rule sends viewers to {rule.dashboard_id!r}, "
                        "a retired grid board"
                    ),
                )
            )

    # Live camera streams dominate panel cost (§7½), so count them separately.
    stream_count = sum(
        1
        for page in dashboard.pages
        for widget in page.widgets
        if widget.type in ("camera", "picture-glance")
    )
    if dashboard.background.kind == "camera":
        stream_count += 1

    return DashboardValidation(
        ok=not any(i.severity == "error" for i in issues),
        issues=issues,
        widget_count=dashboard.widget_count,
        entity_count=len(entity_ids),
        stream_count=stream_count,
    )


# --- backup / restore (NFR-10) --------------------------------------------


class DashboardImport(BaseModel):
    dashboard: dict[str, Any]
    overwrite: bool = False


@router.post("/dashboards/import")
def import_dashboard(
    body: DashboardImport,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Import one dashboard from an exported JSON record (task #116).

    The export half is `GET /api/dashboards/{id}` — the record it returns is
    exactly what this accepts. A missing profile is a warning rather than a
    refusal: profiles are seeded presets, so a record from another box almost
    always references one that exists, and when it does not the builder's
    validate endpoint already names the problem.
    """
    try:
        dashboard = Dashboard.model_validate(body.dashboard)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Not a valid dashboard export: {exc.errors()[0].get('msg', exc)}",
        ) from exc
    refuse_grid(dashboard)

    if ctx.dashboards.exists(dashboard.id) and not body.overwrite:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"A dashboard with id {dashboard.id!r} already exists. "
                "Pass overwrite=true to replace it."
            ),
        )

    warnings: list[str] = []
    if not ctx.profiles.exists(dashboard.profile_id):
        warnings.append(
            f"Device profile {dashboard.profile_id!r} does not exist on this "
            "instance — create it or edit the dashboard to use another."
        )

    saved = ctx.dashboards.save_draft(dashboard)
    log.info("dashboard_imported", dashboard_id=saved.id, warnings=len(warnings))
    return {"ok": True, "dashboard": saved.to_record(), "warnings": warnings}


@router.get("/export")
def export_all(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    export = ctx.dashboards.export_all()
    export["profiles"] = [p.model_dump(mode="json") for p in ctx.profiles.list()]
    return export
