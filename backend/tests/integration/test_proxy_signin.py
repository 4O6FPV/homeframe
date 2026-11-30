"""Proxy sign-in (auth/proxy_signin.py): one sign-in behind a forward-auth proxy.

The threat these pin down: anybody who can reach the port directly — a LAN
device, another container, a phone with a crafted request — sending the very
header the proxy would send. Only the proxy's own socket may be believed, and a
session the proxy minted must die the moment the proxy stops vouching for it.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth import proxy_signin
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.auth.proxy_signin import ProxyMapping, ProxySignInSettings
from homeframe.core.settings import Settings

PROXY = "192.0.2.10"  # the forward-auth proxy's own address
LAN = "192.0.2.50"  # a device on the LAN talking to the port directly
PHONE = "203.0.113.9"  # the phone, as the proxy reports it
LOGOUT = "https://auth.example.com/logout"

OWNER = "owner"
OWNER_PASSWORD = "an-owners-long-password"
VIEWER = "sam"
VIEWER_PASSWORD = "a-viewers-long-password"


def make_app(tmp_path: Path, *, trusted_proxy_ips: str = "", **signin) -> FastAPI:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    app = create_app(Settings(data_dir=data, trusted_proxy_ips=trusted_proxy_ips))
    ctx = app.state.ctx
    ctx.users.create(OWNER, "Owner", OWNER_PASSWORD)
    ctx.users.create(VIEWER, "Sam", VIEWER_PASSWORD, role="viewer")
    config = {
        "enabled": True,
        "trusted_proxies": PROXY,
        "logout_url": LOGOUT,
        "mappings": [
            ProxyMapping(remote_user="phone-sam", user_id=VIEWER),
            ProxyMapping(remote_user="phone-owner", user_id=OWNER),
        ],
    }
    config.update(signin)
    ctx.proxy_signin.save(ProxySignInSettings(**config))

    # What a handler can see of the request, for the "never reaches a
    # handler" checks.
    @app.get("/test-echo")
    def echo(request: Request) -> dict:
        return {
            "headers": {k.lower(): v for k, v in request.headers.items()},
            "client": request.client.host if request.client else None,
            "scheme": request.url.scheme,
        }

    return app


def client_from(app: FastAPI, host: str, **kwargs) -> TestClient:
    return TestClient(app, client=(host, 40000), **kwargs)


def session_cookie(response) -> str | None:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith("hadash_session=") and not header.startswith('hadash_session=""'):
            return header
    return None


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    return make_app(tmp_path)


# --- the happy path -----------------------------------------------------------


def test_the_proxy_vouching_signs_the_phone_in(app: FastAPI) -> None:
    phone = client_from(app, PROXY)
    response = phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 200, response.text
    assert response.json()["user"]["id"] == VIEWER
    minted = session_cookie(response)
    assert minted is not None
    assert "Max-Age=3600" in minted and "HttpOnly" in minted
    # The double-submit token comes with it, so the phone can change things.
    cookies = response.headers.get_list("set-cookie")
    assert any(h.startswith(f"{CSRF_COOKIE_NAME}=") for h in cookies)

    # The next request rides the cookie, with the proxy still vouching.
    again = phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert again.status_code == 200
    assert session_cookie(again) is None  # nothing to re-sign yet


def test_the_name_is_matched_case_insensitively(app: FastAPI) -> None:
    response = client_from(app, PROXY).get("/api/auth/me", headers={"Remote-User": "Phone-Sam"})
    assert response.json()["user"]["id"] == VIEWER


def test_login_page_sends_a_vouched_phone_straight_on(app: FastAPI) -> None:
    response = client_from(app, PROXY).get(
        "/login?next=/panel", headers={"Remote-User": "phone-sam"}, follow_redirects=False
    )
    assert response.status_code == 307
    assert response.headers["location"] == "/panel"


def test_a_vouched_phone_can_make_changes_with_its_csrf_token(app: FastAPI) -> None:
    phone = client_from(app, PROXY)
    phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    csrf = phone.cookies.get(CSRF_COOKIE_NAME)
    response = phone.put(
        "/api/auth/pin",
        json={"pin": "4821"},
        headers={"Remote-User": "phone-sam", CSRF_HEADER_NAME: csrf},
    )
    assert response.status_code == 200, response.text


# --- spoofing -----------------------------------------------------------------


def test_the_header_from_the_lan_is_ignored(app: FastAPI) -> None:
    response = client_from(app, LAN).get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 401
    assert session_cookie(response) is None


def test_the_header_is_ignored_when_proxy_sign_in_is_off(tmp_path: Path) -> None:
    app = make_app(tmp_path, enabled=False)
    response = client_from(app, PROXY).get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 401
    assert session_cookie(response) is None


def test_a_forwarded_for_naming_the_proxy_does_not_make_a_lan_client_the_proxy(
    tmp_path: Path,
) -> None:
    """X-Forwarded-For is what the *client* says; only the socket counts."""
    app = make_app(tmp_path, trusted_proxy_ips=PROXY)
    response = client_from(app, LAN).get(
        "/api/auth/me",
        headers={"Remote-User": "phone-sam", "X-Forwarded-For": PROXY, "X-Real-IP": PROXY},
    )
    assert response.status_code == 401


def test_the_proxy_is_trusted_by_its_socket_even_after_forwarded_headers_apply(
    tmp_path: Path,
) -> None:
    """Behind the proxy the handlers see the phone's address and https, and the
    sign-in still knows the request came from the proxy itself."""
    app = make_app(tmp_path, trusted_proxy_ips=PROXY)
    phone = client_from(app, PROXY)
    headers = {
        "Remote-User": "phone-sam",
        "X-Forwarded-For": PHONE,
        "X-Forwarded-Proto": "https",
    }
    response = phone.get("/api/auth/me", headers=headers)
    assert response.status_code == 200
    assert "Secure" in session_cookie(response)
    echo = phone.get("/test-echo", headers=headers).json()
    assert echo["client"] == PHONE
    assert echo["scheme"] == "https"


def test_identity_headers_never_reach_a_handler(app: FastAPI) -> None:
    for host in (PROXY, LAN):
        echo = client_from(app, host).get(
            "/test-echo",
            headers={
                "Remote-User": "phone-sam",
                "Remote-Groups": "admins",
                "Remote-Email": "x@example.com",
                "Remote-Name": "X",
            },
        ).json()
        assert not any(name.startswith("remote-") for name in echo["headers"]), host


def test_two_copies_of_the_header_are_believed_neither(app: FastAPI) -> None:
    """A proxy that appended instead of replacing passes the client's copy on."""
    response = client_from(app, PROXY).get(
        "/api/auth/me",
        headers=[("Remote-User", "phone-owner"), ("Remote-User", "phone-sam")],
    )
    assert response.status_code == 401


