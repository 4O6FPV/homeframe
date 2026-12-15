"""OAuth sign-in for MCP clients: the rules (api/oauth.py is the HTTP side;
docs/AUTOMATION-API.md, "Signing in with OAuth").

MCP's authorization, revision 2026-07-28: OAuth 2.1 with PKCE, where Homeframe
is the protected resource (the MCP server, RFC 9728) and its own authorization
server (RFC 8414). What this file decides:

- **This server's address.** Never whatever a Host header says: a public name
  only when it is one of *Names this server answers to*, always as https; a
  LAN address or a local name as the request reached it.
- **Who a client is.** A Client ID Metadata Document (the revision's
  preferred way: the client's id is an https URL it publishes its name and
  redirect addresses at), fetched only for a signed-in admin, only from
  public addresses, small, quickly, never following a redirect. Or the older
  Dynamic Client Registration, kept for clients that predate the documents:
  nothing is stored for it, the client id is the registration itself, signed.
- **Where a browser may be sent back.** An https address or a loopback one,
  registered beforehand, compared exactly (a loopback one in any port).
- **PKCE.** S256, always.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from itsdangerous import BadSignature, URLSafeSerializer

from homeframe.auth.ingress import ingress_path
from homeframe.auth.sessions import SESSION_SIGNING_KEY
from homeframe.automation import scopes as scope_catalog
from homeframe.core.logging import get_logger
from homeframe.core.public_url import is_public_name
from homeframe.core.ratelimit import RateLimiter
from homeframe.storage.oauth_grants import OAuthGrantStore, same_text
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

AUTHORIZE_PATH = "/api/oauth/authorize"
TOKEN_PATH = "/api/oauth/token"  # noqa: S105 - a path
REGISTER_PATH = "/api/oauth/register"
RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource"
SERVER_METADATA_PATH = "/.well-known/oauth-authorization-server"

#: A dynamically registered client's id: this, then the signed registration.
REGISTERED_PREFIX = "hfc_"
_CLIENT_SALT = "homeframe.oauth.client.v1"

MAX_URI = 2048
MAX_CLIENT_ID = 4096
#: A registration's signed id rides in the authorization address: kept short.
MAX_REGISTERED_ID = 2048
MAX_REDIRECT_URIS = 5
MAX_NAME = 64
#: A metadata document: a name and a few addresses, never more.
MAX_DOCUMENT_BYTES = 32 * 1024
DOCUMENT_TIMEOUT = httpx.Timeout(5.0)
#: ...and the whole fetch, the name's lookup included: a site that answers a
#: byte at a time is not waited for.
DOCUMENT_DEADLINE = 10.0
DOCUMENT_CACHE_SECONDS = 3600
DOCUMENT_CACHE_MIN = 60
DOCUMENT_CACHE_MAX = 24 * 3600
#: A document that could not be read is not asked for again this soon.
DOCUMENT_RETRY_SECONDS = 60
MAX_CACHED_DOCUMENTS = 64

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

#: A Host header this server will build its own address from: a name or an
#: address, and perhaps a port.
_HOST = re.compile(
    r"(?:\[[0-9a-f:.]{2,45}\]|[a-z0-9](?:[a-z0-9._-]{0,251}[a-z0-9])?)(?::[0-9]{1,5})?"
)
_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")


class ClientError(Exception):
    """A client that cannot be accepted, in words for the admin's browser."""


@dataclass(frozen=True)
class Client:
    client_id: str
    #: "metadata" (a Client ID Metadata Document) or "registered" (dynamic registration).
    kind: str
    name: str
    redirect_uris: tuple[str, ...]

    @property
    def host(self) -> str | None:
        """Where the client published itself, for a metadata client."""
        return urlsplit(self.client_id).hostname if self.kind == "metadata" else None


# --- this server's address ---------------------------------------------------------------


def _strip_default_port(host: str, scheme: str) -> str:
    if scheme == "http" and host.endswith(":80"):
        return host[:-3]
    if scheme == "https" and host.endswith(":443"):
        return host[:-4]
    return host


