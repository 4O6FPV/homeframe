"""Sign in with your own identity provider (auth/oidc.py, api/oidc.py) — #140.

What these pin down is everything somebody could send that is not an honest
sign-in: an answer to a question this browser never asked, a token for another
app or from another issuer, a token nobody signed, a way back that leads off
the site. And the promises to the house: the password form always works, the
provider can never take the house's own admin away, the client secret never
leaves the secret store, and a change of groups at the provider is believed at
the next sign-in. The provider is a fake, in process (tests/doubles/fake_oidc.py).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth import oidc
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.auth.oidc import EmailLink, OidcSettings
from homeframe.auth.proxy_signin import ProxyMapping, ProxySignInSettings
from homeframe.core.settings import Settings
from tests.doubles.fake_oidc import (
    CLIENT_ID,
    CLIENT_SECRET,
    ISSUER,
    FakeProvider,
    Person,
    hs256,
    unsigned,
)
from tests.doubles.recording_log import RecordingLog

OWNER = "owner"
OWNER_PASSWORD = "an-owners-long-password"
SAM = "sam"
SAM_PASSWORD = "a-viewers-long-password"
PROXY = "192.0.2.10"


def make_app(tmp_path: Path, *, settings: dict[str, Any] | None = None,
             **signin: Any) -> tuple[FastAPI, FakeProvider]:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    # A generous limiter: these tests fail sign-ins on purpose, many times.
    app = create_app(Settings(data_dir=data, login_max_attempts=500, **(settings or {})))
    ctx = app.state.ctx
    ctx.users.create(OWNER, "Owner", OWNER_PASSWORD)
    ctx.users.create(SAM, "Sam", SAM_PASSWORD, role="viewer")
    provider = FakeProvider()
    ctx.oidc_client.transport = provider.transport
    config: dict[str, Any] = {
        "enabled": True,
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "admin_groups": ["house-admins"],
        "adult_groups": ["family"],
        "kid_groups": ["kids"],
    }
    config.update(signin)
    ctx.oidc.save(OidcSettings(**config))
    ctx.oidc.set_client_secret(CLIENT_SECRET)
    return app, provider


@pytest.fixture
def house(tmp_path: Path) -> tuple[FastAPI, FakeProvider]:
    return make_app(tmp_path)


def browser(app: FastAPI, **kwargs: Any) -> TestClient:
    return TestClient(app, follow_redirects=False, **kwargs)


def start(client: TestClient, provider: FakeProvider, **params: str) -> str:
    """Begin a sign-in and visit the provider; returns the way back."""
    response = client.get("/api/auth/oidc/login", params=params)
    assert response.status_code == 302, response.text
    return provider.authorize(response.headers["location"])


def sign_in(client: TestClient, provider: FakeProvider, **params: str):
    return client.get(start(client, provider, **params))


def me(client: TestClient) -> dict[str, Any] | None:
    response = client.get("/api/auth/me")
    return response.json()["user"] if response.status_code == 200 else None


def assert_refused(client: TestClient, response, code: str) -> None:
    assert response.status_code == 303
    assert response.headers["location"] == f"/login?sso_error={code}"
    assert me(client) is None, "a refused sign-in must leave nobody signed in"


def password_login(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {CSRF_HEADER_NAME: response.json()["csrf_token"]}


# --- the honest sign-in --------------------------------------------------------


def test_first_sign_in_creates_an_account_by_subject_with_the_groups_role(house) -> None:
    app, provider = house
    client = browser(app)

    response = sign_in(client, provider, next="/panel")

    assert response.status_code == 303
    assert response.headers["location"] == "/panel"
    user = me(client)
    assert user is not None
    assert (user["id"], user["name"], user["role"]) == ("alex", "Alex", "viewer")
    assert user["oidc_linked"] is True and user["has_password"] is False
    stored = app.state.ctx.users.get("alex")
    assert stored.oidc_subject == f"{ISSUER} sub-alex-0001"
    # The flow cookie is spent, and the browser has the CSRF cookie a session needs.
    assert client.cookies.get(oidc.FLOW_COOKIE) is None
    assert client.cookies.get(CSRF_COOKIE_NAME)


def test_the_same_subject_signs_in_as_the_same_account_whatever_else_changed(house) -> None:
    app, provider = house
    sign_in(browser(app), provider)
    # Renamed and re-addressed at the provider: still the same person.
    provider.person = Person(preferred_username="alexandra", name="Alexandra",
                             email="new@example.test")
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "alex"
    assert len(app.state.ctx.users.list_ids()) == 3


def test_the_code_is_exchanged_with_pkce_and_the_client_secret_only_at_the_token_endpoint(
    house,
) -> None:
    app, provider = house
    sign_in(browser(app), provider)  # the fake refuses a wrong verifier or secret
    assert provider.token_requests == 1
    with_secret = [r.url.path for r in provider.requests if "authorization" in r.headers]
    assert with_secret == ["/token"]
    for request in provider.requests:
        assert CLIENT_SECRET not in str(request.url)


def test_groups_from_userinfo_when_the_id_token_has_none(house) -> None:
    app, provider = house
    provider.groups_in_userinfo = True
    provider.person = Person(groups=["house-admins"])
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["role"] == "admin"


def test_userinfo_for_another_subject_is_not_believed(house) -> None:
    app, provider = house
    provider.groups_in_userinfo = True
    provider.userinfo_sub = "somebody-else"
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "token")


def test_a_nested_groups_claim(tmp_path: Path) -> None:
    app, provider = make_app(tmp_path, groups_claim="realm_access.roles")
    provider.groups_in_userinfo = True  # keep the flat claim out of the token
    provider.claims = {"realm_access": {"roles": ["kids"]}}
    client = browser(app)
    sign_in(client, provider)
    assert app.state.ctx.users.get("alex").oidc_profile == "kid"


def test_a_rotated_signing_key_is_fetched(house) -> None:
    app, provider = house
    sign_in(browser(app), provider)
    provider.rotate()
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "alex"
    assert provider.jwks_requests == 2


# --- state, nonce, CSRF -------------------------------------------------------


def test_state_mismatch_is_refused(house) -> None:
    app, provider = house
    client = browser(app)
    response = client.get("/api/auth/oidc/login")
    back = provider.authorize(response.headers["location"], state="A" * 43)
    assert_refused(client, client.get(back), "state")
    assert provider.token_requests == 0, "the code must not even be exchanged"


def test_a_callback_this_browser_never_asked_for_is_refused(house) -> None:
    """Login CSRF: an attacker starts a sign-in as themselves and sends the
    victim's browser the finished callback link. Without the flow cookie the
    victim's browser was never part of it."""
    app, provider = house
    attacker, victim = browser(app), browser(app)
    back = start(attacker, provider)
    assert_refused(victim, victim.get(back), "state")
    assert provider.token_requests == 0


