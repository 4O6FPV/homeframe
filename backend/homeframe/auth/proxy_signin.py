"""Proxy sign-in: one sign-in for phones that come through a forward-auth proxy.

A phone away from home reaches Homeframe through a reverse proxy that already
makes it sign in (Authelia, Authentik, oauth2-proxy… behind Nginx Proxy
Manager or Traefik), and the proxy then tells the app who that was in a header
such as ``Remote-User``. Without this module the phone signs in twice: once at
the proxy, then again at Homeframe's own form.

With it, an admin names the proxy and maps each proxy username to a Homeframe
account (Setup → Network → Sign-in through your proxy). A request carrying the
header *from that proxy's own socket* gets an ordinary Homeframe session for
the mapped account — the same cookie the password form would have set, plus
the proxy identity it was minted for.

What keeps it honest:

- **Only the proxy's socket.** The header is believed when the connection's
  real peer (core/forwarded.py — never an X-Forwarded-For value) is one of the
  trusted proxies, and the feature is on. From anywhere else the identity
  headers are deleted from the request before any handler can read them, so a
  LAN client talking to the port directly cannot claim to be anybody.
- **The proxy must overwrite, not pass through.** The proxy has to set the
  header itself from its auth answer, which replaces whatever the client sent
  (docs/PROXY-SIGN-IN.md has the exact snippet).
- **Bound to the proxy's sign-in.** A proxy-minted session is good only while
  the proxy keeps saying the same name on each request. Seen directly on the
  LAN, or after the proxy's sign-in ended, or with a different name, it is
  dropped — so a copied cookie is worth nothing without the proxy session too,
  and signing out of the proxy signs Homeframe out with it.
- **Short-lived.** It lasts `session_minutes` (re-signed while the proxy keeps
  vouching), not the password sessions' days.
- **Admin is opt-in per mapping.** A mapping onto an admin account is ignored
  unless that mapping says `allow_admin`; the person then signs in with the
  Homeframe password as before. No proxy *group* ever grants a role.
- **Only fills an empty seat.** A valid password session is left alone; the
  proxy never replaces a sign-in someone made on purpose.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, field_validator
from starlette.requests import cookie_parser
from starlette.responses import Response

from homeframe.auth.csrf import CSRF_COOKIE_NAME, generate_token
from homeframe.auth.users import User
from homeframe.core.forwarded import peer_host
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

RECORD_ID = "proxy_signin"

# Deleted from every request that did not come from a trusted proxy, whatever
# the configured name: nothing in Homeframe reads them, and nothing should.
IDENTITY_HEADERS = frozenset(
    {"remote-user", "remote-groups", "remote-name", "remote-email"}
)
# Names a proxy identity header may never be: headers a browser sends itself
# or that other parts of the server already give meaning to.
_RESERVED_HEADERS = frozenset(
    {
        "host", "cookie", "authorization", "origin", "referer", "user-agent",
        "x-real-ip", "x-forwarded-for", "x-forwarded-proto", "x-forwarded-host",
        "x-forwarded-scheme", "forwarded", "x-csrf-token", "x-homeframe-panel-token",
    }
)
_HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,63}$")
_REMOTE_USER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}$")
_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}))*$"
)
# A hostname is looked up again after this long, so a recreated proxy
# container's new address is picked up without a restart.
RESOLVE_TTL_SECONDS = 60.0
# The widest network that may be trusted: a whole Docker bridge or LAN would
# trust every container or computer on it to say who anyone is.
MIN_PREFIX = {4: 24, 6: 64}


class ProxyMapping(BaseModel):
    #: The name the proxy sends (its username), compared case-insensitively.
    remote_user: str = Field(min_length=1, max_length=128)
    #: The Homeframe account that name signs in as.
    user_id: str = Field(min_length=1, max_length=64)
    #: May this mapping sign in to an admin account? Off: an admin account is
    #: never reached through the proxy, and its owner uses the password form.
    allow_admin: bool = False

    @field_validator("remote_user")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not _REMOTE_USER.match(value):
            raise ValueError("letters, digits and . _ @ + - only")
        return value


class ProxySignInSettings(BaseModel):
    enabled: bool = False
    #: Comma-separated: IP addresses, small networks (/24 or narrower), or
    #: names the server resolves (a proxy container's name on a Docker network).
    trusted_proxies: str = Field(default="", max_length=1024)
    #: The header the proxy puts the username in.
    user_header: str = Field(default="Remote-User", max_length=64)
    #: How long a proxy session lasts; re-signed while the proxy vouches.
    session_minutes: int = Field(default=60, ge=5, le=60 * 24)
    #: Where "Sign out" sends a proxy-signed-in browser, so the proxy's own
    #: sign-in ends too (for Authelia: https://auth.example.com/logout).
    logout_url: str = Field(default="", max_length=512)
    mappings: list[ProxyMapping] = Field(default_factory=list, max_length=50)

    @field_validator("user_header")
    @classmethod
    def _header(cls, value: str) -> str:
        value = value.strip()
        if not _HEADER_NAME.match(value):
            raise ValueError("a header name: letters, digits and -")
        if value.lower() in _RESERVED_HEADERS:
            raise ValueError(f"{value} is not a header the proxy may use for this")
        return value

    @field_validator("logout_url")
    @classmethod
    def _logout(cls, value: str) -> str:
        value = value.strip()
        if value and not re.match(r"^https?://[^\s/]+(/\S*)?$", value):
            raise ValueError("a full address starting with https://")
        return value

    @property
    def session_seconds(self) -> int:
        return self.session_minutes * 60


def parse_trusted(raw: str) -> tuple[set, list, list[str]]:
    """Split the list into addresses, networks and names; raise ValueError on junk."""
    addresses: set = set()
    networks: list = []
    names: list[str] = []
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        if "/" in item:
            try:
                net = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError(f"{item!r} is not a network") from exc
            if net.prefixlen < MIN_PREFIX[net.version]:
                raise ValueError(
                    f"{item!r} is too wide: name the proxy itself, or a network of "
                    f"/{MIN_PREFIX[net.version]} or narrower"
                )
            networks.append(net)
            continue
        try:
            addresses.add(ipaddress.ip_address(item))
            continue
        except ValueError:
            pass
        if not _HOSTNAME.match(item):
            raise ValueError(f"{item!r} is not an address, a network or a name")
        names.append(item.lower())
    return addresses, networks, names


class ProxySignInStore:
    """The one record, cached: the middleware reads it on every request."""

    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection
        self._cached: ProxySignInSettings | None = None
        self._trusted: tuple[set, list, list[str]] = (set(), [], [])
        self._resolved: dict[str, tuple[float, set]] = {}

    def get(self) -> ProxySignInSettings:
        if self._cached is None:
            try:
                record = self._col.get(RECORD_ID)
                self._cached = ProxySignInSettings.model_validate(
                    {k: v for k, v in record.items() if k in ProxySignInSettings.model_fields}
                )
            except (RecordNotFound, StorageError):
                self._cached = ProxySignInSettings()
            except ValueError:
                # A hand-edited record that no longer validates: off, loudly.
                log.warning("proxy_signin_record_invalid")
                self._cached = ProxySignInSettings()
            self._trusted = self._parse(self._cached.trusted_proxies)
        return self._cached

    @staticmethod
    def _parse(raw: str) -> tuple[set, list, list[str]]:
        try:
            return parse_trusted(raw)
        except ValueError:
            log.warning("proxy_signin_trusted_invalid")
            return set(), [], []

    def save(self, values: ProxySignInSettings) -> ProxySignInSettings:
        self._col.put(RECORD_ID, {"id": RECORD_ID, **values.model_dump()})
        self._cached = None
        self._resolved.clear()
        log.info(
            "proxy_signin_saved",
            enabled=values.enabled,
            mappings=len(values.mappings),
        )
        return self.get()

    # --- who is a trusted proxy ---------------------------------------------

    async def _lookup(self, name: str) -> set:
        hit = self._resolved.get(name)
        now = time.monotonic()
        if hit is not None and now - hit[0] < RESOLVE_TTL_SECONDS:
            return hit[1]
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                name, None, proto=socket.IPPROTO_TCP
            )
            found = {ipaddress.ip_address(info[4][0]) for info in infos}
        except (OSError, ValueError):
            # Unresolvable trusts nobody; tried again after the TTL.
            log.warning("proxy_signin_resolve_failed", name=name)
            found = set()
        self._resolved[name] = (now, found)
        return found

    async def is_trusted(self, host: str | None) -> bool:
        """Whether this socket peer is a trusted proxy — and the feature is on."""
        settings = self.get()
        if not settings.enabled or not host:
            return False
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        addresses, networks, names = self._trusted
        if ip in addresses or any(ip in net for net in networks):
            return True
        for name in names:
            if ip in await self._lookup(name):
                return True
        return False

    # --- who the proxy says it is ------------------------------------------

    def mapping_for(self, remote_user: str) -> ProxyMapping | None:
        wanted = remote_user.casefold()
        for mapping in self.get().mappings:
            if mapping.remote_user.casefold() == wanted:
                return mapping
        return None


@dataclass(frozen=True)
class Assertion:
    """What a trusted proxy said about this request."""

    remote_user: str
    user: User | None  # the mapped account, or None when it maps to nobody usable


def resolve_account(ctx, remote_user: str) -> User | None:
    """The account a proxy name signs in as, or None — never an admin by accident."""
    mapping = ctx.proxy_signin.mapping_for(remote_user)
    if mapping is None:
        return None
    user = ctx.users.get(mapping.user_id)
    if user is None:
        return None
    if user.role == "admin" and not mapping.allow_admin:
        return None
    return user


def _headers_get(headers: list[tuple[bytes, bytes]], name: bytes) -> list[bytes]:
    return [value for key, value in headers if key == name]


class ProxySignInMiddleware:
    """The single place proxy identity enters (or is kept out of) the server.

    Pure ASGI so it covers WebSockets as well as HTTP, and so it can adjust the
    request's own Cookie header: every later reader — `current_user`, the
    panel socket, the camera socket — sees exactly the session this decided
    on, without any of them knowing a proxy exists.
    """

    def __init__(self, app, ctx) -> None:
        self.app = app
        self.ctx = ctx

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        ctx = self.ctx
        settings = ctx.proxy_signin.get()
        header_name = settings.user_header.lower().encode("latin1")
        stripped = IDENTITY_HEADERS | {header_name.decode("latin1")}
        headers: list[tuple[bytes, bytes]] = list(scope["headers"])
        peer = peer_host(scope)
        trusted = await ctx.proxy_signin.is_trusted(peer)

        assertion: Assertion | None = None
        evidence = getattr(ctx, "proxy_evidence", None)
        if trusted and evidence is not None:
            evidence.note_proxied(scope)
        if trusted:
            values = _headers_get(headers, header_name)
            raw = values[0].decode("latin1").strip() if len(values) == 1 else ""
            if len(values) > 1:
                # Two copies means something upstream appended instead of
                # replacing: believe neither.
                log.warning("proxy_signin_header_repeated", peer=peer)
            elif raw and _REMOTE_USER.match(raw):
                assertion = Assertion(raw, resolve_account(ctx, raw))
                if evidence is not None:
                    evidence.note_signed_in()
        elif any(key.decode("latin1") in stripped for key, _ in headers):
            log.warning(
                "proxy_signin_header_ignored",
                peer=peer,
                reason="not a trusted proxy" if settings.enabled else "proxy sign-in is off",
                path=scope.get("path"),
            )
        # Identity headers never reach a handler, trusted or not: the
        # decision is made here and nowhere else.
        headers = [(k, v) for k, v in headers if k.decode("latin1") not in stripped]

        cookie_name = ctx.settings.session_cookie_name
        cookies = cookie_parser(
            "; ".join(v.decode("latin1") for v in _headers_get(headers, b"cookie"))
        )
        session = None
        current = cookies.get(cookie_name)
        if current:
            session = ctx.sessions.verify(current)

        set_cookies: list[bytes] = []
        drop = False
        mint_for: User | None = None
        if session is not None and session.sso is not None:
            # A proxy session: good only with the same proxy name, still mapped
            # to the same live account.
            user = ctx.users.get(session.user_id)
            ok = (
                time.time() - session.issued_at <= settings.session_seconds
                and assertion is not None
                and assertion.remote_user.casefold() == session.sso.casefold()
                and assertion.user is not None
                and assertion.user.id == session.user_id
                and user is not None
                and user.token_version == session.token_version
            )
            if not ok:
                drop = True
                session = None
            elif time.time() - session.issued_at > settings.session_seconds / 2:
                mint_for = user  # re-sign while the proxy still vouches
        elif session is not None and assertion is not None:
            # Only worth a look when the proxy could fill the seat instead.
            user = ctx.users.get(session.user_id)
            if user is None or user.token_version != session.token_version:
                session = None  # a dead password session; current_user agrees

        if session is None and assertion is not None:
            if assertion.user is not None:
                mint_for = assertion.user
                log.info(
                    "proxy_signin",
                    remote_user=assertion.remote_user,
                    user_id=assertion.user.id,
                    peer=peer,
                )
            else:
                log.info("proxy_signin_unmapped", remote_user=assertion.remote_user)

        secure = ctx.settings.cookie_secure or scope.get("scheme") in ("https", "wss")
        if mint_for is not None and assertion is not None:
            token = ctx.sessions.issue(
                mint_for.id, mint_for.token_version, sso=assertion.remote_user
            )
            cookies[cookie_name] = token
            jar = Response()
            jar.set_cookie(
                cookie_name, token, max_age=settings.session_seconds,
                httponly=True, samesite="lax", secure=secure, path="/",
            )
            if not cookies.get(CSRF_COOKIE_NAME):
                csrf = generate_token()
                cookies[CSRF_COOKIE_NAME] = csrf
                jar.set_cookie(
                    CSRF_COOKIE_NAME, csrf, max_age=settings.session_seconds,
                    httponly=False, samesite="lax", secure=secure, path="/",
                )
            set_cookies = [v for k, v in jar.raw_headers if k == b"set-cookie"]
        elif drop:
            cookies.pop(cookie_name, None)
            jar = Response()
            jar.delete_cookie(cookie_name, path="/")
            set_cookies = [v for k, v in jar.raw_headers if k == b"set-cookie"]

        if mint_for is not None or drop:
            headers = [(k, v) for k, v in headers if k != b"cookie"]
            if cookies:
                headers.append(
                    (b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode("latin1"))
                )
        scope["headers"] = headers

        if scope["type"] != "http" or not set_cookies:
            await self.app(scope, receive, send)
            return

        owned = (f"{cookie_name}=".encode("latin1"), f"{CSRF_COOKIE_NAME}=".encode("latin1"))

        async def send_with_cookies(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                out = list(message.get("headers", []))
                # The handler signed in, out or over on its own (login,
                # logout, password change): its cookies win, ours are dropped.
                if not any(
                    k.lower() == b"set-cookie" and v.startswith(owned) for k, v in out
                ):
                    out.extend((b"set-cookie", value) for value in set_cookies)
                message = {**message, "headers": out}
            await send(message)

        await self.app(scope, receive, send_with_cookies)
