"""What connected assistants may do, and what they ask for, in the admin
(#239; automation/access.py; docs/AUTOMATION-API.md, "Asking for more").

    PATCH  /api/automation/assistants/{id}           rename it, change its scopes, in place
    DELETE /api/automation/access/{id}/{scope}       take one scope back, now (a key or an
                                                     assistant; for good or for a while)
    GET    /api/automation/requests                  what assistants asked for, waiting
    POST   /api/automation/requests/{id}/approve     {scopes, hours}: do it
    POST   /api/automation/requests/{id}/deny        don't

Admin sessions only (`require_admin`): an API key or an assistant's token
cannot reach any of these, so nothing an assistant holds lets it approve its
own request. Every decision is in the audit trail and Settings → Activity.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.automation import access, oauth
from homeframe.core.context import AppContext

router = APIRouter(prefix="/api/automation", tags=["automation"])


def _owner(ctx: AppContext, owner_id: str) -> access.Owner:
    owner = access.owner_of(ctx, owner_id)
    if owner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such assistant.")
    return owner


class AssistantChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    scopes: list[str] | None = Field(default=None, max_length=16)


@router.patch("/assistants/{grant_id}")
def change_assistant(
    grant_id: str,
    body: AssistantChange,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """A connected assistant's name and scopes, changed without a new sign-in.
    Its token follows at once: a scope taken away stops working now."""
    owner = _owner(ctx, grant_id)
    if owner.kind != "assistant":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such assistant.")
    name = oauth.clean_name(body.name, owner.name) if body.name is not None else None
    try:
        changed = access.set_access(ctx, owner, scopes=body.scopes, name=name)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such assistant.") from exc
    ctx.audit.record(
        actor=admin.id, action="assistant.change", target=changed.id,
        detail={"name": changed.name,
                **({"scopes": list(changed.scopes)} if body.scopes is not None else {})},
        request=request,
    )
    grant = ctx.oauth.grants.get(changed.id)
    user = ctx.users.get(grant.user_id) if grant is not None else None
    return grant.public(approved_by=user.name if user else None) if grant else {"ok": True}


@router.delete("/access/{owner_id}/{scope}")
def take_back(
    owner_id: str,
    scope: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    owner = _owner(ctx, owner_id)
    if scope not in owner.holds():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "It does not have that.")
    try:
        access.take_back(ctx, owner, scope)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such assistant.") from exc
    ctx.audit.record(
        actor=admin.id, action="access.take_back", target=owner.id,
        detail={"name": owner.name, "scope": scope, "kind": owner.kind}, request=request,
    )
    return {"ok": True}


@router.get("/requests")
def list_requests(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    store = access.requests_of(ctx)
    out = []
    for record in store.list():
        if access.owner_of(ctx, str(record.get("owner_id") or "")) is None:
            # Revoked or disconnected since: what it asked goes with it.
            store.remove(record["id"])
            continue
        out.append(access.view(ctx, record))
    return {"requests": out}


class Approval(BaseModel):
    #: An access request: the scopes approved, the ones asked or fewer.
    scopes: list[str] | None = Field(default=None, max_length=16)
    #: An access request: for how many hours; None until taken back.
    hours: int | None = Field(default=None, ge=1, le=access.MAX_HOURS)


_SAID = {"access": "access.approve", "rule": "assistant_request.rule",
         "board_copy": "assistant_request.board_copy"}


@router.post("/requests/{request_id}/approve")
async def approve(
    request_id: str,
    body: Approval,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    store = access.requests_of(ctx)
    record = store.get(request_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That request is no longer waiting.")
    try:
        done = await access.approve(ctx, record, scopes=body.scopes, hours=body.hours)
    except access.Refused as exc:
        if exc.status == 404:
            store.remove(request_id)
        raise HTTPException(exc.status, exc.message) from exc
    store.remove(request_id)
    ctx.audit.record(
        actor=admin.id, action=_SAID[record["kind"]], target=str(record.get("owner_id")),
        detail={**done, "reason": record.get("reason", "")}, request=request,
    )
    if record["kind"] == "rule":
        ctx.audit.record(actor=admin.id, action="rule.save", target=done["rule"],
                         request=request)
    return {"ok": True, **done}


@router.post("/requests/{request_id}/deny")
def deny(
    request_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    record = access.requests_of(ctx).remove(request_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That request is no longer waiting.")
    ctx.audit.record(
        actor=admin.id, action="assistant_request.deny", target=str(record.get("owner_id")),
        detail={"name": record.get("owner_name", ""), "kind": record["kind"]}, request=request,
    )
    return {"ok": True}