def test_a_callback_cannot_be_replayed(house) -> None:
    app, provider = house
    client = browser(app)
    back = start(client, provider)
    assert client.get(back).status_code == 303
    client.cookies.clear()
    assert_refused(client, client.get(back), "state")


def test_a_forged_or_stale_flow_cookie_is_refused(house, monkeypatch) -> None:
    app, provider = house
    client = browser(app)
    back = start(client, provider)
    genuine = client.cookies.get(oidc.FLOW_COOKIE)

    forged = browser(app)
    forged.cookies.set(oidc.FLOW_COOKIE, genuine[:-4] + "AAAA", path=oidc.FLOW_COOKIE_PATH)
    assert_refused(forged, forged.get(back), "state")

    # The genuine one, after its ten minutes.
    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + oidc.FLOW_SECONDS + 5)
    assert_refused(client, client.get(back), "state")


def test_a_session_cookie_is_not_a_flow_cookie(house) -> None:
    app, provider = house
    client = browser(app)
    password_login(client, SAM, SAM_PASSWORD)
    session = client.cookies.get(app.state.ctx.settings.session_cookie_name)
    other = browser(app)
    other.cookies.set(oidc.FLOW_COOKIE, session, path=oidc.FLOW_COOKIE_PATH)
    response = other.get("/api/auth/oidc/callback?code=x&state=y")
    assert_refused(other, response, "state")


def test_a_sign_in_never_adopts_a_session_the_browser_already_carried(house) -> None:
    """Session fixation: a session value planted in the browser before the
    sign-in (somebody else's, or made up) is replaced by a fresh one, and the
    planted one stays exactly what it was."""
    app, provider = house
    sams = browser(app)
    password_login(sams, SAM, SAM_PASSWORD)
    cookie_name = app.state.ctx.settings.session_cookie_name
    planted = sams.cookies.get(cookie_name)

    for value in (planted, "a-made-up-session-value"):
        client = browser(app)
        back = start(client, provider)
        flow = client.cookies.get(oidc.FLOW_COOKIE)
        # A fresh client with both cookies sent by hand: the jar would keep the
        # planted one and the server's one side by side.
        response = browser(app).get(
            back, headers={"cookie": f"{oidc.FLOW_COOKIE}={flow}; {cookie_name}={value}"}
        )
        assert response.status_code == 303
        issued = next(
            header.split(";", 1)[0].split("=", 1)[1]
            for header in response.headers.get_list("set-cookie")
            if header.startswith(f"{cookie_name}=")
        )
        assert issued and issued != value
        fresh = browser(app).get("/api/auth/me", headers={"cookie": f"{cookie_name}={issued}"})
        assert fresh.json()["user"]["id"] == "alex"
    assert me(sams)["id"] == SAM, "the planted session was not turned into alex's"


