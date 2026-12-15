"""Sign in with your own identity provider (OpenID Connect) — #140.

A household that already runs Authentik, Authelia, Keycloak or the like signs
in to Homeframe with it: the standard authorization-code flow with PKCE,
endpoints discovered from the issuer, and an ID token checked before anybody
is believed.

What keeps it honest:

- **The browser that started is the browser that finishes.** `state`, `nonce`
  and the PKCE verifier live in a short-lived, signed, HttpOnly cookie. A
  callback without that cookie, or with another `state`, is refused, so a
  sign-in cannot be started in one browser and finished in another (login
  CSRF), and a stolen code is useless without the verifier.
- **The ID token is checked, not trusted.** Signature against the provider's
  published keys with asymmetric algorithms only (never `none`, never a shared
  secret, so the client secret can never double as a signing key), and only
  the algorithm each key is published for, then `iss`, `aud` (and `azp`),
  `exp`, `iat` and `nonce`.
- **People are their subject, not their email.** An account is found by the
  provider's stable `iss` + `sub`. An email address links an existing account
  only where the admin wrote that pairing down (`email_links`), only when the
  provider says the address is verified, and never onto an admin account.
- **Groups give roles, on every sign-in.** A groups claim maps to admin, adult
  or kid; nobody in none of them gets in. The mapping is read again each time,
  so a change at the provider takes effect on the next sign-in.
- **Local accounts stay.** The password form is never turned off. The provider
  manages the role of accounts it created; an account with a Homeframe password
  keeps its role whatever the provider says, so the provider can never demote
  or remove the house's own admin.
- **The client secret** lives only in the encrypted secret store. No endpoint
  returns it and nothing logs it.

- **Signing out reaches the provider, both ways.** With *sign out of the
  provider too* on, signing out here sends the browser to the provider's
  `end_session_endpoint` (RP-initiated logout). And the provider can end
  sessions here with a signed logout token (back-channel logout), which is
  checked as hard as an ID token and can be used once (`auth/oidc_logout.py`).

`docs/OIDC-SIGN-IN.md` has the whole design and what an attacker could try.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass, replace
from typing import Any, Literal
from urllib.parse import quote, urlencode, urlsplit

import httpx
import jwt
from itsdangerous import BadSignature, Signer, URLSafeTimedSerializer
from pydantic import BaseModel, Field, field_validator

from homeframe.auth.sessions import SESSION_SIGNING_KEY
from homeframe.auth.users import User, UserExists, UserStore
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

RECORD_ID = "oidc"
CLIENT_SECRET_KEY = "oidc.client_secret"  # noqa: S105 - key name, not a credential
CALLBACK_PATH = "/api/auth/oidc/callback"
FLOW_COOKIE = "hf_oidc"
#: The cookie goes only to the sign-in endpoints, never to the rest of the app.
FLOW_COOKIE_PATH = "/api/auth/oidc"
#: How long somebody has to finish signing in at the provider.
FLOW_SECONDS = 600
_FLOW_SALT = "homeframe.oidc.flow.v1"

#: Asymmetric signatures only. `none` is no signature at all, and an HS* token
#: is "signed" with a secret the client also holds (or, in the classic
#: confusion attack, with the provider's *public* key).
ALLOWED_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
#: What a key can sign with when its JWK names no `alg` (RFC 7518): its type,
#: and for an elliptic curve the curve, decide. A key that names one is held
#: to exactly that (`_key_algorithms`).
_RSA_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "PS256", "PS384", "PS512"})
_EC_ALGORITHMS = {"P-256": "ES256", "P-384": "ES384", "P-521": "ES512"}
_OKP_CURVES = frozenset({"Ed25519", "Ed448"})
#: Clocks on a home network drift; a minute is forgiven, no more.
CLOCK_LEEWAY_SECONDS = 60
#: The member of a logout token's `events` claim that says what it is
#: (OpenID Connect Back-Channel Logout 1.0, section 2.4).
BACKCHANNEL_EVENT = "http://schemas.openid.net/event/backchannel-logout"
BACKCHANNEL_PATH = "/api/auth/oidc/backchannel-logout"
#: Where the provider's own sign-out page points an iframe, with `iss` and
#: `sid` (OpenID Connect Front-Channel Logout 1.0).
FRONTCHANNEL_PATH = "/api/auth/oidc/frontchannel-logout"
#: A logout token is for now: one issued longer ago than this is refused, with
#: or without an `exp` of its own.
LOGOUT_TOKEN_MAX_AGE_SECONDS = 300
#: Where the provider sends the browser after its own sign-out.
POST_LOGOUT_PATH = "/login"
#: The ID token kept for `id_token_hint`, in its own HttpOnly cookie that goes
#: only to the sign-out endpoints. Larger than this and it is not kept (a
#: browser drops a cookie over about 4 KB), and the sign-out goes without it.
HINT_COOKIE = "hf_oidc_hint"
HINT_COOKIE_PATH = "/api/auth"
HINT_MAX_BYTES = 3600
_HINT_SALT = "homeframe.oidc.hint.v1"
#: How many usernames a first sign-in tries when each is taken as it asks.
CREATE_ATTEMPTS = 5
DISCOVERY_TTL_SECONDS = 600.0
JWKS_TTL_SECONDS = 600.0
#: An unknown key id refetches the keys (a rotation), but not more often than
#: this, so junk tokens cannot turn the server into a hammer on the provider.
JWKS_REFETCH_SECONDS = 60.0
_MAX_DOCUMENT_BYTES = 512 * 1024
_HTTP_TIMEOUT = 10.0

OidcRole = Literal["admin", "adult", "kid"]
_ROLE_ORDER: tuple[OidcRole, ...] = ("admin", "adult", "kid")

_CLAIM_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:/-]{0,127}$")
_SCOPE = re.compile(r"^[\x21\x23-\x5B\x5D-\x7E]+$")  # RFC 6749 scope-token
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")
_USER_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class OidcError(Exception):
    """A sign-in that is refused. `code` is what the sign-in page is told;
    `reason` is for the log and never shown to the person signing in."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


