"""Sign in with your own identity provider: the endpoints (auth/oidc.py, #140).

Public, because they are how somebody signs in:

- `GET  /api/auth/oidc/status`    whether the sign-in page shows the button.
- `GET  /api/auth/oidc/login`     start: sets the flow cookie, redirects to the provider.
- `GET  /api/auth/oidc/callback`  finish: checks everything, signs in, redirects on.
- `POST /api/auth/oidc/backchannel-logout`  the provider ends sessions here
  with a signed logout token (OpenID Connect Back-Channel Logout 1.0).
- `GET  /api/auth/oidc/frontchannel-logout` the provider's sign-out page ends
  one session here, in an iframe, by `iss` and `sid` (Front-Channel Logout 1.0).

For a signed-in person:

- `POST /api/auth/oidc/link`      attach the provider to their own account.

Admin only (Settings → Network & sign-in):

- `GET/PUT /api/setup/oidc`       the settings; the client secret goes in, never out.
- `POST    /api/setup/oidc/test`  read the provider's discovery and keys, and say what was found.

A sign-in that fails always lands back on `/login?sso_error=<code>`, never on
an address the request named: the callback's only inputs from outside are
`code`, `state` and `error`, and none of them is somewhere to go.
"""

from __future__ import annotations

import hmac
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, ValidationError

from homeframe.auth import oidc
from homeframe.auth.deps import _client_ip, current_user, get_context, require_admin, require_csrf
from homeframe.auth.oidc import OidcError, OidcSettings
from homeframe.auth.oidc_logout import session_digest
from homeframe.auth.router import (
    _landing_for,
    clear_session_cookies,
    secure_cookies,
    set_session_cookies,
)
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.public_url import public_url
from homeframe.core.screen_url import screen_base

log = get_logger(__name__)

router = APIRouter(tags=["auth"])


def redirect_uri_for(request: Request, ctx: AppContext) -> str:
    """This server's callback address, as this request reached it.

    Scheme and host are the request's own: the phone's https name behind a
    proxy named in *Reverse proxy address* (the forwarded headers of anything
    else are never applied), the LAN address at home. The provider only sends
    people back to addresses registered with it, so a made-up Host header gets
    a refusal there, not a code here.
    """
    return screen_base(request, ctx).rstrip("/") + oidc.CALLBACK_PATH


