"""The runtime shell refused: a browser is sent to sign in, a screen is told
(api/runtime.py `_signed_out_page`). Not gated on the bundle: the refusal comes
before the shell is read."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_a_browser_without_a_session_is_sent_to_sign_in_not_shown_json(app) -> None:
    """A phone whose session lapsed reloads onto the board: it goes through the
    sign-in and back. A screen whose device token was refused gets a page that
    says so. An API client keeps its 401 (UI sign-off)."""
    with TestClient(app) as anon:
        page = anon.get(
            "/dashboards/kitchen", headers={"Accept": "text/html"}, follow_redirects=False
        )
        assert page.status_code == 307
        assert page.headers["location"] == "/login?next=/dashboards/kitchen"
        assert page.headers["cache-control"] == "no-store"
        screen = anon.get("/dashboards/kitchen?token=revoked", headers={"Accept": "text/html"},
                          follow_redirects=False)
        assert screen.status_code == 401
        assert "not signed in" in screen.text
        assert "detail" not in screen.text
        api = anon.get("/dashboards/kitchen", headers={"Accept": "application/json"})
        assert api.status_code == 401
