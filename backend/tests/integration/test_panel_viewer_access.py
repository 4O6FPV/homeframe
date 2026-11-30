"""What a provisioned panel can reach — FR-SEC-2, FR-W-4, NFR-3.

A panel on the wall holds a device token and no session cookie. Everything its
dashboard needs over HTTP has to work with that alone, and nothing more.

This file exists because it did not: `require_viewer` documented the panel case
long before it implemented it, and every test carried an admin cookie, so a
real panel got 401 from the camera list and from every more-info dialog while
the suite stayed green.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session


@pytest.fixture
def panel_token(admin_client: AdminClient) -> str:
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen Panel"})
    return admin_client.post("/api/panels/kitchen/token").json()["token"]


def test_a_panel_can_list_cameras(admin_client, panel_token) -> None:
    """The Cameras page is a headline feature; it is the first thing a panel
    asks for and it was returning 401."""
    with without_session(admin_client) as panel:
        response = panel.get("/api/frigate/cameras",
                             headers={"X-Panel-Token": panel_token})
    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/api/ha/history", "/api/ha/logbook"])
def test_a_panel_can_reach_the_more_info_data(admin_client, panel_token, path) -> None:
    """FR-W-4's history and logbook. 503 is fine here — HA is not connected in
    this fixture — but 401 would mean more-info is broken on the wall."""
    with without_session(admin_client) as panel:
        response = panel.get(f"{path}?entity_id=light.kitchen_lights",
                             headers={"X-Panel-Token": panel_token})
    assert response.status_code != 401, "a real panel cannot open more-info"


@pytest.mark.adversarial
def test_a_panel_token_is_not_an_admin_token(admin_client, panel_token) -> None:
    """A panel is a device on the LAN. Reading its own dashboard's data is one
    thing; editing dashboards, minting tokens or reading the audit log is
    another, and a stolen panel must not do any of it."""
    with without_session(admin_client) as panel:
        headers = {"X-Panel-Token": panel_token}
        assert panel.get("/api/panels", headers=headers).status_code == 401
        assert panel.get("/api/backup", headers=headers).status_code == 401
        assert panel.get("/api/backup/audit", headers=headers).status_code == 401
        assert panel.get("/api/rules", headers=headers).status_code == 401
        assert panel.post("/api/panels/kitchen/token", headers=headers).status_code in (
            401, 403,
        )
        assert panel.get("/admin", headers=headers).status_code == 401


@pytest.mark.adversarial
def test_a_revoked_panel_loses_viewer_access_too(admin_client, panel_token) -> None:
    """Revocation has to reach every surface, not just the socket."""
    admin_client.delete("/api/panels/kitchen/token")
    with without_session(admin_client) as panel:
        response = panel.get("/api/frigate/cameras",
                             headers={"X-Panel-Token": panel_token})
    assert response.status_code == 401


@pytest.mark.adversarial
def test_no_credential_at_all_is_still_refused(admin_client) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/frigate/cameras").status_code == 401
        assert anon.get("/api/ha/history?entity_id=light.x").status_code == 401


# --- a rotated token must be able to overrule a stale cookie ----------------
#
# The Living Room tablet was stranded exactly here, and could not recover on
# its own: its token was rotated while it sat on another page, so it still held
# a cookie carrying the old one. `_authenticate_panel` took the first token
# that *existed* rather than the first that *worked*, picked the dead cookie,
# and refused the request — and `/panel` then dropped the good token out of the
# redirect because "a cookie exists". Every reload repeated it identically.


def test_a_url_token_beats_a_cookie_that_no_longer_works(admin_client, app) -> None:
    from homeframe.api.panels import PANEL_TOKEN_COOKIE

    created = admin_client.post(
        "/api/panels", json={"id": "hall", "name": "Hall", "dashboard_id": "home"}
    )
    assert created.status_code == 201, created.text
    token = created.json()["token"]

    client = admin_client.raw if hasattr(admin_client, "raw") else admin_client
    response = client.get(
        f"/panel?token={token}",
        cookies={PANEL_TOKEN_COOKIE: "a-token-that-was-revoked"},
        follow_redirects=False,
    )

    # Not a refusal: the URL token is somebody deliberately pointing this device
    # at this panel, and it must outrank whatever the browser is carrying.
    assert response.status_code == 303, response.text
    # And the good token rides along, or the dashboard is reached with only the
    # dead cookie and refuses in turn.
    assert token in response.headers["location"]


def test_the_redirect_carries_a_page_that_asks_again(admin_client) -> None:
    """A browser that fails to follow the 303 (a Pi whose Wi-Fi was still settling)
    is left on the redirect's own document; it must retry, not stay white."""
    created = admin_client.post(
        "/api/panels", json={"id": "porch", "name": "Porch", "dashboard_id": "home"}
    )
    assert created.status_code == 201, created.text
    token = created.json()["token"]

    client = admin_client.raw if hasattr(admin_client, "raw") else admin_client
    response = client.get(f"/panel?token={token}", follow_redirects=False)

    assert response.status_code == 303, response.text
    assert response.headers["content-type"].startswith("text/html")
    location = response.headers["location"]
    assert f'content="5;url={location}"' in response.text
    assert "<script" not in response.text
