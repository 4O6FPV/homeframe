"""The household inbox on a wall screen (#136, from #154; inbox/decide.py).

  GET  /api/wall-inbox           what waits for an adult, where the house turned this on
  POST /api/wall-inbox/decide    approve or decline some of it, with an adult's PIN; one
                                 proposal may be approved with edits (#136)

Off until someone checks **Approve on wall screens** under Inbox settings
(`InboxSettings.wall_approvals`, the `inbox_wall` feature): until then the
list says only that it is off, and a decision is refused.

A wall is shared, so nobody is signed in at it. Every decision needs the PIN
of an adult (chores/household.py `adult_by_pin`, the same PIN that approves a
reward), checked here and never on the screen, and is written as that adult:
their own permissions decide what they may add, as on their phone. A child has
no PIN, so a child never approves what they shared. Wrong PINs share the
wall's budget with the chore chart's (five in five minutes).

Editing on a wall (#136) is approving with edits, as on a phone: one proposal
at a time, the same PIN, the same permissions (`decide.approve` checks the
adult's profile before anything is written, and `decide._edited` checks each
edit). Nothing is changed and left waiting.

Their own prefix, not under /api/inbox/: there `{id}` routes would take "wall".
Someone's own app has its own inbox (api/inbox_phone.py) and is told this one
is off.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import ServiceError
from homeframe.core.logging import get_logger
from homeframe.inbox import decide
from homeframe.inbox.settings import WALL_FEATURE, settings_of
from homeframe.panels.inbox import inbox_of
from homeframe.storage.json_store import RecordNotFound

log = get_logger(__name__)

router = APIRouter(prefix="/api/wall-inbox", tags=["inbox"])

#: What a wall is told about a proposal: enough to say yes or no to it.
PROPOSAL_FIELDS = ("id", "kind", "title", "all_day", "start", "end", "location", "repeat",
                   "due", "date", "slot")
#: Decided in one go, with one PIN.
BATCH_MAX = 30
#: Every field an edit may name (decide.EDITABLE, whatever the kind).
EDITABLE_KEYS = sorted({key for keys in decide.EDITABLE.values() for key in keys})


def enabled(ctx: Any, who: Any) -> bool:
    """Whether this screen offers the inbox: the house turned it on, and it is
    a room's screen or an adult's session, never someone's own app."""
    from homeframe.chores.household import is_adult
    from homeframe.features.gates import feature_on
    from homeframe.panels.personal import owner

    if not settings_of(ctx).get().wall_approvals or not feature_on(ctx, WALL_FEATURE):
        return False
    if isinstance(who, User):
        return is_adult(ctx, who)
    return owner(ctx, who) is None


def _view(ctx: Any) -> dict[str, Any]:
    items = []
    count = 0
    for record in inbox_of(ctx).pending():
        waiting = [
            {k: proposal.get(k) for k in PROPOSAL_FIELDS if proposal.get(k) not in (None, "")}
            | {"error": str(proposal.get("error") or "")}
            for proposal in record.get("proposals") or []
            if proposal.get("status") == "proposed"
        ]
        if not waiting:
            continue
        count += len(waiting)
        items.append({
            "id": record["id"],
            "title": record.get("title") or record.get("note") or record.get("name") or "",
            "kind": record.get("kind"),
            "by_name": record.get("by_name") or "",
            "at": record.get("at"),
            "proposals": waiting,
        })
    return {"enabled": True, "count": count, "items": items}


@router.get("")
def wall_inbox(ctx: AppContext = Depends(get_context), who=Depends(require_viewer)) -> dict:
    if not enabled(ctx, who):
        return {"enabled": False, "count": 0, "items": []}
    return _view(ctx)


class Chosen(BaseModel):
    item: str = Field(min_length=1, max_length=64)
    proposal: str = Field(min_length=1, max_length=64)


class WallDecision(BaseModel):
    action: Literal["approve", "reject"]
    pin: str = Field(default="", max_length=12)
    proposals: list[Chosen] = Field(min_length=1, max_length=BATCH_MAX)
    # What was changed on the wall before approving: one proposal, approved.
    edits: dict[str, Any] | None = Field(default=None, max_length=len(EDITABLE_KEYS))


def _refuse(code: int, words: str, name: str) -> HTTPException:
    return HTTPException(code, detail={"error": words, "code": name})


@router.post("/decide")
async def wall_decide(
    body: WallDecision, request: Request, ctx: AppContext = Depends(get_context),
    who=Depends(require_viewer),
) -> dict:
    """Decide the chosen proposals as the adult whose PIN this is. The answer is
    the list as it stands now, `by` (who decided) and `failed`: what could not
    be added, each with why; those stay waiting."""
    from homeframe.api import chores as chores_api
    from homeframe.chores.household import adult_by_pin

    if not enabled(ctx, who):
        raise _refuse(status.HTTP_403_FORBIDDEN,
                      "Approving on wall screens is off (Inbox settings, in the admin).", "off")
    if body.edits is not None:
        if body.action != "approve" or len(body.proposals) != 1:
            raise _refuse(status.HTTP_422_UNPROCESSABLE_CONTENT,
                          "Edit one proposal at a time, and approve it.", "edit_one")
        if set(body.edits) - set(EDITABLE_KEYS):
            raise _refuse(status.HTTP_422_UNPROCESSABLE_CONTENT,
                          "That cannot be changed here.", "edit_field")
    key = f"chores-pin:{getattr(who, 'id', 'unknown')}"
    if not body.pin:
        raise _refuse(status.HTTP_403_FORBIDDEN, "A grown-up's PIN is needed for this",
                      "pin_required")
    limiter = chores_api.PIN_LIMITER
    if not limiter.allows(key):
        raise _refuse(status.HTTP_429_TOO_MANY_REQUESTS,
                      "Too many wrong PINs. Try again in a few minutes", "rate_limited")
    # Argon2 per candidate: off the event loop.
    adult = await asyncio.to_thread(adult_by_pin, ctx, body.pin)
    if adult is None:
        limiter.check(key)
        log.warning("inbox_wall_pin_rejected", by=key)
        raise _refuse(status.HTTP_403_FORBIDDEN, "That PIN is not a grown-up's", "pin_wrong")
    decider = decide.wall_decider(ctx, adult)
    failed: list[dict[str, str]] = []
    done = 0
    for chosen in body.proposals:
        try:
            if body.action == "reject":
                decide.reject(ctx, chosen.item, chosen.proposal, decider, request=request)
            else:
                await decide.approve(ctx, chosen.item, chosen.proposal, decider,
                                     body.edits, request=request)
            done += 1
        except (ServiceError, RuntimeError, RecordNotFound) as exc:
            # Only a ServiceError carries a sentence meant for the person; anything
            # else is logged and answered in fixed words.
            if isinstance(exc, RecordNotFound):
                words = "That item is no longer in the inbox."
            elif isinstance(exc, ServiceError):
                words = exc.detail[:300]
            else:
                log.warning("inbox_wall_decide_failed", item=chosen.item,
                            error=type(exc).__name__)
                words = "It could not be added."
            failed.append({"item": chosen.item, "proposal": chosen.proposal,
                           "error": words})
    ctx.audit.record(
        actor=f"user:{adult.id}", action="inbox.wall_decide", request=request,
        target=str(getattr(who, "id", "")),
        detail={"action": body.action, "done": done, "failed": len(failed),
                **({"edited": sorted(body.edits)} if body.edits else {})},
    )
    return {**_view(ctx), "by": decider.name, "done": done, "failed": failed}