def test_the_flow_cookie_is_httponly_lax_and_only_for_the_sign_in_endpoints(house) -> None:
    app, _provider = house
    response = browser(app).get("/api/auth/oidc/login")
    cookie = next(
        value for value in response.headers.get_list("set-cookie")
        if value.startswith(f"{oidc.FLOW_COOKIE}=")
    ).lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert f"path={oidc.FLOW_COOKIE_PATH}" in cookie
    assert f"max-age={oidc.FLOW_SECONDS}" in cookie


@pytest.mark.parametrize("nonce", ["N" * 43, None])
def test_nonce_mismatch_is_refused(house, nonce) -> None:
    app, provider = house
    provider.claims = {"nonce": nonce}
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "token")
    assert app.state.ctx.users.get("alex") is None


def test_the_providers_own_error_is_a_refusal_and_never_a_destination(house) -> None:
    app, provider = house
    client = browser(app)
    response = client.get("/api/auth/oidc/login")
    state = dict(
        pair.split("=") for pair in response.headers["location"].split("?")[1].split("&")
    )["state"]
    back = client.get(
        "/api/auth/oidc/callback",
        params={"error": "access_denied", "state": state,
                "error_uri": "https://evil.example/", "next": "https://evil.example/"},
    )
    assert_refused(client, back, "denied")


def test_settings_and_linking_need_the_csrf_token(house) -> None:
    app, _provider = house
    client = browser(app)
    password_login(client, OWNER, OWNER_PASSWORD)
    assert client.put("/api/setup/oidc", json={"enabled": False}).status_code == 403
    assert client.post("/api/setup/oidc/test", json={"issuer": ISSUER}).status_code == 403
    assert client.post("/api/auth/oidc/link", json={}).status_code == 403
    assert app.state.ctx.oidc.get().enabled is True


def test_settings_are_admin_only(house) -> None:
    app, _provider = house
    client = browser(app)
    assert client.get("/api/setup/oidc").status_code == 401
    headers = password_login(client, SAM, SAM_PASSWORD)
    assert client.get("/api/setup/oidc").status_code == 403
    refused = client.put("/api/setup/oidc", json={"enabled": False}, headers=headers)
    assert refused.status_code == 403


# --- the ID token ---------------------------------------------------------------


def _other_key_token(provider: FakeProvider):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return lambda claims: jwt.encode(claims, other, algorithm="RS256",
                                     headers={"kid": provider.kid})


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"aud": "another-app"}, id="wrong-aud"),
        pytest.param({"aud": ["another-app", "a-third"]}, id="wrong-aud-list"),
        pytest.param({"aud": [CLIENT_ID, "another-app"]}, id="several-aud-no-azp"),
        pytest.param({"azp": "another-app"}, id="wrong-azp"),
        pytest.param({"iss": "https://evil.example"}, id="wrong-iss"),
        pytest.param({"iss": ISSUER + "/"}, id="iss-not-exact"),
        pytest.param({"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200},
                     id="expired"),
        pytest.param({"exp": None}, id="no-exp"),
        pytest.param({"iat": int(time.time()) + 3600}, id="issued-in-the-future"),
        pytest.param({"sub": None}, id="no-sub"),
        pytest.param({"sub": ""}, id="empty-sub"),
    ],
)
def test_a_token_with_wrong_claims_is_refused(house, claims) -> None:
    app, provider = house
    provider.claims = claims
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "token")
    assert len(app.state.ctx.users.list_ids()) == 2, "no account for a refused token"


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(lambda p: unsigned, id="alg-none"),
        pytest.param(
            lambda p: lambda claims: jwt.encode(claims, p.key, algorithm="RS256",
                                                headers={"kid": p.kid}).rsplit(".", 1)[0] + ".",
            id="signature-stripped",
        ),
        pytest.param(
            lambda p: lambda claims: hs256(claims, CLIENT_SECRET.encode(), p.kid),
            id="hs256-with-the-client-secret",
        ),
        pytest.param(
            lambda p: lambda claims: hs256(claims, p.public_pem(), p.kid),
            id="hs256-with-the-public-key",
        ),
        pytest.param(_other_key_token, id="another-key-same-kid"),
        pytest.param(lambda p: lambda claims: "not-a-jwt", id="not-a-jwt"),
    ],
)
def test_an_unsigned_or_wrongly_signed_token_is_refused(house, forge) -> None:
    app, provider = house
    provider.person = Person(groups=["house-admins"])
    provider.sign = forge(provider)
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "token")
    assert len(app.state.ctx.users.list_ids()) == 2


