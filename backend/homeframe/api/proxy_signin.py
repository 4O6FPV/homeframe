"""Setup → Network → Sign-in through your proxy (auth/proxy_signin.py).

Admin-only both ways. The answer also says what the server sees on this very
request — its socket peer, whether that is a trusted proxy, and which name the
proxy sent — because "is the header arriving, and from where" is the question
every forward-auth setup gets stuck on, and nothing else can answer it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.proxy_signin import ProxySignInSettings, parse_trusted
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.forwarded import peer_host

router = APIRouter(prefix="/api/setup/proxy-sign-in", tags=["setup"])


async def _out(request: Request, ctx: AppContext) -> dict:
    settings = ctx.proxy_signin.get()
    peer = peer_host(request.scope)
    cookie = request.cookies.get(ctx.settings.session_cookie_name)
    session = ctx.sessions.verify(cookie) if cookie else None
    accounts = []
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None:
            accounts.append({"id": user.id, "name": user.name, "role": user.role})
    return {
        **settings.model_dump(),
        "accounts": accounts,
        "seen": {
            "peer": peer,
            "trusted": await ctx.proxy_signin.is_trusted(peer),
            # The middleware has already removed the header; the session it
            # left behind says what it heard.
            "proxy_user": session.sso if session is not None else None,
        },
    }


@router.get("")
async def get_proxy_signin(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return await _out(request, ctx)


@router.put("")
async def put_proxy_signin(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Checked before it is kept: this decides who may skip the password."""
    try:
        body = ProxySignInSettings.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, f"Not saved: {exc}") from exc
    try:
        addresses, networks, names = parse_trusted(body.trusted_proxies)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.enabled and not (addresses or networks or names):
        raise HTTPException(422, "Name the proxy first: with no proxy, nobody can be trusted")
    seen: set[str] = set()
    for mapping in body.mappings:
        key = mapping.remote_user.casefold()
        if key in seen:
            raise HTTPException(422, f"{mapping.remote_user!r} is mapped twice")
        seen.add(key)
        if ctx.users.get(mapping.user_id) is None:
            raise HTTPException(422, f"There is no account {mapping.user_id!r}")
    ctx.proxy_signin.save(body)
    ctx.audit.record(
        actor=admin.id,
        action="proxy_signin.update",
        detail={
            "enabled": body.enabled,
            "trusted_proxies": body.trusted_proxies,
            "mappings": [m.model_dump() for m in body.mappings],
        },
        request=request,
    )
    return await _out(request, ctx)

