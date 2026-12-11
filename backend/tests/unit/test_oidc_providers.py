"""What Homeframe makes of three providers' discovery documents (#239).

Authelia, Authentik and Keycloak each publish `/.well-known/openid-configuration`
a little differently. The documents are fixtures (tests/fixtures/oidc), served
by an in-process transport: nothing here opens a socket. `docs/OIDC-PROVIDERS.md`
tells an admin the same things in words.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from homeframe.auth import oidc
from homeframe.auth.oidc import OidcClient, OidcError, OidcSettings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "oidc"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def document(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def serving(name: str, jwks: dict[str, Any] | None = None) -> tuple[OidcClient, dict[str, Any]]:
    """A client whose only reachable server is this provider's fixture."""
    doc = document(name)
    well_known = doc["issuer"].rstrip("/") + "/.well-known/openid-configuration"

    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == well_known:
            return httpx.Response(200, json=doc)
        if url == doc["jwks_uri"] and jwks is not None:
            return httpx.Response(200, json=jwks)
        return httpx.Response(404, json={"error": "not_found"})

    return OidcClient(httpx.MockTransport(handle)), doc


def discover(name: str, issuer: str | None = None) -> oidc.Provider:
    client, doc = serving(name)
    return asyncio.run(client.discover(issuer or doc["issuer"]))


@pytest.mark.parametrize("name", ["authelia", "authentik", "keycloak"])
def test_each_provider_is_discovered_with_pkce_and_basic_auth(name: str) -> None:
    provider = discover(name)
    assert provider.pkce_methods is not None and "S256" in provider.pkce_methods
    # All three list client_secret_basic, whatever order they list it in, and
    # that is what the code exchange uses.
    assert "client_secret_basic" in provider.token_auth_methods
    assert provider.userinfo_endpoint


# --- Authelia --------------------------------------------------------------------


def test_authelia_has_nowhere_to_sign_out_and_says_so() -> None:
    provider = discover("authelia")
    assert provider.end_session_endpoint is None
    assert provider.backchannel_logout_supported is False
    # So signing out of the provider too, even turned on, sends nobody anywhere.
    settings = OidcSettings(issuer=provider.issuer, client_id="homeframe", rp_logout=True)
    assert oidc.end_session_url(
        provider, settings,
        post_logout_redirect_uri="https://homeframe.example.test/login", id_token_hint=None,
    ) is None


def test_authelia_offers_the_groups_scope_homeframe_asks_for_by_default() -> None:
    provider = discover("authelia")
    assert set(OidcSettings().scopes.split()) <= set(provider.scopes_supported or ())


# --- Authentik -------------------------------------------------------------------


def test_authentik_issuer_ends_in_a_slash_and_is_found_typed_either_way() -> None:
    with_slash = discover("authentik")
    without = discover("authentik", "https://authentik.example.test/application/o/homeframe")
    # The issuer kept is the one the provider publishes: its tokens carry it.
    assert with_slash.issuer == without.issuer
    assert with_slash.issuer.endswith("/homeframe/")


def test_authentik_shares_its_token_endpoint_across_apps() -> None:
    provider = discover("authentik")
    # Outside the per-app issuer path, and still taken: endpoints are held to
    # https, not to the issuer's path.
    assert not provider.token_endpoint.startswith(provider.issuer)
    assert provider.end_session_endpoint == (
        "https://authentik.example.test/application/o/homeframe/end-session/"
    )


def test_authentik_does_not_list_a_groups_scope() -> None:
    # Groups ride in its `profile` scope; the default scopes ask for `groups`
    # as well, which Test reports as not offered.
    provider = discover("authentik")
    assert "groups" not in (provider.scopes_supported or ())


def test_another_apps_authentik_issuer_is_another_provider() -> None:
    client, _doc = serving("authentik")
    with pytest.raises(OidcError):
        asyncio.run(client.discover("https://authentik.example.test/application/o/other/"))


# --- Keycloak --------------------------------------------------------------------


def test_keycloak_can_sign_out_both_ways() -> None:
    provider = discover("keycloak")
    assert provider.backchannel_logout_supported is True
    assert provider.backchannel_logout_session_supported is True
    assert provider.frontchannel_logout_supported is True
    settings = OidcSettings(issuer=provider.issuer, client_id="homeframe", rp_logout=True)
    url = oidc.end_session_url(
        provider, settings,
        post_logout_redirect_uri="https://homeframe.example.test/login",
        id_token_hint="aaa.bbb.ccc",
    )
    assert url is not None
    parts = httpx.URL(url)
    assert url.startswith("https://keycloak.example.test/realms/home/protocol/openid-connect/logout?")
    # Keycloak wants the hint or the client ID beside the return address.
    assert parts.params["id_token_hint"] == "aaa.bbb.ccc"
    assert parts.params["client_id"] == "homeframe"
    assert parts.params["post_logout_redirect_uri"] == "https://homeframe.example.test/login"


def test_keycloak_lists_no_groups_scope_and_roles_sit_in_a_nested_claim() -> None:
    provider = discover("keycloak")
    assert "groups" not in (provider.scopes_supported or ())
    claims = {"realm_access": {"roles": ["house-admins", "offline_access"]}}
    assert oidc.groups_of(claims, "realm_access.roles") == ["house-admins", "offline_access"]


def test_keycloak_publishes_an_encryption_key_beside_its_signing_key() -> None:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    other = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(
        rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
    ))
    jwks = {"keys": [
        {**other, "kid": "enc-1", "use": "enc", "alg": "RSA-OAEP"},
        {**public, "kid": "sig-1", "use": "sig", "alg": "RS256"},
    ]}
    client, doc = serving("keycloak", jwks)
    provider = asyncio.run(client.discover(doc["issuer"]))
    keyset = asyncio.run(client.keys(provider))
    now = int(time.time())
    claims = {"iss": provider.issuer, "sub": "sub-1", "aud": "homeframe", "iat": now,
              "exp": now + 300, "nonce": "n" * 32, "sid": "kc-session-1"}
    good = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "sig-1"})
    assert oidc.validate_id_token(
        good, keyset, issuer=provider.issuer, client_id="homeframe", nonce="n" * 32
    )["sid"] == "kc-session-1"
    # A token that names the encryption key is signed by nothing published for signing.
    wrong = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "enc-1"})
    with pytest.raises(OidcError):
        oidc.validate_id_token(
            wrong, keyset, issuer=provider.issuer, client_id="homeframe", nonce="n" * 32
        )


def test_an_https_provider_whose_sign_out_address_is_plain_http_is_refused() -> None:
    doc = document("keycloak")
    doc["end_session_endpoint"] = doc["end_session_endpoint"].replace("https://", "http://")
    well_known = doc["issuer"] + "/.well-known/openid-configuration"
    client = OidcClient(httpx.MockTransport(
        lambda request: httpx.Response(200 if str(request.url) == well_known else 404, json=doc)
    ))
    with pytest.raises(OidcError):
        asyncio.run(client.discover(doc["issuer"]))
