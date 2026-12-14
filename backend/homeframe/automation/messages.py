"""A message for a person or a room (messages/, docs/MESSAGES.md), as an action
(scope `screens`): Home Assistant's `homeframe.notify_person`, and the same for
the HTTP API, webhooks and assistants. Routed by the messages service, to the
screen nearest the person, else their phone, else it waits until they are home;
the key's name is who it is from."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import SCREENS
from homeframe.core.errors import ServiceError
from homeframe.core.logging import get_logger
from homeframe.messages.model import SCREENS_MAX

log = get_logger(__name__)


class NotifyPersonBody(BaseModel):
    """One of `person` (a `person.*`, its object id or its name) or `room` (a
    room id or name)."""

    person: str | None = Field(default=None, max_length=128,
                               description="Who it is for: a person's name or id.")
    room: str | None = Field(default=None, max_length=128,
                             description="Or a room's name or id, instead of a person.")
    message: str = Field(min_length=1, max_length=300)
    urgent: bool = Field(default=False, description="Shown even at night.")
    hours: float | None = Field(default=None, ge=0, le=7 * 24,
                                description="How long it waits to be seen.")
    deliver: Literal["auto", "phone", "both"] | None = Field(
        default=None,
        description="For a person: auto (where they are, else their phone), phone (only "
        "their phone), or both (their room and their phone). Unset: the person's default.")
    silent: bool = Field(default=False, description="No chime on the screens it shows on.")
    screens: list[str] = Field(
        default_factory=list, max_length=SCREENS_MAX,
        description="The screens it appears on instead of where the rules say (#241): "
        "screen and TV ids. A room's message: that room's screens only. A person's "
        "phone still gets it with deliver both, never with phone.")


@action(
    "notify_person", scope=SCREENS, model=NotifyPersonBody, title="Message a person",
    description="""A short message for one person (or one room): shown on the screen in
    the room they are in, else on their phone, else it waits until they are home. Quiet
    at night unless urgent; private on shared screens until tapped. Name a person or a
    room, not both. `deliver` phone sends it only to their phone, both to their room
    and their phone. `screens` picks the screens it shows on instead.""",
    said="sent a message", target=lambda b: b.person or b.room,
)
async def notify_person(ctx: Any, body: NotifyPersonBody, caller: Caller) -> dict[str, Any]:
    from homeframe.messages.service import messages_of

    try:
        message = messages_of(ctx).send(
            text=body.message, person=body.person, room=body.room, urgent=body.urgent,
            hours=body.hours, sender=caller.token.name, deliver=body.deliver, silent=body.silent,
            screens=body.screens,
        )
    except ServiceError as exc:
        raise ActionError(exc.detail, status=int(exc.status)) from exc
    log.info("automation_notify_person", id=message.id, to_kind=message.to_kind,
             status=message.status)
    return {"ok": True, "id": message.id, "status": message.status, "reason": message.reason}
