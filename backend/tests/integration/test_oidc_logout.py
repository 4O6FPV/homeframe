"""Signing out, both directions, with an identity provider (#239, from #159).

**Out**: signing out of Homeframe sends the browser on to the provider's
`end_session_endpoint` (RP-initiated logout), only when the admin turned that
on, only for a session the provider made, and only when the provider has such
an address.

**In**: the provider ends sessions here with a signed logout token
(back-channel logout). Most of this file is what must NOT end a session: a
token from another issuer, for another client, expired, used before, carrying
a nonce (an ID token is not a logout token), unsigned, signed with a shared
secret, or signed with a key the provider does not publish. And what an
install that changed nothing sees: nothing new.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth import oidc
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.auth.oidc import EmailLink, OidcSettings
from homeframe.auth.oidc_logout import OidcLogoutStore
from homeframe.core.ratelimit import RateLimiter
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

END_SESSION = f"{ISSUER}/end-session"
ALEX = f"{ISSUER} sub-alex-0001"


@pytest.fixture
def house(tmp_path: Path) -> tuple[FastAPI, FakeProvider]:
    return make_app(tmp_path)


def csrf(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER_NAME: client.cookies.get(CSRF_COOKIE_NAME) or ""}


def sign_out(client: TestClient, path: str = "/api/auth/logout") -> dict[str, Any]:
    response = client.post(path, headers=csrf(client))
    assert response.status_code == 200, response.text
    return response.json()


def provider_says(app: FastAPI, token: str):
    """The provider's server (no cookies of anybody's) posting a logout token."""
    return browser(app).post(oidc.BACKCHANNEL_PATH, data={"logout_token": token})


def with_sid(provider: FakeProvider, sid: str) -> None:
    provider.claims["sid"] = sid


# --- out: signing out of the provider too -----------------------------------------


def rp_house(tmp_path: Path, **signin: Any) -> tuple[FastAPI, FakeProvider]:
    app, provider = make_app(tmp_path, rp_logout=True, **signin)
    provider.discovery_overrides["end_session_endpoint"] = END_SESSION
    return app, provider


def test_it_is_off_until_an_admin_turns_it_on(house) -> None:
    app, provider = house
    provider.discovery_overrides["end_session_endpoint"] = END_SESSION
    assert OidcSettings().rp_logout is False
    client = browser(app)
    response = sign_in(client, provider)
    # No ID token is kept in the browser for a sign-out that will not use it.
    assert response.status_code == 303
    assert client.cookies.get(oidc.HINT_COOKIE) is None

    assert sign_out(client) == {"ok": True}
    assert me(client) is None


def test_signing_out_goes_on_to_the_provider_with_the_hint_and_the_way_back(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    client = browser(app)
    sign_in(client, provider)
    assert me(client)["id"] == "alex"

    body = sign_out(client)

    target = urlsplit(body["redirect"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == END_SESSION
    query = {k: v[0] for k, v in parse_qs(target.query).items()}
    assert query["post_logout_redirect_uri"] == "http://testserver/login"
    assert query["client_id"] == CLIENT_ID
    hinted = jwt.decode(query["id_token_hint"], options={"verify_signature": False})
    assert (hinted["iss"], hinted["sub"], hinted["aud"]) == (ISSUER, "sub-alex-0001", CLIENT_ID)
    # Homeframe's own session is over whatever the provider does next, and the
    # kept ID token went with it.
    assert me(client) is None
    assert client.cookies.get(oidc.HINT_COOKIE) is None


def test_the_kept_id_token_is_httponly_and_goes_only_to_the_sign_out_endpoints(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    response = sign_in(browser(app), provider)
    cookie = next(
        header for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{oidc.HINT_COOKIE}=")
    )
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert f"Path={oidc.HINT_COOKIE_PATH}" in cookie


def test_sign_out_everywhere_goes_on_to_the_provider_too(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    client = browser(app)
    sign_in(client, provider)
    body = sign_out(client, "/api/auth/logout-everywhere")
    assert body["redirect"].startswith(END_SESSION + "?")


def test_a_provider_without_a_sign_out_address_sends_nobody_anywhere(tmp_path) -> None:
    app, provider = make_app(tmp_path, rp_logout=True)  # no end_session_endpoint
    client = browser(app)
    sign_in(client, provider)
    assert sign_out(client) == {"ok": True}
    assert me(client) is None


def test_a_password_session_is_never_sent_to_the_provider(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    client = browser(app)
    password_login(client, OWNER, OWNER_PASSWORD)
    assert sign_out(client) == {"ok": True}


def test_a_provider_that_is_down_does_not_stop_the_sign_out(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    client = browser(app)
    sign_in(client, provider)
    app.state.ctx.oidc_client.forget()  # as after a restart: nothing remembered
    provider.down = True
    assert sign_out(client) == {"ok": True}
    assert me(client) is None


def test_a_hint_this_server_did_not_set_is_not_passed_on(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    client = browser(app)
    sign_in(client, provider)
    client.cookies.delete(oidc.HINT_COOKIE)
    client.cookies.set(oidc.HINT_COOKIE, "aaa.bbb.ccc.forged")

    target = urlsplit(sign_out(client)["redirect"])

    query = parse_qs(target.query)
    assert "id_token_hint" not in query
    assert query["client_id"] == [CLIENT_ID]


def test_a_session_from_a_provider_no_longer_set_is_not_sent_to_the_new_one(tmp_path) -> None:
    app, provider = rp_house(tmp_path)
    ctx = app.state.ctx
    client = browser(app)
    sign_in(client, provider)
    other = FakeProvider("https://other.example.test")
    other.discovery_overrides["end_session_endpoint"] = "https://other.example.test/end-session"
    ctx.oidc.save(ctx.oidc.get().model_copy(update={"issuer": other.issuer}))
    ctx.oidc_client.forget()
    ctx.oidc_client.transport = other.transport
    assert sign_out(client) == {"ok": True}


# --- what the settings page is told ------------------------------------------------


def test_the_settings_list_the_addresses_to_register_and_test_says_what_the_provider_can_do(
    tmp_path,
) -> None:
    app, provider = rp_house(tmp_path)
    provider.discovery_overrides["backchannel_logout_supported"] = True
    client = browser(app)
    headers = password_login(client, OWNER, OWNER_PASSWORD)

    settings = client.get("/api/setup/oidc").json()
    assert settings["rp_logout"] is True and settings["backchannel_logout"] is True
    assert settings["post_logout_uris"][0] == {"where": "here", "url": "http://testserver/login"}
    assert settings["backchannel_uris"][0] == {
        "where": "here", "url": "http://testserver/api/auth/oidc/backchannel-logout",
    }

    answer = client.post("/api/setup/oidc/test", json={}, headers=headers).json()
    assert answer["ok"] is True
    assert answer["logout"] == {
        "end_session": True, "backchannel": True, "backchannel_session": False,
        "frontchannel": False, "frontchannel_session": False,
    }


def test_settings_saved_before_these_existed_load_with_both_at_their_defaults(house) -> None:
    app, _provider = house
    ctx = app.state.ctx
    record = ctx.oidc._col.get(oidc.RECORD_ID)
    for name in ("rp_logout", "backchannel_logout", "frontchannel_logout"):
        record.pop(name, None)
    ctx.oidc._col.put(oidc.RECORD_ID, record)
    ctx.oidc._cached = None
    loaded = ctx.oidc.get()
    assert loaded.enabled is True
    assert (loaded.rp_logout, loaded.backchannel_logout, loaded.frontchannel_logout) == (
        False, True, True,
    )


# --- in: the provider ends one session ------------------------------------------------


def test_a_logout_token_with_a_sid_ends_that_session_and_no_other(house) -> None:
    app, provider = house
    first, second, local = browser(app), browser(app), browser(app)
    with_sid(provider, "session-one")
    sign_in(first, provider)
    with_sid(provider, "session-two")
    sign_in(second, provider)
    password_login(local, SAM, SAM_PASSWORD)

    response = provider_says(app, provider.logout_token(sub="sub-alex-0001", sid="session-one"))

    assert response.status_code == 200 and response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert me(first) is None
    assert me(second)["id"] == "alex"
    assert me(local)["id"] == SAM


def test_a_sid_alone_is_enough(house) -> None:
    app, provider = house
    client = browser(app)
    with_sid(provider, "session-one")
    sign_in(client, provider)
    assert provider_says(app, provider.logout_token(sid="session-one")).status_code == 200
    assert me(client) is None


def test_a_logout_for_a_session_nobody_has_is_accepted_and_ends_nothing(house) -> None:
    app, provider = house
    client = browser(app)
    with_sid(provider, "session-one")
    sign_in(client, provider)
    assert provider_says(app, provider.logout_token(sid="some-other-session")).status_code == 200
    assert me(client)["id"] == "alex"


def test_the_ended_session_stays_ended_after_a_restart(tmp_path) -> None:
    app, provider = make_app(tmp_path)
    ended, kept = browser(app), browser(app)
    with_sid(provider, "session-one")
    sign_in(ended, provider)
    with_sid(provider, "session-two")
    sign_in(kept, provider)
    assert provider_says(app, provider.logout_token(sid="session-one")).status_code == 200

    again = create_app(Settings(data_dir=tmp_path / "data"))
    cookie_name = again.state.ctx.settings.session_cookie_name
    for old, expected in ((ended, None), (kept, "alex")):
        restarted = browser(again)
        restarted.cookies.set(cookie_name, old.cookies.get(cookie_name))
        user = me(restarted)
        assert (user and user["id"]) == expected


# --- in: the provider ends a person's sessions ----------------------------------------


def test_a_logout_token_with_only_a_sub_ends_every_session_of_that_person(house) -> None:
    app, provider = house
    one, two, local = browser(app), browser(app), browser(app)
    with_sid(provider, "session-one")
    sign_in(one, provider)
    provider.claims.pop("sid")
    sign_in(two, provider)  # a provider that sends no sid at all
    password_login(local, OWNER, OWNER_PASSWORD)

    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 200

    assert me(one) is None and me(two) is None
    assert me(local)["id"] == OWNER
    # They can sign in again afterwards (cookie timestamps are whole seconds).
    time.sleep(1.1)
    back = browser(app)
    sign_in(back, provider)
    assert me(back)["id"] == "alex"


def test_a_session_from_before_the_update_ends_for_an_account_with_no_password(house) -> None:
    app, provider = house
    ctx = app.state.ctx
    sign_in(browser(app), provider)
    user = ctx.users.get("alex")
    # The cookie an older build minted for a provider sign-in: no provider identity in it.
    old = browser(app)
    old.cookies.set(
        ctx.settings.session_cookie_name, ctx.sessions.issue(user.id, user.token_version)
    )
    assert me(old)["id"] == "alex"

    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 200
    assert me(old) is None


def test_the_provider_cannot_end_a_password_session(tmp_path) -> None:
    # Sam has a Homeframe password and is linked to the provider by email.
    app, provider = make_app(
        tmp_path, email_links=[EmailLink(email="alex@example.test", user_id=SAM)]
    )
    by_provider, by_password = browser(app), browser(app)
    sign_in(by_provider, provider)
    assert me(by_provider)["id"] == SAM
    password_login(by_password, SAM, SAM_PASSWORD)

    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 200

    assert me(by_provider) is None
    assert me(by_password)["id"] == SAM


def test_a_logout_for_somebody_else_ends_nothing_here(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    assert provider_says(app, provider.logout_token(sub="sub-somebody-else")).status_code == 200
    assert me(client)["id"] == "alex"


# --- in: what is refused ----------------------------------------------------------------

OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EVENT = oidc.BACKCHANNEL_EVENT


def _with(**overrides: Any):
    return lambda p: p.logout_token(sub="sub-alex-0001", **overrides)


def _signed(sign: Any):
    return lambda p: p.logout_token(sub="sub-alex-0001", sign=sign(p))


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(_with(iss="https://evil.example.test"), id="another-issuer"),
        pytest.param(_with(aud="some-other-app"), id="another-audience"),
        pytest.param(_with(aud=[CLIENT_ID, "x"], azp="some-other-app"), id="another-azp"),
        pytest.param(_with(exp=int(time.time()) - 600), id="expired"),
        pytest.param(_with(iat=int(time.time()) - 3600, exp=None), id="old-and-no-exp"),
        pytest.param(
            _with(iat=int(time.time()) - 3600, exp=int(time.time()) + 86400),
            id="old-with-a-long-exp",
        ),
        pytest.param(_with(iat=int(time.time()) + 3600, exp=None), id="from-the-future"),
        pytest.param(_with(iat=None), id="no-iat"),
        pytest.param(_with(nonce="n" * 32), id="carries-a-nonce"),
        pytest.param(_with(events=None), id="no-events"),
        pytest.param(_with(events={"https://example.test/another-event": {}}), id="another-event"),
        pytest.param(_with(events={EVENT: "yes"}), id="event-is-not-an-object"),
        pytest.param(_with(events=[EVENT]), id="events-is-a-list"),
        pytest.param(_with(jti=None), id="no-jti"),
        pytest.param(_with(jti=""), id="empty-jti"),
        pytest.param(lambda p: p.logout_token(), id="neither-sid-nor-sub"),
        pytest.param(lambda p: p.logout_token(sub=""), id="empty-sub"),
        pytest.param(lambda p: p.logout_token(sub="sub-alex-0001", sid=7), id="sid-is-a-number"),
        pytest.param(_signed(lambda p: unsigned), id="alg-none"),
        pytest.param(
            _signed(lambda p: lambda claims: hs256(claims, CLIENT_SECRET.encode(), p.kid)),
            id="hs256-with-the-client-secret",
        ),
        pytest.param(
            _signed(lambda p: lambda claims: hs256(claims, p.public_pem(), p.kid)),
            id="hs256-with-the-public-key",
        ),
        pytest.param(
            _signed(lambda p: lambda claims: jwt.encode(
                claims, OTHER_KEY, algorithm="RS256", headers={"kid": p.kid})),
            id="another-key-under-the-published-kid",
        ),
        pytest.param(
            _signed(lambda p: lambda claims: jwt.encode(
                claims, OTHER_KEY, algorithm="RS256", headers={"kid": "key-from-another-jwks"})),
            id="a-key-from-another-jwks",
        ),
        pytest.param(
            _signed(lambda p: lambda claims: jwt.encode(
                claims, p.key, algorithm="PS256", headers={"kid": p.kid})),
            id="an-algorithm-the-key-is-not-published-for",
        ),
        pytest.param(lambda p: "not-a-token", id="not-a-jwt"),
        pytest.param(lambda p: "", id="empty"),
    ],
)
def test_a_logout_token_that_is_not_right_ends_nothing(house, forge) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)

    response = provider_says(app, forge(provider))

    assert response.status_code == 400, response.text
    # The caller learns nothing about which check failed.
    assert response.json() == {"error": "invalid_request"}
    assert me(client)["id"] == "alex"
    assert app.state.ctx.users.get("alex").token_version == 1


def test_an_id_token_is_not_a_logout_token(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    # A real, freshly signed ID token for the same person and client, with the
    # events claim added for good measure: its nonce gives it away.
    provider.claims["events"] = {EVENT: {}}
    provider.claims["jti"] = "an-id-tokens-jti"
    id_token = provider.id_token(provider.person, "n" * 43)
    assert provider_says(app, id_token).status_code == 400
    assert me(client)["id"] == "alex"


def test_a_logout_token_works_once(house) -> None:
    app, provider = house
    with_sid(provider, "session-one")
    sign_in(browser(app), provider)
    token = provider.logout_token(sub="sub-alex-0001")

    assert provider_says(app, token).status_code == 200
    time.sleep(1.1)
    back = browser(app)
    sign_in(back, provider)
    # The same token again, captured off the wire, must not sign them out again.
    assert provider_says(app, token).status_code == 400
    assert me(back)["id"] == "alex"


def test_a_used_token_is_remembered_across_a_restart(tmp_path) -> None:
    app, provider = make_app(tmp_path)
    token = provider.logout_token(sub="sub-alex-0001")
    assert provider_says(app, token).status_code == 200

    again = create_app(Settings(data_dir=tmp_path / "data"))
    again.state.ctx.oidc_client.transport = provider.transport
    assert provider_says(again, token).status_code == 400


def test_a_refused_token_does_not_use_up_its_jti(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    forged = provider.logout_token(
        sub="sub-alex-0001", jti="one-id",
        sign=lambda claims: jwt.encode(claims, OTHER_KEY, algorithm="RS256",
                                       headers={"kid": provider.kid}),
    )
    assert provider_says(app, forged).status_code == 400
    # The provider's own token with that id still works afterwards.
    assert provider_says(
        app, provider.logout_token(sub="sub-alex-0001", jti="one-id")
    ).status_code == 200
    assert me(client) is None


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({}, id="no-token"),
        pytest.param({"token": "x"}, id="another-field"),
    ],
)
def test_a_request_without_one_logout_token_is_refused(house, body) -> None:
    app, _provider = house
    assert browser(app).post(oidc.BACKCHANNEL_PATH, data=body).status_code == 400


def test_two_logout_tokens_in_one_request_are_refused(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    token = provider.logout_token(sub="sub-alex-0001")
    response = browser(app).post(
        oidc.BACKCHANNEL_PATH,
        content=f"logout_token={token}&logout_token={token}",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 400
    assert me(client)["id"] == "alex"


def test_an_oversized_request_is_refused_unread(house) -> None:
    app, _provider = house
    response = browser(app).post(oidc.BACKCHANNEL_PATH, data={"logout_token": "a" * 40_000})
    assert response.status_code == 413


def test_it_is_only_there_while_sign_in_with_a_provider_is_on(tmp_path) -> None:
    app, provider = make_app(tmp_path, backchannel_logout=False)
    client = browser(app)
    sign_in(client, provider)
    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 404
    assert me(client)["id"] == "alex"

    ctx = app.state.ctx
    ctx.oidc.save(ctx.oidc.get().model_copy(update={"enabled": False, "backchannel_logout": True}))
    assert provider_says(app, provider.logout_token(sub="sub-alex-0001")).status_code == 404


def test_an_install_without_a_provider_answers_404(tmp_path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    app = create_app(Settings(data_dir=data))
    response = browser(app).post(oidc.BACKCHANNEL_PATH, data={"logout_token": "a.b.c"})
    assert response.status_code == 404


def test_a_provider_that_cannot_be_reached_is_asked_to_try_again(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    token = provider.logout_token(sub="sub-alex-0001")
    app.state.ctx.oidc_client.forget()
    provider.down = True
    assert provider_says(app, token).status_code == 503
    assert me(client)["id"] == "alex"
    # And when it is back, the same token still works: it was never used.
    provider.down = False
    assert provider_says(app, token).status_code == 200


def strict_house(tmp_path: Path) -> tuple[FastAPI, FakeProvider]:
    """The house with a sign-in limiter of three tries a minute."""
    app, provider = make_app(tmp_path)
    app.state.ctx.login_limiter = RateLimiter(max_events=3, window_seconds=60.0)
    return app, provider


def test_junk_is_rate_limited_and_does_not_hammer_the_provider(tmp_path) -> None:
    app, provider = strict_house(tmp_path)
    sender = browser(app)
    forged = jwt.encode(
        {"iss": ISSUER, "aud": CLIENT_ID, "iat": int(time.time()), "jti": "x", "sub": "s",
         "events": {EVENT: {}}},
        OTHER_KEY, algorithm="RS256", headers={"kid": "a-key-nobody-publishes"},
    )
    answers = [
        sender.post(oidc.BACKCHANNEL_PATH, data={"logout_token": forged}).status_code
        for _ in range(6)
    ]
    assert answers[:3] == [400, 400, 400]
    assert answers[3:] == [429, 429, 429]
    # An unknown key id refetches the provider's keys at most once a minute.
    assert provider.jwks_requests <= 2


def test_a_run_of_honest_logouts_is_not_rate_limited(tmp_path) -> None:
    app, provider = strict_house(tmp_path)
    sender = browser(app)
    for n in range(8):
        token = provider.logout_token(sid=f"session-{n}")
        assert sender.post(oidc.BACKCHANNEL_PATH, data={"logout_token": token}).status_code == 200


def test_no_csrf_token_or_session_is_needed_and_a_browser_gets_nothing_from_it(house) -> None:
    app, provider = house
    client = browser(app)
    sign_in(client, provider)
    # Posted by the signed-in browser itself, cookies and all: still only the
    # token counts, and this one is not the provider's.
    response = client.post(oidc.BACKCHANNEL_PATH, data={"logout_token": "a.b.c"})
    assert response.status_code == 400
    assert me(client)["id"] == "alex"


def test_tokens_are_never_logged_or_audited(house, monkeypatch) -> None:
    app, provider = house
    api_log, session_log = RecordingLog(), RecordingLog()
    monkeypatch.setattr("homeframe.api.oidc.log", api_log)
    monkeypatch.setattr("homeframe.auth.sessions.log", session_log)
    client = browser(app)
    with_sid(provider, "session-one")
    sign_in(client, provider)
    good = provider.logout_token(sub="sub-alex-0001", sid="session-one", jti="jti-kept-private")
    bad = provider.logout_token(sub="sub-alex-0001", aud="some-other-app")

    assert provider_says(app, bad).status_code == 400
    assert provider_says(app, good).status_code == 200
    assert me(client) is None

    written = repr(api_log.lines) + repr(session_log.lines)
    audit_dir = app.state.ctx.settings.data_dir
    on_disk = "".join(
        path.read_text(errors="ignore") for path in audit_dir.rglob("*") if path.is_file()
    )
    for secret in (good, bad, good.split(".")[2], bad.split(".")[1], "jti-kept-private"):
        assert secret not in written
        assert secret not in on_disk
    assert [event for _level, event, _kw in api_log.lines if event.startswith("oidc_logout")] == [
        "oidc_logout_refused", "oidc_logout",
    ]
    assert session_log.lines[-1][1] == "session_ended_by_provider"


# --- the memory behind it ---------------------------------------------------------------


def test_what_was_ended_is_forgotten_once_no_cookie_could_still_match(tmp_path) -> None:
    from homeframe.storage.json_store import JsonStore

    collection = JsonStore(tmp_path / "store").collection("oidc_logout")
    store = OidcLogoutStore(collection, session_max_age_seconds=60)
    store.end_session(ISSUER, "session-one")
    store.end_subject(ALEX)
    assert store.first_use(ISSUER, "jti-1", time.time() + 30) is True
    assert store.first_use(ISSUER, "jti-1", time.time() + 30) is False
    assert store.first_use("https://other.example.test", "jti-1", time.time() + 30) is True

    reloaded = OidcLogoutStore(collection, session_max_age_seconds=60)
    now = time.time()
    assert reloaded.ended(ALEX, "session-one", now + 10) is True      # by sid
    assert reloaded.ended(ALEX, None, now - 10) is True               # by sub, signed before
    assert reloaded.ended(ALEX, None, now + 10) is False              # signed after
    assert reloaded.ended(f"{ISSUER} sub-other", None, now - 10) is False
    assert reloaded.ended("https://other.example.test sub-x", "session-one", now + 10) is False

    reloaded._prune(now + 60 + 3600 + 1)
    assert reloaded.ended(ALEX, "session-one", now - 10) is False
    assert reloaded.first_use(ISSUER, "jti-1", now + 30) is True


def test_a_proxy_session_and_a_password_session_carry_no_provider_identity(house) -> None:
    app, _provider = house
    sessions = app.state.ctx.sessions
    plain = sessions.verify(sessions.issue("owner", 0))
    assert plain is not None and plain.oidc is None and plain.oidc_sid is None
    marked = sessions.verify(sessions.issue("alex", 0, oidc=ALEX, oidc_sid="session-one"))
    assert (marked.oidc, marked.oidc_sid) == (ALEX, "session-one")
    proxied = sessions.verify(sessions.issue("alex", 0, sso="alex", oidc=ALEX))
    assert proxied is not None and proxied.sso == "alex" and proxied.oidc is None


def test_a_person_with_two_people_at_the_provider_is_not_confused(house) -> None:
    app, provider = house
    alex, robin = browser(app), browser(app)
    sign_in(alex, provider)
    provider.person = Person(sub="sub-robin-0002", preferred_username="robin", name="Robin",
                             email="robin@example.test")
    sign_in(robin, provider)
    assert provider_says(app, provider.logout_token(sub="sub-robin-0002")).status_code == 200
    assert me(alex)["id"] == "alex"
    assert me(robin) is None
