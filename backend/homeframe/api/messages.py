"""Messages for people and rooms (messages/service.py, docs/MESSAGES.md).

  GET  /api/messages                 admin: the history, the household, the rooms, the setting
  POST /api/messages                 admin: send one to a person or a room
  POST /api/messages/{id}/cancel     admin: take one off every screen
  PUT  /api/messages/settings        admin: who sees the words (privacy)

  GET  /api/messages/here            a screen or phone: what it shows now (the
                                     cold start; changes are pushed)
  POST /api/messages/{id}/show       a screen: the words of a private one (Show)
  POST /api/messages/{id}/seen       a screen: Got it, gone everywhere

A screen is its panel when it holds a panel's token, else the signed-in
account's phone (its viewer key): a screen can only see, show or clear what
is routed to it.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from homeframe.auth.deps import current_panel, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.messages.model import MAX_HOURS, TEXT_MAX
from homeframe.messages.service import messages_of
from homeframe.rules.presence import viewer_key

router = APIRouter(prefix="/api/messages", tags=["messages"])


class SendBody(BaseModel):
    person: str | None = Field(default=None, max_length=128)
    room: str | None = Field(default=None, max_length=128)
    text: str = Field(min_length=1, max_length=TEXT_MAX)
    urgent: bool = False
    hours: float | None = Field(default=None, ge=0, le=MAX_HOURS)


class SettingsBody(BaseModel):
    privacy: Literal["away", "always", "never"]


def _key(viewer: Any, panel: Any) -> str:
    """The directive key of the screen asking."""
    if panel is not None:
        return str(panel.id)
    return viewer_key(viewer.id)


@router.get("")
def overview(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    service = messages_of(ctx)
    return {
        "messages": service.history(),
        "people": [{"entity_id": e, "name": n} for e, n in service.people()],
        "rooms": [
            {"id": i, "name": n}
            for i, n in sorted(service.rooms().items(), key=lambda pair: pair[1].casefold())
        ],
        "settings": service.settings.model_dump(mode="json"),
    }


@router.post("")
async def send(
    body: SendBody, ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin)
) -> dict[str, Any]:
    message = messages_of(ctx).send(
        text=body.text,
        person=body.person,
        room=body.room,
        urgent=body.urgent,
        hours=body.hours,
        sender=admin.name or admin.id,
    )
    return {"ok": True, "message": message.for_admin()}


@router.post("/{message_id}/cancel")
async def cancel(
    message_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"ok": True, "message": messages_of(ctx).cancel(message_id[:32]).for_admin()}


@router.put("/settings")
async def save_settings(
    body: SettingsBody,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return messages_of(ctx).set_privacy(body.privacy).model_dump(mode="json")


@router.get("/here")
def here(
    ctx: AppContext = Depends(get_context),
    viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict[str, Any]:
    return {"messages": messages_of(ctx).for_key(_key(viewer, panel))}


@router.post("/{message_id}/show")
async def show(
    message_id: str,
    ctx: AppContext = Depends(get_context),
    viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict[str, Any]:
    return {"id": message_id, "text": messages_of(ctx).reveal(message_id[:32], _key(viewer, panel))}


@router.post("/{message_id}/seen")
async def seen(
    message_id: str,
    ctx: AppContext = Depends(get_context),
    viewer=Depends(require_viewer),
    panel=Depends(current_panel),
) -> dict[str, Any]:
    await messages_of(ctx).acknowledge(message_id[:32], _key(viewer, panel))
    return {"ok": True}
