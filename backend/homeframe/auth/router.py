"""Auth endpoints — FR-SEC-1.

Cookie policy, in one place so it cannot drift between login and logout:

- session cookie: HttpOnly (JS must never read it), SameSite=Lax, Secure when
  `cookie_secure` is on (FR-SEC-4 / behind TLS), path=/.
- CSRF cookie: deliberately *not* HttpOnly — the admin SPA has to read it to
  echo it back in the header. That is the double-submit design, not an
  oversight; the token is useless without the session cookie.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator

from homeframe.auth import oidc
from homeframe.auth.csrf import CSRF_COOKIE_NAME, generate_token
from homeframe.auth.deps import _client_ip, current_user, get_context, require_csrf
from homeframe.auth.passwords import MIN_LENGTH, PasswordError
from homeframe.auth.users import PinTaken, User
from homeframe.core.context import AppContext
from homeframe.core.languages import validate_locale
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.core.screen_url import screen_base

log = get_logger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


# Twelve, not eight (auth/passwords.py MIN_LENGTH). This guards a house — the
# locks, the garage door and every camera in it — from anything that reaches
# the admin's port, and the only person who ever types it is the one who owns
# the house.
MIN_PASSWORD_LENGTH = MIN_LENGTH


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1024)
    # Optional: renaming and re-passwording are the same errand on a first
    # login, and making them two round trips means two chances to be
    # interrupted halfway.
    new_username: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$"
    )


def secure_cookies(request: Request, settings) -> bool:
    """Whether a cookie minted for this request should carry `Secure`.

    Per-request rather than the global switch alone, because this server
    fronts two schemes at once: wall panels load bare LAN HTTP and phones come
    through the TLS proxy. A single bool has to choose between Secure cookies
    the panels can never send back and non-Secure session cookies on the WAN.
    So the global setting is a floor, and any request that arrived over HTTPS
    gets Secure regardless — `request.url.scheme` says https exactly when TLS
    terminated here or a proxy named in HOMEFRAME_TRUSTED_PROXY_IPS said so via
    X-Forwarded-Proto; an unnamed proxy cannot claim it.
    """
    return settings.cookie_secure or request.url.scheme == "https"


def set_session_cookies(
    response: Response,
    ctx: AppContext,
    user: User,
    *,
    request: Request,
    oidc_identity: str | None = None,
    oidc_sid: str | None = None,
) -> str:
    """Mint the session + CSRF cookie pair. Returns the CSRF token.

    `oidc_identity` (and the provider's `oidc_sid`) only for a sign-in through
    the identity provider: the session remembers who it is there.
    """
    settings = ctx.settings
    token = ctx.sessions.issue(
        user.id, user.token_version, oidc=oidc_identity, oidc_sid=oidc_sid
    )
    csrf_token = generate_token()
    secure = secure_cookies(request, settings)

    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        max_age=settings.session_max_age_seconds,
        httponly=False,  # the SPA must read this to echo it back
        samesite="lax",
        secure=secure,
        path="/",
    )
    return csrf_token


def clear_session_cookies(response: Response, ctx: AppContext) -> None:
    response.delete_cookie(ctx.settings.session_cookie_name, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")
    # The ID token kept for signing out at the provider (auth/oidc.py).
    response.delete_cookie(oidc.HINT_COOKIE, path=oidc.HINT_COOKIE_PATH)


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
) -> dict:
    limiter_key = f"{_client_ip(request)}:{body.username}"
    if not ctx.login_limiter.check(limiter_key):
        retry_after = ctx.login_limiter.retry_after(limiter_key)
        log.warning("login_rate_limited", username=body.username, ip=_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = ctx.users.authenticate(body.username, body.password)
    if user is None:
        # One message for both wrong-user and wrong-password: no enumeration.
        log.warning("login_failed", username=body.username, ip=_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password"
        )

    ctx.login_limiter.reset(limiter_key)
    csrf_token = set_session_cookies(response, ctx, user, request=request)
    log.info("login_succeeded", user_id=user.id, ip=_client_ip(request))
    return {"user": user.public(), "csrf_token": csrf_token}


class EnrollRequest(BaseModel):
    code: str = Field(min_length=1, max_length=512)
    # The same floor every other password has; enforced here so a too-short
    # choice is a 422 about the password, before the code is ever examined.
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1024)


@router.post("/enroll")
def enroll(
    body: EnrollRequest,
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
) -> dict:
    """Redeem a one-time invite: choose a password, land signed in.

    Public like `/login` — the code *is* the credential — and rate-limited the
    same way, keyed per IP under a name no real username can occupy (user ids
    must start alphanumeric).

    Unknown, expired and already-used codes all get the identical 400: which
    of the three it was is information about who has an invite outstanding,
    and this endpoint faces the WAN.

    On success the password is *chosen*, not issued (`must_change=False` —
    the whole reason invites exist), and `set_password` bumps
    `token_version`, so every session minted before this moment dies. Those
    are lost-phone semantics: re-minting an invite for an account whose phone
    is gone ends with only the new phone signed in. The invite is marked used
    only after the password sticks, so a rejected password does not burn the
    code.
    """
    limiter_key = f"{_client_ip(request)}:__enroll__"
    if not ctx.login_limiter.check(limiter_key):
        retry_after = ctx.login_limiter.retry_after(limiter_key)
        log.warning("enroll_rate_limited", ip=_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    invite = ctx.invites.authenticate(body.code)
    user = ctx.users.get(invite.user_id) if invite is not None else None
    if invite is None or user is None:
        log.warning("enroll_failed", ip=_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invite is invalid, expired, or was already used",
        )

    try:
        updated = ctx.users.set_password(user, body.password, must_change=False)
    except PasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    ctx.invites.mark_used(invite.user_id)
    ctx.login_limiter.reset(limiter_key)
    csrf_token = set_session_cookies(response, ctx, updated, request=request)
    ctx.audit.record(
        actor=updated.id, action="user.enroll", target=updated.id, request=request
    )
    log.info("enroll_succeeded", user_id=updated.id, ip=_client_ip(request))
    return {
        "user": updated.public(),
        "csrf_token": csrf_token,
        # Where the page sends them. The entry board outranks the role: the
        # owner enrolled his own phone and the role rule dropped him into the
        # desktop builder, cooked, on a 390px screen — enrollment is a phone
        # flow, and anyone WITH a board belongs on it. The builder is reached
        # by asking for /admin, not by default.
        "landing": _landing_for(updated),
    }


def _landing_for(user: User) -> str:
    """Board first, role second — the one landing rule, used by enroll and
    the login page alike."""
    if user.dashboard_id:
        return "/panel"
    return "/admin" if user.role == "admin" else "/panel"


async def _provider_sign_out(request: Request, ctx: AppContext, session) -> str | None:
    """Where to send the browser so the identity provider signs it out too
    (RP-initiated logout), or None.

    Only for a session the provider made, only while the admin has it on, and
    only when the provider's discovery names an `end_session_endpoint`. A
    provider that cannot be reached is no reason not to sign out here: the
    answer is then None and Homeframe's own session still ends.
    """
    settings = ctx.oidc.get()
    if session is None or session.oidc is None or not (settings.active and settings.rp_logout):
        return None
    try:
        provider = await ctx.oidc_client.discover(settings.issuer)
    except oidc.OidcError as exc:
        log.warning("oidc_signout_skipped", reason=exc.reason)
        return None
    if not session.oidc.startswith(provider.issuer.rstrip("/") + " "):
        return None  # a session from a provider that is no longer the one set
    return oidc.end_session_url(
        provider,
        settings,
        post_logout_redirect_uri=screen_base(request, ctx).rstrip("/") + oidc.POST_LOGOUT_PATH,
        id_token_hint=ctx.oidc_flows.open_hint(request.cookies.get(oidc.HINT_COOKIE)),
    )


async def _signed_out(request: Request, ctx: AppContext) -> dict:
    """The sign-out answer, with where to go next for a proxy sign-in or a
    sign-in through the identity provider.

    A session the proxy minted (auth/proxy_signin.py) would be minted again on
    the very next request while the proxy's own sign-in lasts, so signing out
    of Homeframe alone would look like it did nothing. The page is sent on to
    the proxy's sign-out address instead, which ends both.
    """
    body: dict = {"ok": True}
    cookie = request.cookies.get(ctx.settings.session_cookie_name)
    session = ctx.sessions.verify(cookie) if cookie else None
    logout_url = ctx.proxy_signin.get().logout_url
    if session is not None and session.sso is not None and logout_url:
        body["redirect"] = logout_url
        return body
    onward = await _provider_sign_out(request, ctx, session)
    if onward:
        body["redirect"] = onward
    return body


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict:
    # A viewer's "sign out" revokes, not just clears. The session is a
    # stateless signed cookie, so deleting it client-side leaves every copy —
    # a synced phone backup, an intercepted Set-Cookie — valid until it
    # expires, and a viewer has no logout-everywhere button to reach for.
    # Admins keep the split: their logout releases one browser, and
    # /logout-everywhere is the deliberate act that kills the rest.
    if user is not None and user.role != "admin":
        ctx.users.revoke_sessions(user)
        log.info("sessions_revoked", user_id=user.id)
    body = await _signed_out(request, ctx)
    clear_session_cookies(response, ctx)
    return body


@router.post("/logout-everywhere")
async def logout_everywhere(
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict:
    """Bump `token_version`, invalidating every outstanding cookie, and
    disconnect every AI assistant this person approved."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    body = await _signed_out(request, ctx)
    ctx.users.revoke_sessions(user)
    # And the assistants this person approved: they act with the same say-so
    # the browsers had (automation/oauth.py).
    assistants = ctx.oauth.signed_out_everywhere(user.id)
    clear_session_cookies(response, ctx)
    log.info("sessions_revoked", user_id=user.id, assistants=assistants)
    return body


class LocaleRequest(BaseModel):
    # None: the house's language. Any language with a catalog
    # (homeframe.core.languages), as the house's.
    locale: str | None = Field(default=None, max_length=35)

    @field_validator("locale")
    @classmethod
    def _known_language(cls, value: str | None) -> str | None:
        return None if value is None else validate_locale(value)


@router.put("/me/locale")
def set_my_locale(
    body: LocaleRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict:
    """The signed-in person's own language (docs/TRANSLATING.md): their admin and their phone."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    updated = ctx.users.set_locale(user, body.locale)
    ctx.audit.record(
        actor=user.id, action="auth.locale", detail={"locale": body.locale}, request=request
    )
    return {"user": updated.public()}


#: "That PIN is taken" answers, per account: a few a day. Each PIN is
#: someone's own (#239), so each refusal is a hint at somebody else's.
PIN_TAKEN_LIMITER = RateLimiter(max_events=5, window_seconds=86400)


class PinRequest(BaseModel):
    pin: str = Field(min_length=4, max_length=12)


@router.put("/pin")
def set_pin(
    body: PinRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict:
    """Set the PIN guarding sensitive actions (FR-SEC-5).

    Only its hash is stored, and no endpoint reads it back — the PIN is
    verified server-side when an action is fired, never compared in the browser.
    """
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    # Each refusal for "someone has that PIN" says that some account has it,
    # so they are counted: a child's account must not be able to walk the
    # four-digit space to find a grown-up's PIN (#239).
    key = f"pin-taken:{user.id}"
    if not PIN_TAKEN_LIMITER.allows(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many tries. Try again tomorrow",
        )
    try:
        ctx.users.set_pin(user, body.pin)
    except PinTaken as exc:
        PIN_TAKEN_LIMITER.check(key)
        log.warning("pin_taken", user=user.id)
        ctx.audit.record(actor=user.id, action="pin.taken", request=request)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Someone in the house already uses that PIN. Choose a different one",
        ) from exc
    except PasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    ctx.audit.record(actor=user.id, action="pin.set", request=request)
    return {"ok": True, "pin_set": True}


@router.delete("/pin")
def clear_pin(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    ctx.users.clear_pin(user)
    ctx.audit.record(actor=user.id, action="pin.clear", request=request)
    return {"ok": True, "pin_set": False}


@router.get("/pin")
def pin_status(
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> dict:
    """Whether a PIN exists — never its value."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    from homeframe.chores.household import household_pin_holder

    # Walls still take the household PIN from before each adult had their own
    # (#239): the admin is asked to set adult PINs. Says nothing of whose it is.
    return {"pin_set": user.pin_hash is not None,
            "household_pin": household_pin_holder(ctx) is not None}


@router.post("/password")
def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(current_user),
) -> dict:
    """Change your own password, and optionally your username with it.

    The current password is required even though the caller is already
    authenticated. A live session is not proof of identity at the keyboard —
    it is proof that a browser somewhere holds a cookie — and a panel left
    logged in on a wall is exactly the browser in question.

    Every session is revoked, including this one, and a fresh cookie is issued
    so the person who just changed it is not logged out by their own action.
    That combination is the point: anybody else holding a session loses it.
    """
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    if ctx.users.authenticate(user.id, body.current_password) is None:
        log.warning("password_change_rejected", user_id=user.id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Current password is not correct"
        )

    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The new password must be different from the current one",
        )

    # The new name is settled before anything changes: a refused rename after
    # the password had already moved would leave somebody signed out with a
    # password they did not know had taken.
    renaming = bool(body.new_username) and body.new_username != user.id
    if renaming and ctx.users.get(body.new_username) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That username is taken"
        )

    updated = ctx.users.set_password(user, body.new_password)
    if renaming:
        updated = ctx.users.rename(updated, body.new_username)
    ctx.audit.record(
        actor=updated.id,
        action="auth.password_change",
        target=updated.id,
        detail={"renamed_from": user.id} if renaming else None,
        request=request,
    )

    csrf_token = set_session_cookies(response, ctx, updated, request=request)
    log.info("password_changed", user_id=updated.id, renamed=updated.id != user.id)
    return {"user": updated.public(), "csrf_token": csrf_token}


@router.get("/me")
def me(user: User | None = Depends(current_user)) -> dict:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    return {"user": user.public()}