def _hostname(host: str) -> str:
    if host.startswith("["):
        return host[1:].partition("]")[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


#: Carrier-grade NAT, where overlay networks (Tailscale) give out addresses:
#: not the open internet, though `ipaddress` does not call it private.
_SHARED = ipaddress.ip_network("100.64.0.0/10")


def _private_address(name: str) -> bool:
    """Whether plain http may be used with this host: a local name, or an
    address on a private network, on this link or on this machine. An address
    anybody on the internet could be at is not."""
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return True  # a name: `is_public_name` already had its say
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_loopback or address.is_link_local or address.is_private:
        return True
    return address.version == 4 and address in _SHARED


def base_url(request: Any, ctx: Any) -> str | None:
    """This server's address for OAuth (the issuer), or None when the request
    did not come to an address Homeframe will put its name to.

    With *Names this server answers to* set, the request's host is already one
    of them (the middleware refused anything else). Unset, a LAN address or a
    local name is taken as the request has it, and a public-looking name is
    not: it could be anybody's name pointed at this address. A public name is
    always https, as everywhere else (core/public_url.py), and so is a public
    address given by its number: plain http is only ever the issuer for a
    private or link-local address, a local name, or this machine. Inside Home
    Assistant's frame there is no address a client could reach.
    """
    if ingress_path(request.scope):
        return None
    host = (request.headers.get("host") or "").strip().lower()
    # A name or an address, and perhaps a port: nothing else is put in an issuer.
    if _HOST.fullmatch(host) is None:
        return None
    name = _hostname(host)
    allowed = list(getattr(ctx.settings, "allowed_hosts_list", None) or [])
    if is_public_name(name):
        from homeframe.auth.deps import host_allowed

        if not allowed or not host_allowed(name, allowed):
            return None
        return "https://" + _strip_default_port(host, "https")
    scheme = "https" if request.url.scheme == "https" else "http"
    if scheme == "http" and not _private_address(name):
        # A public address by its number is as public as a public name:
        # plain http is for the house's own network and this machine only.
        return None
    return f"{scheme}://{_strip_default_port(host, scheme)}"


def same_resource(presented: str, resource: str) -> bool:
    """Whether a client's `resource` names this MCP server (RFC 8707). The
    scheme and host compare without case, and a trailing slash is forgiven."""
    try:
        parts = urlsplit(presented.strip())
    except ValueError:
        return False
    if parts.fragment or not parts.scheme or not parts.netloc:
        return False
    normal = urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), parts.query, "")
    )
    return same_text(normal, resource)


# --- redirect addresses -------------------------------------------------------------------


def _clean_uri(uri: Any) -> str | None:
    if not isinstance(uri, str) or not uri or len(uri) > MAX_URI:
        return None
    # ASCII only: the consent page shows these hosts, and a name in another
    # script can be drawn to look like one the admin trusts. An international
    # name is welcome in its punycode form (xn--...), which looks like itself.
    if not uri.isascii():
        return None
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in uri) or "\\" in uri:
        return None
    return uri


def is_loopback(uri: str) -> bool:
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    return parts.scheme == "http" and (parts.hostname or "") in LOOPBACK_HOSTS


def valid_redirect_uri(uri: Any) -> bool:
    """An address a client may register: https anywhere, or plain http on the
    device's own loopback (a native app's local listener). No fragment, no
    user name, nothing a browser would read as another address."""
    uri = _clean_uri(uri)
    if uri is None:
        return False
    try:
        parts = urlsplit(uri)
        _ = parts.port
    except ValueError:
        return False
    if parts.fragment or "#" in uri or parts.username or parts.password or not parts.hostname:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS


def _without_port(uri: str) -> tuple[str, str, str, str]:
    parts = urlsplit(uri)
    return parts.scheme, parts.hostname or "", parts.path, parts.query


def redirect_matches(registered: tuple[str, ...], presented: Any) -> bool:
    """Whether `presented` is one of a client's registered addresses: the same
    string, or, for a loopback address, the same but for its port (a native
    app listens on whatever port is free, OAuth 2.1 section 8.4.2)."""
    if not valid_redirect_uri(presented):
        return False
    for known in registered:
        if same_text(known, presented):
            return True
        if is_loopback(known) and is_loopback(presented):
            if _without_port(known) == _without_port(presented):
                return True
    return False


def with_params(uri: str, params: dict[str, str]) -> str:
    """`uri` with `params` added to its query, the client's own kept."""
    parts = urlsplit(uri)
    query = parse_qsl(parts.query, keep_blank_values=True) + list(params.items())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


# --- PKCE ----------------------------------------------------------------------------------


