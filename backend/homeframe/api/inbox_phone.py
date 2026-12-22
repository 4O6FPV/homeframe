"""The household inbox on someone's own phone (#52; inbox/decide.py).

  GET  /api/agent/personal/inbox                      what waits for this person
  POST /api/agent/personal/inbox/{id}/proposals/{pid} approve (with edits) or reject
  POST /api/agent/personal/inbox/telegram-code        a code that links this person's
                                                      Telegram to the house's bot
  POST /api/agent/personal/inbox/signal-code          the same for the house's Signal number

The app's key from the header alone, as every write route of someone's own
app (api/agent.py `_personal_app`). An adult whose profile may use the
calendar sees the whole inbox; anyone else sees what they shared themselves,
and decides only what their profile allows (a Kid's list item, never a
calendar event). The calendars and lists to choose from when editing are the
ones Quick add offers (`GET /api/agent/personal/quick`).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from homeframe.auth.deps import get_context
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.inbox import decide
from homeframe.inbox.service import waiting_for
from homeframe.panels.inbox import inbox_of

log = get_logger(__name__)

router = APIRouter(prefix="/api/agent/personal/inbox", tags=["agent"])

PROPOSAL_FIELDS = (
    "id", "kind", "status", "title", "confidence", "source", "who", "all_day", "start", "end",
    "location", "repeat", "rrule", "calendar", "list", "due", "date", "slot", "warnings",
    "error", "decided_by",
)


def _decider(ctx: Any, panel: Any) -> decide.Decider:
    from homeframe.panels.personal import owner

    account = owner(ctx, panel)
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose whose app this is in the admin.")
    return decide.phone_decider(ctx, panel, account)


def waiting(ctx: Any, panel: Any) -> list[dict[str, Any]]:
    """For the app's poll: items with proposals this person can see, to notify."""
    try:
        who = _decider(ctx, panel)
    except HTTPException:
        return []
    if not who.may:
        return []
    return waiting_for(ctx, who.only_by)


def _phone(record: dict[str, Any], who: decide.Decider) -> dict[str, Any]:
    proposals = []
    for proposal in record.get("proposals") or []:
        entry = {k: proposal.get(k) for k in PROPOSAL_FIELDS if k in proposal}
        entry["may"] = who.refusal(proposal.get("kind", "event")) is None
        proposals.append(entry)
    return {
        "id": record["id"], "kind": record.get("kind"), "title": record.get("title") or "",
        "note": record.get("note") or "", "name": record.get("name") or "",
        "by_name": record.get("by_name") or "", "at": record.get("at"),
        "status": record.get("status"),
        "reading": (record.get("reading") or {}).get("state", "none"),
        "proposals": proposals,
    }


async def _app(request: Request, ctx: AppContext) -> Any:
    from homeframe.api.agent import _personal_app

    return await _personal_app(request, ctx)


@router.get("")
async def phone_inbox(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    panel = await _app(request, ctx)
    who = _decider(ctx, panel)
    items = [
        _phone(r, who) for r in inbox_of(ctx).pending()
        if who.only_by is None or r.get("by") == who.only_by
    ]
    return {"items": items, "may": sorted(who.may)}


@router.post("/telegram-code")
async def phone_telegram_code(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """For the owner of this app only: their own Telegram, never someone else's."""
    from homeframe.inbox.telegram import bot_of
    from homeframe.panels.personal import owner

    panel = await _app(request, ctx)
    account = owner(ctx, panel)
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose whose app this is in the admin.")
    made = bot_of(ctx).make_code(account.id)
    ctx.audit.record(actor=f"panel:{panel.id}", action="inbox.telegram_code",
                     target=account.id, request=request)
    return made


@router.post("/signal-code")
async def phone_signal_code(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The same for Signal (inbox/signal_bot.py): the owner of this app only."""
    from homeframe.inbox.signal_bot import bot_of
    from homeframe.panels.personal import owner

    panel = await _app(request, ctx)
    account = owner(ctx, panel)
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose whose app this is in the admin.")
    made = bot_of(ctx).make_code(account.id)
    ctx.audit.record(actor=f"panel:{panel.id}", action="inbox.signal_code",
                     target=account.id, request=request)
    return made


class PhoneDecision(BaseModel):
    action: Literal["approve", "reject"]
    edits: dict[str, Any] | None = None


@router.post("/{item_id}/proposals/{proposal_id}")
async def phone_decide(
    item_id: str, proposal_id: str, body: PhoneDecision, request: Request,
    ctx: AppContext = Depends(get_context),
) -> dict:
    panel = await _app(request, ctx)
    who = _decider(ctx, panel)
    if body.action == "reject":
        record = decide.reject(ctx, item_id, proposal_id, who, request=request)
    else:
        try:
            record = await decide.approve(ctx, item_id, proposal_id, who, body.edits,
                                          request=request)
        except RuntimeError as exc:
            log.info("inbox_phone_approve_failed", panel=panel.id, error=str(exc)[:200])
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return _phone(record, who)