class EmailLink(BaseModel):
    """One existing account the admin has said a verified email belongs to."""

    email: str = Field(min_length=3, max_length=320)
    user_id: str = Field(min_length=1, max_length=64)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip()
        if not _EMAIL.match(value):
            raise ValueError("an email address")
        return value


def _groups(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        value = value.strip()
        if not value:
            continue
        if len(value) > 256:
            raise ValueError("a group name is at most 256 characters")
        if value not in out:
            out.append(value)
    return out


class OidcSettings(BaseModel):
    enabled: bool = False
    #: What the sign-in page calls it: "Sign in with <label>".
    label: str = Field(default="", max_length=40)
    #: The provider's issuer URL; discovery is read from under it.
    issuer: str = Field(default="", max_length=512)
    client_id: str = Field(default="", max_length=256)
    #: Space-separated. `openid` is always sent.
    scopes: str = Field(default="openid profile email groups", max_length=256)
    #: The claim that lists the person's groups. A dotted name reads a nested
    #: claim (Keycloak's `realm_access.roles`).
    groups_claim: str = Field(default="groups", max_length=128)
    admin_groups: list[str] = Field(default_factory=list, max_length=20)
    adult_groups: list[str] = Field(default_factory=list, max_length=20)
    kid_groups: list[str] = Field(default_factory=list, max_length=20)
    #: Off: only people who already have a linked account get in.
    create_accounts: bool = True
    #: The board a newly created adult or kid account opens on. None: the
    #: admin gives each person one under People.
    default_dashboard_id: str | None = Field(default=None, max_length=64)
    #: Existing accounts linked by a verified email, one pairing at a time.
    email_links: list[EmailLink] = Field(default_factory=list, max_length=50)
    #: Signing out here also signs out at the provider (RP-initiated logout),
    #: when its discovery lists an `end_session_endpoint`. Off until the admin
    #: turns it on: the address people come back to has to be registered at
    #: the provider first, or the provider answers with an error page.
    rp_logout: bool = False
    #: The provider may end sessions here with a signed logout token
    #: (back-channel logout). It does nothing until the admin registers the
    #: address at the provider, which is the only sender a token is believed from.
    backchannel_logout: bool = True
    #: The provider's sign-out page may end the session it names here, in an
    #: iframe (front-channel logout). Like the back channel, nothing happens
    #: until the admin registers the address at the provider.
    frontchannel_logout: bool = True

    @field_validator("label", "client_id")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        return value.strip()

    @field_validator("issuer")
    @classmethod
    def _issuer(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return value
        parts = urlsplit(value)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            raise ValueError("the issuer is a full address starting with https://")
        if parts.query or parts.fragment or parts.username or parts.password:
            raise ValueError("the issuer has no ?query, #fragment or user:password@")
        return value

    @field_validator("scopes")
    @classmethod
    def _scopes(cls, value: str) -> str:
        wanted = value.split()
        for scope in wanted:
            if not _SCOPE.match(scope):
                raise ValueError(f"{scope!r} is not a scope")
        if "openid" not in wanted:
            wanted.insert(0, "openid")
        return " ".join(dict.fromkeys(wanted))

    @field_validator("groups_claim")
    @classmethod
    def _claim(cls, value: str) -> str:
        value = value.strip()
        if not _CLAIM_NAME.match(value):
            raise ValueError("a claim name such as groups")
        return value

    @field_validator("admin_groups", "adult_groups", "kid_groups")
    @classmethod
    def _group_names(cls, values: list[str]) -> list[str]:
        return _groups(values)

    @field_validator("default_dashboard_id")
    @classmethod
    def _board(cls, value: str | None) -> str | None:
        return value or None

    @property
    def configured(self) -> bool:
        return bool(self.issuer and self.client_id)

    @property
    def active(self) -> bool:
        return self.enabled and self.configured

    def role_for(self, groups: list[str]) -> OidcRole | None:
        """The highest role any of the person's groups gives, or None."""
        mine = set(groups)
        for role in _ROLE_ORDER:
            if mine.intersection(getattr(self, f"{role}_groups")):
                return role
        return None


class OidcStore:
    """The one settings record, and the client secret beside it (encrypted)."""

    def __init__(self, collection: JsonCollection, secret_store: SecretStore) -> None:
        self._col = collection
        self._secrets = secret_store
        self._cached: OidcSettings | None = None

    def get(self) -> OidcSettings:
        if self._cached is None:
            try:
                record = self._col.get(RECORD_ID)
                self._cached = OidcSettings.model_validate(
                    {k: v for k, v in record.items() if k in OidcSettings.model_fields}
                )
            except (RecordNotFound, StorageError):
                self._cached = OidcSettings()
            except ValueError:
                # A hand-edited record that no longer validates: off, loudly.
                log.warning("oidc_record_invalid")
                self._cached = OidcSettings()
        return self._cached

    def save(self, values: OidcSettings) -> OidcSettings:
        self._col.put(RECORD_ID, {"id": RECORD_ID, **values.model_dump()})
        self._cached = None
        log.info("oidc_saved", enabled=values.enabled, issuer=values.issuer)
        return self.get()

    # The secret never rides in the record above: that file is plain JSON and
    # is what a backup or a stray `cat` shows.

    @property
    def has_client_secret(self) -> bool:
        return bool(self._secrets.get(CLIENT_SECRET_KEY))

    def client_secret(self) -> str:
        return self._secrets.get(CLIENT_SECRET_KEY) or ""

    def set_client_secret(self, value: str) -> None:
        if value:
            self._secrets.set(CLIENT_SECRET_KEY, value)
        else:
            self._secrets.delete(CLIENT_SECRET_KEY)


# --- the provider ------------------------------------------------------------


@dataclass(frozen=True)
class Provider:
    """What discovery said, checked."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str | None
    token_auth_methods: tuple[str, ...]
    pkce_methods: tuple[str, ...] | None
    scopes_supported: tuple[str, ...] | None
    #: RP-initiated logout: where the browser goes to sign out at the provider.
    end_session_endpoint: str | None = None
    #: What the provider says it can send (the Test button reports these).
    backchannel_logout_supported: bool = False
    backchannel_logout_session_supported: bool = False
    frontchannel_logout_supported: bool = False
    frontchannel_logout_session_supported: bool = False


def same_issuer(a: str, b: str) -> bool:
    """Issuers compare exactly, but for one trailing slash: people paste it
    both ways, and providers publish it both ways (Authentik's ends in one)."""
    return a.rstrip("/") == b.rstrip("/") and bool(a.rstrip("/"))


def _endpoint(document: dict[str, Any], name: str, issuer: str, *, required: bool = True) -> str:
    value = document.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise OidcError("provider", f"discovery has no {name}")
    parts = urlsplit(value)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise OidcError("provider", f"discovery's {name} is not an http(s) address")
    if urlsplit(issuer).scheme == "https" and parts.scheme != "https":
        # An https provider that points the secret or the keys at plain http.
        raise OidcError("provider", f"discovery's {name} leaves https")
    return value


def _strings(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(item for item in value if isinstance(item, str))


class OidcClient:
    """Talks to the provider: discovery, keys, the code exchange, userinfo.

    `transport` is the test seam: the suite hands in an in-process fake
    provider, and nothing here opens a socket.
    """

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport
        self._discovery: dict[str, tuple[float, Provider]] = {}
        self._jwks: dict[str, tuple[float, jwt.PyJWKSet]] = {}
        self._jwks_refetched: dict[str, float] = {}

    def forget(self) -> None:
        self._discovery.clear()
        self._jwks.clear()
        self._jwks_refetched.clear()

    def _http(self) -> httpx.AsyncClient:
        # Redirects are not followed: a provider that answers the token
        # endpoint with a redirect would have the secret sent on elsewhere.
        return httpx.AsyncClient(
            transport=self.transport, timeout=_HTTP_TIMEOUT, follow_redirects=False
        )

    async def _json(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with self._http() as http:
                response = await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise OidcError("provider", f"could not reach {urlsplit(url).netloc}: "
                            f"{type(exc).__name__}") from exc
        if len(response.content) > _MAX_DOCUMENT_BYTES:
            raise OidcError("provider", "the provider's answer is too large")
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.status_code != 200 or not isinstance(body, dict):
            error = body.get("error") if isinstance(body, dict) else None
            raise OidcError(
                "provider",
                f"{urlsplit(url).path} answered {response.status_code}"
                + (f" ({str(error)[:80]})" if error else ""),
            )
        return body

    async def discover(self, issuer: str, *, fresh: bool = False) -> Provider:
        hit = self._discovery.get(issuer)
        if hit is not None and not fresh and time.monotonic() - hit[0] < DISCOVERY_TTL_SECONDS:
            return hit[1]
        document = await self._json(
            "GET", issuer.rstrip("/") + "/.well-known/openid-configuration"
        )
        published = document.get("issuer")
        if not isinstance(published, str) or not same_issuer(published, issuer):
            # A document that names another issuer is another provider's.
            raise OidcError(
                "provider", f"discovery names another issuer ({str(published)[:120]!r})"
            )
        provider = Provider(
            issuer=published,
            authorization_endpoint=_endpoint(document, "authorization_endpoint", issuer),
            token_endpoint=_endpoint(document, "token_endpoint", issuer),
            jwks_uri=_endpoint(document, "jwks_uri", issuer),
            userinfo_endpoint=_endpoint(document, "userinfo_endpoint", issuer, required=False)
            or None,
            token_auth_methods=_strings(document.get("token_endpoint_auth_methods_supported"))
            or ("client_secret_basic",),
            pkce_methods=_strings(document.get("code_challenge_methods_supported")),
            scopes_supported=_strings(document.get("scopes_supported")),
            end_session_endpoint=_endpoint(
                document, "end_session_endpoint", issuer, required=False
            ) or None,
            # Only a real `true`, as with `email_verified`.
            backchannel_logout_supported=document.get("backchannel_logout_supported") is True,
            backchannel_logout_session_supported=(
                document.get("backchannel_logout_session_supported") is True
            ),
            frontchannel_logout_supported=document.get("frontchannel_logout_supported") is True,
            frontchannel_logout_session_supported=(
                document.get("frontchannel_logout_session_supported") is True
            ),
        )
        self._discovery[issuer] = (time.monotonic(), provider)
        return provider

    async def keys(self, provider: Provider, *, kid: str | None = None) -> jwt.PyJWKSet:
        """The provider's signing keys. An unknown `kid` refetches them once
        in a while: providers rotate keys."""
        now = time.monotonic()
        hit = self._jwks.get(provider.jwks_uri)
        if hit is not None and now - hit[0] < JWKS_TTL_SECONDS:
            known = kid is None or any(key.key_id == kid for key in hit[1].keys)
            last = self._jwks_refetched.get(provider.jwks_uri, float("-inf"))
            if known or now - last < JWKS_REFETCH_SECONDS:
                return hit[1]
            self._jwks_refetched[provider.jwks_uri] = now
        document = await self._json("GET", provider.jwks_uri)
        try:
            keyset = jwt.PyJWKSet.from_dict(document)
        except jwt.PyJWTError as exc:
            raise OidcError("provider", "the provider publishes no usable signing key") from exc
        self._jwks[provider.jwks_uri] = (now, keyset)
        return keyset

    async def exchange(
        self,
        provider: Provider,
        *,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str,
        verifier: str,
    ) -> dict[str, Any]:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
        headers = {"Accept": "application/json"}
        if not client_secret:
            data["client_id"] = client_id  # a public client: PKCE is its proof
        elif "client_secret_basic" in provider.token_auth_methods or (
            "client_secret_post" not in provider.token_auth_methods
        ):
            # RFC 6749 §2.3.1: both halves form-encoded before the base64.
            pair = f"{quote(client_id, safe='')}:{quote(client_secret, safe='')}"
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        else:
            data["client_id"] = client_id
            data["client_secret"] = client_secret
        return await self._json("POST", provider.token_endpoint, data=data, headers=headers)

    async def userinfo(self, provider: Provider, access_token: str) -> dict[str, Any]:
        if not provider.userinfo_endpoint:
            return {}
        return await self._json(
            "GET",
            provider.userinfo_endpoint,
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        )


# --- the ID token ------------------------------------------------------------


def _key_algorithms(key: jwt.PyJWK) -> frozenset[str]:
    """The algorithms a token signed with this published key may name.

    The provider's JWK says which with `alg`, and then only that one is taken:
    a key published for RS256 does not also vouch for a PS384 token. A JWK
    without `alg` (it is optional) is held to what its key type can do. Read
    from the JWK itself: PyJWT's `algorithm_name` is a guess when `alg` is
    absent (RS256 for every RSA key), which is not what the provider said.
    """
    jwk: dict[str, Any] = getattr(key, "_jwk_data", None) or {}
    kty, curve = jwk.get("kty"), jwk.get("crv")
    if kty == "RSA":
        compatible = _RSA_ALGORITHMS
    elif kty == "EC":
        compatible = frozenset({_EC_ALGORITHMS[curve]}) if curve in _EC_ALGORITHMS else frozenset()
    elif kty == "OKP":
        compatible = frozenset({"EdDSA"}) if curve in _OKP_CURVES else frozenset()
    else:
        compatible = frozenset()
    published = jwk.get("alg")
    if published is None:
        return compatible & ALLOWED_ALGORITHMS
    # A published `alg` its own key type cannot do vouches for nothing.
    return compatible & ALLOWED_ALGORITHMS & {published}


def _signing_key(token: Any, keyset: jwt.PyJWKSet, what: str) -> tuple[Any, str]:
    """The published key a token must verify against, and the one algorithm
    it may use, or `OidcError("token", why)`. Shared by the ID token and the
    logout token, so neither can be held to less than the other."""
    if not isinstance(token, str) or not token or len(token) > 16 * 1024:
        raise OidcError("token", f"no {what} in the provider's answer")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise OidcError("token", f"the {what} is not a JWT") from exc
    algorithm = header.get("alg")
    if algorithm not in ALLOWED_ALGORITHMS:
        raise OidcError(
            "token", f"the {what}'s algorithm {str(algorithm)[:20]!r} is not accepted"
        )
    kid = header.get("kid")
    signing = [key for key in keyset.keys if key.public_key_use in (None, "sig")]
    if kid is not None:
        candidates = [key for key in signing if key.key_id == kid]
    else:
        # No key id is only unambiguous when there is one key to mean.
        candidates = signing if len(signing) == 1 else []
    if not candidates:
        raise OidcError("token", f"the {what} is signed with a key the provider does not publish")
    # The key decides the algorithm, not the token: the header's `alg` is only
    # believed when the key it names is published for it (#159).
    candidates = [key for key in candidates if algorithm in _key_algorithms(key)]
    if not candidates:
        raise OidcError(
            "token",
            f"the {what}'s algorithm {algorithm!r} is not the one "
            "its signing key is published for",
        )
    return candidates[0].key, algorithm


def validate_id_token(
    token: str,
    keyset: jwt.PyJWKSet,
    *,
    issuer: str,
    client_id: str,
    nonce: str,
) -> dict[str, Any]:
    """The token's claims, or `OidcError("token", why)`.

    Every check that fails says which, for the log; the person signing in is
    only told that the sign-in did not work.
    """
    key, algorithm = _signing_key(token, keyset, "ID token")
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[algorithm],
            audience=client_id,
            issuer=issuer,
            leeway=CLOCK_LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise OidcError("token", "the ID token has expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise OidcError("token", "the ID token was issued to another client (aud)") from exc
    except jwt.InvalidIssuerError as exc:
        raise OidcError("token", "the ID token names another issuer (iss)") from exc
    except jwt.InvalidSignatureError as exc:
        raise OidcError("token", "the ID token's signature does not verify") from exc
    except jwt.PyJWTError as exc:
        raise OidcError("token", f"the ID token is not valid ({type(exc).__name__})") from exc

    audience = claims.get("aud")
    authorized = claims.get("azp")
    if authorized is not None and authorized != client_id:
        raise OidcError("token", "the ID token was issued to another client (azp)")
    if isinstance(audience, list) and len(audience) > 1 and authorized is None:
        raise OidcError("token", "the ID token has several audiences and no azp")
    seen = claims.get("nonce")
    if not isinstance(seen, str) or not hmac.compare_digest(seen.encode(), nonce.encode()):
        raise OidcError("token", "the ID token's nonce is not this sign-in's")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise OidcError("token", "the ID token has no usable subject")
    return claims


@dataclass(frozen=True)
class LogoutClaims:
    """A logout token that passed every check."""

    issuer: str
    #: At least one of the two is set.
    subject: str | None
    sid: str | None
    jti: str
    #: When the replay guard may forget this `jti`: past this the token is
    #: refused for its age anyway.
    forget_after: float


def _short_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and len(value) <= 255


def validate_logout_token(
    token: Any,
    keyset: jwt.PyJWKSet,
    *,
    issuer: str,
    client_id: str,
    now: float | None = None,
) -> LogoutClaims:
    """A back-channel logout token's claims, or `OidcError("token", why)`.

    OpenID Connect Back-Channel Logout 1.0, section 2.6: the signature as for
    an ID token (the same keys, the same algorithm rules), `iss`, `aud`, a
    recent `iat` (and `exp` when the token has one), an `events` claim with
    the back-channel logout member, a `sid` or a `sub`, a `jti`, and no
    `nonce`. The last is what keeps an ID token from ever being taken for a
    logout token: every ID token Homeframe asks for carries a nonce.

    Replay (the same `jti` twice) is the caller's to refuse: it needs memory.
    """
    key, algorithm = _signing_key(token, keyset, "logout token")
    now = time.time() if now is None else now
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[algorithm],
            audience=client_id,
            issuer=issuer,
            leeway=CLOCK_LEEWAY_SECONDS,
            options={"require": ["iat", "iss", "aud", "jti", "events"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise OidcError("token", "the logout token has expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise OidcError("token", "the logout token was issued to another client (aud)") from exc
    except jwt.InvalidIssuerError as exc:
        raise OidcError("token", "the logout token names another issuer (iss)") from exc
    except jwt.InvalidSignatureError as exc:
        raise OidcError("token", "the logout token's signature does not verify") from exc
    except jwt.PyJWTError as exc:
        raise OidcError("token", f"the logout token is not valid ({type(exc).__name__})") from exc

    if "nonce" in claims:
        raise OidcError("token", "the logout token carries a nonce (an ID token is not one)")
    authorized = claims.get("azp")
    if authorized is not None and authorized != client_id:
        raise OidcError("token", "the logout token was issued to another client (azp)")
    events = claims.get("events")
    if not isinstance(events, dict) or not isinstance(events.get(BACKCHANNEL_EVENT), dict):
        raise OidcError("token", "the logout token's events claim is not a back-channel logout")
    issued = claims.get("iat")
    if isinstance(issued, bool) or not isinstance(issued, (int, float)):
        raise OidcError("token", "the logout token has no usable iat")
    if now - issued > LOGOUT_TOKEN_MAX_AGE_SECONDS + CLOCK_LEEWAY_SECONDS:
        raise OidcError("token", "the logout token is too old")
    if issued - now > CLOCK_LEEWAY_SECONDS:
        raise OidcError("token", "the logout token is from the future")
    subject, sid = claims.get("sub"), claims.get("sid")
    if subject is not None and not _short_text(subject):
        raise OidcError("token", "the logout token's subject is not usable")
    if sid is not None and not _short_text(sid):
        raise OidcError("token", "the logout token's session id is not usable")
    if subject is None and sid is None:
        raise OidcError("token", "the logout token names neither a session nor a subject")
    jti = claims.get("jti")
    if not _short_text(jti):
        raise OidcError("token", "the logout token has no usable jti")
    expires = claims.get("exp")
    latest = issued + LOGOUT_TOKEN_MAX_AGE_SECONDS
    if isinstance(expires, (int, float)) and not isinstance(expires, bool):
        latest = min(latest, expires)
    return LogoutClaims(
        issuer=claims["iss"], subject=subject, sid=sid, jti=jti,
        forget_after=latest + 2 * CLOCK_LEEWAY_SECONDS,
    )


def identity_key(issuer: str, subject: str) -> str:
    """The stable name an account is linked by, and a session remembers. A
    space cannot appear in an issuer URL, so the two halves cannot run into
    each other."""
    return f"{issuer.rstrip('/')} {subject}"


def unverified_kid(token: Any) -> str | None:
    """The key id a token says it was signed with, to pick (or refetch) the
    key. Nothing else is read before the signature is checked."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except (jwt.PyJWTError, TypeError, AttributeError):
        return None
    return kid if isinstance(kid, str) else None


def claim(claims: dict[str, Any], name: str) -> Any:
    """A claim by name; a dotted name that is not a claim itself walks into
    nested objects (`realm_access.roles`)."""
    if name in claims:
        return claims[name]
    value: Any = claims
    for part in name.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def groups_of(claims: dict[str, Any], name: str) -> list[str] | None:
    """The person's groups, or None when the claim is not there at all."""
    value = claim(claims, name)
    if value is None:
        return None
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


# --- the sign-in in flight -----------------------------------------------------


def safe_next(raw: str | None) -> str:
    """A path on this server to land on afterwards, or "" for the default.

    `next` is attacker-supplied. A browser reads `//host`, `/\\host` and
    `/<tab>/host` as another site, so anything but a plain absolute path is
    dropped rather than cleaned.
    """
    if not raw or len(raw) > 512 or not raw.startswith("/") or raw.startswith("//"):
        return ""
    if "\\" in raw or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        return ""
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return ""
    return raw


@dataclass(frozen=True)
class Flow:
    state: str
    nonce: str
    verifier: str
    redirect_uri: str
    issuer: str
    next: str = ""
    #: Set when a signed-in person is attaching the provider to their account.
    link_user: str | None = None

    @property
    def challenge(self) -> str:
        digest = hashlib.sha256(self.verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class FlowSigner:
    """Signs the in-flight sign-in into its cookie and reads it back.

    The session key under its own salt: a flow cookie can never be read as a
    session, nor a session as a flow.
    """

    def __init__(self, secret_store: SecretStore) -> None:
        key = secret_store.get(SESSION_SIGNING_KEY)
        if key is None:  # the session manager makes it; this is belt and braces
            key = secrets.token_urlsafe(48)
            secret_store.set(SESSION_SIGNING_KEY, key)
        self._serializer = URLSafeTimedSerializer(key, salt=_FLOW_SALT)
        self._hints = Signer(key, salt=_HINT_SALT, key_derivation="hmac",
                             digest_method=hashlib.sha256)

    def new(self, *, redirect_uri: str, issuer: str, next_path: str = "",
            link_user: str | None = None) -> Flow:
        return Flow(
            state=secrets.token_urlsafe(32),
            nonce=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(64),
            redirect_uri=redirect_uri,
            issuer=issuer,
            next=next_path,
            link_user=link_user,
        )

    def dumps(self, flow: Flow) -> str:
        return self._serializer.dumps({
            "s": flow.state, "n": flow.nonce, "v": flow.verifier, "r": flow.redirect_uri,
            "i": flow.issuer, "x": flow.next, "l": flow.link_user,
        })

    # The ID token kept for `id_token_hint`. Signed as it is (no second
    # encoding, a JWT is already cookie-safe), so the sign-out never hands the
    # provider a hint this server did not put in the browser itself.

    def seal_hint(self, id_token: str) -> str | None:
        sealed = self._hints.sign(id_token.encode("ascii", "ignore")).decode("ascii")
        return sealed if len(sealed) <= HINT_MAX_BYTES else None

    def open_hint(self, cookie: str | None) -> str | None:
        if not cookie or len(cookie) > HINT_MAX_BYTES:
            return None
        try:
            return self._hints.unsign(cookie.encode("ascii", "ignore")).decode("ascii")
        except BadSignature:
            return None

    def loads(self, cookie: str | None) -> Flow | None:
        if not cookie:
            return None
        try:
            data = self._serializer.loads(cookie, max_age=FLOW_SECONDS)
        except BadSignature:  # expiry is a BadSignature too
            return None
        if not isinstance(data, dict):
            return None
        fields = [data.get(key) for key in ("s", "n", "v", "r", "i")]
        if not all(isinstance(value, str) and value for value in fields):
            return None
        link = data.get("l")
        onward = data.get("x")
        return Flow(
            state=fields[0], nonce=fields[1], verifier=fields[2], redirect_uri=fields[3],
            issuer=fields[4], next=safe_next(onward if isinstance(onward, str) else ""),
            link_user=link if isinstance(link, str) and link else None,
        )


def authorization_url(provider: Provider, settings: OidcSettings, flow: Flow) -> str:
    query = urlencode({
        "response_type": "code",
        "client_id": settings.client_id,
        "redirect_uri": flow.redirect_uri,
        "scope": settings.scopes,
        "state": flow.state,
        "nonce": flow.nonce,
        "code_challenge": flow.challenge,
        "code_challenge_method": "S256",
    })
    joiner = "&" if urlsplit(provider.authorization_endpoint).query else "?"
    return provider.authorization_endpoint + joiner + query


def end_session_url(
    provider: Provider,
    settings: OidcSettings,
    *,
    post_logout_redirect_uri: str,
    id_token_hint: str | None,
) -> str | None:
    """Where the browser goes to sign out at the provider too (OpenID Connect
    RP-Initiated Logout 1.0), or None when the provider has no such place.

    `client_id` rides along: a provider needs it to check the return address
    when there is no hint (the token was too large to keep, or the cookie is
    gone).
    """
    if not provider.end_session_endpoint:
        return None
    query = {"client_id": settings.client_id,
             "post_logout_redirect_uri": post_logout_redirect_uri}
    if id_token_hint:
        query["id_token_hint"] = id_token_hint
    joiner = "&" if urlsplit(provider.end_session_endpoint).query else "?"
    return provider.end_session_endpoint + joiner + urlencode(query)


# --- who it is -----------------------------------------------------------------


@dataclass(frozen=True)
class Identity:
    """What the provider said about the person, after every check."""

    issuer: str
    subject: str
    groups: list[str]
    username: str = ""
    name: str = ""
    email: str = ""
    email_verified: bool = False
    #: The provider's name for this sign-in session (`sid`), when it gives
    #: one: what a back-channel logout token names to end only this session.
    sid: str | None = None

    @property
    def key(self) -> str:
        """The stable name an account is linked by (`identity_key`)."""
        return identity_key(self.issuer, self.subject)


def identity_from(provider: Provider, claims: dict[str, Any], settings: OidcSettings) -> Identity:
    def text(name: str, limit: int) -> str:
        value = claims.get(name)
        return value.strip()[:limit] if isinstance(value, str) else ""

    return Identity(
        issuer=provider.issuer,
        subject=claims["sub"],
        groups=groups_of(claims, settings.groups_claim) or [],
        username=text("preferred_username", 64),
        name=text("name", 64),
        email=text("email", 320),
        # Only a real `true`: "true" as a string, or a missing claim, is not
        # the provider vouching for the address.
        email_verified=claims.get("email_verified") is True,
        sid=claims["sid"] if _short_text(claims.get("sid")) else None,
    )


def find_linked(users: UserStore, key: str) -> User | None:
    for user_id in users.list_ids():
        user = users.get(user_id)
        if user is not None and user.oidc_subject == key:
            return user
    return None


def _new_user_id(users: UserStore, identity: Identity) -> str:
    """A username for a new account: theirs at the provider if it fits, and
    never one somebody already has. A taken name is never a link."""
    for source in (identity.username, identity.email.split("@")[0], identity.name):
        base = re.sub(r"[^a-z0-9_-]+", "-", source.lower()).strip("-_")[:56]
        if base and _USER_ID.match(base):
            break
    else:
        base = "person"
    candidate, n = base, 1
    while users.get(candidate) is not None:
        n += 1
        candidate = f"{base}-{n}"
    return candidate


@dataclass(frozen=True)
class SignIn:
    user: User
    created: bool = False
    linked: bool = False


def resolve_account(ctx: Any, settings: OidcSettings, identity: Identity) -> SignIn:
    """The account this identity signs in as, with its role brought up to date.

    Raises `OidcError` when nobody should be signed in. Order matters: the
    group mapping is read before any account is found, created or linked, so
    somebody in none of the groups changes nothing.
    """
    users: UserStore = ctx.users
    role = settings.role_for(identity.groups)
    user = find_linked(users, identity.key)

    if role is None:
        if user is not None and not user.has_password and (
            user.role == "admin" or user.oidc_profile != "none"
        ):
            # Taken out of every group at the provider: the account stays (its
            # board, its person), but it is nobody's admin any more and every
            # session it had ends now.
            users.save(replace(
                user, role="viewer", oidc_profile="none",
                token_version=user.token_version + 1,
            ))
        raise OidcError("not_allowed", "in none of the mapped groups")

    linked = False
    if user is None and identity.email and identity.email_verified:
        wanted = identity.email.casefold()
        for pairing in settings.email_links:
            if pairing.email.casefold() != wanted:
                continue
            candidate = users.get(pairing.user_id)
            # Never an admin, and never an account that is already somebody
            # else's at the provider.
            if candidate is not None and candidate.role != "admin" and not candidate.oidc_subject:
                user = replace(candidate, oidc_subject=identity.key)
                linked = True
            break

    if user is None:
        if not settings.create_accounts:
            raise OidcError("not_allowed", "no linked account, and new accounts are off")
        board = settings.default_dashboard_id if role != "admin" else None
        if board and ctx.dashboards.get_published(board) is None:
            board = None  # deleted since it was chosen: no board beats a dead one
        # Two first sign-ins can want the same new username (two people the
        # provider both calls "alex", or an admin adding that name by hand at
        # the same moment). The store refuses the second, and it is asked
        # again for the next free name rather than answered with a 500 (#159).
        for _attempt in range(CREATE_ATTEMPTS):
            try:
                user = users.create_external(
                    _new_user_id(users, identity),
                    identity.name or identity.username or "New person",
                    oidc_subject=identity.key,
                    role="admin" if role == "admin" else "viewer",
                    oidc_profile=role,
                    dashboard_id=board,
                )
            except UserExists:
                # The same person twice (a double click at the provider): the
                # other request made their account, and this one signs in as it.
                existing = find_linked(users, identity.key)
                if existing is not None:
                    return SignIn(user=existing)
                continue
            return SignIn(user=user, created=True)
        log.warning("oidc_username_taken", attempts=CREATE_ATTEMPTS)
        raise OidcError("busy", "every username tried for the new account was taken meanwhile")

    if user.has_password:
        # A Homeframe account that also has the provider attached. Its role is
        # Homeframe's: the provider can neither demote the house's own admin
        # nor make an admin of somebody the house made a viewer.
        if user.role == "admin" and role != "admin":
            raise OidcError("use_password", "a local admin the provider does not list as admin")
        updated = user if user.role == "admin" else replace(user, oidc_profile=role)
    else:
        updated = replace(
            user,
            role="admin" if role == "admin" else "viewer",
            oidc_profile=role,
        )
    if updated.role != user.role or (
        user.oidc_profile is not None and updated.oidc_profile != user.oidc_profile
    ):
        # A changed role ends the sessions made under the old one. (A first
        # link changes nothing the account could do, and ends nothing.)
        updated = replace(updated, token_version=updated.token_version + 1)
    if updated != user or linked:
        users.save(updated)
    return SignIn(user=updated, linked=linked)


def link_account(ctx: Any, user: User, identity: Identity) -> User:
    """Attach the provider's identity to the signed-in account that asked."""
    other = find_linked(ctx.users, identity.key)
    if other is not None and other.id != user.id:
        raise OidcError("linked_elsewhere", "that identity is already another account's")
    updated = replace(user, oidc_subject=identity.key)
    ctx.users.save(updated)
    return updated
