"""A fake OpenID Connect provider, in process — #140's fixture.

An `httpx.MockTransport` handed to `ctx.oidc_client.transport`, so the code
under test talks real HTTP shapes to it and no socket opens. It behaves like a
strict provider where that matters to the tests:

- `GET  /.well-known/openid-configuration`, `GET /jwks`, `GET /userinfo`
- `POST /token`: checks the client's credentials, that the code is unused,
  that `redirect_uri` is the one the code was issued for, and the PKCE
  verifier against the S256 challenge.
- `authorize(url)` stands in for the browser's visit to the sign-in page: it
  checks the request the way a provider would (registered redirect URI, S256)
  and returns the address the browser is sent back to.

And it misbehaves on request. `claims` overrides any ID-token claim, `sign`
replaces how the token is signed (`unsigned`, `hs256_with`, another key), and
`groups_in_userinfo` moves the groups out of the ID token.

`logout_token()` makes the token a provider sends for back-channel logout;
set `claims["sid"]` to put a session id in the ID tokens.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://id.example.test"
CLIENT_ID = "homeframe"
CLIENT_SECRET = "s3cr3t-that-must-never-leak-0123456789"  # noqa: S105 - a test value


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unsigned(claims: dict[str, Any]) -> str:
    """An `alg: none` token: a header, a body and an empty signature."""
    header = _b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    return f"{header}.{_b64(json.dumps(claims).encode())}."


def hs256(claims: dict[str, Any], key: bytes, kid: str | None = None) -> str:
    """Signed by hand with a shared secret. PyJWT refuses to *make* a token
    HMAC-signed with a PEM public key, which is exactly the forgery to try."""
    import hmac

    header: dict[str, Any] = {"alg": "HS256", "typ": "JWT"}
    if kid:
        header["kid"] = kid
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    signature = hmac.new(key, signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


@dataclass
class Person:
    sub: str = "sub-alex-0001"
    groups: list[str] = field(default_factory=lambda: ["family"])
    preferred_username: str = "alex"
    name: str = "Alex"
    email: str = "alex@example.test"
    email_verified: bool = True


class FakeProvider:
    def __init__(self, issuer: str = ISSUER) -> None:
        self.issuer = issuer
        self.kid = "key-1"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.client_id = CLIENT_ID
        self.client_secret = CLIENT_SECRET
        self.redirect_uris = {"http://testserver/api/auth/oidc/callback"}
        self.person = Person()
        #: ID-token claims to override (or remove, with None).
        self.claims: dict[str, Any] = {}
        #: Replaces the signing: called with the finished claims, returns a token.
        self.sign: Any = None
        self.groups_claim = "groups"
        self.groups_in_userinfo = False
        self.userinfo_sub: str | None = None
        self.discovery_overrides: dict[str, Any] = {}
        self.down = False
        self.codes: dict[str, dict[str, Any]] = {}
        self.access_tokens: dict[str, Person] = {}
        self.requests: list[httpx.Request] = []
        self.token_requests = 0
        self.jwks_requests = 0
        self.transport = httpx.MockTransport(self._handle)

    # --- keys ------------------------------------------------------------

    def rotate(self) -> None:
        self.kid = f"key-{secrets.token_hex(3)}"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def public_pem(self) -> bytes:
        return self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def jwks(self) -> dict[str, Any]:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**jwk, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    # --- the browser's visit ------------------------------------------------

    def authorize(self, url: str, *, state: str | None = None) -> str:
        """Sign `self.person` in at the provider and return where the browser
        is sent back to (path and query on the app)."""
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}" == self.issuer, url
        assert parts.path == "/authorize", url
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        assert query["response_type"] == "code"
        assert query["client_id"] == self.client_id
        assert query["redirect_uri"] in self.redirect_uris, (
            f"redirect_uri {query['redirect_uri']!r} is not registered"
        )
        assert query["code_challenge_method"] == "S256"
        assert len(query["code_challenge"]) >= 43
        assert "openid" in query["scope"].split()
        assert len(query["state"]) >= 32 and len(query["nonce"]) >= 32
        code = secrets.token_urlsafe(16)
        self.codes[code] = {
            "redirect_uri": query["redirect_uri"],
            "challenge": query["code_challenge"],
            "nonce": query["nonce"],
            "person": self.person,
        }
        back = urlsplit(query["redirect_uri"])
        answer = urlencode({"code": code, "state": query["state"] if state is None else state})
        return f"{back.path}?{answer}"

    # --- the ID token --------------------------------------------------------

    def id_token(self, person: Person, nonce: str) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "sub": person.sub,
            "aud": self.client_id,
            "iat": now,
            "exp": now + 300,
            "nonce": nonce,
            "preferred_username": person.preferred_username,
            "name": person.name,
            "email": person.email,
            "email_verified": person.email_verified,
        }
        if not self.groups_in_userinfo:
            claims[self.groups_claim] = list(person.groups)
        for key, value in self.claims.items():
            if value is None:
                claims.pop(key, None)
            else:
                claims[key] = value
        if self.sign is not None:
            return self.sign(claims)
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})

    # --- the logout token (back-channel logout) --------------------------------

    def logout_token(self, *, sub: str | None = None, sid: str | None = None,
                     sign: Any = None, **overrides: Any) -> str:
        """What a provider POSTs to end sessions. `overrides` replaces any
        claim (None removes it); `sign` replaces the signing."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.client_id,
            "iat": now,
            "exp": now + 120,
            "jti": secrets.token_urlsafe(12),
            "events": {"http://schemas.openid.net/event/backchannel-logout": {}},
        }
        if sub is not None:
            claims["sub"] = sub
        if sid is not None:
            claims["sid"] = sid
        for key, value in overrides.items():
            if value is None:
                claims.pop(key, None)
            else:
                claims[key] = value
        if sign is not None:
            return sign(claims)
        return jwt.encode(claims, self.key, algorithm="RS256",
                          headers={"kid": self.kid, "typ": "logout+jwt"})

    # --- HTTP ------------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("the provider is down", request=request)
        base = f"{request.url.scheme}://{request.url.netloc.decode()}"
        if base != self.issuer:
            return httpx.Response(404, json={"error": "not_found"})
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token",
                "jwks_uri": f"{self.issuer}/jwks",
                "userinfo_endpoint": f"{self.issuer}/userinfo",
                "response_types_supported": ["code"],
                "id_token_signing_alg_values_supported": ["RS256"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic"],
                "scopes_supported": ["openid", "profile", "email", "groups"],
                **self.discovery_overrides,
            })
        if path == "/jwks":
            self.jwks_requests += 1
            return httpx.Response(200, json=self.jwks())
        if path == "/token" and request.method == "POST":
            return self._token(request)
        if path == "/userinfo":
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            person = self.access_tokens.get(token)
            if person is None:
                return httpx.Response(401, json={"error": "invalid_token"})
            return httpx.Response(200, json={
                "sub": self.userinfo_sub or person.sub,
                self.groups_claim: list(person.groups),
            })
        return httpx.Response(404, json={"error": "not_found"})

    def _token(self, request: httpx.Request) -> httpx.Response:
        self.token_requests += 1
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        expected = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        if request.headers.get("authorization") != f"Basic {expected}":
            return httpx.Response(401, json={"error": "invalid_client"})
        grant = self.codes.pop(form.get("code", ""), None)  # a code works once
        if form.get("grant_type") != "authorization_code" or grant is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        if form.get("redirect_uri") != grant["redirect_uri"]:
            return httpx.Response(400, json={"error": "invalid_grant",
                                             "error_description": "redirect_uri"})
        digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
        if _b64(digest) != grant["challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant",
                                             "error_description": "pkce"})
        access = secrets.token_urlsafe(16)
        self.access_tokens[access] = grant["person"]
        return httpx.Response(200, json={
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 300,
            "id_token": self.id_token(grant["person"], grant["nonce"]),
        })
