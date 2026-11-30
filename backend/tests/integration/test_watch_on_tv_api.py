"""GET /api/media/watch/targets: every Homeframe TV, the asking panel's room first."""

from __future__ import annotations

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session
from tests.unit.test_watch_on_tv import FakePlex, FakeTvs

CSRF = "test-csrf-token"


def test_a_bedroom_panel_is_offered_every_tv_its_own_first(admin_client: AdminClient) -> None:
    ctx = admin_client.raw.app.state.ctx
    ctx.watch._tvs = FakeTvs(online={"bedroom"})
    ctx.watch._plex = FakePlex(item={"rating_key": "42", "title": "Primetime"})
    admin_client.post("/api/panels", json={"id": "bedroom", "name": "Bedroom"})
    ctx.panels.update("bedroom", {"room_id": "bedroom"})
    token = admin_client.post("/api/panels/bedroom/token").json()["token"]

    admin = admin_client.get("/api/media/watch/targets").json()["targets"]
    assert [t["name"] for t in admin] == ["Office", "Living Room", "Bedroom"]
    assert all(t["auto"] for t in admin)

    with without_session(admin_client) as raw:
        raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
        headers = {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}
        targets = raw.get("/api/media/watch/targets", headers=headers).json()["targets"]
        assert [t["name"] for t in targets][0] == "Bedroom"
        assert targets[0]["tv_id"] == "bedroom"

        played = raw.post(
            "/api/media/watch",
            headers=headers,
            json={
                "target": "Bedroom",
                "media_type": "movie",
                "title": "Primetime",
                "year": 2026,
            },
        )
        assert played.status_code == 200, played.text
        assert played.json()["ok"], played.json()
    assert ctx.watch._tvs.played == [
        ("bedroom", {"rating_key": "42", "machine_id": "machine-1", "title": "Primetime"}),
    ]
