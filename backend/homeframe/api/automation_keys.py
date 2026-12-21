"""The admin's API keys for the automation API, webhooks and AI assistants
(Settings → API and assistants; docs/AUTOMATION-API.md, "Keys and scopes").

    GET    /api/automation/keys                 the keys, the connected assistants, the
                                                scopes, whether MCP is on
    POST   /api/automation/keys                 make one: {name, scopes, webhook, signed}
    PATCH  /api/automation/keys/{id}            rename it, change its scopes
    POST   /api/automation/keys/{id}/webhook    a new webhook URL (and secret): {signed}
    DELETE /api/automation/keys/{id}/webhook    no webhook any more
    DELETE /api/automation/keys/{id}            revoke it

A key, a webhook id and a webhook secret are each shown once, in the answer
that makes them, and never again: only digests are kept (the secret, which an
HMAC needs whole, in the encrypted secret store). Every change is audited.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api.automation import API_VERSION
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.automation import access, scopes, webhooks
from homeframe.core.context import AppContext
from homeframe.features import registry
from homeframe.models.api_token import AUTOMATION_SCOPE, ApiToken

router = APIRouter(prefix="/api/automation/keys", tags=["automation"])

#: The feature an assistant needs switched on (features/registry.yaml).
MCP_FEATURE = "ai_assistants"
MCP_PATH = "/api/mcp"
HOOK_PATH = f"/api/automation/v{API_VERSION}/hooks/"
#: Keys at most: one per script or assistant, not one per call.
MAX_KEYS = 50


def mcp_enabled(request: Request, ctx: AppContext) -> bool:
    from homeframe.api.features import gates_of

    feature = registry.load().feature(MCP_FEATURE)
    return feature is not None and gates_of(request, ctx).enabled(feature)


def _key(ctx: AppContext, key_id: str) -> ApiToken:
    token = ctx.api_tokens.get(key_id)
    if token is None or token.scope != AUTOMATION_SCOPE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such key.")
    return token


def _scopes(wanted: list[str]) -> list[str]:
    try:
        return scopes.clean(wanted)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _webhook(ctx: AppContext, token: ApiToken, signed: bool) -> tuple[ApiToken, dict[str, Any]]:
    token, webhook_id = ctx.api_tokens.set_webhook(token, signed=signed)
    shown: dict[str, Any] = {"webhook_path": HOOK_PATH + webhook_id}
    if signed:
        secret = webhooks.new_secret()
        ctx.secrets.set(webhooks.secret_key(token.id), secret)
        shown["webhook_secret"] = secret
    else:
        ctx.secrets.delete(webhooks.secret_key(token.id))
    return token, shown


@router.get("")
def list_keys(
    request: Request, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.api.oauth import assistants

    return {
        "keys": [token.public() for token in ctx.api_tokens.list_of(AUTOMATION_SCOPE)],
        # Assistants that signed in with OAuth (api/oauth.py): no key was pasted.
        "assistants": assistants(ctx),
        "scopes": scopes.catalog(),
        "mcp": {"enabled": mcp_enabled(request, ctx), "path": MCP_PATH, "feature": MCP_FEATURE},
    }


class NewKey(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scopes: list[str] = Field(default_factory=lambda: list(scopes.DEFAULT_SCOPES), max_length=16)
    webhook: bool = False
    signed: bool = False


@router.post("", status_code=status.HTTP_201_CREATED)
def create_key(
    body: NewKey,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the key a name.")
    if len(ctx.api_tokens.list_of(AUTOMATION_SCOPE)) >= MAX_KEYS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{MAX_KEYS} keys at most: revoke one first.")
    wanted = _scopes(body.scopes)
    token, plaintext = ctx.api_tokens.create(
        name, created_by=admin.id, scope=AUTOMATION_SCOPE, scopes=wanted
    )
    shown: dict[str, Any] = {}
    if body.webhook:
        token, shown = _webhook(ctx, token, body.signed)
    ctx.audit.record(
        actor=admin.id, action="automation_key.create", target=token.id,
        detail={"name": token.name, "scopes": wanted, "webhook": body.webhook,
                "signed": body.webhook and body.signed},
        request=request,
    )
    # The only time the key (and the webhook's id and secret) are ever sent.
    return {**token.public(), "token": plaintext, **shown}


class KeyChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    scopes: list[str] | None = Field(default=None, max_length=16)


@router.patch("/{key_id}")
def change_key(
    key_id: str,
    body: KeyChange,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    token = _key(ctx, key_id)
    update: dict[str, Any] = {}
    if body.name is not None and body.name.strip():
        update["name"] = body.name.strip()
    if body.scopes is not None:
        update["scopes"] = _scopes(body.scopes)
        # A scope it now holds for good is no longer also a temporary one.
        update["temporary"] = {
            s: u for s, u in token.live_temporary().items() if s not in update["scopes"]
        }
    token = ctx.api_tokens.save(token.model_copy(update=update))
    ctx.audit.record(
        actor=admin.id, action="automation_key.change", target=token.id,
        detail={"name": token.name, **({"scopes": update["scopes"]} if "scopes" in update else {})},
        request=request,
    )
    return token.public()


class WebhookBody(BaseModel):
    signed: bool = False


@router.post("/{key_id}/webhook")
def new_webhook(
    key_id: str,
    body: WebhookBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    token, shown = _webhook(ctx, _key(ctx, key_id), body.signed)
    ctx.audit.record(
        actor=admin.id, action="automation_key.webhook", target=token.id,
        detail={"name": token.name, "signed": body.signed}, request=request,
    )
    return {**token.public(), **shown}


@router.delete("/{key_id}/webhook")
def remove_webhook(
    key_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    token = ctx.api_tokens.clear_webhook(_key(ctx, key_id))
    ctx.secrets.delete(webhooks.secret_key(token.id))
    ctx.audit.record(
        actor=admin.id, action="automation_key.webhook_remove", target=token.id,
        detail={"name": token.name}, request=request,
    )
    return token.public()


@router.delete("/{key_id}")
def revoke_key(
    key_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    token = _key(ctx, key_id)
    ctx.api_tokens.revoke(token.id)
    ctx.secrets.delete(webhooks.secret_key(token.id))
    access.requests_of(ctx).forget_owner(token.id)
    ctx.audit.record(
        actor=admin.id, action="automation_key.revoke", target=token.id,
        detail={"name": token.name}, request=request,
    )
    return {"ok": True}
