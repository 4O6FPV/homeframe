"""Send the shopping list to a Kroger cart (#136; groceries/kroger.py). Admin only.

  GET    /api/kroger                 the settings (the secret only as "one is stored")
  PUT    /api/kroger                 save them
  POST   /api/kroger/sign-in         the link to Kroger's sign-in page
  GET    /api/kroger/callback        where Kroger sends the browser back
  POST   /api/kroger/finish          the address the browser landed on, pasted back
  DELETE /api/kroger/sign-in         sign out (forget the token)
  GET    /api/kroger/stores?zip=     Kroger's stores near a ZIP code, to pick from
  POST   /api/kroger/match           a list's items, each with products to choose from
  POST   /api/kroger/cart            the chosen products into the cart (and remembered)
  DELETE /api/kroger/matches/{key}   forget a remembered choice
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from homeframe.auth.deps import entity_scope, get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.groceries.kroger import CART_MAX, UPC_PATTERN, KrogerError, KrogerSettings, kroger_of

router = APIRouter(prefix="/api/kroger", tags=["groceries"])


def _plain(exc: KrogerError) -> Invalid:
    if exc.status in (401, 403):
        return Invalid("Kroger refused the client ID or secret. Check them in your Kroger app.")
    return Invalid(f"Kroger: {exc}" if str(exc) else "Kroger did not answer. Try again.")


class SettingsBody(KrogerSettings):
    #: None keeps the stored secret; "" forgets it.
    client_secret: str | None = Field(default=None, max_length=500)


@router.get("")
def read(ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
         ) -> dict[str, Any]:
    return kroger_of(ctx).public()


@router.put("")
def write(body: SettingsBody, request: Request, ctx: AppContext = Depends(get_context),
          admin: User = Depends(require_admin)) -> dict[str, Any]:
    kroger = kroger_of(ctx)
    secret = body.client_secret.strip() if body.client_secret is not None else None
    kroger.save(KrogerSettings.model_validate(body.model_dump(exclude={"client_secret"})),
                secret)
    ctx.audit.record(actor=f"user:{admin.id}", action="groceries.kroger_settings",
                     request=request, detail={"enabled": body.enabled})
    return kroger.public()


@router.post("/sign-in")
def sign_in(ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
            ) -> dict[str, str]:
    return {"url": kroger_of(ctx).sign_in_link()}


@router.delete("/sign-in")
def sign_out(request: Request, ctx: AppContext = Depends(get_context),
             admin: User = Depends(require_admin)) -> dict[str, Any]:
    kroger_of(ctx).disconnect()
    ctx.audit.record(actor=f"user:{admin.id}", action="groceries.kroger_sign_out",
                     request=request)
    return kroger_of(ctx).public()


@router.get("/callback")
async def callback(
    request: Request, code: str = Query(default="", max_length=2000),
    state: str = Query(default="", max_length=200), error: str = Query(default="", max_length=200),
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> RedirectResponse:
    said = "kroger=refused"
    if not error:
        try:
            await kroger_of(ctx).finish(code, state)
            said = "kroger=connected"
            ctx.audit.record(actor=f"user:{admin.id}", action="groceries.kroger_sign_in",
                             request=request)
        except Invalid:
            said = "kroger=failed"
    return RedirectResponse(url=f"/admin?{said}#/settings/connection-kroger", status_code=303)


class FinishBody(BaseModel):
    address: str = Field(min_length=1, max_length=4000)


@router.post("/finish")
async def finish(body: FinishBody, request: Request, ctx: AppContext = Depends(get_context),
                 admin: User = Depends(require_admin)) -> dict[str, Any]:
    await kroger_of(ctx).finish_from(body.address)
    ctx.audit.record(actor=f"user:{admin.id}", action="groceries.kroger_sign_in",
                     request=request)
    return kroger_of(ctx).public()


@router.get("/stores")
async def stores(zip_code: str = Query(alias="zip", min_length=1, max_length=10),
                 ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
                 ) -> dict[str, Any]:
    try:
        return {"stores": await kroger_of(ctx).stores(zip_code.strip())}
    except KrogerError as exc:
        raise _plain(exc) from None


class MatchBody(BaseModel):
    list_id: str = Field(default="", max_length=255, alias="list")


@router.post("/match")
async def match(body: MatchBody, ctx: AppContext = Depends(get_context),
                _admin: User = Depends(require_admin),
                scope: set[str] | None = Depends(entity_scope)) -> dict[str, Any]:
    """What is still to buy on the list "Share the list" reads, each with products."""
    from homeframe.api.groceries import _open_items, _picked

    target, lists, chosen, name = await _picked(ctx, body.list_id, "", scope)
    items = await _open_items(ctx, target, chosen)
    try:
        matched = await kroger_of(ctx).match(items)
    except KrogerError as exc:
        raise _plain(exc) from None
    return {"lists": lists, "list": chosen, "name": name, "items": matched,
            "more": max(0, len(items) - len(matched))}


class Pick(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    upc: str = Field(pattern=UPC_PATTERN)
    description: str = Field(default="", max_length=200)
    size: str = Field(default="", max_length=60)
    quantity: int = Field(default=1, ge=1, le=99)


class CartBody(BaseModel):
    items: list[Pick] = Field(min_length=1, max_length=CART_MAX)


@router.post("/cart")
async def cart(body: CartBody, request: Request, ctx: AppContext = Depends(get_context),
               admin: User = Depends(require_admin)) -> dict[str, Any]:
    try:
        added = await kroger_of(ctx).add_to_cart([p.model_dump() for p in body.items])
    except KrogerError as exc:
        if exc.status == 401:
            raise Invalid("Kroger signed Homeframe out. Sign in to Kroger again.") from None
        raise _plain(exc) from None
    ctx.audit.record(actor=f"user:{admin.id}", action="groceries.kroger_cart",
                     request=request, detail={"count": added})
    return {"added": added}


@router.delete("/matches/{key}")
def forget(key: str, ctx: AppContext = Depends(get_context),
           _admin: User = Depends(require_admin)) -> dict[str, bool]:
    return {"ok": kroger_of(ctx).forget(key)}
