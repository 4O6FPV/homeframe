"""QR-ready one-time invite enrollment (#75 follow-on).

The flow under test: the admin mints an invite for a user, the phone scans
the QR of the invite URL, `/enroll` greets them by name, they choose their
own password, and they land signed in. Re-minting for an existing account is
the clean password reset — the old password and every old session die, and
nothing the admin typed or a terminal printed survives.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import ADMIN_USER, AdminClient, without_session
from tests.doubles.boards import window_pages
from tests.doubles.html_scripts import scripts

VIEWER = "phone1"
VIEWER_NAME = "Sam"
ISSUED_PASSWORD = "typed-by-the-admin-1"
CHOSEN_PASSWORD = "chosen-on-the-phone-1"

DEAD_WORDS = "This invite has expired or was already used"


def create_viewer(client: AdminClient, user_id: str = VIEWER) -> None:
    response = client.post(
        "/api/users",
        json={"id": user_id, "name": VIEWER_NAME, "password": ISSUED_PASSWORD},
    )
    assert response.status_code == 201, response.text


def mint(client: AdminClient, user_id: str = VIEWER) -> tuple[str, str, dict]:
    """Mint via the API; returns (code, enroll path, full response body)."""
    response = client.post(f"/api/users/{user_id}/invite")
    assert response.status_code == 200, response.text
    body = response.json()
    parts = urlsplit(body["url"])
    code = parse_qs(parts.query)["code"][0]
    return code, f"{parts.path}?{parts.query}", body


def redeem(client: AdminClient, code: str, password: str = CHOSEN_PASSWORD):
    """POST the redeem as the phone would: no session, no CSRF header."""
    with without_session(client) as anon:
        return anon.post("/api/auth/enroll", json={"code": code, "password": password})


# --- mint --------------------------------------------------------------------


def test_mint_returns_an_absolute_url_and_expiry(admin_client: AdminClient) -> None:
    create_viewer(admin_client)
    code, _path, body = mint(admin_client)
    assert body["url"].startswith("http://testserver/enroll?code=")
    expires = datetime.fromisoformat(body["expires_at"])
    remaining = expires - datetime.now(UTC)
    assert timedelta(hours=23) < remaining <= timedelta(hours=24)
    assert len(code) >= 40  # token_urlsafe(32)


def test_mint_for_an_unknown_user_is_404(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/users/nobody/invite").status_code == 404


def test_mint_url_follows_the_requests_own_scheme_and_host(
    admin_client: AdminClient,
) -> None:
    """Minted through the TLS hostname the QR must say that hostname — a phone
    away from home can reach nothing else — and minted from the LAN it must
    say the LAN. The request's forwarded-aware base is the only honest
    source; a configured hostname would be wrong at one door or the other."""
    create_viewer(admin_client)
    raw = admin_client.raw
    csrf = {CSRF_HEADER_NAME: admin_client.csrf_token}

    # Same host, https scheme — cookies minted over http still apply.
    response = raw.post(f"https://testserver/api/users/{VIEWER}/invite", headers=csrf)
    assert response.status_code == 200, response.text
    assert response.json()["url"].startswith("https://testserver/enroll?code=")

    # The public hostname. httpx scopes cookies per host, so the admin's
    # session has to be re-stated for the new domain first.
    session = raw.cookies.get("hadash_session")
    csrf_cookie = raw.cookies.get(CSRF_COOKIE_NAME)
    for name, value in (("hadash_session", session), (CSRF_COOKIE_NAME, csrf_cookie)):
        raw.cookies.set(name, value, domain="screens.example.com")
    response = raw.post(
        f"https://screens.example.com/api/users/{VIEWER}/invite", headers=csrf
    )
    assert response.status_code == 200, response.text
    assert response.json()["url"].startswith(
        "https://screens.example.com/enroll?code="
    )


# --- the enroll page ---------------------------------------------------------


def test_the_page_greets_by_name_with_no_inline_script(
    admin_client: AdminClient,
) -> None:
    create_viewer(admin_client)
    _code, path, _body = mint(admin_client)
    with without_session(admin_client) as anon:
        response = anon.get(path)
        script = anon.get("/pages/enroll.js")
    assert response.status_code == 200
    assert "You're enrolling as" in response.text
    assert VIEWER_NAME in response.text
    assert "12 characters" in response.text
    assert response.headers["cache-control"] == "no-store"
    # The form's script is a file from this origin, which script-src 'self'
    # admits; nothing inline needs a nonce or 'unsafe-inline'.
    assert scripts(response.text) == [{"src": "/pages/enroll.js", "defer": None, "#text": ""}]
    assert script.status_code == 200 and "/api/auth/enroll" in script.text
    assert "__NAME__" not in response.text


def test_a_dead_or_absent_code_gets_one_honest_page_with_no_name(
    admin_client: AdminClient,
) -> None:
    create_viewer(admin_client)
    with without_session(admin_client) as anon:
        no_code = anon.get("/enroll")
        garbage = anon.get("/enroll?code=" + "x" * 43)
    for response in (no_code, garbage):
        assert response.status_code == 200
        assert DEAD_WORDS in response.text
        assert VIEWER_NAME not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_the_enroll_page_is_rate_limited_like_the_redeem(
    app: FastAPI, admin_client: AdminClient
) -> None:
    """The page does the same full code scan the redeem does, and it faces
    the WAN; the two share one per-IP budget so a guesser cannot use the GET
    as an unlimited oracle."""
    create_viewer(admin_client)
    limit = app.state.ctx.settings.login_max_attempts
    with without_session(admin_client) as anon:
        for _ in range(limit):
            response = anon.get("/enroll?code=" + "j" * 43)
            assert response.status_code == 200
            assert DEAD_WORDS in response.text
        throttled = anon.get("/enroll?code=" + "j" * 43)
    assert throttled.status_code == 429
    assert "retry-after" in throttled.headers
    assert DEAD_WORDS in throttled.text
    assert VIEWER_NAME not in throttled.text


# --- redeem ------------------------------------------------------------------


def test_happy_path_lands_signed_in_with_a_chosen_password(
    app: FastAPI, admin_client: AdminClient
) -> None:
    create_viewer(admin_client)
    code, _path, _body = mint(admin_client)

    with without_session(admin_client) as anon:
        response = anon.post(
            "/api/auth/enroll", json={"code": code, "password": CHOSEN_PASSWORD}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["landing"] == "/panel"
        assert body["user"]["id"] == VIEWER
        assert body["user"]["role"] == "viewer"
        # Chosen, not issued: no forced change on first sign-in.
        assert body["user"]["must_change_password"] is False
        assert body["csrf_token"]
        # The cookies minted in that response are a working session.
        me = anon.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["id"] == VIEWER

    actions = [entry["action"] for entry in app.state.ctx.audit.tail()]
    assert "user.invite" in actions
    assert "user.enroll" in actions


def test_an_invite_is_single_use(admin_client: AdminClient) -> None:
    create_viewer(admin_client)
    code, path, _body = mint(admin_client)
    assert redeem(admin_client, code).status_code == 200
    second = redeem(admin_client, code, "a-second-password-1")
    assert second.status_code == 400
    # And the page for the used code no longer names anybody.
    with without_session(admin_client) as anon:
        page = anon.get(path)
    assert DEAD_WORDS in page.text
    assert VIEWER_NAME not in page.text


def test_an_expired_invite_is_refused(app: FastAPI, admin_client: AdminClient) -> None:
    create_viewer(admin_client)
    _invite, code = app.state.ctx.invites.mint(VIEWER, ttl_seconds=0)
    assert redeem(admin_client, code).status_code == 400
    with without_session(admin_client) as anon:
        page = anon.get(f"/enroll?code={code}")
    assert DEAD_WORDS in page.text


def test_a_remint_kills_the_previous_code(admin_client: AdminClient) -> None:
    """One live code per account, ever: the QR on last week's screenshot goes
    dead the moment a fresh one is minted."""
    create_viewer(admin_client)
    old_code, _path, _body = mint(admin_client)
    new_code, _path, _body = mint(admin_client)
    assert redeem(admin_client, old_code).status_code == 400
    assert redeem(admin_client, new_code).status_code == 200


def test_a_short_password_is_refused_without_burning_the_invite(
    admin_client: AdminClient,
) -> None:
    create_viewer(admin_client)
    code, _path, _body = mint(admin_client)
    assert redeem(admin_client, code, "short").status_code == 422
    # The 422 was about the password; the code must survive to be retried.
    assert redeem(admin_client, code).status_code == 200


def test_unknown_used_and_expired_codes_are_indistinguishable(
    app: FastAPI, admin_client: AdminClient
) -> None:
    """Which of the three it was is information about who holds an invite,
    and the endpoint faces the WAN. One status, one body, all reasons."""
    create_viewer(admin_client, "phone1")
    create_viewer(admin_client, "phone2")
    used_code, _path, _body = mint(admin_client, "phone1")
    assert redeem(admin_client, used_code).status_code == 200
    _invite, expired_code = app.state.ctx.invites.mint("phone2", ttl_seconds=0)
    unknown_code = "y" * 43

    responses = [
        redeem(admin_client, code, "another-fine-password-1")
        for code in (unknown_code, used_code, expired_code)
    ]
    assert [r.status_code for r in responses] == [400, 400, 400]
    assert len({r.text for r in responses}) == 1


def test_redeem_is_rate_limited_per_ip(app: FastAPI, admin_client: AdminClient) -> None:
    limit = app.state.ctx.settings.login_max_attempts
    with without_session(admin_client) as anon:
        for _ in range(limit):
            response = anon.post(
                "/api/auth/enroll",
                json={"code": "z" * 43, "password": CHOSEN_PASSWORD},
            )
            assert response.status_code == 400
        throttled = anon.post(
            "/api/auth/enroll", json={"code": "z" * 43, "password": CHOSEN_PASSWORD}
        )
    assert throttled.status_code == 429
    assert "retry-after" in throttled.headers


# --- reset semantics ---------------------------------------------------------


def test_a_remint_for_an_existing_account_is_a_clean_reset(
    admin_client: AdminClient,
) -> None:
    """Lost-phone semantics: after enrollment the issued password is gone and
    every session that predates it is dead — only the new phone is in."""
    create_viewer(admin_client)

    with without_session(admin_client) as anon:
        login = anon.post(
            "/api/auth/login",
            json={"username": VIEWER, "password": ISSUED_PASSWORD},
        )
        assert login.status_code == 200
        assert login.json()["user"]["must_change_password"] is True
        old_session = anon.cookies.get("hadash_session")

    code, _path, _body = mint(admin_client)
    assert redeem(admin_client, code).status_code == 200

    with without_session(admin_client) as anon:
        # The pre-enrollment session cookie is revoked, not merely superseded.
        anon.cookies.set("hadash_session", old_session)
        assert anon.get("/api/auth/me").status_code == 401
        anon.cookies.delete("hadash_session")
        # The admin-typed password no longer opens the account…
        assert (
            anon.post(
                "/api/auth/login",
                json={"username": VIEWER, "password": ISSUED_PASSWORD},
            ).status_code
            == 401
        )
        # …and the chosen one does, with nothing left demanding a change.
        fresh = anon.post(
            "/api/auth/login", json={"username": VIEWER, "password": CHOSEN_PASSWORD}
        )
        assert fresh.status_code == 200
        assert fresh.json()["user"]["must_change_password"] is False


def test_the_admin_may_enroll_too_and_keeps_the_admin_role(
    admin_client: AdminClient,
) -> None:
    """Alex's phone enrolls by QR like anyone's. Redeeming never touches
    `role` — the invite grants exactly the account it names — and with no
    entry board assigned, the landing falls back to the role's desk."""
    code, _path, _body = mint(admin_client, ADMIN_USER)
    response = redeem(admin_client, code, "the-owners-new-password-1")
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == "admin"
    assert body["landing"] == "/admin"


def test_an_admin_with_an_entry_board_lands_on_the_board_not_the_builder(
    admin_client: AdminClient,
) -> None:
    """The rule that bit the owner on day one: he scanned his own QR and the
    role rule dropped his phone into the desktop builder, cooked, at 390px.
    Enrollment is a phone flow — anyone WITH a board belongs on it, admin or
    not. The builder is reached by asking for /admin."""
    admin_client.put(
        "/api/dashboards/phone",
        json={
            "id": "phone",
            "name": "Phone",
            "profile_id": "pi-15in-1080p",
            "pages": window_pages(),
        },
    )
    admin_client.post("/api/dashboards/phone/publish")
    patched = admin_client.patch(
        f"/api/users/{ADMIN_USER}", json={"dashboard_id": "phone"}
    )
    assert patched.status_code == 200, patched.text
    code, _path, _body = mint(admin_client, ADMIN_USER)
    response = redeem(admin_client, code, "the-owners-new-password-2")
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == "admin"
    assert body["landing"] == "/panel"
