"""The provider signs people out through the browser, and a provider logout
disconnects the AI assistants approved in what it ended (#239, from #159).

**Front channel** (OpenID Connect Front-Channel Logout 1.0): the provider's
sign-out page loads `GET /api/auth/oidc/frontchannel-logout?iss=…&sid=…` in an
iframe. Nothing is signed, so most of this file is what must NOT end a session:
a missing, repeated or forged `iss` or `sid`, an issuer that is merely like the
provider's, a `sid` this server never gave out, somebody else's session, a
replay. And the headers: framable by the provider's origin alone, while every
other page keeps `frame-ancestors 'none'`.

**Assistants**: an assistant approved in a session the provider made is
disconnected when the provider ends that session (either channel), or ends the
person; one approved in a password session, or by somebody else, stays.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth import oidc
from homeframe.auth.csrf import CSRF_COOKIE_NAME
from homeframe.auth.oidc_logout import OidcLogoutStore
from homeframe.core.ratelimit import RateLimiter
from homeframe.core.settings import Settings
from homeframe.storage.json_store import JsonStore
from homeframe.tv import pubsub
from tests.conftest import AdminClient
from tests.doubles.fake_oidc import ISSUER, FakeProvider
from tests.doubles.recording_log import RecordingLog
from tests.integration.test_mcp_oauth import (
    code_of,
    consent,
    decide,
    exchange,
    refresh,
    register,
    rpc,
    ticket_of,
)
from tests.integration.test_oidc_logout import provider_says, with_sid
from tests.integration.test_oidc_signin import (
    OWNER,
    OWNER_PASSWORD,
    SAM,
    SAM_PASSWORD,
    browser,
    make_app,
    me,
    password_login,
    sign_in,
)

PATH = oidc.FRONTCHANNEL_PATH


@pytest.fixture(autouse=True)
def tv_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))

    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)


@pytest.fixture
def house(tmp_path: Path) -> tuple[FastAPI, FakeProvider]:
    return make_app(tmp_path)


def frame(app: FastAPI, *pairs: tuple[str, str], client: TestClient | None = None):
    """The provider's sign-out page loading the address in its iframe: a
    browser with none of this server's cookies (a cross-site frame gets none)."""
    query = "&".join(f"{k}={v}" for k, v in pairs)
    return (client or browser(app)).get(f"{PATH}?{query}" if query else PATH)


def signed_in(app: FastAPI, provider: FakeProvider, sid: str) -> TestClient:
    client = browser(app)
    with_sid(provider, sid)
    sign_in(client, provider)
    assert me(client)["id"] == "alex"
    return client


def audit(app: FastAPI, action: str) -> list[dict[str, Any]]:
    return [e for e in app.state.ctx.audit.tail(500) if e.get("action") == action]


# --- the honest front-channel logout -------------------------------------------------


def test_the_provider_ends_that_session_and_no_other(house) -> None:
    app, provider = house
    first = signed_in(app, provider, "session-one")
    second = signed_in(app, provider, "session-two")
    local = browser(app)
    password_login(local, SAM, SAM_PASSWORD)

    response = frame(app, ("iss", ISSUER), ("sid", "session-one"))

    assert response.status_code == 200
    assert me(first) is None
    assert me(second)["id"] == "alex"
    assert me(local)["id"] == SAM
    (entry,) = audit(app, "oidc.frontchannel_logout")
    assert entry["target"] == "alex" and entry["detail"]["scope"] == "session"


def test_the_page_can_be_framed_by_the_provider_alone_and_is_never_cached(house) -> None:
    app, provider = house
    signed_in(app, provider, "session-one")
    response = frame(app, ("iss", ISSUER), ("sid", "session-one"))

    policy = response.headers["content-security-policy"]
    assert f"frame-ancestors {ISSUER}" in policy
    assert policy.count("frame-ancestors") == 1
    assert "default-src 'none'" in policy and "<script" not in response.text
    assert "x-frame-options" not in response.headers
    assert response.headers["cache-control"] == "no-cache, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["content-type"].startswith("text/html")
    # Every other page keeps refusing every frame.
    login_page = browser(app).get("/login")
    assert "frame-ancestors 'none'" in login_page.headers["content-security-policy"]


def test_a_refusal_can_be_framed_by_the_provider_too_but_by_nobody_else(house) -> None:
    app, _provider = house
    response = frame(app, ("iss", "https://evil.example.test"), ("sid", "x"))
    assert response.status_code == 400
    policy = response.headers["content-security-policy"]
    assert f"frame-ancestors {ISSUER}" in policy and "evil" not in policy