def test_a_tampered_payload_fails_its_signature(house) -> None:
    app, provider = house

    def promote(claims: dict[str, Any]) -> str:
        header, _body, signature = jwt.encode(
            claims, provider.key, algorithm="RS256", headers={"kid": provider.kid}
        ).split(".")
        forged = jwt.encode({**claims, "groups": ["house-admins"]}, provider.key,
                            algorithm="RS256").split(".")[1]
        return f"{header}.{forged}.{signature}"

    provider.sign = promote
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "token")


def test_discovery_for_another_issuer_is_refused(house) -> None:
    app, provider = house
    provider.discovery_overrides = {"issuer": "https://evil.example"}
    client = browser(app)
    response = client.get("/api/auth/oidc/login")
    assert_refused(client, response, "provider")


def test_an_https_provider_may_not_send_the_secret_to_http(house) -> None:
    app, provider = house
    provider.discovery_overrides = {"token_endpoint": "http://id.example.test/token"}
    client = browser(app)
    assert_refused(client, client.get("/api/auth/oidc/login"), "provider")


# --- the redirect URI, and the way back ---------------------------------------------


def test_the_redirect_uri_is_this_servers_own_and_a_parameter_cannot_change_it(house) -> None:
    app, provider = house
    client = browser(app)
    response = client.get(
        "/api/auth/oidc/login",
        params={"redirect_uri": "https://evil.example/cb", "next": "/panel"},
    )
    location = response.headers["location"]
    assert "redirect_uri=http%3A%2F%2Ftestserver%2Fapi%2Fauth%2Foidc%2Fcallback" in location
    assert "evil.example" not in location


def test_an_answer_that_comes_back_to_another_address_is_refused(house) -> None:
    """Started on one name, finished on another: the code was issued for the
    first address, so the second one is not where this sign-in lives."""
    app, provider = house
    client = browser(app)
    back = start(client, provider)
    response = client.get(back, headers={"host": "evil.example"})
    assert response.status_code == 303
    assert response.headers["location"] == "/login?sso_error=state"
    assert provider.token_requests == 0
    assert me(client) is None


def test_a_sign_in_started_under_an_unregistered_name_gets_no_code(house) -> None:
    app, provider = house
    client = browser(app)
    response = client.get("/api/auth/oidc/login", headers={"host": "evil.example"})
    with pytest.raises(AssertionError, match="not registered"):
        provider.authorize(response.headers["location"])


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/",
        "//evil.example/",
        "/\\evil.example/",
        "/\t/evil.example/",
        "\\\\evil.example",
        "javascript:alert(1)",
        "evil.example",
        "/ok\r\nLocation: https://evil.example",
        "/" + "a" * 600,
    ],
)
def test_the_way_back_never_leaves_this_server(house, target) -> None:
    app, provider = house
    assert oidc.safe_next(target) == ""
    client = browser(app)
    response = sign_in(client, provider, next=target)
    assert response.status_code == 303
    assert response.headers["location"] == "/panel"  # a viewer's own landing


@pytest.mark.parametrize("target", ["/panel", "/admin#settings/network", "/panel?x=1&y=/z"])
def test_a_path_on_this_server_is_kept(target) -> None:
    assert oidc.safe_next(target) == target


def test_behind_a_trusted_proxy_the_redirect_uri_is_the_phones_https_address(
    tmp_path: Path,
) -> None:
    app, provider = make_app(
        tmp_path, settings={"trusted_proxy_ips": PROXY, "allowed_hosts": "home.example.com"}
    )
    provider.redirect_uris.add("https://home.example.com/api/auth/oidc/callback")
    forwarded = {"host": "home.example.com", "x-forwarded-proto": "https",
                 "x-forwarded-for": "203.0.113.9"}
    client = browser(app, client=(PROXY, 40000))

    response = client.get("/api/auth/oidc/login", headers=forwarded)
    location = response.headers["location"]
    assert "redirect_uri=https%3A%2F%2Fhome.example.com%2Fapi%2Fauth%2Foidc%2Fcallback" in location
    flow_cookie = response.headers["set-cookie"]
    assert "Secure" in flow_cookie and "HttpOnly" in flow_cookie
    assert f"Path={oidc.FLOW_COOKIE_PATH}" in flow_cookie

    # The jar will not send a Secure cookie over the test's plain http, so the
    # phone's cookie is handed over by hand.
    value = flow_cookie.split(";")[0].split("=", 1)[1]
    back = provider.authorize(location)
    done = client.get(back, headers={**forwarded, "cookie": f"{oidc.FLOW_COOKIE}={value}"})
    assert done.status_code == 303 and done.headers["location"] == "/panel"
    session = [c for c in done.headers.get_list("set-cookie")
               if c.startswith(app.state.ctx.settings.session_cookie_name + "=")]
    assert session and "Secure" in session[0]


