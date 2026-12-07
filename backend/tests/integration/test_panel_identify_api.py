"""POST /api/panels/{id}/identify, POST /api/panels/{id}/reload and GET /api/panels/{id}/live
(ADMIN-UX-PLAN §9.4, §9.5)."""

from __future__ import annotations

from tests.conftest import AdminClient
from tests.doubles.boards import window_board


def _screen(admin: AdminClient) -> None:
    admin.put("/api/dashboards/kitchen", json=window_board("kitchen"))
    admin.post("/api/dashboards/kitchen/publish")
    created = admin.post(
        "/api/panels", json={"id": "hall", "name": "Hall screen", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text


def test_identify_says_when_the_screen_is_not_connected(admin_client: AdminClient) -> None:
    _screen(admin_client)
    response = admin_client.post("/api/panels/hall/identify")
    assert response.status_code == 200
    assert response.json() == {"delivered": 0}


def test_identify_reaches_a_connected_screen_with_its_name(admin_client: AdminClient) -> None:
    _screen(admin_client)
    bus = admin_client.raw.app.state.ctx.directives
    got: list[dict] = []
    bus.subscribe("hall", lambda d: None)  # the agent: not the one that draws it
    bus.subscribe("hall", got.append, kind="browser", dashboard_id="kitchen")
    assert admin_client.post("/api/panels/hall/identify").json() == {"delivered": 1}
    assert got[-1]["type"] == "identify"
    assert got[-1]["name"] == "Hall screen"
    live = admin_client.get("/api/panels/hall/live").json()
    assert live == {"connected": True, "showing": ["kitchen"]}


def test_identify_with_only_the_agent_says_it_did_not_show(admin_client: AdminClient) -> None:
    _screen(admin_client)
    admin_client.raw.app.state.ctx.directives.subscribe("hall", lambda d: None)
    assert admin_client.post("/api/panels/hall/identify").json() == {"delivered": 0}


def test_reload_reaches_a_connected_screen(admin_client: AdminClient) -> None:
    _screen(admin_client)
    bus = admin_client.raw.app.state.ctx.directives
    got: list[dict] = []
    bus.subscribe("hall", got.append, kind="browser", dashboard_id="kitchen")
    assert admin_client.post("/api/panels/hall/reload").json() == {"delivered": 1}
    assert got[-1] == {"type": "reload", "by": "person"}


def test_reload_says_when_the_screen_is_not_connected(admin_client: AdminClient) -> None:
    _screen(admin_client)
    assert admin_client.post("/api/panels/hall/reload").json() == {"delivered": 0}
    assert admin_client.post("/api/panels/nope/reload").status_code == 404


def test_live_says_what_the_screen_reports(admin_client: AdminClient) -> None:
    _screen(admin_client)
    body = admin_client.get("/api/panels/hall/live").json()
    assert body == {"connected": False, "showing": []}


def test_an_unknown_screen_is_404(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/panels/nope/identify").status_code == 404
    assert admin_client.get("/api/panels/nope/live").status_code == 404
