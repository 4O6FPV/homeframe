"""The tablet as a Bluetooth proxy (#241; models/panel.py `TabletBluetoothProxy`,
panels/android.py).

Pinned:

- whether a tablet is a Bluetooth proxy is per tablet, off by default, and only
  for a tablet running the Android app;
- it reaches the tablet as `bluetooth_proxy` in `GET /api/agent/config` (a Pi is
  told nothing);
- a change is kept, audited and pushed (`agent_config`);
- what the app says of its scanner reaches the admin as `bluetooth_proxy_status`
  while the proxy is on, and an unknown word is dropped, never a refused report;
- the install grants scanning (Nearby devices, or location before Android 12).
"""

from __future__ import annotations

from homeframe.panels.android import GRANTS
from tests.conftest import AdminClient, without_session

ANDROID = {"platform": "android", "screen_state": "on", "agent_version": "0.3.0", "plugged": True}
URL = "/api/panels/hall/android/bluetooth-proxy"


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


def test_off_by_default_and_served_to_the_tablet(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["tablet_bluetooth_proxy"] == {"enabled": False}
    assert panel["bluetooth_proxy_status"] is None
    assert _config(admin_client, token)["bluetooth_proxy"] == {"enabled": False}


def test_a_change_is_kept_audited_and_pushed(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    answer = admin_client.put(URL, json={"enabled": True})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"enabled": True}
    assert _config(admin_client, token)["bluetooth_proxy"] == {"enabled": True}
    # Absent fields keep what is set.
    assert admin_client.put(URL, json={}).json() == {"enabled": True}
    assert admin_client.put(URL, json={"enabled": False}).json() == {"enabled": False}
    assert sent == [{"type": "agent_config"}] * 3
    actions = [row.get("action") for row in app.state.ctx.audit.tail()]
    assert actions.count("panel.android.bluetooth_proxy") == 3


def test_the_scanner_s_state_reaches_the_admin_while_on(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    admin_client.put(URL, json={"enabled": True})
    assert admin_client.get("/api/panels/hall").json()["bluetooth_proxy_status"] is None
    _report(admin_client, token, **ANDROID, bluetooth_proxy="no_permission")
    status = admin_client.get("/api/panels/hall").json()["bluetooth_proxy_status"]
    assert status["state"] == "no_permission"
    _report(admin_client, token, **ANDROID, bluetooth_proxy="scanning")
    status = admin_client.get("/api/panels/hall").json()["bluetooth_proxy_status"]
    assert status["state"] == "scanning"
    # A word from a newer app, or another shape: dropped, the report still taken.
    _report(admin_client, token, **ANDROID, bluetooth_proxy={"state": "scanning"})
    assert admin_client.get("/api/panels/hall").json()["bluetooth_proxy_status"] is None
    _report(admin_client, token, **ANDROID, bluetooth_proxy="scanning")
    # Off: nothing is said, whatever was kept.
    admin_client.put(URL, json={"enabled": False})
    assert admin_client.get("/api/panels/hall").json()["bluetooth_proxy_status"] is None


def test_only_a_tablet_is_a_bluetooth_proxy(admin_client: AdminClient) -> None:
    token = _tablet(admin_client, android=False)
    refused = admin_client.put(URL, json={"enabled": True})
    assert refused.status_code == 422
    assert "Bluetooth proxy" in refused.text
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    assert "bluetooth_proxy" not in _config(admin_client, token)
    missing = admin_client.put("/api/panels/nobody/android/bluetooth-proxy", json={})
    assert missing.status_code == 404


def test_the_install_grants_scanning_by_android_version() -> None:
    grant = dict(GRANTS)["bluetooth"]
    assert "android.permission.BLUETOOTH_SCAN" in grant
    assert "android.permission.ACCESS_FINE_LOCATION" in grant
    assert "-ge 31" in grant