def test_forwarded_headers_from_anybody_else_change_nothing(tmp_path: Path) -> None:
    app, _provider = make_app(tmp_path, settings={"trusted_proxy_ips": PROXY})
    client = browser(app, client=("192.0.2.50", 40000))
    response = client.get(
        "/api/auth/oidc/login",
        headers={"x-forwarded-proto": "https", "x-forwarded-host": "evil.example"},
    )
    location = response.headers["location"]
    assert "redirect_uri=http%3A%2F%2Ftestserver%2F" in location


def test_a_sign_in_made_here_is_left_alone_by_proxy_sign_in(house) -> None:
    app, provider = house
    app.state.ctx.proxy_signin.save(ProxySignInSettings(
        enabled=True, trusted_proxies=PROXY,
        mappings=[ProxyMapping(remote_user="phone-sam", user_id=SAM)],
    ))
    client = browser(app, client=(PROXY, 40000))
    sign_in(client, provider)
    # The proxy vouches for somebody else on the next request; the sign-in
    # made on purpose stands.
    response = client.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.json()["user"]["id"] == "alex"


# --- groups and roles ---------------------------------------------------------------


def test_nobody_in_no_mapped_group_gets_in_or_gets_an_account(house) -> None:
    app, provider = house
    provider.person = Person(groups=["strangers"])
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "not_allowed")
    assert app.state.ctx.users.get("alex") is None


def test_group_changes_take_effect_on_the_next_sign_in(house) -> None:
    app, provider = house
    ctx = app.state.ctx
    first = browser(app)
    sign_in(first, provider)
    assert me(first)["role"] == "viewer"
    assert first.get("/api/setup/oidc").status_code == 403

    # Promoted at the provider. The old session, made as a viewer, ends.
    provider.person = Person(groups=["family", "house-admins"])
    second = browser(app)
    assert sign_in(second, provider).headers["location"] == "/admin"
    assert me(second)["role"] == "admin"
    assert second.get("/api/setup/oidc").status_code == 200
    assert me(first) is None

    # Now a kid: no longer an admin, and held to the Kid profile.
    provider.person = Person(groups=["kids"])
    third = browser(app)
    sign_in(third, provider)
    assert me(third)["role"] == "viewer"
    assert me(second) is None, "the admin session must not outlive the admin group"
    assert third.get("/api/setup/oidc").status_code == 403
    assert [p.profile for p in ctx.permissions.user_policies("alex")] == ["kid"]

    # Back to an adult: the Kid profile goes with the group.
    provider.person = Person(groups=["family"])
    fourth = browser(app)
    sign_in(fourth, provider)
    # (An adult is unrestricted: no policy at all.)
    assert ctx.permissions.user_policies("alex") == []

    # Out of every group: refused, signed out everywhere, admin of nothing.
    provider.person = Person(groups=[])
    fifth = browser(app)
    assert_refused(fifth, sign_in(fifth, provider), "not_allowed")
    assert me(fourth) is None
    account = ctx.users.get("alex")
    assert (account.role, account.oidc_profile) == ("viewer", "none")


def test_an_admin_removed_from_every_group_is_no_longer_an_admin(house) -> None:
    app, provider = house
    provider.person = Person(groups=["house-admins"])
    admin = browser(app)
    sign_in(admin, provider)
    assert me(admin)["role"] == "admin"

    provider.person = Person(groups=[])
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "not_allowed")
    assert me(admin) is None
    assert app.state.ctx.users.get("alex").role == "viewer"


def test_the_highest_role_of_several_groups_wins() -> None:
    settings = OidcSettings(admin_groups=["a"], adult_groups=["b"], kid_groups=["c"])
    assert settings.role_for(["c", "b"]) == "adult"
    assert settings.role_for(["c", "a"]) == "admin"
    assert settings.role_for(["C"]) is None  # group names are exact
    assert settings.role_for([]) is None


def test_new_accounts_can_be_turned_off(tmp_path: Path) -> None:
    app, provider = make_app(tmp_path, create_accounts=False)
    client = browser(app)
    assert_refused(client, sign_in(client, provider), "not_allowed")
    assert len(app.state.ctx.users.list_ids()) == 2


# --- accounts: by subject, never by a name or an email alone -----------------------------


def test_a_matching_username_or_email_is_never_a_link(house) -> None:
    """Somebody at the provider who calls themselves `sam`, or `owner`, is not
    this house's Sam or its owner."""
    app, provider = house
    ctx = app.state.ctx
    provider.person = Person(sub="sub-imposter", preferred_username=OWNER,
                             email="owner@example.test", groups=["house-admins"])
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "owner-2"
    assert ctx.users.get(OWNER).oidc_subject is None
    # The house's owner still signs in with the password, to the same account.
    owner = browser(app)
    password_login(owner, OWNER, OWNER_PASSWORD)
    assert me(owner)["id"] == OWNER


