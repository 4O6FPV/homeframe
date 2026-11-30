"""Bedroom presence and the sleep guess: the admin's settings (sleep/service.py).

- `GET /api/sleep`: every configured room's occupancy and sleep guess with
  why, and every tablet's counting.
- `GET /api/sleep/rooms/{room_id}`: one room's settings and state (`config`
  null when it has none); `PUT` sets them (a whole `RoomSleepConfig`),
  `DELETE` removes them and the room's sensors with them.
- `GET/PUT /api/panels/{panel_id}/android/presence`: a tablet's on-device
  person/dog counting, `{"enabled", "fps"}` (PUT takes either or both).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.sleep.config import RoomSleepConfig
from homeframe.sleep.service import sleep_of

router = APIRouter(prefix="/api", tags=["sleep"])


class PresenceBody(BaseModel):
    enabled: bool | None = None
    fps: float | None = Field(default=None, ge=0.1, le=10.0)


@router.get("/sleep")
def sleep_now(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return sleep_of(ctx).snapshot()


@router.get("/sleep/rooms/{room_id}")
def get_room(
    room_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if ctx.panels.get_room(room_id) is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return sleep_of(ctx).room_view(room_id)


@router.put("/sleep/rooms/{room_id}")
def put_room(
    room_id: str, body: RoomSleepConfig, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return sleep_of(ctx).set_room_config(room_id, body, actor=admin.id, request=request)


@router.delete("/sleep/rooms/{room_id}")
def delete_room(
    room_id: str, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    sleep_of(ctx).delete_room_config(room_id, actor=admin.id, request=request)
    return {"ok": True}


@router.get("/panels/{panel_id}/android/presence")
def get_presence(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if ctx.panels.get(panel_id) is None:
        raise HTTPException(status_code=404, detail="Panel not found")
    return sleep_of(ctx).panel_view(panel_id)


@router.put("/panels/{panel_id}/android/presence")
def put_presence(
    panel_id: str, body: PresenceBody, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    sent = {key: getattr(body, key) for key in body.model_fields_set}
    return sleep_of(ctx).set_panel_presence(panel_id, sent, actor=admin.id, request=request)