def test_a_name_nobody_mapped_signs_nobody_in(app: FastAPI) -> None:
    response = client_from(app, PROXY).get("/api/auth/me", headers={"Remote-User": "stranger"})
    assert response.status_code == 401
    assert session_cookie(response) is None


def test_a_malformed_name_is_refused(app: FastAPI) -> None:
    response = client_from(app, PROXY).get(
        "/api/auth/me", headers={"Remote-User": "phone-sam; admin"}
    )
    assert response.status_code == 401


# --- a proxy session is bound to the proxy ------------------------------------


def _signed_in_phone(app: FastAPI) -> tuple[TestClient, str]:
    phone = client_from(app, PROXY)
    phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    return phone, phone.cookies.get("hadash_session")


def test_a_proxy_session_copied_to_the_lan_is_worth_nothing(app: FastAPI) -> None:
    _, cookie = _signed_in_phone(app)
    lan = client_from(app, LAN)
    lan.cookies.set("hadash_session", cookie)
    response = lan.get("/api/auth/me")
    assert response.status_code == 401
    # And it is told to drop it.
    assert any(
        h.startswith('hadash_session=""') for h in response.headers.get_list("set-cookie")
    )


def test_a_proxy_session_ends_when_the_proxy_stops_vouching(app: FastAPI) -> None:
    """Signed out of the proxy (or let in by a bypass rule with no name): the
    Homeframe half must not keep working."""
    phone, _ = _signed_in_phone(app)
    assert phone.get("/api/auth/me").status_code == 401


