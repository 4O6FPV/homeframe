"""Device health (#123): one page for every screen, Diagnose and Restart.

What a screen reports (Wi-Fi, temperature, uptime, storage) reaches the page,
an update is remembered when it lands, Diagnose explains what it found, and
the page is for admins only.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board


@pytest.fixture
def pi(admin_client: AdminClient) -> tuple[AdminClient, str]:
    """A Pi screen showing a published board, with its device token."""
    admin_client.put("/api/dashboards/hallway", json=window_board("hallway", name="Hallway"))
    admin_client.post("/api/dashboards/hallway/publish")
    admin_client.post(
        "/api/panels", json={"id": "hall", "name": "Hall screen", "dashboard_id": "hallway"}
    )
    token = admin_client.post("/api/panels/hall/token").json()["token"]
    return admin_client, token


def report(client: AdminClient, token: str, **body) -> None:
    with without_session(client) as anon:
        sent = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
        assert sent.status_code == 200, sent.text


def screen(client: AdminClient, screen_id: str = "hall") -> dict:
    body = client.get("/api/device-health").json()
    return next(s for s in body["screens"] if s["id"] == screen_id)


def test_a_pis_vitals_reach_the_page(pi) -> None:
    client, token = pi
    report(
        client, token,
        agent_version="0.5.0", page_painting=True, disk_free_mb=812.5,
        wifi_rssi_dbm=-71, network="wifi", temp_c=63.44, uptime_s=5400,
    )
    item = screen(client)
    assert item["vitals"]["wifi_rssi_dbm"] == -71
    assert item["vitals"]["network"] == "wifi"
    assert item["vitals"]["temp_c"] == 63.4
    assert item["vitals"]["uptime_s"] == 5400
    assert item["vitals"]["storage_free_mb"] == 812.5
    assert item["board"] == {"id": "hallway", "name": "Hallway"}
    assert item["software"]["version"] == "0.5.0"
    assert item["drawing"] is True


def test_an_unusable_reading_is_not_said_and_the_report_still_counts(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", wifi_rssi_dbm=-127, temp_c=255, network="lte")
    item = screen(client)
    assert item["vitals"]["wifi_rssi_dbm"] is None
    assert item["vitals"]["temp_c"] is None
    assert item["vitals"]["network"] is None
    assert item["last_seen"] is not None


def test_vitals_are_not_carried_forward_from_an_older_report(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", wifi_rssi_dbm=-60)
    report(client, token, agent_version="0.5.0")
    assert screen(client)["vitals"]["wifi_rssi_dbm"] is None


def test_a_new_version_is_remembered_as_the_last_update(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.4.3")
    assert screen(client)["software"]["updated_at"] is None
    report(client, token, agent_version="0.5.0")
    assert screen(client)["software"]["updated_at"] is not None


def test_the_page_has_the_houses_totals(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", page_painting=True)
    body = client.get("/api/device-health").json()
    assert set(body["counts"]) == {"total", "working", "attention", "setup"}
    assert set(body["ha"]) == {"configured", "connected"}


def test_diagnose_explains_a_full_disk(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", page_painting=True, disk_free_mb=120)
    found = client.post("/api/device-health/panel/hall/diagnose").json()
    checks = {c["id"]: c for c in found["checks"]}
    assert checks["storage"]["result"] == "fail"
    assert checks["storage"]["params"] == {"mb": 120}
    assert checks["board"]["result"] == "ok"
    assert found["verdict"]["result"] == "fail"
    assert found["screen"]["id"] == "hall"


def test_diagnose_finds_a_board_that_is_no_longer_published(pi, app) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", page_painting=True)
    app.state.ctx.dashboards.unpublish("hallway")
    found = client.post("/api/device-health/panel/hall/diagnose").json()
    board = next(c for c in found["checks"] if c["id"] == "board")
    assert board["result"] == "fail"


def test_diagnose_for_a_screen_that_is_not_there_is_404(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/device-health/panel/nope/diagnose").status_code == 404
    assert admin_client.post("/api/device-health/fridge/nope/diagnose").status_code == 422


def test_an_update_and_an_asked_for_restart_are_not_restarting_itself(pi) -> None:
    """#213: a screen that came back on new software, or after Homeframe asked
    it to restart, did not restart itself: nothing is counted, the last error
    stays empty and Diagnose has no restarts line. One nobody asked for is."""
    from homeframe.core import asked_restarts

    client, token = pi
    report(client, token, agent_version="0.6.0", page_painting=True)
    # An update: the version changed, and the browser came back with it.
    report(client, token, agent_version="0.6.1", page_painting=True, restarts={"app": 1})
    # Homeframe asked (Restart, a server-started update): the marker.
    asked_restarts.ask("panel", "hall", "restart")
    report(client, token, agent_version="0.6.1", page_painting=True, restarts={"app": 2},
           last_restart={"kind": "app", "reason": "systemd started it again", "at": 1_800_000_000})
    item = screen(client)
    assert item["restarts"] is None or item["restarts"]["week"] == 0
    assert item["last_error"] is None
    found = client.post("/api/device-health/panel/hall/diagnose").json()
    assert not [c for c in found["checks"] if c["id"] == "restarts"]
    health = client.get("/api/panels/hall").json()["health"]
    assert health["restarts"] == {"app": 2}
    assert health["restarts_asked"] == {"app": 2}
    assert health["last_restart_asked"] is True
    events = client.get("/api/panels/hall/events").json()["events"]
    assert [e["why"] for e in events if e["kind"] == "asked_restart"] == ["restart", "update"]
    assert not [e for e in events if e["kind"] == "restart"]

    # The window over, the browser dies on its own: that one counts.
    asked_restarts.reset()
    report(client, token, agent_version="0.6.1", page_painting=True, restarts={"app": 3},
           last_restart={"kind": "app", "reason": "killed by SIGSEGV", "at": 1_800_000_900})
    item = screen(client)
    assert item["restarts"]["week"] == 1 and item["restarts"]["total"] == 1
    assert item["restarts"]["last"]["reason"] == "killed by SIGSEGV"
    assert item["last_error"]["kind"] == "restart"
    assert client.get("/api/panels/hall").json()["health"]["last_restart_asked"] is False


def test_restart_asks_an_old_agent_to_update_first(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.5.0", page_painting=True)
    assert screen(client)["actions"]["restart_needs_update"] is True
    answer = client.post("/api/device-health/panel/hall/restart")
    assert answer.status_code == 409
    assert "Update this screen first" in answer.text


def test_restart_needs_the_pi_connected(pi) -> None:
    client, token = pi
    report(client, token, agent_version="0.6.0", page_painting=True)
    assert screen(client)["actions"]["restart_needs_update"] is False
    answer = client.post("/api/device-health/panel/hall/restart")
    # The report came over HTTP: no agent socket is open to carry the restart.
    assert answer.status_code == 409
    assert "Update this screen first" not in answer.text


def test_device_health_is_for_admins_only(pi) -> None:
    client, _ = pi
    with without_session(client) as anonymous:
        assert anonymous.get("/api/device-health").status_code in (401, 403)
        assert anonymous.post("/api/device-health/panel/hall/diagnose").status_code in (401, 403)
        assert anonymous.post("/api/device-health/panel/hall/restart").status_code in (401, 403)
