"""Viewer accounts — WHO is asking, made real (#75).

The smallest honest identity for a phone: a `role: viewer` user (the shape
`auth.users` has carried since v1) with these facts on the record — which
`person.*` entity they are, which board their phone enters through, and
(optionally) the board it shows instead while that person is away. The
existing login page, session cookies and CSRF all apply unchanged; a viewer
session simply fails `require_admin` everywhere it should.

Deliberately not here (deferred, see the task report): an admin UI for these
endpoints, admin-driven password reset (the `adminctl reset` recovery command
already covers it), and per-viewer PINs.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from urllib.parse import quote

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api.dashboards import require_window_board
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.router import MIN_PASSWORD_LENGTH
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.screen_url import screen_base
from homeframe.models.dashboard import ID_PATTERN, PERSON_ENTITY_PATTERN

log = get_logger(__name__)

router = APIRouter(prefix="/api/users", tags=["users"])

USER_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class CreateViewerRequest(BaseModel):
    id: str = Field(pattern=USER_ID_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    # The same floor the admin password has: a viewer session can still flip
    # every switch in the house.
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1024)
    person_entity_id: str | None = Field(default=None, pattern=PERSON_ENTITY_PATTERN)
    dashboard_id: str | None = Field(default=None, pattern=ID_PATTERN)
    # Served instead of `dashboard_id` while their person entity says away.
    away_dashboard_id: str | None = Field(default=None, pattern=ID_PATTERN)


class UpdateUserRequest(BaseModel):
    """Fields an admin may change. `None` clears where it is meaningful, so
    `model_fields_set` (not truthiness) decides what was asked for."""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    person_entity_id: str | None = Field(default=None, pattern=PERSON_ENTITY_PATTERN)
    dashboard_id: str | None = Field(default=None, pattern=ID_PATTERN)
    away_dashboard_id: str | None = Field(default=None, pattern=ID_PATTERN)


def _require_published(ctx: AppContext, dashboard_id: str | None) -> None:
    """The panel-reassignment guard, applied to a person: an entry board that
    has never been published would greet the phone with a closed socket."""
    if dashboard_id and ctx.dashboards.get_published(dashboard_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Dashboard {dashboard_id!r} has never been published. "
                "Publish it first."
            ),
        )
    require_window_board(ctx, dashboard_id)


@router.get("")
def list_users(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    users = [ctx.users.get(user_id) for user_id in ctx.users.list_ids()]
    return {"users": [user.public() for user in users if user is not None]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_viewer(
    body: CreateViewerRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Create a viewer. Always `role: viewer` — a second admin is a decision
    for the recovery tooling, not a JSON field away from a viewer form."""
    _require_published(ctx, body.dashboard_id)
    _require_published(ctx, body.away_dashboard_id)
    try:
        # Argon2 is deliberately slow: hashed on a worker, not the event loop.
        user = await to_thread.run_sync(
            partial(
                ctx.users.create,
                body.id,
                body.name,
                body.password,
                role="viewer",
                person_entity_id=body.person_entity_id,
                dashboard_id=body.dashboard_id,
                away_dashboard_id=body.away_dashboard_id,
                # Typed by the admin, so its owner is asked for a new one first.
                must_change_password=True,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    # An account is a presence subject: its person entity is consulted by the
    # viewer axis, so the live switch re-derives what it watches (like the
    # alert watcher re-resolving when its rules change).
    await ctx.presence_switch.refresh()
    ctx.audit.record(actor=admin.id, action="user.create", target=user.id, request=request)
    return {"user": user.public()}


@router.patch("/{user_id}")
async def update_user(
    user_id: str,
    body: UpdateUserRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    user = ctx.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    patch = {field: getattr(body, field) for field in body.model_fields_set}
    for field in ("dashboard_id", "away_dashboard_id"):
        if field in patch:
            _require_published(ctx, patch[field])

    updated = replace(user, **patch)
    ctx.users.save(updated)
    # The patch may have re-pointed the person entity or the entry board;
    # either changes what the live switch has to watch.
    await ctx.presence_switch.refresh()
    ctx.audit.record(
        actor=admin.id, action="user.update", target=user_id, detail=patch, request=request
    )
    return {"user": updated.public()}


@router.post("/{user_id}/invite")
def mint_invite(
    user_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Mint a one-time enrollment invite: a URL the admin shows as a QR code.

    The phone scans it, `/enroll` greets its owner by name, they choose their
    own password and land signed in. Re-minting replaces any outstanding
    invite for the account, which makes this the admin's password-reset lever
    too — the enroll flow sets a chosen password and revokes every prior
    session, so nothing typed by the admin or printed to a terminal survives.

    Any account, including an admin: the owner enrolls his own phone the same
    way. That is safe because redeeming never touches `role` — an invite
    grants exactly the account it names, nothing more.

    The URL is built from the *request's* base rather than a configured
    hostname, because this server answers at two addresses at once: minted
    from https://screens.example.com/admin the QR must say that (a phone
    away from home can reach nothing else), minted from the LAN IP it must
    say the LAN. The scheme and host are trustworthy here exactly as far as
    `HOMEFRAME_TRUSTED_PROXY_IPS` says — uvicorn rewrites them from the named
    proxy's forwarded headers before the app sees the request.
    """
    user = ctx.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    invite, code = ctx.invites.mint(user_id)
    url = f"{screen_base(request, ctx).rstrip('/')}/enroll?code={quote(code, safe='')}"
    ctx.audit.record(
        actor=admin.id,
        action="user.invite",
        target=user_id,
        detail={"expires_at": invite.expires_at},
        request=request,
    )
    return {"url": url, "expires_at": invite.expires_at}


@router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    user = ctx.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.role == "admin" and (user.has_password or user.id == admin.id):
        # Deleting an admin from a browser is how a house locks itself out;
        # that door stays behind the recovery command on the server. An admin
        # the identity provider made (#140) has no password to be locked out
        # of, so another admin may remove it; the house's own stay.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts cannot be deleted from the API",
        )
    ctx.users.delete(user_id)
    ctx.presence.forget_viewer(user_id)
    # Their personal apps (#90) were theirs: each is removed (kept in the
    # trash for a week, so it can come back), and its key stops working.
    from homeframe.panels import registry
    from homeframe.panels.personal import devices_of

    for device in devices_of(ctx, user_id):
        registry.delete(ctx, device.id, actor=admin.id, request=request)
    # Their person entity may have been the only reason it was watched.
    await ctx.presence_switch.refresh()
    ctx.audit.record(actor=admin.id, action="user.delete", target=user_id, request=request)
    return {"ok": True}