def test_the_browsers_own_cookie_is_cleared_only_when_it_is_that_session(house) -> None:
    """A provider on the same site gets the session cookie in its frame."""
    app, provider = house
    ended = signed_in(app, provider, "session-one")
    other = signed_in(app, provider, "session-two")
    cookie_name = app.state.ctx.settings.session_cookie_name

    # The frame loaded in the browser of session two, naming session one:
    # session one ends, and this browser's own cookie is left alone.
    kept = frame(app, ("iss", ISSUER), ("sid", "session-one"), client=other)
    assert not any(cookie_name in h for h in kept.headers.get_list("set-cookie"))
    assert me(other)["id"] == "alex" and me(ended) is None

    cleared = frame(app, ("iss", ISSUER), ("sid", "session-two"), client=other)
    assert any(h.startswith(f"{cookie_name}=") for h in cleared.headers.get_list("set-cookie"))
    assert other.cookies.get(cookie_name) is None and other.cookies.get(CSRF_COOKIE_NAME) is None


def test_it_survives_a_restart(tmp_path) -> None:
    app, provider = make_app(tmp_path)
    client = signed_in(app, provider, "session-one")
    cookie_name = app.state.ctx.settings.session_cookie_name

    again = create_app(Settings(data_dir=tmp_path / "data"))
    again.state.ctx.oidc_client.transport = provider.transport
    assert frame(again, ("iss", ISSUER), ("sid", "session-one")).status_code == 200
    restarted = browser(again)
    restarted.cookies.set(cookie_name, client.cookies.get(cookie_name))
    assert me(restarted) is None


# --- what must not end a session -------------------------------------------------------


@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param((), id="nothing"),
        pytest.param((("sid", "session-one"),), id="no iss"),
        pytest.param((("iss", ISSUER),), id="no sid"),
        pytest.param((("iss", ISSUER), ("sid", "")), id="empty sid"),
        pytest.param((("iss", ""), ("sid", "session-one")), id="empty iss"),
        pytest.param((("iss", ISSUER), ("iss", ISSUER), ("sid", "session-one")), id="two iss"),
        pytest.param((("iss", ISSUER), ("sid", "session-one"), ("sid", "session-one")),
                     id="two sid"),
        pytest.param((("iss", "https://evil.example.test"), ("sid", "session-one")),
                     id="another issuer"),
        pytest.param((("iss", "https://id.example.test.evil.test"), ("sid", "session-one")),
                     id="an issuer that starts like it"),
        pytest.param((("iss", "http://id.example.test"), ("sid", "session-one")),
                     id="the issuer over http"),
        pytest.param((("iss", "https://ID.example.test"), ("sid", "session-one")),
                     id="the issuer in other case"),
        pytest.param((("iss", ISSUER + "/realms/other"), ("sid", "session-one")),
                     id="a path under the issuer"),
        pytest.param((("iss", ISSUER), ("sid", "x" * 256)), id="a sid too long"),
        pytest.param((("iss", ISSUER), ("sid", "session-one%0A")), id="a control character"),
    ],
)
def test_a_request_that_is_not_right_ends_nothing(house, pairs) -> None:
    app, provider = house
    client = signed_in(app, provider, "session-one")
    response = frame(app, *pairs)
    assert response.status_code == 400
    assert me(client)["id"] == "alex"
    assert audit(app, "oidc.frontchannel_logout") == []


def test_an_issuer_with_a_slash_the_provider_did_not_write_ends_nothing(house) -> None:
    """Strictly the issuer the sign-in was given: not merely like it."""
    app, provider = house
    client = signed_in(app, provider, "session-one")
    assert frame(app, ("iss", ISSUER + "/"), ("sid", "session-one")).status_code == 200
    assert me(client)["id"] == "alex"
    assert audit(app, "oidc.frontchannel_logout") == []


def test_a_session_this_server_never_gave_out_ends_nothing_and_says_nothing(house) -> None:
    app, provider = house
    client = signed_in(app, provider, "session-one")
    unknown = frame(app, ("iss", ISSUER), ("sid", "a-guess"))
    known = frame(app, ("iss", ISSUER), ("sid", "session-one"))
    # Answered alike: the address tells nobody which sessions exist.
    assert (unknown.status_code, unknown.content) == (known.status_code, known.content)
    assert me(client) is None
    assert len(audit(app, "oidc.frontchannel_logout")) == 1


