"""A tablet's display care (models/panel.py `TabletDisplay`, panels/android.py).

Pinned:

- face wake, auto brightness and the burn-in shift are per tablet, all on by
  default, checked, and only for a tablet running the app;
- they reach the tablet as `display` in `GET /api/agent/config` (a Pi is told
  nothing), and a change asks it to read its config again;
- the app's report of face wake's state, the room's light and the glass's
  brightness is kept on the tablet's record.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
DEFAULTS = {
    "face_wake": True, "auto_brightness": True, "burn_in_shift": True,
    "burn_in_minutes": 3, "burn_in_px": 4, "orientation": "auto",
}


def _tablet(admin: AdminClient, panel_id: str = "hall", *, android: bool = True) -> str:
    assert (
        admin.post("/api/panels", json={"id": panel_id, "name": "Hall tablet"}).status_code == 201
    )
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    if android:
        _report(admin, token, **ANDROID)
    return token


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as anon:
        response = anon.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def test_everything_is_on_by_default_and_served_to_the_tablet(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    assert admin_client.get("/api/panels/hall").json()["tablet_display"] == DEFAULTS
    assert _config(admin_client, token)["display"] == DEFAULTS


def test_a_change_is_kept_merged_and_pushed(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    answer = admin_client.put(
        "/api/panels/hall/android/display", json={"face_wake": False, "burn_in_px": 2}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json() == {**DEFAULTS, "face_wake": False, "burn_in_px": 2}
    # Absent fields keep what is set.
    again = admin_client.put("/api/panels/hall/android/display", json={"auto_brightness": False})
    assert again.json() == {
        **DEFAULTS,
        "face_wake": False,
        "burn_in_px": 2,
        "auto_brightness": False,
    }
    assert _config(admin_client, token)["display"]["face_wake"] is False
    assert admin_client.get("/api/panels/hall").json()["tablet_display"]["auto_brightness"] is False
    assert sent == [{"type": "agent_config"}, {"type": "agent_config"}]


def test_a_tablet_in_a_case_is_held_one_way_up(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    answer = admin_client.put("/api/panels/hall/android/display", json={"orientation": "landscape"})
    assert answer.status_code == 200, answer.text
    assert _config(admin_client, token)["display"]["orientation"] == "landscape"


def test_out_of_range_is_refused(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    for body in (
        {"burn_in_px": 0},
        {"burn_in_px": 13},
        {"burn_in_minutes": 0},
        {"burn_in_minutes": 61},
        {"orientation": "sideways"},
    ):
        assert admin_client.put("/api/panels/hall/android/display", json=body).status_code == 422
    assert admin_client.get("/api/panels/hall").json()["tablet_display"] == DEFAULTS


def test_only_a_tablet_has_display_care(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, android=False)
    assert (
        admin_client.put("/api/panels/hall/android/display", json={"face_wake": False}).status_code
        == 422
    )
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    assert "display" not in _config(admin_client, token)
    assert admin_client.put("/api/panels/nobody/android/display", json={}).status_code == 404


def test_the_route_is_admin_only(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    with without_session(admin_client) as anon:
        assert anon.put(
            "/api/panels/hall/android/display", json={"face_wake": False}
        ).status_code in (401, 403)


def test_the_report_of_face_wake_and_light_is_kept(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(
        admin_client,
        token,
        **ANDROID,
        face_wake="watching_stream",
        light_lux=42.5,
        glass_brightness=61,
    )
    seen = admin_client.get("/api/panels/hall").json()["android"]
    assert seen["face_wake"] == "watching_stream"
    assert seen["light_lux"] == 42.5
    assert seen["glass_brightness"] == 61
    # An app from before display care says nothing, which is not "off".
    _report(admin_client, token, **ANDROID)
    assert admin_client.get("/api/panels/hall").json()["android"]["face_wake"] is None
    with without_session(admin_client) as anon:
        bad = anon.post("/api/agent/report", json={**ANDROID, "glass_brightness": 101},
                        headers={"X-Panel-Token": token})
    assert bad.status_code == 422
