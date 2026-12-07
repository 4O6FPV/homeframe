"""Admin auth — FR-SEC-1 and the M0 gate "auth blocks unauthenticated; CSRF enforced".

Also covers the M0 adversarial categories: auth bypass (no/forged/expired/revoked
session), CSRF omission, and user enumeration.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.auth.deps import require_admin
from homeframe.core.settings import Settings

USERNAME = "admin"
PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    application = create_app(Settings(data_dir=tmp_path))
    # A protected endpoint standing in for every admin API.
    application.get("/api/_protected")(lambda _u=Depends(require_admin): {"ok": True})
    application.post("/api/_mutate")(lambda _u=Depends(require_admin): {"ok": True})
    application.state.ctx.users.create(USERNAME, "Admin", PASSWORD)
    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def login(client: TestClient) -> str:
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def csrf_headers(client: TestClient) -> dict[str, str]:
    """The double-submit header every mutating endpoint requires."""
    return {"X-CSRF-Token": client.cookies.get("hadash_csrf", "")}


# --- happy path ------------------------------------------------------------


def test_login_sets_cookies_and_returns_user(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {
        "id": USERNAME,
        "name": "Admin",
        "role": "admin",
        "must_change_password": False,
        # Absent until #75 linked accounts to people and entry boards; the
        # wizard's admin has neither.
        "person_entity_id": None,
        "dashboard_id": None,
        "away_dashboard_id": None,
        "locale": None,
        # How the account signs in (#140): the wizard's admin has a password
        # and no identity provider.
        "has_password": True,
        "oidc_linked": False,
        "oidc_profile": None,
    }
    assert client.cookies.get("hadash_session")
    assert client.cookies.get(CSRF_COOKIE_NAME)


def test_session_cookie_is_httponly_and_lax(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    session_cookie = next(
        h for h in response.headers.get_list("set-cookie") if h.startswith("hadash_session=")
    )
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie.replace("samesite", "SameSite")

    csrf_cookie = next(
        h for h in response.headers.get_list("set-cookie") if h.startswith(CSRF_COOKIE_NAME)
    )
    # Must be readable by the SPA — that is the double-submit design.
    assert "HttpOnly" not in csrf_cookie


def test_me_and_protected_route_after_login(client: TestClient) -> None:
    login(client)
    assert client.get("/api/auth/me").json()["user"]["id"] == USERNAME
    assert client.get("/api/_protected").status_code == 200


def test_mutation_succeeds_with_csrf_header(client: TestClient) -> None:
    csrf = login(client)
    response = client.post("/api/_mutate", headers={CSRF_HEADER_NAME: csrf})
    assert response.status_code == 200


def test_logout_clears_session(client: TestClient) -> None:
    csrf = login(client)
    assert client.post("/api/auth/logout", headers={CSRF_HEADER_NAME: csrf}).status_code == 200
    assert client.get("/api/auth/me").status_code == 401


# --- auth bypass ---------------------------------------------


@pytest.mark.adversarial
def test_unauthenticated_access_denied(client: TestClient) -> None:
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_forged_session_cookie_rejected(client: TestClient) -> None:
    client.cookies.set("hadash_session", "forged.cookie.value")
    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_session_signed_with_another_key_rejected(client: TestClient, tmp_path: Path) -> None:
    """A cookie minted by a different install must not authenticate here."""
    other = create_app(Settings(data_dir=tmp_path / "other"))
    other.state.ctx.users.create(USERNAME, "Admin", PASSWORD)
    other_client = TestClient(other)
    other_client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    stolen = other_client.cookies.get("hadash_session")

    client.cookies.set("hadash_session", stolen)
    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_revoked_session_rejected(client: TestClient, app: FastAPI) -> None:
    """logout-everywhere / password change must kill outstanding cookies."""
    login(client)
    assert client.get("/api/_protected").status_code == 200

    user = app.state.ctx.users.get(USERNAME)
    app.state.ctx.users.revoke_sessions(user)

    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_password_change_revokes_sessions(client: TestClient, app: FastAPI) -> None:
    login(client)
    user = app.state.ctx.users.get(USERNAME)
    app.state.ctx.users.set_password(user, "a-brand-new-password-9")
    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_deleted_user_session_rejected(client: TestClient, app: FastAPI) -> None:
    login(client)
    app.state.ctx.store.collection("users").delete(USERNAME)
    assert client.get("/api/_protected").status_code == 401


@pytest.mark.adversarial
def test_expired_session_rejected(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path, session_max_age_seconds=1))
    app.get("/api/_protected")(lambda _u=Depends(require_admin): {"ok": True})
    app.state.ctx.users.create(USERNAME, "Admin", PASSWORD)
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})

    # Verify against a clock past the max_age rather than sleeping.
    import time as _time

    session_cookie = client.cookies.get("hadash_session")
    real_time = _time.time
    try:
        _time.time = lambda: real_time() + 10  # type: ignore[assignment]
        assert app.state.ctx.sessions.verify(session_cookie) is None
    finally:
        _time.time = real_time  # type: ignore[assignment]


# --- CSRF -----------------------------------------------------


@pytest.mark.adversarial
def test_mutation_without_csrf_header_denied(client: TestClient) -> None:
    login(client)
    assert client.post("/api/_mutate").status_code == 403


@pytest.mark.adversarial
def test_mutation_with_wrong_csrf_header_denied(client: TestClient) -> None:
    login(client)
    response = client.post("/api/_mutate", headers={CSRF_HEADER_NAME: "not-the-token"})
    assert response.status_code == 403


@pytest.mark.adversarial
def test_csrf_header_without_cookie_denied(client: TestClient) -> None:
    """An attacker who guesses a token but has no cookie must still fail."""
    login(client)
    client.cookies.delete(CSRF_COOKIE_NAME)
    assert client.post("/api/_mutate", headers={CSRF_HEADER_NAME: "x"}).status_code == 403


@pytest.mark.adversarial
def test_logout_requires_csrf(client: TestClient) -> None:
    login(client)
    assert client.post("/api/auth/logout").status_code == 403


def test_safe_methods_exempt_from_csrf(client: TestClient) -> None:
    login(client)
    assert client.get("/api/_protected").status_code == 200


# --- credential handling ---------------------------------------------------


@pytest.mark.adversarial
def test_wrong_password_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login", json={"username": USERNAME, "password": "wrong"}
    )
    assert response.status_code == 401


@pytest.mark.adversarial
def test_no_user_enumeration(client: TestClient) -> None:
    """Unknown user and wrong password must be indistinguishable."""
    unknown = client.post(
        "/api/auth/login", json={"username": "nobody", "password": "wrong"}
    )
    wrong = client.post("/api/auth/login", json={"username": USERNAME, "password": "wrong"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]


@pytest.mark.adversarial
def test_password_hash_never_in_any_response(client: TestClient, app: FastAPI) -> None:
    login(client)
    stored = app.state.ctx.users.get(USERNAME)
    for response in (client.get("/api/auth/me"), client.get("/api/_protected")):
        assert stored.password_hash not in response.text
        # Deliberately not a bare substring check any more: `public()` carries
        # `must_change_password`, a boolean that says nothing secret, and a
        # canary that cannot tell it from a leaked credential is a canary
        # somebody will eventually delete. What must never appear is a
        # *value* — a hash, or a key holding one.
        assert "$argon2" not in response.text
        assert '"password"' not in response.text.lower()
        assert "password_hash" not in response.text.lower()


@pytest.mark.adversarial
def test_login_is_rate_limited(client: TestClient) -> None:
    """FR-SEC-7: exceeding the limit returns 429."""
    codes = [
        client.post(
            "/api/auth/login", json={"username": USERNAME, "password": "wrong"}
        ).status_code
        for _ in range(12)
    ]
    assert 429 in codes
    assert codes.count(401) == 10  # limiter allows exactly max_events through


# --- changing your own password --------------------------------------------


NEW_PASSWORD = "a-much-longer-one-thanks"


def test_a_password_can_be_changed(client: TestClient) -> None:
    login(client)
    response = client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf_headers(client),
    )
    assert response.status_code == 200, response.text

    # The old one stops working and the new one starts.
    client.cookies.clear()
    assert client.post(
        "/api/auth/login", json={"username": USERNAME, "password": PASSWORD}
    ).status_code == 401
    assert client.post(
        "/api/auth/login", json={"username": USERNAME, "password": NEW_PASSWORD}
    ).status_code == 200


def test_the_current_password_is_required_even_when_logged_in(client: TestClient) -> None:
    """A live session is not proof of identity at the keyboard.

    It is proof that a browser somewhere holds a cookie — and a panel left
    logged in on a wall is exactly the browser in question. Without this,
    walking up to an unattended admin screen is enough to take the account.
    """
    login(client)
    response = client.post(
        "/api/auth/password",
        json={"current_password": "not-it-at-all", "new_password": NEW_PASSWORD},
        headers=csrf_headers(client),
    )
    assert response.status_code == 403


def test_the_new_password_has_to_be_long_enough(client: TestClient) -> None:
    # This guards a house: the locks, the garage door and every camera in it.
    login(client)
    assert client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "short"},
        headers=csrf_headers(client),
    ).status_code == 422


def test_changing_it_to_itself_is_refused(client: TestClient) -> None:
    # Otherwise "you must change your password" is satisfied by not doing so.
    login(client)
    assert client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": PASSWORD},
        headers=csrf_headers(client),
    ).status_code == 422


def test_changing_it_logs_out_everyone_else_but_not_you(client: TestClient, app) -> None:
    """The point of revoking on a password change.

    Somebody changing their password is usually acting on a suspicion, and
    leaving the old cookies valid makes it a gesture — the session that
    worried them keeps working. But logging *themselves* out at the same
    moment is the kind of thing that makes people avoid doing it at all.
    """
    login(client)
    other = TestClient(app)
    login(other)

    response = client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf_headers(client),
    )
    assert response.status_code == 200

    assert client.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401


def test_the_username_can_change_at_the_same_time(client: TestClient) -> None:
    # Renaming and re-passwording are one errand on a first login; two round
    # trips is two chances to be interrupted halfway.
    login(client)
    response = client.post(
        "/api/auth/password",
        json={
            "current_password": PASSWORD,
            "new_password": NEW_PASSWORD,
            "new_username": "alex",
        },
        headers=csrf_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] == "alex"

    client.cookies.clear()
    assert client.post(
        "/api/auth/login", json={"username": "alex", "password": NEW_PASSWORD}
    ).status_code == 200
    # The old account must not still be there to log into.
    assert client.post(
        "/api/auth/login", json={"username": USERNAME, "password": NEW_PASSWORD}
    ).status_code == 401


def test_changing_it_needs_a_session(client: TestClient) -> None:
    assert client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    ).status_code in (401, 403)


# --- the sign-in page -------------------------------------------------------


HTML = {"Accept": "text/html,application/xhtml+xml"}


def test_a_browser_at_the_admin_is_sent_to_a_form(client: TestClient) -> None:
    """There was no form. `/admin` answered a browser with
    `{"detail": "Authentication required"}` and the bundle's own notice said
    "sign in, then reload" — pointing at something that did not exist. The API
    had `/api/auth/login` from the first commit and nothing ever called it, so
    the only way into a configured instance was curl."""
    response = client.get("/admin", headers=HTML, follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"].startswith("/login")


def test_an_api_client_still_gets_its_401(client: TestClient) -> None:
    # Redirecting XHR would turn every expired session into an HTML page
    # arriving where JSON was expected.
    response = client.get("/admin", headers={"Accept": "application/json"},
                          follow_redirects=False)
    assert response.status_code == 401


def test_the_form_is_served_and_posts_to_the_login_api(client: TestClient) -> None:
    body = client.get("/login").text
    assert "<form" in body
    assert "/api/auth/login" in client.get("/pages/login.js").text
    # It must work with no admin bundle built — that is exactly the state
    # somebody is in when a first install has gone wrong.
    assert "admin-assets" not in body


def test_the_form_says_how_to_recover(client: TestClient) -> None:
    # The likeliest reason somebody is staring at this page.
    assert "adminctl reset" in client.get("/login").text


def test_the_page_cannot_be_turned_into_an_open_redirect(client: TestClient) -> None:
    # `next` is attacker-supplied. A bare assign() would make this "sign in
    # here, land on somebody else's site", which is the classic phish.
    assert client.get("/login?next=https://evil.example/").status_code == 200
    script = client.get("/pages/login.js").text
    # Resolved as the browser will and kept only on this origin; the cases
    # (`//`, `/\\`, `/<tab>/`, `javascript:`) run in frontend/src/core/login-page.test.js.
    assert "url.origin === location.origin" in script
    assert "location.assign(location.origin + landing(" in script


def test_someone_already_signed_in_is_not_shown_the_form(client: TestClient) -> None:
    login(client)
    response = client.get("/login", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/admin"


VIEWER = "sam"
VIEWER_PASSWORD = "a-viewer-password-long-enough"


def viewer_login(client: TestClient, app: FastAPI) -> None:
    app.state.ctx.users.create(VIEWER, "Sam", VIEWER_PASSWORD, role="viewer")
    response = client.post(
        "/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD}
    )
    assert response.status_code == 200


def test_a_signed_in_viewer_lands_on_their_board_not_the_builder(
    client: TestClient, app: FastAPI
) -> None:
    """With no explicit `next`, the role decides. The default used to be
    /admin for everyone, which handed a viewer signing in the obvious way a
    raw 403 — the wrong door, discovered after the key turned."""
    viewer_login(client, app)
    response = client.get("/login", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/panel"


def test_an_explicit_next_still_wins_for_a_viewer(
    client: TestClient, app: FastAPI
) -> None:
    viewer_login(client, app)
    response = client.get("/login?next=/dashboards/phone", follow_redirects=False)
    assert response.headers["location"] == "/dashboards/phone"


@pytest.mark.adversarial
def test_a_viewer_next_cannot_leave_the_origin_either(
    client: TestClient, app: FastAPI
) -> None:
    # The role fallback must not weaken the open-redirect guard.
    viewer_login(client, app)
    response = client.get("/login?next=//evil.example/", follow_redirects=False)
    assert response.headers["location"] == "/panel"


def test_the_form_itself_routes_by_role_when_next_is_absent(
    client: TestClient,
) -> None:
    # The same rule, client-side, for the fresh sign-in the page exists for.
    script = client.get("/pages/login.js").text
    assert "'/panel'" in script
    assert "user.role === 'admin'" in script


def test_the_form_is_fit_for_a_phone(client: TestClient) -> None:
    """It fronts phones now: sub-16px inputs make iOS Safari zoom on focus and
    never zoom back, 44px is the touch floor, and the wording must not claim
    the page belongs to the builder alone."""
    body = client.get("/login").text
    style = client.get("/pages/auth.css").text
    assert "font-size: 16px" in style
    assert "min-height: 44px" in style
    assert "viewport-fit=cover" in body
    assert "builder" not in body.lower()


def test_the_login_page_is_never_cached(client: TestClient) -> None:
    assert client.get("/login").headers["cache-control"] == "no-store"


def test_an_issued_password_is_advertised_so_the_admin_can_insist(
    client: TestClient, app
) -> None:
    """`adminctl reset` issues a password; the admin gates on this flag.

    Without it being visible on `/me`, "you must change your password" would
    be a note in a log file — the builder would open normally and the issued
    password, which an installer typed and a terminal printed, would stay in
    use indefinitely.
    """
    user = app.state.ctx.users.get(USERNAME)
    app.state.ctx.users.set_password(user, "issued-by-somebody", must_change=True)

    client.post("/api/auth/login", json={"username": USERNAME, "password": "issued-by-somebody"})
    assert client.get("/api/auth/me").json()["user"]["must_change_password"] is True


def test_choosing_a_password_clears_the_flag(client: TestClient, app) -> None:
    # Otherwise the gate never lifts and the builder is unreachable — the
    # failure mode of a gate is that it stays shut.
    user = app.state.ctx.users.get(USERNAME)
    app.state.ctx.users.set_password(user, "issued-by-somebody", must_change=True)
    client.post("/api/auth/login", json={"username": USERNAME, "password": "issued-by-somebody"})

    response = client.post(
        "/api/auth/password",
        json={"current_password": "issued-by-somebody", "new_password": NEW_PASSWORD},
        headers=csrf_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["user"]["must_change_password"] is False
    assert client.get("/api/auth/me").json()["user"]["must_change_password"] is False
