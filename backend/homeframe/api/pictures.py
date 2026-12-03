"""The picture library's connections (Immich) for the admin's Connections page.

Albums and uploads are still served under /api/tv-hub (they began as the TV
hub's); they move here when the TV side stops being a separate area.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.ha.errors import HAInvalidURL
from homeframe.ha.urls import normalize_base_url
from homeframe.pictures.library import STATUS_KEY, note_probe

router = APIRouter(prefix="/api/pictures", tags=["pictures"])


class ImmichRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    # Omitted: keep the stored key.
    api_key: str | None = Field(default=None, max_length=512)


@router.get("/immich")
async def immich_status(
    ctx: AppContext = Depends(get_context), _: User = Depends(require_admin)
) -> dict:
    # Asked of Immich each time the page looks: `verified` was only set by the
    # form's Save, so a key adopted from the environment read "not connected"
    # while the TVs showed its memories (2026-10-31).
    status = ctx.immich_config.to_public()
    if status["configured"]:
        result = await ctx.immich_config.test()
        live = bool(result.get("ok"))
        note_probe(ctx.status, result)
        if live != status["verified"]:
            ctx.immich_config.save(ctx.immich_config.url(), verified=live)
            status = ctx.immich_config.to_public()
    return status


@router.post("/immich")
async def save_immich(
    body: ImmichRequest, ctx: AppContext = Depends(get_context), _: User = Depends(require_admin)
) -> dict:
    try:
        base_url = normalize_base_url(body.base_url)
    except HAInvalidURL as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    ctx.immich_config.save(base_url, api_key=body.api_key)
    result = await ctx.immich_config.test()
    note_probe(ctx.status, result)
    if result.get("ok"):
        ctx.immich_config.save(base_url, verified=True)
    return {**result, "connection": ctx.immich_config.to_public()}


@router.delete("/immich")
def clear_immich(ctx: AppContext = Depends(get_context), _: User = Depends(require_admin)) -> dict:
    ctx.immich_config.clear()
    ctx.status.clear(STATUS_KEY)
    return {"ok": True}