def test_an_email_links_only_where_the_admin_paired_it_and_the_provider_verified_it(
    tmp_path: Path,
) -> None:
    app, provider = make_app(
        tmp_path, email_links=[EmailLink(email="Sam@Example.test", user_id=SAM)]
    )
    ctx = app.state.ctx

    # Unverified: a new account, and Sam's stays unlinked.
    provider.person = Person(sub="sub-unverified", preferred_username="sammy",
                             email="sam@example.test", email_verified=False)
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "sammy"
    assert ctx.users.get(SAM).oidc_subject is None

    # "true" as a string is not the provider vouching.
    provider.person = Person(sub="sub-stringly", preferred_username="sammy2",
                             email="sam@example.test")
    provider.claims = {"email_verified": "true"}
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "sammy2"
    provider.claims = {}

    # Verified: linked, once. Sam keeps the password and the viewer role.
    provider.person = Person(sub="sub-sam", preferred_username="sam.at.idp",
                             email="sam@example.test")
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == SAM
    assert ctx.users.get(SAM).oidc_subject == f"{ISSUER} sub-sam"

    # Somebody else with the same verified address later does not take it over.
    provider.person = Person(sub="sub-second", preferred_username="second",
                             email="sam@example.test")
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "second"
    assert ctx.users.get(SAM).oidc_subject == f"{ISSUER} sub-sam"


def test_an_admin_account_cannot_be_paired_by_email(house) -> None:
    app, _provider = house
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    current = client.get("/api/setup/oidc").json()
    response = client.put(
        "/api/setup/oidc",
        json={**_editable(current),
              "email_links": [{"email": "owner@example.test", "user_id": OWNER}]},
        headers=headers,
    )
    assert response.status_code == 422
    assert app.state.ctx.oidc.get().email_links == []


def _editable(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k in OidcSettings.model_fields}


# --- local accounts stay ------------------------------------------------------------------


def test_the_password_form_works_with_the_provider_on_and_with_it_down(house) -> None:
    app, provider = house
    provider.down = True
    client = browser(app)
    assert_refused(client, client.get("/api/auth/oidc/login"), "provider")
    password_login(client, OWNER, OWNER_PASSWORD)
    assert me(client)["role"] == "admin"
    assert client.get("/api/setup/oidc").status_code == 200


def test_linking_my_account_then_signing_in_through_the_provider(house) -> None:
    app, provider = house
    provider.person = Person(sub="sub-owner", preferred_username="the-owner",
                             groups=["house-admins"])
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)

    linked = client.post("/api/auth/oidc/link", json={"next": "/admin#settings/network"},
                         headers=headers)
    assert linked.status_code == 200
    back = provider.authorize(linked.json()["url"])
    done = client.get(back)
    assert done.status_code == 303 and done.headers["location"] == "/admin#settings/network"
    assert app.state.ctx.users.get(OWNER).oidc_subject == f"{ISSUER} sub-owner"

    phone = browser(app)
    sign_in(phone, provider)
    assert me(phone)["id"] == OWNER and me(phone)["role"] == "admin"
    assert len(app.state.ctx.users.list_ids()) == 2


def test_a_link_can_only_be_finished_by_the_account_that_asked(house) -> None:
    app, provider = house
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    url = client.post("/api/auth/oidc/link", json={}, headers=headers).json()["url"]
    back = provider.authorize(url)
    flow = client.cookies.get(oidc.FLOW_COOKIE)

    # The flow cookie carried to a browser where nobody is signed in...
    nobody = browser(app)
    nobody.cookies.set(oidc.FLOW_COOKIE, flow, path=oidc.FLOW_COOKIE_PATH)
    assert_refused(nobody, nobody.get(back), "state")
    # ...or where somebody else is.
    back = provider.authorize(url)
    other = browser(app)
    password_login(other, SAM, SAM_PASSWORD)
    other.cookies.set(oidc.FLOW_COOKIE, flow, path=oidc.FLOW_COOKIE_PATH)
    assert other.get(back).headers["location"] == "/login?sso_error=state"
    ctx = app.state.ctx
    assert ctx.users.get(OWNER).oidc_subject is None
    assert ctx.users.get(SAM).oidc_subject is None


def test_an_identity_already_linked_cannot_be_attached_to_a_second_account(house) -> None:
    app, provider = house
    sign_in(browser(app), provider)  # alex now exists, by subject
    client = browser(app)
    headers = password_login(client, SAM, SAM_PASSWORD)
    url = client.post("/api/auth/oidc/link", json={}, headers=headers).json()["url"]
    response = client.get(provider.authorize(url))
    assert response.headers["location"] == "/login?sso_error=linked_elsewhere"
    assert app.state.ctx.users.get(SAM).oidc_subject is None