def test_a_proxy_session_does_not_carry_over_to_another_name(app: FastAPI) -> None:
    phone, _ = _signed_in_phone(app)
    response = phone.get("/api/auth/me", headers={"Remote-User": "stranger"})
    assert response.status_code == 401


def test_a_proxy_session_follows_a_changed_mapping(app: FastAPI) -> None:
    phone, _ = _signed_in_phone(app)
    ctx = app.state.ctx
    settings = ctx.proxy_signin.get()
    settings.mappings = [ProxyMapping(remote_user="phone-sam", user_id=OWNER, allow_admin=True)]
    ctx.proxy_signin.save(settings)
    response = phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.json()["user"]["id"] == OWNER


def test_turning_proxy_sign_in_off_ends_its_sessions(app: FastAPI) -> None:
    phone, _ = _signed_in_phone(app)
    ctx = app.state.ctx
    settings = ctx.proxy_signin.get()
    settings.enabled = False
    ctx.proxy_signin.save(settings)
    assert phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"}).status_code == 401


def test_a_proxy_session_is_re_signed_while_vouched_and_lapses_on_its_own(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone, first = _signed_in_phone(app)
    later = time.time() + 40 * 60  # past half of the hour
    monkeypatch.setattr(proxy_signin.time, "time", lambda: later)
    response = phone.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 200
    assert session_cookie(response) is not None

    # Past its hour the old cookie is not taken as it is: a new one is signed
    # (the proxy still vouches) rather than the stale one honoured.
    much_later = time.time() + 2 * 3600
    monkeypatch.setattr(proxy_signin.time, "time", lambda: much_later)
    stale = client_from(app, PROXY)
    stale.cookies.set("hadash_session", first)
    response = stale.get("/api/auth/me", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 200
    assert session_cookie(response) is not None


def test_a_password_session_is_left_alone(app: FastAPI) -> None:
    """The proxy fills an empty seat; it never replaces a deliberate sign-in."""
    phone = client_from(app, PROXY)
    login = phone.post("/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD})
    assert login.status_code == 200
    response = phone.get("/api/auth/me", headers={"Remote-User": "phone-owner"})
    assert response.json()["user"]["id"] == VIEWER
    assert session_cookie(response) is None


def test_the_lan_password_sign_in_is_unchanged(app: FastAPI) -> None:
    lan = client_from(app, LAN)
    login = lan.post("/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD})
    assert login.status_code == 200
    assert lan.get("/api/auth/me").json()["user"]["id"] == VIEWER


# --- admin ---------------------------------------------------------------------


def test_an_admin_account_is_not_reached_without_allow_admin(app: FastAPI) -> None:
    response = client_from(app, PROXY).get("/api/auth/me", headers={"Remote-User": "phone-owner"})
    assert response.status_code == 401


def test_allow_admin_opens_the_admin_to_that_mapping(tmp_path: Path) -> None:
    app = make_app(
        tmp_path,
        mappings=[ProxyMapping(remote_user="phone-owner", user_id=OWNER, allow_admin=True)],
    )
    owner = client_from(app, PROXY)
    response = owner.get("/api/setup/network", headers={"Remote-User": "phone-owner"})
    assert response.status_code == 200


def test_a_viewer_mapping_never_gets_the_admin(app: FastAPI) -> None:
    phone = client_from(app, PROXY)
    response = phone.get("/api/setup/network", headers={"Remote-User": "phone-sam"})
    assert response.status_code == 403


# --- sign-out ------------------------------------------------------------------


def test_signing_out_of_a_proxy_session_sends_the_page_to_the_proxy(app: FastAPI) -> None:
    phone, _ = _signed_in_phone(app)
    csrf = phone.cookies.get(CSRF_COOKIE_NAME)
    response = phone.post(
        "/api/auth/logout", headers={"Remote-User": "phone-sam", CSRF_HEADER_NAME: csrf}
    )
    assert response.status_code == 200
    assert response.json()["redirect"] == LOGOUT
    # The handler's cookie deletion is what the browser gets, not a re-mint.
    cookies = response.headers.get_list("set-cookie")
    assert any(h.startswith('hadash_session=""') for h in cookies)
    assert session_cookie(response) is None


def test_signing_out_of_a_password_session_stays_here(app: FastAPI) -> None:
    lan = client_from(app, LAN)
    csrf = lan.post(
        "/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD}
    ).json()["csrf_token"]
    response = lan.post("/api/auth/logout", headers={CSRF_HEADER_NAME: csrf})
    assert "redirect" not in response.json()


# --- trusting a name -----------------------------------------------------------


def test_a_trusted_name_is_resolved(tmp_path: Path) -> None:
    app = make_app(tmp_path, trusted_proxies="localhost")
    response = client_from(app, "127.0.0.1").get(
        "/api/auth/me", headers={"Remote-User": "phone-sam"}
    )
    assert response.status_code == 200


# --- the setup page ------------------------------------------------------------


def _admin(app: FastAPI, host: str = LAN) -> tuple[TestClient, dict]:
    client = client_from(app, host)
    csrf = client.post(
        "/api/auth/login", json={"username": OWNER, "password": OWNER_PASSWORD}
    ).json()["csrf_token"]
    return client, {CSRF_HEADER_NAME: csrf}


def test_setup_says_what_it_sees(app: FastAPI) -> None:
    client, _ = _admin(app)
    body = client.get("/api/setup/proxy-sign-in").json()
    assert body["seen"] == {"peer": LAN, "trusted": False, "proxy_user": None}
    assert {a["id"] for a in body["accounts"]} == {OWNER, VIEWER}
    assert body["mappings"][0] == {
        "remote_user": "phone-sam", "user_id": VIEWER, "allow_admin": False,
    }


def test_setup_needs_the_admin(app: FastAPI) -> None:
    assert client_from(app, LAN).get("/api/setup/proxy-sign-in").status_code == 401
    phone = client_from(app, PROXY)
    assert phone.get(
        "/api/setup/proxy-sign-in", headers={"Remote-User": "phone-sam"}
    ).status_code == 403


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"trusted_proxies": "172.16.0.0/16"}, "too wide"),
        ({"trusted_proxies": ""}, "Name the proxy"),
        ({"trusted_proxies": "not a host!"}, "not an address"),
        ({"user_header": "Cookie"}, "Not saved"),
        ({"logout_url": "javascript:alert(1)"}, "Not saved"),
        ({"mappings": [{"remote_user": "a", "user_id": "nobody"}]}, "no account"),
        (
            {
                "mappings": [
                    {"remote_user": "a", "user_id": VIEWER},
                    {"remote_user": "A", "user_id": OWNER},
                ]
            },
            "mapped twice",
        ),
    ],
)
def test_setup_refuses_what_would_be_unsafe(app: FastAPI, change: dict, words: str) -> None:
    client, headers = _admin(app)
    body = {**ProxySignInSettings(enabled=True, trusted_proxies=PROXY).model_dump(), **change}
    response = client.put("/api/setup/proxy-sign-in", json=body, headers=headers)
    assert response.status_code == 422, response.text
    assert words in response.json()["detail"]


def test_setup_saves(app: FastAPI) -> None:
    client, headers = _admin(app)
    body = ProxySignInSettings(
        enabled=True,
        trusted_proxies="npm, 192.0.2.0/28",
        session_minutes=30,
        mappings=[ProxyMapping(remote_user="phone-sam", user_id=VIEWER)],
    ).model_dump()
    response = client.put("/api/setup/proxy-sign-in", json=body, headers=headers)
    assert response.status_code == 200, response.text
    assert app.state.ctx.proxy_signin.get().session_minutes == 30


def test_a_proxy_session_is_no_ordinary_session_to_an_older_build(app: FastAPI) -> None:
    """Signed under its own salt: a rollback to a build without proxy sign-in
    sees a bad signature, not a fourteen-day session it would honour anywhere."""
    from itsdangerous import BadSignature, URLSafeTimedSerializer

    from homeframe.auth.sessions import SESSION_SIGNING_KEY

    _, cookie = _signed_in_phone(app)
    key = app.state.ctx.secrets.get(SESSION_SIGNING_KEY)
    with pytest.raises(BadSignature):
        URLSafeTimedSerializer(key, salt="hadash.session.v1").loads(cookie)