def test_a_replay_does_nothing_more_and_a_new_session_stays(house) -> None:
    app, provider = house
    signed_in(app, provider, "session-one")
    assert frame(app, ("iss", ISSUER), ("sid", "session-one")).status_code == 200
    # Signed in again, in a new provider session: a replay of the old request
    # cannot reach it.
    again = signed_in(app, provider, "session-two")
    assert frame(app, ("iss", ISSUER), ("sid", "session-one")).status_code == 200
    assert me(again)["id"] == "alex"
    assert len(audit(app, "oidc.frontchannel_logout")) == 1


def test_somebody_elses_session_id_from_a_password_session_ends_nothing(house) -> None:
    """A password session has no provider session to name."""
    app, provider = house
    owner = browser(app)
    password_login(owner, OWNER, OWNER_PASSWORD)
    alex = signed_in(app, provider, "session-one")
    assert frame(app, ("iss", ISSUER), ("sid", "")).status_code == 400
    assert frame(app, ("iss", ISSUER), ("sid", "None")).status_code == 200
    assert me(owner)["id"] == OWNER and me(alex)["id"] == "alex"


def test_a_session_the_back_channel_ended_is_not_ended_again(house) -> None:
    app, provider = house
    signed_in(app, provider, "session-one")
    assert provider_says(app, provider.logout_token(sid="session-one")).status_code == 200
    assert frame(app, ("iss", ISSUER), ("sid", "session-one")).status_code == 200
    assert audit(app, "oidc.frontchannel_logout") == []


def test_it_is_only_there_while_it_and_sign_in_with_a_provider_are_on(tmp_path) -> None:
    app, provider = make_app(tmp_path, frontchannel_logout=False)
    client = signed_in(app, provider, "session-one")
    off = frame(app, ("iss", ISSUER), ("sid", "session-one"))
    assert off.status_code == 404
    assert "frame-ancestors 'none'" in off.headers["content-security-policy"]
    assert me(client)["id"] == "alex"

    ctx = app.state.ctx
    ctx.oidc.save(ctx.oidc.get().model_copy(update={"frontchannel_logout": True,
                                                    "enabled": False}))
    assert frame(app, ("iss", ISSUER), ("sid", "session-one")).status_code == 404


def test_junk_is_rate_limited_and_never_pushes_out_what_was_ended(tmp_path) -> None:
    app, provider = make_app(tmp_path)
    app.state.ctx.login_limiter = RateLimiter(max_events=3, window_seconds=60.0)
    client = signed_in(app, provider, "session-one")
    answers = [frame(app, ("iss", ISSUER), ("sid", f"guess-{n}")).status_code for n in range(5)]
    assert answers == [200, 200, 200, 429, 429]
    # Guesses add nothing to what is kept.
    logouts = app.state.ctx.oidc_logouts
    assert logouts._sids == {}
    assert len(logouts._known) == 1
    assert me(client)["id"] == "alex"


def test_the_session_id_is_kept_only_as_a_digest_and_never_logged(house, monkeypatch) -> None:
    app, provider = house
    api_log = RecordingLog()
    monkeypatch.setattr("homeframe.api.oidc.log", api_log)
    signed_in(app, provider, "sid-kept-private")
    on_disk = "".join(
        path.read_text(errors="ignore")
        for path in app.state.ctx.settings.data_dir.rglob("oidc_logout/*") if path.is_file()
    )
    assert "sid-kept-private" not in on_disk
    frame(app, ("iss", ISSUER), ("sid", "sid-kept-private"))
    assert "sid-kept-private" not in repr(api_log.lines)


def test_the_store_ends_only_known_sessions_once(tmp_path) -> None:
    store = OidcLogoutStore(JsonStore(tmp_path).collection("oidc_logout"), 3600)
    store.remember(ISSUER, "s1", "alex")
    assert store.end_known(ISSUER, "s2") is None
    assert store.end_known("https://other.example.test", "s1") is None
    assert store.end_known(ISSUER, "s1") == "alex"
    assert store.end_known(ISSUER, "s1") is None
    assert store.ended(f"{ISSUER} sub", "s1", issued_at=0.0)
    again = OidcLogoutStore(JsonStore(tmp_path).collection("oidc_logout"), 3600)
    assert again.ended(f"{ISSUER} sub", "s1", issued_at=0.0)


def test_the_settings_list_the_front_channel_address_and_test_reports_it(tmp_path) -> None:
    app, provider = make_app(tmp_path)
    provider.discovery_overrides["frontchannel_logout_supported"] = True
    provider.discovery_overrides["frontchannel_logout_session_supported"] = True
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    settings = client.get("/api/setup/oidc").json()
    assert settings["frontchannel_logout"] is True
    assert settings["frontchannel_uris"][0] == {
        "where": "here", "url": f"http://testserver{PATH}",
    }
    answer = client.post("/api/setup/oidc/test", json={}, headers=headers).json()
    assert answer["logout"]["frontchannel"] is True
    assert answer["logout"]["frontchannel_session"] is True


