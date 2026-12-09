"""Look inside a screen, for the admin (#235; panels/support.py).

    GET    /api/panels/{id}/support            the last report and remote access's state
    POST   /api/panels/{id}/support/report     ask the screen for a device report
    GET    /api/panels/{id}/support/report     that report (poll while `running`)
    POST   /api/panels/{id}/support/ssh        turn remote access (SSH) on
    DELETE /api/panels/{id}/support/ssh        turn it off

Admins only, every one of them (`require_admin`: a signed-in account with the
admin role, and the CSRF check on every change). Each request is written to
the audit trail and the screen's history. The one-time password is in the
answer to the POST and nowhere else.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.panels import support

router = APIRouter(prefix="/api/panels", tags=["screen-support"])

_NO_STORE = {"Cache-Control": "no-store"}


class SshBody(BaseModel):
    # An OpenSSH public key line; absent or empty asks for a one-time password.
    public_key: str | None = Field(default=None, max_length=4000)
    hours: int | None = Field(default=None, ge=1, le=support.MAX_HOURS)
    # "Until I turn it off": only with a public key.
    until_off: bool = False


@router.get("/{panel_id}/support")
def get_support(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return support.view(ctx, panel_id)


@router.post("/{panel_id}/support/report")
def post_report(
    panel_id: str, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return support.request_report(ctx, panel_id, actor=admin.id, request=request)


@router.get("/{panel_id}/support/report")
def get_report(
    panel_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    support._wall(ctx, panel_id)  # noqa: SLF001 - the same "which screens" rule
    return {"report": support.report_view(ctx, panel_id)}


@router.post("/{panel_id}/support/ssh")
def post_ssh(
    panel_id: str, body: SshBody, request: Request, response: Response,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    # The answer may hold the one-time password: never kept by a cache.
    response.headers.update(_NO_STORE)
    key = (body.public_key or "").strip() or None
    return support.ssh_on(ctx, panel_id, key=key, hours=body.hours, forever=body.until_off,
                          actor=admin.id, request=request)


@router.delete("/{panel_id}/support/ssh")
def delete_ssh(
    panel_id: str, request: Request,
    ctx: AppContext = Depends(get_context), admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return support.ssh_off(ctx, panel_id, actor=admin.id, request=request)
