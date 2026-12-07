"""Screensaver profiles (models/screensaver.py): list, make, change, delete.

Which screens use a profile is part of every answer, because that is what a
person deciding to change one needs to know. Saving a profile re-applies it
to the walls that use it and to the TVs (who pick it up on their next config).
"""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.screensavers import apply_to_walls
from homeframe.models.screensaver import DEFAULT_SCREENSAVER, Effect, Screensaver, Style
from homeframe.pictures.rotation import ScreensaverOrder
from homeframe.pictures.rules import PhotoRules
from homeframe.pictures.shape import FitToScreen
from homeframe.storage.screensavers import ScreensaverInUse
from homeframe.tv import store as tv_store

router = APIRouter(prefix="/api/screensavers", tags=["screensavers"])


class ScreensaverBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    albums: list[str] = Field(default_factory=list, max_length=32)
    memories: bool = False
    start_after_minutes: int = Field(default=10, ge=1, le=240)
    interval_seconds: int = Field(default=30, ge=5, le=3600)
    effect: Effect = "crossfade_pan"
    fit_to_screen: FitToScreen = "all"
    order: ScreensaverOrder = "shuffle"
    videos: bool = False
    leave_out: list[str] = Field(default_factory=list, max_length=32)
    rules: PhotoRules = Field(default_factory=PhotoRules)
    caption: bool = False
    caption_place: bool = False
    style: Style = "window"
    show_clock: bool = True
    show_weather: bool = True
    show_next_event: bool = True


def _users(ctx: AppContext) -> dict[str, list[dict[str, str]]]:
    """Profile id -> the screens using it (walls and TVs)."""
    out: dict[str, list[dict[str, str]]] = {}
    for panel in ctx.panels.list():
        out.setdefault(panel.screensaver_id or DEFAULT_SCREENSAVER, []).append(
            {"kind": "wall", "id": panel.id, "name": panel.name})
    try:
        tvs = tv_store.q("select id, name, config from tvs")
    except Exception:  # noqa: BLE001 - no TV store on this server
        tvs = []
    for tv in tvs:
        chosen = json.loads(tv["config"]).get("screensaver_id") or DEFAULT_SCREENSAVER
        out.setdefault(chosen, []).append({"kind": "tv", "id": tv["id"], "name": tv["name"]})
    return out


def _view(profile: Screensaver, users: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    return {**profile.model_dump(mode="json"), "used_by": users.get(profile.id, [])}


async def _push_tvs(ids: list[str]) -> None:
    from homeframe.tv.admin import push_config

    for tv_id in ids:
        await push_config(tv_id)


@router.get("")
def list_screensavers(
    ctx: AppContext = Depends(get_context), _: User = Depends(require_admin)
) -> dict:
    users = _users(ctx)
    profiles = ctx.screensavers.list() or [ctx.screensavers.resolve(None)]
    return {"screensavers": [_view(p, users) for p in profiles]}


def _slug(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "screensaver"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


@router.post("", status_code=status.HTTP_201_CREATED)
def create_screensaver(
    body: ScreensaverBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    profile = Screensaver(
        id=_slug(body.name, {p.id for p in ctx.screensavers.list()}), **body.model_dump()
    )
    ctx.screensavers.put(profile)
    ctx.audit.record(
        actor=admin.id, action="screensaver.create", target=profile.id, request=request
    )
    return _view(profile, _users(ctx))


@router.put("/{screensaver_id}")
async def update_screensaver(
    screensaver_id: str,
    body: ScreensaverBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    if ctx.screensavers.get(screensaver_id) is None and screensaver_id != DEFAULT_SCREENSAVER:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such screensaver")
    profile = ctx.screensavers.put(Screensaver(id=screensaver_id, **body.model_dump()))
    apply_to_walls(ctx, only=screensaver_id)
    users = _users(ctx)
    await _push_tvs([u["id"] for u in users.get(screensaver_id, []) if u["kind"] == "tv"])
    ctx.audit.record(
        actor=admin.id, action="screensaver.update", target=screensaver_id, request=request
    )
    return _view(profile, users)


@router.delete("/{screensaver_id}")
def delete_screensaver(
    screensaver_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    using = [u["name"] for u in _users(ctx).get(screensaver_id, [])]
    try:
        ctx.screensavers.delete(screensaver_id, using)
    except ScreensaverInUse as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Still used by: {', '.join(exc.used_by)}"
        ) from exc
    ctx.audit.record(
        actor=admin.id, action="screensaver.delete", target=screensaver_id, request=request
    )
    return {"ok": True}
