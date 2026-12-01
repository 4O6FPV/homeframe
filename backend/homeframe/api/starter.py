"""Starter boards and the starter feature set (core/starter.py, features/starter_set.py).

  GET  /api/starter/rooms/{room_id}?choice=   what the room's starter (or blank) board would be
  POST /api/starter/rooms/{room_id}           {choice}: make it the room's board
  GET  /api/starter/house?choice=             the same for screens in no room
  POST /api/starter/house                     {choice, panel_id?}
  GET  /api/setup/have                        "What do you have?": the checklist, detected ticked
  PUT  /api/setup/have                        {chosen}: keep the answers, turn on the starter set

A board somebody made or changed is never replaced (409, said in a sentence).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from homeframe.api import status as status_api
from homeframe.api.features import gates_of
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core import starter
from homeframe.core.context import AppContext
from homeframe.core.errors import NotFound
from homeframe.features import detect, starter_set
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

router = APIRouter(tags=["starter"])


class MakeBody(BaseModel):
    choice: Literal["starter", "blank"] = "starter"
    #: For the house board: the screen (in no room) to put on it.
    panel_id: str | None = Field(default=None, max_length=64)


@router.get("/api/starter/rooms/{room_id}")
async def room_preview(
    room_id: str,
    choice: Literal["starter", "blank"] = "starter",
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await starter.preview(ctx, room_id, choice)


@router.post("/api/starter/rooms/{room_id}")
async def room_make(
    room_id: str,
    body: MakeBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await starter.make(ctx, room_id, body.choice, admin=admin, request=request)


@router.get("/api/starter/house")
async def house_preview(
    choice: Literal["starter", "blank"] = "starter",
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return await starter.preview(ctx, starter.HOUSE, choice)


@router.post("/api/starter/house")
async def house_make(
    body: MakeBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    panel = None
    if body.panel_id:
        panel = ctx.panels.get(body.panel_id)
        if panel is None:
            raise NotFound("No such screen")
    made = await starter.make(ctx, starter.HOUSE, body.choice, admin=admin, request=request)
    if panel is not None and not panel.dashboard_id:
        from homeframe.panels import registry

        registry.update(
            ctx, panel.id, {"dashboard_id": starter.HOUSE_BOARD}, actor=admin.id, request=request
        )
        made["assigned"] = [panel.id]
    return made


# --- what do you have? --------------------------------------------------------------


def _collection(ctx: AppContext) -> Any:
    return ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)


def _probe(request: Request, ctx: AppContext) -> detect.Probe:
    return detect.Probe(ctx=ctx, request=request, screens=status_api.screens(request, ctx))


@router.get("/api/setup/have")
def get_have(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return starter_set.checklist(_probe(request, ctx), _collection(ctx))


class HaveBody(BaseModel):
    chosen: list[str] = Field(default_factory=list, max_length=32)


@router.put("/api/setup/have")
def put_have(
    body: HaveBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    result = starter_set.apply(
        _probe(request, ctx), _collection(ctx), gates_of(request, ctx), body.chosen
    )
    ctx.audit.record(actor=admin.id, action="setup.have", detail=result, request=request)
    return result
