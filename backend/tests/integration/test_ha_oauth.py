"""Sign in with Home Assistant (ha/oauth.py, api/setup.py; ADMIN-UX-PLAN §15.1).

Home Assistant itself is faked at the two edges this server talks to: the
code exchange and the one-shot connection test. What is pinned: only a state
we handed out is accepted, nothing is saved unless the token works, the
refresh token is kept and the long-lived token goes, and the admin comes
back to the page it left with the outcome in the address.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from homeframe.api import setup as setup_api
from homeframe.ha import oauth
from tests.conftest import AdminClient


@pytest.fixture
def fake_ha(monkeypatch: pytest.MonkeyPatch, admin_client: AdminClient):
    calls: dict = {}

    async def exchange(base_url, code, *, client_id, timeout):
        calls["exchange"] = (base_url, code, client_id)
        return oauth.Tokens(access_token="access-1", expires_in=1800, refresh_token="refresh-1")

    async def check(base_url, token, *, timeout=10.0, summary=False):
        calls["check"] = token
        return {"ok": True, "ha_version": "2026.11.1"}

    async def nothing(*_a, **_k):
        return True

    monkeypatch.setattr(oauth, "exchange_code", exchange)
    monkeypatch.setattr(setup_api, "check_connection", check)
    ctx = admin_client.raw.app.state.ctx
    monkeypatch.setattr(ctx.ha, "restart", nothing)
    monkeypatch.setattr(ctx.ha, "wait_ready", nothing)
    monkeypatch.setattr(oauth.ACCESS, "keep_fresh", lambda _ctx: None)
    yield calls
    oauth.ACCESS.clear()


def _start(admin: AdminClient, back: str = "guide") -> str:
    body = admin.post(
        "/api/setup/ha/oauth/start", json={"base_url": "http://ha.local:8123", "back": back}
    ).json()
    url = urlparse(body["authorize_url"])
    assert url.path == "/auth/authorize"
    query = parse_qs(url.query)
    assert query["client_id"] == ["http://testserver/"]
    assert query["redirect_uri"] == ["http://testserver/api/setup/ha/oauth/callback"]
    return query["state"][0]


def test_signing_in_keeps_the_refresh_token_and_connects(
    admin_client: AdminClient, fake_ha
) -> None:
    state = _start(admin_client)
    response = admin_client.get(
        f"/api/setup/ha/oauth/callback?state={state}&code=abc", follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin?ha=signed-in#/settings/guide"
    assert fake_ha["exchange"] == ("http://ha.local:8123", "abc", "http://testserver/")
    assert fake_ha["check"] == "access-1"
    ctx = admin_client.raw.app.state.ctx
    assert ctx.ha_config.via == "oauth"
    assert ctx.ha_config.get_token() == "access-1"
    assert ctx.secrets.get(oauth.HA_REFRESH_TOKEN) == "refresh-1"
    public = admin_client.get("/api/setup/ha").json()
    assert public["configured"] is True
    assert "refresh-1" not in str(public) and "access-1" not in str(public)


def test_a_state_we_did_not_hand_out_is_refused(admin_client: AdminClient, fake_ha) -> None:
    response = admin_client.get(
        "/api/setup/ha/oauth/callback?state=forged&code=abc", follow_redirects=False
    )
    assert response.headers["location"] == "/admin?ha=expired#/settings"
    assert "exchange" not in fake_ha
    assert admin_client.raw.app.state.ctx.ha_config.get() is None


def test_a_state_is_good_once(admin_client: AdminClient, fake_ha) -> None:
    state = _start(admin_client, back="settings")
    admin_client.get(f"/api/setup/ha/oauth/callback?state={state}&code=abc", follow_redirects=False)
    again = admin_client.get(
        f"/api/setup/ha/oauth/callback?state={state}&code=abc", follow_redirects=False
    )
    assert again.headers["location"] == "/admin?ha=expired#/settings"


def test_nothing_is_saved_when_the_token_does_not_work(
    admin_client: AdminClient, fake_ha, monkeypatch
) -> None:
    async def refused(base_url, token, *, timeout=10.0, summary=False):
        return {"ok": False, "reason": "not_admin"}

    monkeypatch.setattr(setup_api, "check_connection", refused)
    state = _start(admin_client, back="settings")
    response = admin_client.get(
        f"/api/setup/ha/oauth/callback?state={state}&code=abc", follow_redirects=False
    )
    assert response.headers["location"] == "/admin?ha=not_admin#/settings"
    assert admin_client.raw.app.state.ctx.ha_config.get() is None


def test_a_long_lived_token_replaces_a_sign_in_and_forget_clears_both(
    admin_client: AdminClient, fake_ha
) -> None:
    state = _start(admin_client)
    admin_client.get(f"/api/setup/ha/oauth/callback?state={state}&code=abc", follow_redirects=False)
    ctx = admin_client.raw.app.state.ctx
    ctx.ha_config.save("http://ha.local:8123", "long-lived", verified=True)
    assert ctx.ha_config.via == "token"
    assert ctx.ha_config.get_token() == "long-lived"
    assert ctx.secrets.get(oauth.HA_REFRESH_TOKEN) is None
    ctx.ha_config.clear()
    assert ctx.ha_config.get_token() is None


def test_the_sign_in_is_for_admins(admin_client: AdminClient) -> None:
    from tests.conftest import without_session

    with without_session(admin_client) as anonymous:
        assert anonymous.post(
            "/api/setup/ha/oauth/start", json={"base_url": "http://ha.local:8123"}
        ).status_code in (401, 403)


async def test_a_renewal_starts_the_client_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """After a power cut Home Assistant may come up after this server: the first
    renewal fails, and the one that succeeds must start the client, not only
    hand it a token (C1 in the review)."""
    from types import SimpleNamespace

    started: list[str] = []
    configured: list[str] = []

    async def start() -> None:
        started.append("start")

    ctx = SimpleNamespace(
        ha_config=SimpleNamespace(
            get=lambda: SimpleNamespace(base_url="http://ha.local:8123"),
            oauth_client_id="http://testserver/",
        ),
        secrets=SimpleNamespace(get=lambda key: "refresh-1"),
        settings=SimpleNamespace(ha_request_timeout_seconds=1.0),
        ha=SimpleNamespace(configure=lambda url, token: configured.append(token), start=start),
    )
    answers = iter([oauth.OAuthError("not up yet"), None])

    async def refresh(base_url, refresh_token, *, client_id, timeout):
        answer = next(answers)
        if answer is not None:
            raise answer
        return oauth.Tokens(access_token="access-2", expires_in=1800)

    monkeypatch.setattr(oauth, "refresh", refresh)
    keeper = oauth.AccessTokens()
    assert await keeper.renew(ctx) is False
    assert started == []
    assert await keeper.renew(ctx) is True
    assert configured == ["access-2"] and started == ["start"]
    assert keeper.renew_early == 300