def _failed(request: Request, code: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?sso_error={quote(code, safe='')}", status_code=303)
    _clear_flow(response)
    response.headers["Cache-Control"] = "no-store"
    return response


def _clear_flow(response: Any) -> None:
    response.delete_cookie(oidc.FLOW_COOKIE, path=oidc.FLOW_COOKIE_PATH)


def _set_flow(response: Any, request: Request, ctx: AppContext, flow: oidc.Flow) -> None:
    response.set_cookie(
        oidc.FLOW_COOKIE,
        ctx.oidc_flows.dumps(flow),
        max_age=oidc.FLOW_SECONDS,
        httponly=True,
        # Lax, not Strict: the provider sends the browser back with a
        # top-level GET from another site, which Strict would strip the
        # cookie from. Lax still keeps it off every cross-site subrequest.
        samesite="lax",
        secure=secure_cookies(request, ctx.settings),
        path=oidc.FLOW_COOKIE_PATH,
    )


async def _begin(
    request: Request, ctx: AppContext, *, next_path: str, link_user: str | None = None
) -> tuple[str, oidc.Flow]:
    settings = ctx.oidc.get()
    if not settings.active:
        raise OidcError("off", "sign-in with a provider is off")
    provider = await ctx.oidc_client.discover(settings.issuer)
    flow = ctx.oidc_flows.new(
        redirect_uri=redirect_uri_for(request, ctx),
        issuer=provider.issuer,
        next_path=next_path,
        link_user=link_user,
    )
    return oidc.authorization_url(provider, settings, flow), flow


@router.get("/api/auth/oidc/status")
def oidc_status(ctx: AppContext = Depends(get_context)) -> dict:
    """What the sign-in page needs, and nothing else: no issuer, no client."""
    settings = ctx.oidc.get()
    return {"enabled": settings.active, "label": settings.label if settings.active else ""}


@router.get("/api/auth/oidc/login", include_in_schema=False, response_model=None)
async def oidc_login(
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> RedirectResponse:
    next_path = oidc.safe_next(request.query_params.get("next"))
    try:
        url, flow = await _begin(request, ctx, next_path=next_path)
    except OidcError as exc:
        log.warning("oidc_start_failed", reason=exc.reason)
        return _failed(request, exc.code)
    response = RedirectResponse(url, status_code=302)
    _set_flow(response, request, ctx, flow)
    response.headers["Cache-Control"] = "no-store"
    return response


class LinkRequest(BaseModel):
    next: str = Field(default="", max_length=512)


@router.post("/api/auth/oidc/link", response_model=None)
async def oidc_link(
    body: LinkRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> JSONResponse:
    """Start attaching the provider to the signed-in account.

    A POST with the CSRF token, not a link: started by a bare GET, another
    site could send a signed-in admin through it and attach whatever provider
    identity that browser happened to be signed in as.
    """
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    try:
        url, flow = await _begin(
            request, ctx, next_path=oidc.safe_next(body.next), link_user=user.id
        )
    except OidcError as exc:
        log.warning("oidc_start_failed", reason=exc.reason)
        raise HTTPException(
            status.HTTP_409_CONFLICT if exc.code == "off" else status.HTTP_502_BAD_GATEWAY,
            "Sign-in with your provider is off" if exc.code == "off"
            else "Could not reach your sign-in provider",
        ) from exc
    response = JSONResponse({"url": url})
    _set_flow(response, request, ctx, flow)
    response.headers["Cache-Control"] = "no-store"
    return response


async def _identity(
    request: Request, ctx: AppContext, settings: OidcSettings, flow: oidc.Flow, code: str
) -> tuple[oidc.Identity, str]:
    """Who signed in, and the ID token that said so (kept, when signing out at
    the provider is on, as the hint that sign-out carries)."""
    provider = await ctx.oidc_client.discover(settings.issuer)
    if provider.issuer != flow.issuer:
        raise OidcError("state", "the provider changed while this sign-in was under way")
    tokens = await ctx.oidc_client.exchange(
        provider,
        client_id=settings.client_id,
        client_secret=ctx.oidc.client_secret(),
        code=code,
        # The address the sign-in started with, which the provider compares
        # with the one it sent the code to.
        redirect_uri=flow.redirect_uri,
        verifier=flow.verifier,
    )
    id_token = tokens.get("id_token")
    keyset = await ctx.oidc_client.keys(provider, kid=oidc.unverified_kid(id_token))
    claims = oidc.validate_id_token(
        id_token, keyset, issuer=provider.issuer, client_id=settings.client_id, nonce=flow.nonce
    )
    access_token = tokens.get("access_token")
    if (
        oidc.groups_of(claims, settings.groups_claim) is None
        and isinstance(access_token, str) and access_token
        and provider.userinfo_endpoint
    ):
        # Some providers (Authelia) keep groups out of the ID token and answer
        # them at userinfo. Its answer counts only for the same subject.
        info = await ctx.oidc_client.userinfo(provider, access_token)
        if info.get("sub") != claims["sub"]:
            raise OidcError("token", "userinfo answered for another subject")
        claims = {**info, **claims}
    # `sid` is believed from the signed ID token only, never from userinfo.
    return oidc.identity_from(provider, claims, settings), id_token


@router.get("/api/auth/oidc/callback", include_in_schema=False, response_model=None)
async def oidc_callback(
    request: Request,
    ctx: AppContext = Depends(get_context),
    current: User | None = Depends(current_user),
) -> RedirectResponse:
    ip = _client_ip(request)
    limiter_key = f"{ip}:__oidc__"
    if not ctx.login_limiter.check(limiter_key):
        log.warning("oidc_rate_limited", ip=ip)
        return _failed(request, "slow_down")

    settings = ctx.oidc.get()
    flow = ctx.oidc_flows.loads(request.cookies.get(oidc.FLOW_COOKIE))
    params = request.query_params
    state = params.get("state") or ""
    try:
        if not settings.active:
            raise OidcError("off", "sign-in with a provider is off")
        # The cookie and the state first, before the provider's own error is
        # even read: an answer nobody here asked for is not an answer.
        if flow is None:
            raise OidcError("state", "no sign-in was started in this browser")
        if not hmac.compare_digest(state.encode(), flow.state.encode()):
            raise OidcError("state", "the state is not this sign-in's")
        if flow.redirect_uri != redirect_uri_for(request, ctx):
            raise OidcError("state", "the answer came back to another address than it started from")
        if params.get("error"):
            raise OidcError("denied", f"the provider answered {params.get('error', '')[:80]!r}")
        code = params.get("code") or ""
        if not code or len(code) > 4096:
            raise OidcError("state", "no code in the provider's answer")

        identity, id_token = await _identity(request, ctx, settings, flow, code)

        if flow.link_user is not None:
            if current is None or current.id != flow.link_user:
                raise OidcError("state", "the account that asked to be linked is not signed in")
            oidc.link_account(ctx, current, identity)
            ctx.audit.record(
                actor=current.id, action="oidc.link", target=current.id, request=request
            )
            ctx.login_limiter.reset(limiter_key)
            log.info("oidc_linked", user_id=current.id)
            response = RedirectResponse(flow.next or _landing_for(current), status_code=303)
            _clear_flow(response)
            response.headers["Cache-Control"] = "no-store"
            return response

        result = oidc.resolve_account(ctx, settings, identity)
    except OidcError as exc:
        log.warning("oidc_signin_refused", code=exc.code, reason=exc.reason, ip=ip)
        return _failed(request, exc.code)

    user = result.user
    ctx.login_limiter.reset(limiter_key)
    if result.created or result.linked:
        await ctx.presence_switch.refresh()
        ctx.audit.record(
            actor=user.id,
            action="oidc.account_created" if result.created else "oidc.account_linked",
            target=user.id,
            detail={"role": user.role, "profile": user.oidc_profile},
            request=request,
        )
    response = RedirectResponse(flow.next or _landing_for(user), status_code=303)
    set_session_cookies(
        response, ctx, user, request=request,
        oidc_identity=identity.key, oidc_sid=identity.sid,
    )
    if identity.sid is not None:
        # What a front-channel logout may later end: only a session given here.
        ctx.oidc_logouts.remember(identity.issuer, identity.sid, user.id)
    # Always written or removed, so a hint left by an earlier sign-in in this
    # browser can never be sent for this one.
    hint = ctx.oidc_flows.seal_hint(id_token) if settings.rp_logout else None
    if hint:
        response.set_cookie(
            oidc.HINT_COOKIE,
            hint,
            max_age=ctx.settings.session_max_age_seconds,
            httponly=True,
            samesite="lax",
            secure=secure_cookies(request, ctx.settings),
            path=oidc.HINT_COOKIE_PATH,
        )
    else:
        response.delete_cookie(oidc.HINT_COOKIE, path=oidc.HINT_COOKIE_PATH)
    _clear_flow(response)
    response.headers["Cache-Control"] = "no-store"
    log.info("oidc_signin", user_id=user.id, role=user.role, created=result.created, ip=ip)
    return response


# --- the provider ends sessions here ---------------------------------------------

#: A logout token is a few hundred bytes; the form around it adds little.
_MAX_LOGOUT_BODY = 20 * 1024


def _logout_answer(status_code: int, error: str | None = None) -> Response:
    """The spec's answers: 200 with nothing, or 400 with an OAuth-style error.
    Never the reason: that is for the log."""
    if error is None:
        response: Response = Response(status_code=status_code)
    else:
        response = JSONResponse({"error": error}, status_code=status_code)
    response.headers["Cache-Control"] = "no-store"
    return response


def end_sessions(ctx: AppContext, claims: oidc.LogoutClaims) -> dict[str, Any]:
    """End what a checked logout token names. Returns what was done, for the audit.

    With a `sid`: that one provider session, wherever its cookie is. With only
    a `sub`: every provider session of that person. A session made before
    sessions remembered their provider identity cannot be matched that way, so
    for an account that has no Homeframe password (every session it has came
    through a provider or a proxy) the account's sessions are all ended. An
    account with a password keeps its password sessions: the provider can end
    what it started, not what the house started.
    """
    if claims.sid is not None:
        ctx.oidc_logouts.end_session(claims.issuer, claims.sid)
        key = oidc.identity_key(claims.issuer, claims.subject or "")
        user = oidc.find_linked(ctx.users, key) if claims.subject else None
        assistants = disconnect_assistants(ctx, claims.issuer, claims.sid)
        return {"scope": "session", "user_id": user.id if user is not None else None,
                "assistants": assistants}
    key = oidc.identity_key(claims.issuer, claims.subject or "")
    ctx.oidc_logouts.end_subject(key)
    user = oidc.find_linked(ctx.users, key)
    passwordless = user is not None and not user.has_password
    if passwordless:
        ctx.users.revoke_sessions(user)
    assistants = ctx.oauth.provider_signed_out(
        identity=key, user_id=user.id if passwordless else None
    )
    return {"scope": "person", "user_id": user.id if user is not None else None,
            "assistants": assistants}


def disconnect_assistants(ctx: AppContext, issuer: str, sid: str) -> list[str]:
    """The AI assistants approved in the provider session `sid` ended with it:
    they act with the say-so that session had (automation/oauth.py)."""
    return ctx.oauth.provider_signed_out(
        identity="", session=session_digest(issuer.rstrip("/"), sid)
    )


@router.post(oidc.BACKCHANNEL_PATH, include_in_schema=False, response_model=None)
async def oidc_backchannel_logout(
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> Response:
    """The provider says a session, or a person, is signed out.

    Public and without a CSRF token by design: the caller is the provider's
    server, not a browser, and the signed `logout_token` is the whole proof.
    Nothing in the request but that token is read, and the token itself is
    never logged.
    """
    ip = _client_ip(request)
    limiter_key = f"{ip}:__oidc_logout__"
    if not ctx.login_limiter.check(limiter_key):
        log.warning("oidc_logout_rate_limited", ip=ip)
        response = _logout_answer(status.HTTP_429_TOO_MANY_REQUESTS, "slow_down")
        response.headers["Retry-After"] = str(ctx.login_limiter.retry_after(limiter_key))
        return response

    settings = ctx.oidc.get()
    if not (settings.active and settings.backchannel_logout):
        return _logout_answer(status.HTTP_404_NOT_FOUND, "not_found")
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = _MAX_LOGOUT_BODY + 1
    if declared > _MAX_LOGOUT_BODY:
        return _logout_answer(413, "invalid_request")
    raw = await request.body()
    if len(raw) > _MAX_LOGOUT_BODY:
        return _logout_answer(413, "invalid_request")
    try:
        form = parse_qs(raw.decode("ascii"), max_num_fields=8)
    except ValueError:  # not ASCII, or far too many fields
        form = {}
    tokens = form.get("logout_token") or []
    try:
        if len(tokens) != 1:
            raise OidcError("token", "the request has no single logout_token")
        token = tokens[0]
        provider = await ctx.oidc_client.discover(settings.issuer)
        keyset = await ctx.oidc_client.keys(provider, kid=oidc.unverified_kid(token))
        claims = oidc.validate_logout_token(
            token, keyset, issuer=provider.issuer, client_id=settings.client_id
        )
        # Last, so only a token that is good in every other way uses up its id.
        if not ctx.oidc_logouts.first_use(claims.issuer, claims.jti, claims.forget_after):
            raise OidcError("token", "the logout token was already used (jti)")
    except OidcError as exc:
        log.warning("oidc_logout_refused", code=exc.code, reason=exc.reason, ip=ip)
        if exc.code == "provider":
            # Could not read the provider's keys: the provider may try again.
            return _logout_answer(status.HTTP_503_SERVICE_UNAVAILABLE, "temporarily_unavailable")
        return _logout_answer(status.HTTP_400_BAD_REQUEST, "invalid_request")

    done = end_sessions(ctx, claims)
    ctx.login_limiter.reset(limiter_key)
    ctx.audit.record(
        actor="oidc", action="oidc.backchannel_logout", target=done.get("user_id"),
        detail={"scope": done["scope"], "assistants": len(done["assistants"])}, request=request,
    )
    log.info("oidc_logout", scope=done["scope"], user_id=done.get("user_id"), ip=ip)
    return _logout_answer(status.HTTP_200_OK)


#: A blank page: what the provider's hidden iframe shows.
_FRONTCHANNEL_PAGE = b"<!DOCTYPE html><title>Signed out</title>"


def frame_ancestor(issuer: str) -> str | None:
    """The provider's origin, the one page allowed to frame the front-channel
    address. None for anything that is not a plain http(s) origin, which then
    gets `'none'` like every other page here."""
    parts = urlsplit(issuer)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return None
    origin = f"{parts.scheme}://{parts.netloc}"
    # A CSP source is one token: nothing that could end it or start another.
    if any(ch in origin for ch in " ;,'\"\\") or "@" in parts.netloc:
        return None
    return origin


def _frontchannel_answer(status_code: int, ancestor: str | None) -> Response:
    """The page the provider's iframe loads. Framable by the provider's origin
    and nothing else; never cached (the spec asks for no-cache, no-store)."""
    response = Response(
        _FRONTCHANNEL_PAGE if status_code == 200 else b"",
        status_code=status_code, media_type="text/html; charset=utf-8",
    )
    response.headers["Cache-Control"] = "no-cache, no-store"
    response.headers["Pragma"] = "no-cache"
    # Set here, so the security headers middleware's own (frame-ancestors
    # 'none') does not apply to this one page; it runs no script at all.
    framers = ancestor or "'none'"
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors {framers}"
    )
    return response


@router.get(oidc.FRONTCHANNEL_PATH, include_in_schema=False, response_model=None)
def oidc_frontchannel_logout(
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> Response:
    """The provider's sign-out page loads this in an iframe: end the one
    session `iss` + `sid` names.

    Unsigned, by the spec, so it is held to what it can prove: both `iss` and
    `sid` exactly once, `iss` exactly the issuer a sign-in here was given (not
    merely like it), and a `sid` a sign-in here was given and that is not ended
    yet. That ends that session alone, wherever its cookie is, and disconnects
    the assistants approved in it. Anything else ends nothing, and a request
    for a session that is unknown or already ended (a replay) is answered like
    one that worked, so the address says nothing about which sessions exist.
    """
    settings = ctx.oidc.get()
    ancestor = frame_ancestor(settings.issuer)
    if not (settings.active and settings.frontchannel_logout):
        return _frontchannel_answer(status.HTTP_404_NOT_FOUND, None)
    ip = _client_ip(request)
    limiter_key = f"{ip}:__oidc_frontchannel__"
    if not ctx.login_limiter.check(limiter_key):
        log.warning("oidc_frontchannel_rate_limited", ip=ip)
        return _frontchannel_answer(status.HTTP_429_TOO_MANY_REQUESTS, ancestor)
    params = request.query_params
    issuers, sids = params.getlist("iss"), params.getlist("sid")
    if len(issuers) != 1 or len(sids) != 1:
        log.warning("oidc_frontchannel_refused", reason="iss and sid, once each", ip=ip)
        return _frontchannel_answer(status.HTTP_400_BAD_REQUEST, ancestor)
    issuer, sid = issuers[0], sids[0]
    if not (0 < len(sid) <= 255 and sid.isprintable()) or len(issuer) > 512:
        log.warning("oidc_frontchannel_refused", reason="unusable iss or sid", ip=ip)
        return _frontchannel_answer(status.HTTP_400_BAD_REQUEST, ancestor)
    if not oidc.same_issuer(issuer, settings.issuer):
        log.warning("oidc_frontchannel_refused", reason="another issuer", ip=ip)
        return _frontchannel_answer(status.HTTP_400_BAD_REQUEST, ancestor)

    # This browser's own cookie, read before the session is ended: cleared
    # below only when it is the very session named (a provider on the same
    # site gets it; a cross-site iframe never does).
    cookie = request.cookies.get(ctx.settings.session_cookie_name)
    here = ctx.sessions.verify(cookie) if cookie else None
    user_id = ctx.oidc_logouts.end_known(issuer, sid)
    response = _frontchannel_answer(status.HTTP_200_OK, ancestor)
    if user_id is None:
        log.info("oidc_frontchannel_nothing", ip=ip)
        return response
    ctx.login_limiter.reset(limiter_key)
    assistants = disconnect_assistants(ctx, issuer, sid)
    if (
        here is not None and here.oidc_sid is not None
        and hmac.compare_digest(here.oidc_sid.encode(), sid.encode())
        and here.oidc is not None and here.oidc.startswith(issuer.rstrip("/") + " ")
    ):
        clear_session_cookies(response, ctx)
    ctx.audit.record(
        actor="oidc", action="oidc.frontchannel_logout", target=user_id,
        detail={"scope": "session", "assistants": len(assistants)}, request=request,
    )
    log.info("oidc_frontchannel_logout", user_id=user_id, ip=ip)
    return response


# --- Settings → Network & sign-in ------------------------------------------------


class OidcSettingsRequest(OidcSettings):
    #: A new secret. Left out (or None): the stored one stays.
    client_secret: str | None = Field(default=None, max_length=2048)
    #: Remove the stored secret (a public client, which PKCE alone protects).
    clear_client_secret: bool = False


class TestRequest(BaseModel):
    issuer: str = Field(default="", max_length=512)


def _redirect_uris(request: Request, ctx: AppContext) -> list[dict[str, str]]:
    """The addresses to register at the provider: where this page was opened,
    and the house's public name when it has one and this is not it."""
    here = redirect_uri_for(request, ctx)
    out = [{"where": "here", "url": here}]
    public = public_url(ctx.settings)
    if public and public + oidc.CALLBACK_PATH != here:
        out.append({"where": "public", "url": public + oidc.CALLBACK_PATH})
    return out


def _out(request: Request, ctx: AppContext) -> dict:
    settings = ctx.oidc.get()
    accounts = []
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None:
            accounts.append({
                "id": user.id, "name": user.name, "role": user.role,
                "has_password": user.has_password,
                "oidc_linked": user.oidc_subject is not None,
            })
    return {
        **settings.model_dump(),
        "has_client_secret": ctx.oidc.has_client_secret,
        "redirect_uris": _redirect_uris(request, ctx),
        # The two other addresses a provider is told, each as this page was
        # opened and as the house's public name.
        "post_logout_uris": [
            {"where": item["where"],
             "url": item["url"].removesuffix(oidc.CALLBACK_PATH) + oidc.POST_LOGOUT_PATH}
            for item in _redirect_uris(request, ctx)
        ],
        "backchannel_uris": [
            {"where": item["where"],
             "url": item["url"].removesuffix(oidc.CALLBACK_PATH) + oidc.BACKCHANNEL_PATH}
            for item in _redirect_uris(request, ctx)
        ],
        "frontchannel_uris": [
            {"where": item["where"],
             "url": item["url"].removesuffix(oidc.CALLBACK_PATH) + oidc.FRONTCHANNEL_PATH}
            for item in _redirect_uris(request, ctx)
        ],
        "accounts": accounts,
        "boards": [
            {"id": board.id, "name": getattr(board, "name", None) or board.id}
            for board in ctx.dashboards.list_published()
        ],
    }


@router.get("/api/setup/oidc")
def get_oidc(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return _out(request, ctx)


@router.put("/api/setup/oidc")
async def put_oidc(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Checked before it is kept: this decides who gets in without a password."""
    try:
        body = OidcSettingsRequest.model_validate(await request.json())
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, f"Not saved: {exc}") from exc
    values = OidcSettings.model_validate(
        body.model_dump(exclude={"client_secret", "clear_client_secret"})
    )
    if values.enabled:
        if not values.configured:
            raise HTTPException(422, "Give the issuer and the client ID first")
        if not (values.admin_groups or values.adult_groups or values.kid_groups):
            raise HTTPException(
                422, "Name at least one group: with no group mapped, nobody could sign in"
            )
    if values.default_dashboard_id and (
        ctx.dashboards.get_published(values.default_dashboard_id) is None
    ):
        raise HTTPException(422, f"There is no published board {values.default_dashboard_id!r}")
    seen: set[str] = set()
    for pairing in values.email_links:
        key = pairing.email.casefold()
        if key in seen:
            raise HTTPException(422, f"{pairing.email!r} is listed twice")
        seen.add(key)
        account = ctx.users.get(pairing.user_id)
        if account is None:
            raise HTTPException(422, f"There is no account {pairing.user_id!r}")
        if account.role == "admin":
            raise HTTPException(
                422,
                "An admin account is not linked by email. Sign in as that admin and use "
                "Link my account instead.",
            )

    if body.clear_client_secret:
        ctx.oidc.set_client_secret("")
    elif body.client_secret:
        ctx.oidc.set_client_secret(body.client_secret)
    ctx.oidc.save(values)
    ctx.oidc_client.forget()
    ctx.audit.record(
        actor=admin.id,
        action="oidc.update",
        # The settings, and only whether the secret changed: never the secret.
        detail={
            **values.model_dump(),
            "client_secret_changed": bool(body.client_secret or body.clear_client_secret),
        },
        request=request,
    )
    return _out(request, ctx)


@router.post("/api/setup/oidc/test")
async def test_oidc(
    body: TestRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Read the provider's discovery document and keys, and say what was found.

    Tests the issuer in the form (saved or not). It cannot test the client ID
    or secret: a provider only checks those when somebody signs in.
    """
    try:
        issuer = OidcSettings(issuer=body.issuer or ctx.oidc.get().issuer).issuer
    except ValidationError as exc:
        raise HTTPException(422, "The issuer is a full address starting with https://") from exc
    if not issuer:
        raise HTTPException(422, "Give the issuer first")

    checks: list[dict[str, Any]] = []

    def note(check: str, ok: bool, **detail: Any) -> None:
        checks.append({"id": check, "ok": ok, **detail})

    try:
        provider = await ctx.oidc_client.discover(issuer, fresh=True)
    except OidcError as exc:
        note("discovery", False, reason=exc.reason)
        return {"ok": False, "checks": checks}
    note("discovery", True, issuer=provider.issuer)
    try:
        keyset = await ctx.oidc_client.keys(provider)
        usable = [k for k in keyset.keys if k.public_key_use in (None, "sig")]
        note("keys", bool(usable), count=len(usable))
    except OidcError as exc:
        note("keys", False, reason=exc.reason)
    # Published and without S256: the provider would refuse the sign-in.
    note("pkce", provider.pkce_methods is None or "S256" in provider.pkce_methods)
    wanted = ctx.oidc.get().scopes.split()
    if provider.scopes_supported is not None:
        missing = [scope for scope in wanted if scope not in provider.scopes_supported]
        note("scopes", not missing, missing=missing)
    # What the provider can do about signing out. Told, never a failure: a
    # provider without them signs people in exactly as well.
    logout = {
        "end_session": provider.end_session_endpoint is not None,
        "backchannel": provider.backchannel_logout_supported,
        "backchannel_session": provider.backchannel_logout_session_supported,
        "frontchannel": provider.frontchannel_logout_supported,
        "frontchannel_session": provider.frontchannel_logout_session_supported,
    }
    # Advice, not a failure: a provider on the home network may be plain http.
    warnings = ["http"] if urlsplit(provider.issuer).scheme != "https" else []
    return {
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "warnings": warnings,
        "logout": logout,
    }
