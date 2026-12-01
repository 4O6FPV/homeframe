"""Home Assistant ingress: the admin opened from Home Assistant's own sidebar.

As an add-on, Homeframe's admin can be opened inside Home Assistant (the add-on's
"Open Web UI" and a sidebar panel), through Home Assistant's ingress: Home
Assistant checks who you are, and its Supervisor forwards the request to this
server under a path of its own (`/api/hassio_ingress/<token>/…`), saying so in
headers:

    X-Ingress-Path             the path prefix the browser sees
    X-Remote-User-Id           the Home Assistant user
    X-Remote-User-Name         their username
    X-Remote-User-Display-Name their name

What keeps it honest:

- **Only the Supervisor's socket, only in the add-on.** The headers are believed
  when the connection's real peer (core/forwarded.py, never a forwarded value)
  is the Supervisor's address on Home Assistant's internal network,
  172.30.32.2, and the server runs as the add-on (SUPERVISOR_TOKEN is set).
  From anywhere else they are deleted before any handler can read them, so a
  client on the LAN cannot claim to be a Home Assistant user.
- **Home Assistant admins only.** An add-on's ingress panel is open to Home
  Assistant administrators only (`panel_admin`, the default), and they already
  control the add-on itself; each one gets a Homeframe admin account of their
  own, made the first time they open it and linked to their Home Assistant
  user id, so the activity log says who did what.
- **An ordinary session, on Home Assistant's origin.** The cookie it sets is
  the password form's, scoped to the address Home Assistant is opened at; it is
  never sent to Homeframe's own port.

The path prefix is left in the request scope (`INGRESS_SCOPE_KEY`) for the
pages that need it: the admin's shell names it (`<meta name="hf-base">`), so
every URL the admin builds goes through it (frontend/admin/lib/base.ts).
"""

from __future__ import annotations

import os
import re
import secrets
import time
from typing import Any

from starlette.requests import cookie_parser
from starlette.responses import Response

from homeframe.auth.csrf import CSRF_COOKIE_NAME, generate_token
from homeframe.auth.users import User
from homeframe.core.forwarded import peer_host
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

#: The Supervisor's address on Home Assistant OS's internal network: the only
#: peer whose ingress headers are believed.
SUPERVISOR_PEER = "172.30.32.2"
INGRESS_HEADERS = frozenset(
    {"x-ingress-path", "x-remote-user-id", "x-remote-user-name", "x-remote-user-display-name"}
)
INGRESS_SCOPE_KEY = "homeframe.ingress_path"
#: Home Assistant ids are hex; a path prefix is its own ingress path.
_HA_ID = re.compile(r"^[0-9a-f]{8,64}$")
_PREFIX = re.compile(r"^/api/hassio_ingress/[A-Za-z0-9_-]{8,128}$")
#: How long an ingress session lasts before it is made again (it is, on the
#: next request, as long as Home Assistant still vouches).
SESSION_SECONDS = 12 * 60 * 60
LINKS = "ingress-users"


def in_addon() -> bool:
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def ingress_path(scope: dict[str, Any]) -> str:
    """The prefix the browser sees for this request; "" when not through ingress."""
    return str(scope.get(INGRESS_SCOPE_KEY) or "")


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> str:
    values = [v for k, v in headers if k == name]
    return values[0].decode("latin1").strip() if len(values) == 1 else ""


def linked_account(ctx: Any, ha_user_id: str, username: str, display_name: str) -> User | None:
    """The Homeframe admin account linked to this Home Assistant user, made on
    their first visit."""
    links = ctx.store.collection(LINKS)
    try:
        user = ctx.users.get(str(links.get(ha_user_id)["user_id"]))
    except (RecordNotFound, StorageError, KeyError, TypeError):
        user = None
    if user is not None:
        return user if user.role == "admin" else None
    base = re.sub(r"[^a-z0-9_-]", "", (username or "ha").lower())[:24] or "ha"
    user_id = f"ha-{base}"
    n = 2
    while ctx.users.get(user_id) is not None:
        user_id = f"ha-{base}-{n}"
        n += 1
    # The password is never shown or used: this account signs in through Home
    # Assistant. An admin can set one later from People → Accounts.
    name = display_name or username or "Home Assistant"
    first = bool(getattr(ctx, "is_first_run", False))
    user = ctx.users.create(user_id, name, secrets.token_urlsafe(32))
    if first:
        # The install's first account, made here rather than by the first-run
        # form: a new install all the same, so only the core features are on
        # (features/gates.py `start_fresh`), though the add-on is connected to
        # Home Assistant from its first second.
        _start_fresh(ctx)
    links.put(ha_user_id, {"user_id": user.id, "linked_at": time.time()})
    log.info("ingress_account_made", user_id=user.id, ha_user_id=ha_user_id)
    return user


