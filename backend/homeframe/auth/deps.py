"""FastAPI auth dependencies — FR-SEC-1.

`require_admin` is the single gate in front of every admin API and `/admin`
itself. It also enforces CSRF, because putting the two in one dependency means
a handler cannot accidentally get authentication without getting CSRF: there is
no way to write a mutating admin endpoint that skips the check.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, WebSocket, status

from homeframe.auth.csrf import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SAFE_METHODS,
    tokens_match,
)
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger

log = get_logger(__name__)


def get_context(request: Request) -> AppContext:
    return request.app.state.ctx


def get_ws_context(websocket: WebSocket) -> AppContext:
    """The same lookup for a WebSocket route.

    FastAPI resolves a `Request`-annotated dependency only for HTTP routes; on
    a WebSocket it never fills the parameter, and the endpoint dies with
    "missing 1 required positional argument" at connect time — which surfaces
    to the client as an ordinary disconnect and to the log as nothing at all.
    """
    return websocket.app.state.ctx


def _client_ip(request: Request | WebSocket) -> str:
    """The address a rate limiter keys on — the socket's, never a header's.

    No proxy header trust by default: X-Forwarded-For is attacker-controlled
    unless a reverse proxy we own is setting it, and treating it as identity
    would let one client evade the limiter by rotating the header. Behind a
    proxy named in HOMEFRAME_TRUSTED_PROXY_IPS, uvicorn has already rewritten
    `request.client` from the forwarded header, so this stays header-blind.
    """
    return request.client.host if request.client else "unknown"


# Origins already complained about, so a page that retries its socket forever
# — which is what the runtime correctly does — is one log line, not a flood.
# Capped because the strings are attacker-chosen: a client cycling fabricated
# Origins would otherwise grow this for the life of the process. Past the cap
# the set resets — the worst case is a repeat log line, not repeat memory.
_DENIED_ORIGINS_CAP = 256
_denied_origins: set[str] = set()


def _strip_default_port(netloc: str, scheme: str) -> str:
    if scheme in ("http", "ws") and netloc.endswith(":80"):
        return netloc[:-3]
    if scheme in ("https", "wss") and netloc.endswith(":443"):
        return netloc[:-4]
    return netloc


def ws_origin_allowed(websocket: WebSocket) -> bool:
    """Whether this handshake's Origin is ours — the DNS-rebinding gate.

    Cookies and the panel token cookie ride the WS handshake, and browsers do
    not apply CORS to WebSockets: a page at ``http://evil.example`` that has
    rebound its name to our address (or simply knows it) may open a socket
    here and the browser will attach the credentials. The Origin header is the
    one thing that page cannot forge.

    No Origin at all is allowed: the Pi agent, curl, and every non-browser
    client omit it, and they are not the confused deputy this check is about.

    With ``HOMEFRAME_ALLOWED_HOSTS`` set, a present Origin must name one of the
    configured hosts — the same list ``TrustedHostMiddleware`` holds the Host
    header to. Comparing Origin against the request's own Host is what this
    did before, and it is exactly the comparison a *real* rebinding defeats:
    the browser resolved ``evil.example`` to our address, so Host and Origin
    both say ``evil.example`` and agree with each other perfectly. Only a
    list the server owns can tell that apart (security-6).

    With the list unset the Host compare stands, which covers
    ``http://192.0.2.71:8080`` and ``https://screens.example.com`` alike
    without naming either — and `allowed_hosts_unset` is logged at boot so
    the gap is a known one.
    """
    origin = websocket.headers.get("origin")
    if not origin:
        return True

    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(origin)
    except ValueError:
        parsed = None
    host = (websocket.headers.get("host") or "").lower()
    host = _strip_default_port(host, websocket.url.scheme)
    allowed = _configured_hosts(websocket)
    if parsed is not None and parsed.netloc:
        if allowed:
            if host_allowed((parsed.hostname or "").lower(), allowed):
                return True
        elif host and _strip_default_port(parsed.netloc.lower(), parsed.scheme) == host:
            return True

    if origin not in _denied_origins:
        if len(_denied_origins) >= _DENIED_ORIGINS_CAP:
            _denied_origins.clear()
        _denied_origins.add(origin)
        log.warning(
            "ws_origin_rejected",
            origin=origin,
            host=host,
            allowed_hosts=allowed,
            path=websocket.url.path,
        )
    return False


def _configured_hosts(websocket: WebSocket) -> list[str]:
    ctx = getattr(getattr(websocket, "app", None), "state", None)
    settings = getattr(getattr(ctx, "ctx", None), "settings", None)
    return list(getattr(settings, "allowed_hosts_list", None) or [])


def host_allowed(host: str, patterns: list[str]) -> bool:
    """`TrustedHostMiddleware`'s own rule: exact, or `*.example` by suffix."""
    for pattern in patterns:
        if host == pattern:
            return True
        if pattern.startswith("*.") and host.endswith(pattern[1:]):
            return True
    return False


