"""Themes: the library, Customize (fork), edit, revert, and who wears what.

Reads are for any signed-in viewer (a panel styles itself); writes are admin.
Every change that alters what a screen wears reloads the screens, as the
appearance record does: a theme reaches a panel with `hello`, and a TV with
its config bundle (`world`, themes/tv.py), resent to every TV at once.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.themes.contrast import check, fix
from homeframe.themes.derive import compile_theme
from homeframe.themes.schema import Theme, json_schema
from homeframe.themes.store import TV_SCREEN, ThemeError, tv_screen

router = APIRouter(prefix="/api/themes", tags=["themes"])
log = get_logger(__name__)


def _err(exc: ThemeError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def screens(ctx: AppContext) -> list[dict]:
    """Every screen a theme can be assigned to, by the key `assign` takes as its
    target: the panels by id, the TVs as "tv:<id>" (store.tv_screen)."""
    out = [
        {"id": p.id, "name": p.name, "kind": "panel", "room": p.room_id} for p in ctx.panels.list()
    ]
    try:
        from homeframe.tv import store as tv_db

        rows = tv_db.q("select id, name, room from tvs order by created")
    except Exception:  # noqa: BLE001 - no TV store: no TVs to list
        log.exception("themes_tv_listing_failed")
        rows = []
    out += [
        {"id": tv_screen(r["id"]), "name": r["name"], "kind": "tv", "room": r["room"]} for r in rows
    ]
    return out


async def _tvs_follow() -> None:
    """A TV is sent what it wears in its config: every TV gets it again now."""
    try:
        from homeframe.tv import tvs

        await tvs.push_all()
    except Exception:  # noqa: BLE001 - a TV gets it on its next connect
        log.exception("themes_tv_push_failed")


def _worn(ctx: AppContext, theme_id: str) -> tuple[bool, bool]:
    """Whether a panel and whether a TV may wear `theme_id` now (the house's,
    a room's, or a screen's own): only they need telling when it changes."""
    a = ctx.themes.assignments()
    if a["house"] == theme_id or theme_id in a["rooms"].values():
        return True, True
    own = [k for k, t in a["screens"].items() if t == theme_id]
    return any(not k.startswith(TV_SCREEN) for k in own), any(k.startswith(TV_SCREEN) for k in own)


async def _tell(
    ctx: AppContext, *, panels: bool, tvs: bool, only: list[str] | None = None
) -> int:
    """Reload the panels and resend the TVs' configs, each only when it changed:
    one TV's theme never flashes every wall. `only` narrows the reload to those
    panels (one screen's theme, one room's). A person chose this, so the page
    does not hold it to the runaway-reload limit."""
    if tvs:
        await _tvs_follow()
    if not panels:
        return 0
    if only is None:
        return ctx.directives.reload_all(by="person")
    return sum(ctx.directives.reload(pid, by="person") for pid in only)


def _reach_panels(ctx: AppContext, scope: str, target: str | None) -> list[str] | None:
    """The panels a theme for `scope` reaches, or None for all of them."""
    if scope == "screen" and target and not target.startswith(TV_SCREEN):
        return [target]
    if scope == "room" and target:
        return [p.id for p in ctx.panels.list() if p.room_id == target]
    return None


def _scope_reach(scope: str, target: str | None) -> tuple[bool, bool]:
    if scope == "screen" and target:
        tv = target.startswith(TV_SCREEN)
        return not tv, tv
    return True, True


@router.get("")
def list_themes(ctx: AppContext = Depends(get_context), _u: User = Depends(require_viewer)) -> dict:
    return {
        "themes": ctx.themes.list(),
        "assignments": _public(ctx.themes.assignments()),
        "screens": screens(ctx),
    }


@router.get("/schema")
def schema(_u: User = Depends(require_viewer)) -> dict:
    return json_schema()


class Assign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["house", "room", "screen"]
    target: str | None = None
    theme: str | None


class Revert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["house", "room", "screen"]
    target: str | None = None


def _public(a: dict) -> dict:
    out = {k: a[k] for k in ("house", "rooms", "screens")}
    out["can_revert"] = [
        {"scope": h["scope"], "target": h.get("target"), "previous": h["previous"], "at": h["at"]}
        for h in a.get("history", [])
    ]
    return out


@router.put("/assignments")
async def assign(
    body: Assign, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    try:
        a = ctx.themes.assign(body.scope, body.theme, body.target)
    except ThemeError as exc:
        raise _err(exc) from None
    ctx.audit.record(actor=admin.id, action="themes.assign", detail=body.model_dump())
    panels, tvs = _scope_reach(body.scope, body.target)
    only = _reach_panels(ctx, body.scope, body.target)
    return {**_public(a), "panels_reloaded": await _tell(ctx, panels=panels, tvs=tvs, only=only)}


@router.post("/assignments/revert")
async def revert_assignment(
    body: Revert, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    try:
        a = ctx.themes.revert(body.scope, body.target)
    except ThemeError as exc:
        raise _err(exc) from None
    ctx.audit.record(actor=admin.id, action="themes.revert", detail=body.model_dump())
    panels, tvs = _scope_reach(body.scope, body.target)
    only = _reach_panels(ctx, body.scope, body.target)
    return {**_public(a), "panels_reloaded": await _tell(ctx, panels=panels, tvs=tvs, only=only)}


@router.post("/check")
def check_draft(body: dict, _u: User = Depends(require_admin)) -> dict:
    """Contrast and the compiled preview of a draft, before it is saved."""
    try:
        theme = Theme.model_validate(body)
    except Exception as exc:  # noqa: BLE001 - validation detail is the answer
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return {"contrast": check(theme).as_dict(), "compiled": compile_theme(theme)}


@router.post("/fix-contrast")
def fix_contrast(body: dict, _u: User = Depends(require_admin)) -> dict:
    try:
        theme = Theme.model_validate(body)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=str(exc)) from None
    fixed, moves = fix(theme)
    return {"theme": fixed.dump(), "moves": moves, "contrast": check(fixed).as_dict()}


@router.get("/{theme_id}")
def get_theme(
    theme_id: str, ctx: AppContext = Depends(get_context), _u: User = Depends(require_viewer)
) -> dict:
    try:
        return ctx.themes.describe(theme_id)
    except ThemeError as exc:
        raise _err(exc) from None


@router.get("/{theme_id}/compare")
def compare(
    theme_id: str, ctx: AppContext = Depends(get_context), _u: User = Depends(require_viewer)
) -> dict:
    try:
        return {"changes": ctx.themes.compare(theme_id)}
    except ThemeError as exc:
        raise _err(exc) from None


class ForkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None


@router.post("/{theme_id}/fork")
def fork(
    theme_id: str,
    body: ForkBody | None = None,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    try:
        theme = ctx.themes.fork(theme_id, name=(body.name if body else None))
    except ThemeError as exc:
        raise _err(exc) from None
    ctx.audit.record(
        actor=admin.id,
        action="themes.fork",
        detail={"from": theme_id, "id": theme.id, "name": theme.name},
    )
    return ctx.themes.describe(theme.id)


@router.put("/{theme_id}")
async def save(
    theme_id: str,
    body: dict,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    try:
        theme = Theme.model_validate({**body, "id": theme_id})
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=str(exc)) from None
    try:
        ctx.themes.save(theme)
    except ThemeError as exc:
        raise _err(exc) from None
    ctx.audit.record(
        actor=admin.id, action="themes.save", detail={"id": theme_id, "name": theme.name}
    )
    panels, tvs = _worn(ctx, theme_id)
    return {
        **ctx.themes.describe(theme_id),
        "panels_reloaded": await _tell(ctx, panels=panels, tvs=tvs),
    }


@router.post("/{theme_id}/revert")
async def revert_to_original(
    theme_id: str, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    try:
        theme = ctx.themes.revert_to_original(theme_id)
    except ThemeError as exc:
        raise _err(exc) from None
    ctx.audit.record(
        actor=admin.id, action="themes.revert_original", detail={"id": theme_id, "name": theme.name}
    )
    panels, tvs = _worn(ctx, theme_id)
    return {
        **ctx.themes.describe(theme_id),
        "panels_reloaded": await _tell(ctx, panels=panels, tvs=tvs),
    }


@router.delete("/{theme_id}")
def delete(
    theme_id: str, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict:
    theme = ctx.themes.get(theme_id)
    try:
        ctx.themes.delete(theme_id)
    except ThemeError as exc:
        raise _err(exc) from None
    # The name, for Activity: once deleted, the id names nothing.
    ctx.audit.record(
        actor=admin.id,
        action="themes.delete",
        detail={"id": theme_id, "name": theme.name if theme else None},
    )
    return {"deleted": theme_id}