def valid_challenge(challenge: Any) -> bool:
    return isinstance(challenge, str) and _CHALLENGE.match(challenge) is not None


def pkce_matches(challenge: str, verifier: Any) -> bool:
    if not isinstance(verifier, str) or _VERIFIER.match(verifier) is None:
        return False
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    made = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(made, challenge)


# --- scopes and names ----------------------------------------------------------------------


def requested_scopes(raw: Any) -> list[str]:
    """The scopes a client asks for that Homeframe has, in the catalog's order.
    Asking for none (or only for things Homeframe does not have, such as
    `offline_access`) is asking for what a new key gets."""
    asked = set(str(raw or "").split())
    known = [scope.id for scope in scope_catalog.SCOPES if scope.id in asked]
    return known or list(scope_catalog.DEFAULT_SCOPES)


def clean_name(raw: Any, fallback: str = "MCP client") -> str:
    """A client's or an admin's name for the assistant: one line, no control
    characters, short enough for a table."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(raw or ""))
    text = " ".join(text.split())[:MAX_NAME].strip()
    return text or fallback


# --- clients -------------------------------------------------------------------------------


def is_metadata_id(client_id: str) -> bool:
    """Whether `client_id` has the shape of a Client ID Metadata Document's
    address: https, a host, a path, and none of the parts the draft forbids."""
    if _clean_uri(client_id) is None or not client_id.startswith("https://"):
        return False
    try:
        parts = urlsplit(client_id)
        _ = parts.port
    except ValueError:
        return False
    if not parts.hostname or parts.username or parts.password or parts.fragment or "#" in client_id:
        return False
    if parts.path in ("", "/"):
        return False
    return not any(segment in (".", "..") for segment in parts.path.split("/"))


def _document_client(client_id: str, document: Any) -> Client:
    if not isinstance(document, dict):
        raise ClientError("The client's metadata document is not a JSON object.")
    if document.get("client_id") != client_id:
        raise ClientError("The client's metadata document names a different client.")
    if any(key in document for key in ("client_secret", "client_secret_expires_at")):
        raise ClientError("The client's metadata document holds a secret, which is not allowed.")
    method = document.get("token_endpoint_auth_method", "none")
    if method != "none":
        raise ClientError(
            "The client asks to sign in with a key of its own, which Homeframe does not support."
        )
    grant_types = document.get("grant_types")
    if grant_types is not None and (
        not isinstance(grant_types, list) or "authorization_code" not in grant_types
    ):
        raise ClientError("The client does not use the authorization code flow.")
    name = document.get("client_name")
    if not isinstance(name, str) or not name.strip():
        raise ClientError("The client's metadata document does not say its name.")
    listed = document.get("redirect_uris")
    if not isinstance(listed, list) or not listed or len(listed) > 32:
        raise ClientError("The client's metadata document lists no redirect addresses.")
    uris = tuple(uri for uri in listed if valid_redirect_uri(uri))
    if not uris:
        raise ClientError(
            "None of the client's redirect addresses is https or on this device (localhost)."
        )
    return Client(client_id, "metadata", clean_name(name)[:MAX_NAME], uris)


def _cache_seconds(header: str | None) -> int:
    seconds = DOCUMENT_CACHE_SECONDS
    for part in (header or "").lower().split(","):
        part = part.strip()
        if part in ("no-store", "no-cache"):
            return DOCUMENT_CACHE_MIN
        if part.startswith("max-age="):
            value = part.removeprefix("max-age=")
            if value.isdigit():
                seconds = int(value)
    return max(DOCUMENT_CACHE_MIN, min(DOCUMENT_CACHE_MAX, seconds))


class Clients:
    """Who a `client_id` is: a fetched metadata document, or a registration
    this server signed."""

    def __init__(self, secret_store: SecretStore) -> None:
        key = secret_store.get(SESSION_SIGNING_KEY)
        if key is None:  # the session manager makes it; this is belt and braces
            key = secrets.token_urlsafe(48)
            secret_store.set(SESSION_SIGNING_KEY, key)
        # The session key under its own salt: a registration can never be read
        # as a session, nor a session as a registration.
        self._signer = URLSafeSerializer(key, salt=_CLIENT_SALT)
        #: client id -> (expires, the client or the reason it was refused).
        self._documents: dict[str, tuple[float, Client | ClientError]] = {}
        #: Where a test puts its fake client website.
        self.transport: httpx.AsyncBaseTransport | None = None

    # --- dynamic registration ---

    def register(self, name: str, redirect_uris: list[str]) -> Client:
        """A signed registration. ClientError when it would make an id too
        long to travel in an address."""
        # "t" (when) is recorded and not enforced: a registration is free and
        # open to anybody, so an old one running out would stop no one (they
        # register again) and would break an honest client that kept its id.
        # What matters is decided at consent, by a person, every time.
        payload = {"n": name, "r": list(redirect_uris), "t": int(time.time())}
        client_id = REGISTERED_PREFIX + self._signer.dumps(payload)
        if len(client_id) > MAX_REGISTERED_ID:
            raise ClientError("The redirect addresses are too long.")
        return Client(client_id, "registered", name, tuple(redirect_uris))

    def _registered(self, client_id: str) -> Client:
        try:
            payload = self._signer.loads(client_id.removeprefix(REGISTERED_PREFIX))
        except BadSignature as exc:
            raise ClientError("Homeframe does not know this client.") from exc
        uris = payload.get("r") if isinstance(payload, dict) else None
        if not isinstance(uris, list) or not uris or not all(valid_redirect_uri(u) for u in uris):
            raise ClientError("Homeframe does not know this client.")
        return Client(client_id, "registered", clean_name(payload.get("n")), tuple(uris))

    # --- metadata documents ---

    async def _fetch(self, client_id: str) -> tuple[Client, int]:
        # The calendar feeds' guard (standalone/ics.py): the name is resolved
        # once, every address it has must be a public one, and the request
        # goes to those checked addresses, so the name cannot answer
        # differently a moment later.
        from homeframe.standalone.ics import FeedError, checked_calendar_target

        try:
            target = await checked_calendar_target(client_id, lan=False)
        except FeedError as exc:
            if exc.code == "blocked":
                raise ClientError(
                    "The client's address points at a private network, which Homeframe "
                    "does not fetch."
                ) from exc
            raise ClientError("The client's metadata document could not be reached.") from exc
        failed: Exception | None = None
        for address in target.addresses:
            try:
                async with (
                    httpx.AsyncClient(
                        timeout=DOCUMENT_TIMEOUT, follow_redirects=False, trust_env=False,
                        transport=self.transport,
                    ) as http,
                    http.stream(
                        "GET",
                        target.pinned(address),
                        # identity: no compressed answer to unpack before it is measured.
                        headers={"Host": target.host_header, "Accept": "application/json",
                                 "Accept-Encoding": "identity"},
                        extensions={"sni_hostname": target.tls_name},
                    ) as response,
                ):
                    if response.status_code != 200:
                        # A redirect is not followed: the document must be at its own address.
                        raise ClientError(
                            "The client's metadata document was not found at its address."
                        )
                    size = 0
                    chunks: list[bytes] = []
                    if response.headers.get("content-encoding", "identity").lower() not in (
                        "", "identity"
                    ):
                        raise ClientError("The client's metadata document is compressed.")
                    # Nothing to unpack past this point: a compressed answer was refused.
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_DOCUMENT_BYTES:
                            raise ClientError("The client's metadata document is too large.")
                        chunks.append(chunk)
                    seconds = _cache_seconds(response.headers.get("cache-control"))
                try:
                    document = json.loads(b"".join(chunks))
                except (ValueError, RecursionError) as exc:  # nested too deep to read
                    raise ClientError("The client's metadata document is not JSON.") from exc
                return _document_client(client_id, document), seconds
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                failed = exc
            except (httpx.HTTPError, httpx.StreamError) as exc:
                raise ClientError("The client's metadata document could not be read.") from exc
        raise ClientError("The client's metadata document could not be reached.") from failed

    async def resolve(self, client_id: str) -> Client:
        """The client `client_id` names, or ClientError. Call it only for a
        signed-in admin: a metadata client means a request leaves this server."""
        if not isinstance(client_id, str) or not client_id or len(client_id) > MAX_CLIENT_ID:
            raise ClientError("Homeframe does not know this client.")
        if client_id.startswith(REGISTERED_PREFIX):
            return self._registered(client_id)
        if not is_metadata_id(client_id):
            raise ClientError("Homeframe does not know this client.")
        now = time.time()
        cached = self._documents.get(client_id)
        if cached is not None and cached[0] > now:
            if isinstance(cached[1], ClientError):
                raise cached[1]
            return cached[1]
        for key in [k for k, (expires, _v) in self._documents.items() if expires <= now]:
            del self._documents[key]
        while len(self._documents) >= MAX_CACHED_DOCUMENTS:
            del self._documents[next(iter(self._documents))]
        try:
            try:
                client, seconds = await asyncio.wait_for(
                    self._fetch(client_id), DOCUMENT_DEADLINE
                )
            except TimeoutError as exc:
                raise ClientError(
                    "The client's metadata document took too long to read."
                ) from exc
        except ClientError as exc:
            self._documents[client_id] = (now + DOCUMENT_RETRY_SECONDS, exc)
            log.info("oauth_client_document_refused", host=urlsplit(client_id).hostname,
                     reason=str(exc))
            raise
        self._documents[client_id] = (now + seconds, client)
        return client


class OAuth:
    """Everything OAuth keeps: the grants, the clients, and the limits."""

    def __init__(self, store: Any, secret_store: SecretStore, audit: Any = None) -> None:
        self.grants = OAuthGrantStore(store)
        self.clients = Clients(secret_store)
        self._audit = audit
        # The limits are per address, and none of them can lock out somebody
        # who is doing the right thing: a signed-in admin's consent page, a
        # valid code and a valid refresh token are never counted or refused.
        # (Behind a reverse proxy every visitor is one address unless
        # *Reverse proxy address* is set: docs/help/remote-access.md.)
        #
        # Registrations: a client registers once per install. There is no
        # limit across addresses: a registration stores nothing and costs one
        # signature, so a shared cap would protect nothing and would let a
        # dozen addresses keep every honest client out.
        self.registrations = RateLimiter(max_events=20, window_seconds=600.0)
        # Authorization requests from somebody not signed in (each parks a
        # request until sign-in).
        self.authorizations = RateLimiter(max_events=30, window_seconds=60.0)
        # Refused token requests: past this a refusal is 429. A request that
        # would succeed is never refused for it.
        self.token_failures = RateLimiter(max_events=20, window_seconds=60.0)
        # Metadata documents fetched for one admin.
        self.fetches = RateLimiter(max_events=20, window_seconds=60.0)

    def user_changed(self, user_id: str, user: Any) -> None:
        """An account was saved or deleted (auth/users.py). What it approved
        ends with its admin role: at once, so that making the person an admin
        again later brings no assistant back."""
        if user is not None and getattr(user, "role", None) == "admin":
            return
        for grant in self.grants.revoke_for_user(user_id):
            if self._audit is not None:
                self._audit.record(
                    actor="system", action="assistant.approver_gone", target=grant.id,
                    detail={"name": grant.name}, outcome="revoked",
                )

    def signed_out_everywhere(self, user_id: str) -> int:
        """The person chose "Sign out everywhere" (auth/router.py): every
        assistant they approved is disconnected with their browsers. It acts
        with their say-so, and this is them taking it all back. How many."""
        gone = self.grants.revoke_for_user(user_id)
        for grant in gone:
            if self._audit is not None:
                self._audit.record(
                    actor=user_id, action="assistant.signed_out_everywhere", target=grant.id,
                    detail={"name": grant.name},
                )
        return len(gone)

    def provider_signed_out(
        self,
        *,
        identity: str,
        session: str | None = None,
        user_id: str | None = None,
    ) -> list[str]:
        """The identity provider signed somebody out (api/oidc.py: back- or
        front-channel logout). Disconnect the assistants approved in what it
        ended, and say so in the audit log. Returns the grant ids.

        - `session` (a session digest): those approved in that provider session.
        - otherwise: those approved in any provider session of `identity`.
        - `user_id`: every one that account approved, however; given only for
          an account with no Homeframe password, whose sessions all end too.
        """
        gone = []
        for grant in self.grants.list():
            if session is not None:
                hit = grant.oidc_session is not None and same_text(grant.oidc_session, session)
            else:
                hit = grant.oidc is not None and same_text(grant.oidc, identity)
            if hit or (user_id is not None and grant.user_id == user_id):
                if self.grants.revoke(grant.id) is not None:
                    gone.append(grant)
        for grant in gone:
            if self._audit is not None:
                self._audit.record(
                    actor="system", action="assistant.provider_logout", target=grant.id,
                    detail={"name": grant.name, "user_id": grant.user_id},
                    outcome="revoked",
                )
        return [grant.id for grant in gone]