def current_user(
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> User | None:
    """Resolve the session cookie to a live user, or None. Never raises."""
    cookie = request.cookies.get(ctx.settings.session_cookie_name)
    if not cookie:
        return None
    session = ctx.sessions.verify(cookie)
    if session is None:
        return None
    user = ctx.users.get(session.user_id)
    if user is None:
        # Account deleted since the cookie was minted.
        return None
    if user.token_version != session.token_version:
        # Revoked: password change or explicit sign-out-everywhere.
        log.info("session_revoked", user_id=user.id)
        return None
    return user


def require_csrf(request: Request) -> None:
    if request.method in SAFE_METHODS:
        return
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    if not tokens_match(cookie_token, header_token):
        log.warning("csrf_rejected", path=request.url.path, method=request.method)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid"
        )


def current_panel(
    request: Request,
    ctx: AppContext = Depends(get_context),
):
    """Resolve a panel device token, or None. Never raises.

    Separate from `current_user` because the two are genuinely different
    principals: a user has a role and a password, a panel has a revocable
    device token and no rights beyond displaying its dashboard.
    """
    from homeframe.api.panels import _authenticate_panel

    return _authenticate_panel(request, ctx)


def require_viewer(
    user: User | None = Depends(current_user),
    panel=Depends(current_panel),
    _csrf: None = Depends(require_csrf),
) -> User | object:
    """Any authenticated identity — an admin session *or* a provisioned panel.

    Read paths a panel legitimately needs — the camera list, and the history and
    logbook behind more-info (FR-W-4) — sit behind this rather than
    `require_admin`: a kiosk in the kitchen must open more-info without holding
    admin rights.

    The panel branch was documented here long before it existed. Until it did,
    a real panel — device token, no session — got 401 from every one of these
    endpoints, so the Cameras page and every more-info dialog were broken on
    exactly the device the product is for. Every test had an admin cookie, and
    the panel's *WebSocket* authenticates separately, so nothing caught it.
    """
    if user is not None:
        return user
    if panel is not None:
        return panel
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
    )


def require_admin(
    request: Request,
    user: User | None = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required"
        )
    if request.method not in SAFE_METHODS:
        # Whatever the route does next, the audit middleware writes it down.
        request.state.audit_actor = user.id
    return user


def entity_scope(
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
    panel=Depends(current_panel),
) -> set[str] | None:
    """The entities a read endpoint may answer about for this caller — security-5.

    ``None`` means unscoped: a signed-in session may ask about anything, the
    way the admin's entity picker always could. A panel gets its own boards'
    entities — the assigned board (or its default), plus whatever presence has
    it showing right now — with the chrome's speakers, people, weather,
    calendars and sun on top, because the dock and the resting screen open
    more-info on those without any tile naming them. A device token stolen off
    a wall is then worth that wall's history and nobody else's.

    Every board is read published-and-expanded, the same way the socket reads
    it, so a group reference resolves to the entities the tile actually shows.
    """
    if user is not None:
        return None
    if panel is None:
        return set()

    # Local: `panel_ws` imports this module for the socket's own gates.
    from homeframe.api.panel_ws import _chrome_ids
    from homeframe.models.dashboard import collect_entity_ids

    scope = _chrome_ids(ctx)
    boards = {
        ctx.presence.choose_for_panel(panel).entry_id,
        ctx.presence.currently_shown().get(panel.id),
    }
    for board_id in boards:
        if not board_id:
            continue
        dashboard = ctx.groups.expand_dashboard(ctx.dashboards.get_published(board_id))
        if dashboard is not None:
            scope |= collect_entity_ids(dashboard)
    return scope


def caller_of(principal: object) -> str:
    """A route's caller in the service funnel's words: `user:<id>` for a person's
    account, `panel:<id>` for a screen's token. The audit, the rate limit and the
    screen's profile (docs/PERMISSIONS.md) all key on it, so a wall must never
    be named as an account."""
    if isinstance(principal, User):
        return f"user:{principal.id}"
    return f"panel:{getattr(principal, 'id', 'unknown')}"
