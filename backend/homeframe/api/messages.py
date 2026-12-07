"""Messages for people and rooms (messages/service.py, docs/MESSAGES.md).

  GET  /api/messages                 admin: the history, the household, the rooms, the setting
  POST /api/messages                 admin: send one to a person or a room
  POST /api/messages/{id}/cancel     admin: take one off every screen
  PUT  /api/messages/settings        admin: who sees the words (privacy), the chime

  GET  /api/messages/here            a screen or phone: what it shows now (the
                                     cold start; changes are pushed)
  POST /api/messages/{id}/show       a screen: the words of a private one (Show)
  POST /api/messages/{id}/seen       a screen: Got it, gone everywhere
  GET|POST /api/messages/{id}/opened?k=
                                     a phone notification tapped or its Got it
                                     (messages/push.py): a link signed for that
                                     message is its only credential; GET goes on
                                     to the board

A screen is its panel when it holds a panel's token, else the signed-in
account's phone (its viewer key): a screen can only see, show or clear what
is routed to it.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from homeframe.auth.deps import current_panel, get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.messages import world
from homeframe.messages.model import MAX_HOURS, SCREENS_MAX, TEXT_MAX
from homeframe.messages.service import messages_of
from homeframe.rules.presence import viewer_key

router = APIRouter(prefix="/api/messages", tags=["messages"])


class SendBody(BaseModel):
    person: str | None = Field(default=None, max_length=128)
    room: str | None = Field(default=None, max_length=128)
    text: str = Field(min_length=1, max_length=TEXT_MAX)
    urgent: bool = False
    hours: float | None = Field(default=None, ge=0, le=MAX_HOURS)
    # "auto" where they are, "phone" only their phone, "both"; unset is the
    # person's own default (docs/MESSAGES.md).
    deliver: Literal["auto", "phone", "both"] | None = None
    # No chime on the screens it shows on.
    silent: bool = False
    # The screens it appears on (#127): panel ids and TV ids; unset is where
    # the rules say (docs/MESSAGES.md, "Choosing the screens").
    screens: list[Annotated[str, Field(max_length=128)]] | None = Field(
        default=None, max_length=SCREENS_MAX)


class SettingsBody(BaseModel):
    privacy: Literal["away", "always", "never"] | None = None
    # A chime when a message arrives on a room's screen.
    chime: bool | None = None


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
    phones = world.phones_of(ctx)
    return {
        "messages": service.history(),
        # `phone`: a phone to send to (a personal app paired, or a signed-in
        # phone); `deliver`: their default.
        "people": [
            {
                "entity_id": e,
                "name": n,
                "phone": bool(phones.get(e)) or world.has_push(ctx, e),
                "deliver": world.deliver_of(ctx, e),
            }
            for e, n in service.people()
        ],
        "rooms": [
            {"id": i, "name": n}
            for i, n in sorted(service.rooms().items(), key=lambda pair: pair[1].casefold())
        ],
        # The screens a message can be sent to by choice (#127).
        "screens": service.screens(),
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
        deliver=body.deliver,
        silent=body.silent,
        screens=body.screens,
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
    service = messages_of(ctx)
    if body.privacy is not None:
        service.set_privacy(body.privacy)
    if body.chime is not None:
        service.set_chime(body.chime)
    return service.settings.model_dump(mode="json")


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


async def _opened(ctx: AppContext, message_id: str, k: str) -> bool:
    from homeframe.messages import push

    message_id = message_id[:32]
    if not push.signed(ctx, message_id, k):
        return False
    return await messages_of(ctx).seen_on_phone(message_id, "push:link")


@router.get("/{message_id}/opened")
async def opened(
    message_id: str, k: str = Query(default="", max_length=64),
    ctx: AppContext = Depends(get_context),
) -> RedirectResponse:
    """A tap on a phone notification: seen, then their board (sign-in as usual)."""
    await _opened(ctx, message_id, k)
    return RedirectResponse("/", status_code=303)


@router.post("/{message_id}/opened")
async def opened_action(
    message_id: str, k: str = Query(default="", max_length=64),
    ctx: AppContext = Depends(get_context),
) -> dict[str, Any]:
    """ntfy's Got it button."""
    return {"ok": await _opened(ctx, message_id, k)}