def test_the_provider_cannot_demote_or_sign_in_as_a_local_admin_it_does_not_list(house) -> None:
    """The house's own admin, linked to the provider, then dropped from the
    admin group there (or the mapping mistyped). The provider's sign-in is
    refused; the account, its role and its password are untouched."""
    app, provider = house
    ctx = app.state.ctx
    provider.person = Person(sub="sub-owner", groups=["house-admins"])
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    url = client.post("/api/auth/oidc/link", json={}, headers=headers).json()["url"]
    client.get(provider.authorize(url))
    before = ctx.users.get(OWNER)

    for groups in (["family"], ["kids"], []):
        provider.person = Person(sub="sub-owner", groups=groups)
        phone = browser(app)
        response = sign_in(phone, provider)
        assert_refused(phone, response, "use_password" if groups else "not_allowed")
        assert ctx.users.get(OWNER) == before
    assert me(client)["role"] == "admin", "the password session is still good"
    again = browser(app)
    password_login(again, OWNER, OWNER_PASSWORD)
    assert me(again)["role"] == "admin"


def test_the_provider_cannot_make_an_admin_of_a_local_viewer(tmp_path: Path) -> None:
    app, provider = make_app(
        tmp_path, email_links=[EmailLink(email="sam@example.test", user_id=SAM)]
    )
    provider.person = Person(sub="sub-sam", email="sam@example.test", groups=["house-admins"])
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == SAM and me(client)["role"] == "viewer"
    assert client.get("/api/setup/oidc").status_code == 403


def test_an_account_the_provider_made_has_no_password_to_guess(house) -> None:
    app, provider = house
    sign_in(browser(app), provider)
    client = browser(app)
    for guess in ("", " ", "password", "None", "a-sufficiently-long-password"):
        response = client.post("/api/auth/login", json={"username": "alex", "password": guess})
        assert response.status_code in (401, 422)
    assert me(client) is None


def test_an_admin_the_provider_made_can_be_removed_but_the_houses_own_cannot(house) -> None:
    app, provider = house
    provider.person = Person(groups=["house-admins"])
    sign_in(browser(app), provider)
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    assert client.delete(f"/api/users/{OWNER}", headers=headers).status_code == 403
    assert client.delete("/api/users/alex", headers=headers).status_code == 200
    assert app.state.ctx.users.get("alex") is None


def test_turned_off_it_signs_nobody_in(tmp_path: Path) -> None:
    app, provider = make_app(tmp_path, enabled=False)
    client = browser(app)
    assert client.get("/api/auth/oidc/status").json() == {"enabled": False, "label": ""}
    assert_refused(client, client.get("/api/auth/oidc/login"), "off")
    assert_refused(client, client.get("/api/auth/oidc/callback?code=x&state=y"), "off")


def test_callbacks_are_rate_limited(tmp_path: Path) -> None:
    app, _provider = make_app(tmp_path)
    app.state.ctx.login_limiter._max_events = 3  # noqa: SLF001 - the limiter under test
    client = browser(app)
    codes = [
        client.get("/api/auth/oidc/callback?code=x&state=y").headers["location"]
        for _ in range(5)
    ]
    assert codes[:3] == ["/login?sso_error=state"] * 3
    assert codes[3:] == ["/login?sso_error=slow_down"] * 2


# --- the settings, and the secret ---------------------------------------------------------


def test_the_client_secret_goes_in_and_never_comes_out(tmp_path: Path, monkeypatch) -> None:
    app, provider = make_app(tmp_path)
    ctx = app.state.ctx
    api_log, auth_log = RecordingLog(), RecordingLog()
    monkeypatch.setattr("homeframe.api.oidc.log", api_log)
    monkeypatch.setattr("homeframe.auth.oidc.log", auth_log)
    secret = "a-brand-new-secret-9f8e7d6c5b4a"  # noqa: S105 - a test value
    provider.client_secret = secret

    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    current = client.get("/api/setup/oidc")
    assert CLIENT_SECRET not in current.text and current.json()["has_client_secret"] is True
    saved = client.put(
        "/api/setup/oidc",
        json={**_editable(current.json()), "client_secret": secret},
        headers=headers,
    )
    assert saved.status_code == 200
    assert secret not in saved.text
    assert secret not in client.get("/api/setup/oidc").text
    assert "client_secret" not in saved.json()

    # A sign-in that works (the fake accepts only the new secret), one whose
    # token is refused, and one the provider's token endpoint turns down.
    phone = browser(app)
    assert sign_in(phone, provider).headers["location"] == "/panel"
    provider.claims = {"aud": "another-app"}
    sign_in(browser(app), provider)
    provider.claims = {}
    provider.client_secret = "the-provider-changed-it"  # noqa: S105 - a test value
    phone = browser(app)
    assert_refused(phone, sign_in(phone, provider), "provider")

    # Saving without a secret keeps the stored one.
    kept = client.put("/api/setup/oidc", json=_editable(saved.json()), headers=headers)
    assert kept.json()["has_client_secret"] is True
    assert ctx.oidc.client_secret() == secret

    lines = repr(api_log.lines) + repr(auth_log.lines)
    assert secret not in lines and CLIENT_SECRET not in lines
    assert secret not in repr(ctx.audit.tail(200))
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            assert secret.encode() not in path.read_bytes(), f"the secret is readable in {path}"

    cleared = client.put(
        "/api/setup/oidc",
        json={**_editable(saved.json()), "clear_client_secret": True},
        headers=headers,
    )
    assert cleared.json()["has_client_secret"] is False


