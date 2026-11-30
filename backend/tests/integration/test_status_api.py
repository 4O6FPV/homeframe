"""GET /api/status: every screen's verdict and the totals, from one place.

The band, the Screens badge, Home and the Screens list all read this, so the
counts can no longer disagree (ADMIN-UX-PLAN §14.1, checks 7 and 8).
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


def _browser_screen(admin: AdminClient) -> str:
    admin.put("/api/dashboards/kitchen", json=window_board("kitchen"))
    admin.post("/api/dashboards/kitchen/publish")
    created = admin.post(
        "/api/panels", json={"id": "hall", "name": "Hall screen", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text
    return created.json()["token"]


def test_a_browser_screen_paired_with_no_agent_reads_working(admin_client: AdminClient) -> None:
    token = _browser_screen(admin_client)
    # Only the page has ever said hello: no agent, as on a screen paired by code.
    with without_session(admin_client) as browser:
        assert (
            browser.post(
                "/api/panels/hall/heartbeat",
                json={"screen_state": "on"},
                headers={"X-Panel-Token": token},
            ).status_code
            == 200
        )

    body = admin_client.get("/api/status").json()
    [screen] = body["screens"]
    assert screen["id"] == "hall"
    assert screen["kind"] == "browser"
    assert screen["href"] == "#/screens/panel/hall"
    assert screen["status"]["word"] == "Working"
    assert body["counts"] == {"total": 1, "working": 1, "attention": 0, "setup": 0}


def test_a_screen_not_opened_yet_is_setting_up_and_out_of_the_total(
    admin_client: AdminClient,
) -> None:
    _browser_screen(admin_client)
    body = admin_client.get("/api/status").json()
    assert body["screens"][0]["status"]["state"] == "setup"
    assert body["counts"]["total"] == 0
    assert body["counts"]["setup"] == 1


def test_status_says_whether_home_assistant_is_connected(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/status").json()
    assert set(body["ha"]) == {"configured", "connected"}


def test_status_is_for_admins_only(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/status").status_code in (401, 403)