def _start_fresh(ctx: Any) -> None:
    from homeframe.features import registry
    from homeframe.features.gates import FeatureGates
    from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

    try:
        config = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
        gates = FeatureGates(config)
        gates.start_fresh(registry.load())
    except Exception as exc:  # noqa: BLE001 - the sign-in matters more than the switches
        log.warning("features_start_fresh_failed", error=str(exc)[:200])


class IngressMiddleware:
    """Believes Home Assistant's ingress headers from the Supervisor only, and
    signs a Home Assistant admin in to their own Homeframe account."""

    def __init__(self, app: Any, ctx: Any) -> None:
        self.app = app
        self.ctx = ctx

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers: list[tuple[bytes, bytes]] = list(scope["headers"])
        peer = peer_host(scope)
        trusted = in_addon() and peer == SUPERVISOR_PEER
        prefix = _header(headers, b"x-ingress-path") if trusted else ""
        ha_id = _header(headers, b"x-remote-user-id") if trusted else ""
        name = _header(headers, b"x-remote-user-name") if trusted else ""
        display = _header(headers, b"x-remote-user-display-name") if trusted else ""
        if not trusted and any(k.decode("latin1") in INGRESS_HEADERS for k, _ in headers):
            log.warning("ingress_headers_ignored", peer=peer, path=scope.get("path"))
        # The headers never reach a handler: the decision is made here.
        headers = [(k, v) for k, v in headers if k.decode("latin1") not in INGRESS_HEADERS]
        scope["headers"] = headers
        if not (trusted and _PREFIX.match(prefix)):
            await self.app(scope, receive, send)
            return
        scope[INGRESS_SCOPE_KEY] = prefix

        ctx = self.ctx
        cookie_name = ctx.settings.session_cookie_name
        cookies = cookie_parser(
            "; ".join(v.decode("latin1") for k, v in headers if k == b"cookie")
        )
        session = ctx.sessions.verify(cookies[cookie_name]) if cookies.get(cookie_name) else None
        user = None
        if _HA_ID.match(ha_id):
            try:
                user = linked_account(ctx, ha_id, name, display)
            except (StorageError, ValueError) as exc:
                log.warning("ingress_account_failed", error=str(exc))
        if user is None or (
            session is not None
            and session.user_id == user.id
            and session.token_version == user.token_version
            and time.time() - session.issued_at < SESSION_SECONDS
        ):
            await self.app(scope, receive, send)
            return

        token = ctx.sessions.issue(user.id, user.token_version)
        cookies[cookie_name] = token
        jar = Response()
        # Path "/": the ingress prefix is per Home Assistant session and
        # changes, and the cookie stays on Home Assistant's origin either way.
        jar.set_cookie(cookie_name, token, max_age=SESSION_SECONDS, httponly=True,
                       samesite="lax", secure=scope.get("scheme") in ("https", "wss"), path="/")
        if not cookies.get(CSRF_COOKIE_NAME):
            csrf = generate_token()
            cookies[CSRF_COOKIE_NAME] = csrf
            jar.set_cookie(CSRF_COOKIE_NAME, csrf, max_age=SESSION_SECONDS, httponly=False,
                           samesite="lax", secure=scope.get("scheme") in ("https", "wss"), path="/")
        set_cookies = [v for k, v in jar.raw_headers if k == b"set-cookie"]
        headers = [(k, v) for k, v in headers if k != b"cookie"]
        jarred = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", jarred.encode("latin1")))
        scope["headers"] = headers
        log.info("ingress_signin", user_id=user.id)

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_cookies(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []),
                                                  *((b"set-cookie", v) for v in set_cookies)]}
            await send(message)

        await self.app(scope, receive, send_with_cookies)