# --- assistants go with the session they were approved in -------------------------------


def admin_house(tmp_path: Path) -> tuple[FastAPI, FakeProvider]:
    app, provider = make_app(tmp_path)
    provider.person.groups = ["house-admins"]
    return app, provider


def as_admin(app: FastAPI, provider: FakeProvider, sid: str) -> AdminClient:
    client = signed_in(app, provider, sid)
    admin = AdminClient(client, client.cookies.get(CSRF_COOKIE_NAME) or "")
    out = admin.put("/api/features/ai_assistants", json={"enabled": True})
    assert out.status_code == 200, out.text
    return admin


def connect(admin: AdminClient) -> tuple[str, dict]:
    client_id = register(admin)
    code = code_of(decide(admin, ticket_of(consent(admin, client_id))))
    out = exchange(admin, client_id, code)
    assert out.status_code == 200, out.text
    return client_id, out.json()


def password_admin(app: FastAPI) -> AdminClient:
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)
    return AdminClient(client, next(iter(headers.values())))


def test_a_grant_remembers_the_provider_session_it_was_approved_in(tmp_path) -> None:
    app, provider = admin_house(tmp_path)
    admin = as_admin(app, provider, "session-one")
    connect(admin)
    (grant,) = app.state.ctx.oauth.grants.list()
    assert grant.oidc == f"{ISSUER} sub-alex-0001"
    assert grant.oidc_session and "session-one" not in grant.oidc_session
    # Never shown to the admin.
    listed = admin.get("/api/automation/keys").json()["assistants"][0]
    assert "oidc" not in listed and "oidc_session" not in listed


@pytest.mark.parametrize("channel", ["front", "back"])
def test_a_provider_logout_disconnects_the_assistants_of_that_session_only(
    tmp_path, channel
) -> None:
    app, provider = admin_house(tmp_path)
    first = as_admin(app, provider, "session-one")
    client_id, ended = connect(first)
    second = as_admin(app, provider, "session-two")
    _, kept = connect(second)
    owner = password_admin(app)
    _, owners = connect(owner)

    if channel == "front":
        assert frame(app, ("iss", ISSUER), ("sid", "session-one")).status_code == 200
    else:
        token = provider.logout_token(sub="sub-alex-0001", sid="session-one")
        assert provider_says(app, token).status_code == 200

    assert rpc(first, ended["access_token"]).status_code == 401
    assert refresh(first, client_id, ended["refresh_token"]).status_code == 400
    assert rpc(second, kept["access_token"]).status_code == 200
    assert rpc(owner, owners["access_token"]).status_code == 200
    (entry,) = audit(app, "assistant.provider_logout")
    assert entry["actor"] == "system" and entry["detail"]["user_id"] == "alex"
    sentences = [i["sentence"] for i in owner.get("/api/activity").json()["items"]]
    assert any("signed out at the sign-in provider" in s for s in sentences)


def test_a_person_logout_disconnects_every_assistant_they_approved_through_it(tmp_path) -> None:
    app, provider = admin_house(tmp_path)
    first = as_admin(app, provider, "session-one")
    _, one = connect(first)
    second = as_admin(app, provider, "session-two")
    _, two = connect(second)
    owner = password_admin(app)
    _, owners = connect(owner)

    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 200

    assert rpc(first, one["access_token"]).status_code == 401
    assert rpc(second, two["access_token"]).status_code == 401
    assert rpc(owner, owners["access_token"]).status_code == 200
    assert len(audit(app, "assistant.provider_logout")) == 2
    (entry,) = audit(app, "oidc.backchannel_logout")
    assert entry["detail"] == {"scope": "person", "assistants": 2}


def test_a_logout_for_somebody_else_disconnects_nothing(tmp_path) -> None:
    app, provider = admin_house(tmp_path)
    admin = as_admin(app, provider, "session-one")
    _, tokens = connect(admin)
    assert provider_says(app, provider.logout_token(sub="sub-someone-else")).status_code == 200
    assert provider_says(app, provider.logout_token(sid="session-other")).status_code == 200
    assert frame(app, ("iss", ISSUER), ("sid", "session-other")).status_code == 200
    assert rpc(admin, tokens["access_token"]).status_code == 200
    assert audit(app, "assistant.provider_logout") == []

