"""`/panel` — the server decides what a screen shows, not the screen.

A kiosk URL naming a dashboard puts the decision on the device. Reassigning from
the admin works while the panel is up, but the URL the browser boots to is on
disk, so a reboot returns it to whatever was written months ago. On this house
`~/.xinitrc` held `/dashboards/desk` and the only durable way to change it was an
SSH session — exactly the "run around and update every endpoint" this is meant to
end. See ENDPOINT-CONTRACT.md.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


def board(dashboard_id: str) -> dict:
    return window_board(dashboard_id)


@pytest.fixture
def panel(admin_client: AdminClient):
    for name in ("kitchen", "bedroom"):
        admin_client.put(f"/api/dashboards/{name}", json=board(name))
        admin_client.post(f"/api/dashboards/{name}/publish")
    created = admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text
    return admin_client, created.json()["token"]


def test_it_sends_the_panel_to_its_assigned_dashboard(panel) -> None:
    client, token = panel

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboards/kitchen"


def test_reassigning_changes_where_it_sends_them(panel) -> None:
    """The assertion the whole route exists for: no device is touched."""
    client, token = panel
    client.patch("/api/panels/wall", json={"dashboard_id": "bedroom"})

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.headers["location"] == "/dashboards/bedroom"


def test_it_is_never_cached(panel) -> None:
    """The answer changes when the assignment does, so a cached redirect would
    reintroduce the very staleness this removes."""
    client, token = panel

    response = client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert "no-store" in response.headers.get("cache-control", "")


def test_a_first_boot_token_is_carried_through(panel) -> None:
    """The kiosk URL carries the token once, before the cookie exists. Dropping it
    would send a fresh panel to a 401 on its own first frame."""
    client, token = panel

    response = client.raw.get(
        f"/panel?token={token}", follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/dashboards/kitchen?token=")


@pytest.mark.adversarial
def test_no_token_is_refused_rather_than_guessed(panel) -> None:
    client, _token = panel

    assert client.raw.get("/panel", follow_redirects=False).status_code == 401


def test_an_anonymous_browser_is_sent_to_sign_in_instead(panel) -> None:
    """`/panel` is the URL a phone bookmarks. An anonymous browser was handed
    `{"detail": "A panel device token is required"}` as a page — a dead end
    with no form on it. Same repair `/admin` got: browsers to the form, and
    back through the signed-in rung afterwards."""
    client, _token = panel

    with without_session(client) as anon:
        response = anon.get(
            "/panel", headers={"Accept": "text/html"}, follow_redirects=False
        )

    assert response.status_code == 307
    assert response.headers["location"] == "/login?next=/panel"
    assert "no-store" in response.headers.get("cache-control", "")


@pytest.mark.adversarial
def test_an_api_client_keeps_its_401(panel) -> None:
    # Redirecting XHR would hand an HTML page to code expecting JSON.
    client, _token = panel

    with without_session(client) as anon:
        response = anon.get(
            "/panel", headers={"Accept": "application/json"}, follow_redirects=False
        )

    assert response.status_code == 401


@pytest.mark.adversarial
def test_a_signed_in_browser_with_no_board_is_not_bounced_to_login(panel) -> None:
    """`/login` sends signed-in callers straight on to `next`. Redirecting a
    session that /panel itself refuses would ping-pong the browser between the
    two routes forever — the refusal has to stay a refusal."""
    client, _token = panel

    response = client.raw.get(
        "/panel", headers={"Accept": "text/html"}, follow_redirects=False
    )

    assert response.status_code == 401


@pytest.mark.adversarial
def test_a_panel_with_nothing_assigned_is_told_what_to_do(
    admin_client: AdminClient,
) -> None:
    """Not a 500, and not a blank screen. A panel nobody has assigned is a setup
    step somebody has not finished, and the message should say which."""
    created = admin_client.post("/api/panels", json={"id": "spare", "name": "Spare"})
    token = created.json()["token"]

    response = admin_client.raw.get(
        "/panel", headers={"X-Panel-Token": token}, follow_redirects=False
    )

    assert response.status_code == 409
    assert "pick one for it, or for its room" in response.json()["detail"]


def _spare(admin_client: AdminClient, name: str = "Spare") -> str:
    created = admin_client.post("/api/panels", json={"id": "spare", "name": name})
    assert created.status_code == 201, created.text
    return created.json()["token"]


def test_a_screen_with_no_board_shows_a_page_that_says_where_to_pick_one(
    admin_client: AdminClient,
) -> None:
    """The glass is a browser: it is shown a designed page, never the JSON."""
    token = _spare(admin_client, "Hall <tablet>")

    response = admin_client.raw.get(
        f"/panel?token={token}", headers={"Accept": "text/html"}, follow_redirects=False
    )

    assert response.status_code == 409
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    body = response.text
    assert "This screen doesn’t have a board yet." in body
    assert "Pick one in the admin: <strong>Screens → Hall &lt;tablet&gt;</strong>" in body
    assert '"detail"' not in body
    # Looks again at the same address, so the token of a first boot is kept.
    assert '<meta http-equiv="refresh" content="30">' in body
    assert "/pages/no-board.css" in body
    # The house's face and accent: the default face, the default accents.
    assert 'data-face="artifact"' in body
    assert "--hd-accent-day: #c97a10; --hd-accent-dark: #eda63f" in body


def test_the_no_board_page_wears_the_house_s_face(admin_client: AdminClient) -> None:
    look = admin_client.get("/api/appearance").json()
    look.update(face="bloom", accent_dark="#ee95d1")
    saved = admin_client.put("/api/appearance", json=look)
    assert saved.status_code == 200, saved.text
    token = _spare(admin_client)

    body = admin_client.raw.get(
        "/panel", headers={"X-Panel-Token": token, "Accept": "text/html"},
        follow_redirects=False,
    ).text

    assert 'data-face="bloom"' in body
    assert "--hd-accent-dark: #ee95d1" in body


def test_the_no_board_page_s_stylesheet_is_served(admin_client: AdminClient) -> None:
    css = admin_client.raw.get("/pages/no-board.css")
    assert css.status_code == 200
    assert ":root[data-face='bloom']" in css.text