def test_the_settings_page_gets_the_redirect_uris_to_copy(tmp_path: Path) -> None:
    app, _provider = make_app(tmp_path, settings={"allowed_hosts": "testserver,home.example.com"})
    client = browser(app)
    password_login(client, OWNER, OWNER_PASSWORD)
    body = client.get("/api/setup/oidc").json()
    assert body["redirect_uris"] == [
        {"where": "here", "url": "http://testserver/api/auth/oidc/callback"},
        {"where": "public", "url": "https://home.example.com/api/auth/oidc/callback"},
    ]
    assert {"id": OWNER, "name": "Owner", "role": "admin", "has_password": True,
            "oidc_linked": False} in body["accounts"]


def test_settings_are_checked_before_they_are_kept(house) -> None:
    app, _provider = house
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    good = _editable(client.get("/api/setup/oidc").json())
    for bad in (
        {"issuer": "id.example.test"},
        {"issuer": "ftp://id.example.test"},
        {"issuer": "https://user:pw@id.example.test"},
        {"issuer": "https://id.example.test/?x=1"},
        {"issuer": ""},
        {"client_id": ""},
        {"admin_groups": [], "adult_groups": [], "kid_groups": []},
        {"groups_claim": "has spaces"},
        {"scopes": 'openid "quoted"'},
        {"default_dashboard_id": "no-such-board"},
        {"email_links": [{"email": "not-an-address", "user_id": SAM}]},
        {"email_links": [{"email": "a@example.test", "user_id": "nobody"}]},
        {"email_links": [{"email": "a@example.test", "user_id": SAM},
                         {"email": "A@example.test", "user_id": SAM}]},
    ):
        response = client.put("/api/setup/oidc", json={**good, **bad}, headers=headers)
        assert response.status_code == 422, bad
    assert _editable(client.get("/api/setup/oidc").json()) == good
    # `openid` is always asked for, whatever was typed.
    saved = client.put("/api/setup/oidc", json={**good, "scopes": "profile groups"},
                       headers=headers)
    assert saved.json()["scopes"] == "openid profile groups"


def test_the_test_button_reads_discovery_and_keys(house) -> None:
    app, provider = house
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)

    good = client.post("/api/setup/oidc/test", json={"issuer": ISSUER}, headers=headers).json()
    assert good["ok"] is True and good["warnings"] == []
    assert {c["id"]: c["ok"] for c in good["checks"]} == {
        "discovery": True, "keys": True, "pkce": True, "scopes": True,
    }

    provider.discovery_overrides = {"code_challenge_methods_supported": ["plain"],
                                    "scopes_supported": ["openid", "profile"]}
    weak = client.post("/api/setup/oidc/test", json={"issuer": ISSUER}, headers=headers).json()
    assert weak["ok"] is False
    checks = {c["id"]: c for c in weak["checks"]}
    assert checks["pkce"]["ok"] is False
    assert checks["scopes"]["missing"] == ["email", "groups"]

    provider.discovery_overrides = {"issuer": "https://evil.example"}
    wrong = client.post("/api/setup/oidc/test", json={"issuer": ISSUER}, headers=headers).json()
    assert wrong["ok"] is False and wrong["checks"][0]["id"] == "discovery"

    provider.down = True
    down = client.post("/api/setup/oidc/test", json={"issuer": ISSUER}, headers=headers).json()
    assert down["ok"] is False
    assert CLIENT_SECRET not in repr(down)


def test_the_sign_in_page_offers_the_provider_and_keeps_the_form(tmp_path: Path) -> None:
    app, _provider = make_app(tmp_path, label="Our house")
    client = browser(app)
    assert client.get("/api/auth/oidc/status").json() == {"enabled": True, "label": "Our house"}
    page = client.get("/login").text
    assert 'id="sso"' in page and "hidden" in page.split('id="sso"')[1].split(">")[0]
    assert 'name="password"' in page
    script = client.get("/pages/login.js").text
    assert "/api/auth/oidc/status" in script and "sso_error" in script
