"""Screens → Add a screen → Found on your network (api/provision_guide.py `found`)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.core.settings import Settings
from homeframe.provision import scan as scan_module
from homeframe.provision import sweep as sweep_module
from homeframe.provision.scan import Device
from tests.conftest import ADMIN_PASSWORD, ADMIN_USER, AdminClient, without_session


def _quiet_network(monkeypatch, *, heard, knocked=(), mode="host", knocks=None) -> None:
    monkeypatch.setattr(scan_module, "scan", lambda: list(heard))
    monkeypatch.setattr(scan_module, "scan_socket", lambda: None)
    monkeypatch.setattr(scan_module, "network_mode", lambda: mode)

    def knock(addresses, **_kw):
        if knocks is not None:
            knocks.append(addresses)
        return list(knocked)

    monkeypatch.setattr(sweep_module, "sweep", knock)


def test_it_lists_what_answered_and_marks_what_is_already_ours(
    admin_client: AdminClient, monkeypatch
) -> None:
    app_ctx = admin_client.raw.app.state.ctx
    app_ctx.panels.create("hall", "Hall tablet", kind="fully", fully_host="10.20.30.20:2323")
    knocks: list[list[str]] = []
    _quiet_network(
        monkeypatch,
        heard=[
            Device(
                address="10.20.30.20",
                name="Hall",
                kind="tablet",
                flow="tablet",
                services=["_adb-tls-connect._tcp.local"],
            )
        ],
        knocked=[
            Device(
                address="10.20.30.30",
                name="Den TV",
                kind="tv",
                flow="tv",
                services=["_googlecast._tcp.local"],
                found_by=["probe"],
            )
        ],
        mode="bridge",
        knocks=knocks,
    )
    body = admin_client.get("/api/provision/found").json()
    rows = {row["address"]: row for row in body["devices"]}
    assert rows["10.20.30.20"]["known"] == {"type": "screen", "id": "hall", "name": "Hall tablet"}
    assert rows["10.20.30.20"]["found_by"] == ["mdns"]
    assert rows["10.20.30.30"]["known"] is None and rows["10.20.30.30"]["flow"] == "tv"
    assert rows["10.20.30.30"]["found_by"] == ["probe"]
    # Bridged: not Docker's network, but the screen's.
    assert body["network_mode"] == "bridge" and body["subnets"] == ["10.20.30.0/24"]
    assert "looked for them directly on 10.20.30.0/24" in body["note"]
    assert len(knocks) == 1 and "10.20.30.1" in knocks[0]


def test_it_is_kept_for_a_minute_and_scan_again_is_limited(
    admin_client: AdminClient, monkeypatch
) -> None:
    knocks: list[list[str]] = []
    _quiet_network(monkeypatch, heard=[], knocks=knocks)
    monkeypatch.setattr("homeframe.announce.lan_networks", lambda: ["10.4.4.2/24"])
    assert admin_client.get("/api/provision/found").status_code == 200
    assert admin_client.get("/api/provision/found").status_code == 200
    assert len(knocks) == 1
    statuses = [admin_client.get("/api/provision/found?fresh=1").status_code for _ in range(5)]
    assert statuses == [200, 200, 200, 200, 429]
    assert len(knocks) == 5


def test_it_is_for_the_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        assert raw.get("/api/provision/found").status_code == 401


def _a_tv(address: str, *, ident: str = "", name: str = "Den TV") -> Device:
    return Device(
        address=address, name=name, kind="tv", flow="tv",
        services=["_googlecast._tcp.local"], ident=ident,
    )


def test_a_hidden_device_drops_out_of_the_list_and_comes_back_when_unhidden(
    admin_client: AdminClient, monkeypatch
) -> None:
    _quiet_network(
        monkeypatch,
        heard=[_a_tv("192.0.2.40", ident="cast:0a1b2c3d"), _a_tv("192.0.2.41", name="Built-in")],
    )
    listed = admin_client.get("/api/provision/found").json()["devices"]
    rows = {row["address"]: row for row in listed}
    # The Cast id where it announced one; what and where when it did not.
    assert rows["192.0.2.40"]["key"] == "cast:0a1b2c3d"
    assert rows["192.0.2.41"]["key"] == "tv@192.0.2.41"

    hid = admin_client.post("/api/provision/found/hide", json={"key": "cast:0a1b2c3d"})
    assert hid.status_code == 200 and hid.json() == {"hidden": ["cast:0a1b2c3d"]}
    body = admin_client.get("/api/provision/found").json()
    assert [row["address"] for row in body["devices"]] == ["192.0.2.41"]
    assert [row["address"] for row in body["hidden"]] == ["192.0.2.40"]

    unhid = admin_client.post("/api/provision/found/unhide", json={"key": "cast:0a1b2c3d"})
    assert unhid.status_code == 200 and unhid.json() == {"hidden": []}
    body = admin_client.get("/api/provision/found").json()
    assert sorted(row["address"] for row in body["devices"]) == ["192.0.2.40", "192.0.2.41"]
    assert body["hidden"] == []
    audit = (admin_client.raw.app.state.ctx.settings.data_dir / "audit.jsonl").read_text()
    assert "/api/provision/found/hide" in audit and "/api/provision/found/unhide" in audit


def test_a_device_that_became_a_screen_is_never_hidden(
    admin_client: AdminClient, monkeypatch
) -> None:
    _quiet_network(monkeypatch, heard=[_a_tv("192.0.2.40")])
    admin_client.post("/api/provision/found/hide", json={"key": "tv@192.0.2.40"})
    assert admin_client.get("/api/provision/found").json()["devices"] == []
    admin_client.raw.app.state.ctx.panels.create(
        "den", "Den screen", kind="fully", fully_host="192.0.2.40:2323"
    )
    body = admin_client.get("/api/provision/found").json()
    assert [row["known"]["id"] for row in body["devices"]] == ["den"]
    assert body["hidden"] == []


def test_hiding_needs_the_admin_and_a_key(admin_client: AdminClient) -> None:
    refused = admin_client.post("/api/provision/found/hide", json={"key": "no spaces"})
    assert refused.status_code == 422
    # CSRF, like every other write.
    assert admin_client.raw.post(
        "/api/provision/found/hide", json={"key": "tv@192.0.2.40"}
    ).status_code == 403
    with without_session(admin_client) as raw:
        assert raw.post("/api/provision/found/hide", json={"key": "tv@192.0.2.40"}).status_code in (
            401, 403,
        )


def test_the_hidden_set_survives_a_restart_and_rides_in_the_backup(tmp_path, monkeypatch) -> None:
    _quiet_network(monkeypatch, heard=[_a_tv("192.0.2.40", ident="mac:a0b1c2d3e4f5")])
    with TestClient(create_app(Settings(data_dir=tmp_path))) as one:
        made = one.post(
            "/api/setup/admin",
            json={"username": ADMIN_USER, "display_name": "Admin", "password": ADMIN_PASSWORD},
        )
        headers = {CSRF_HEADER_NAME: made.json()["csrf_token"]}
        assert one.post(
            "/api/provision/found/hide", json={"key": "mac:a0b1c2d3e4f5"}, headers=headers
        ).status_code == 200
    with TestClient(create_app(Settings(data_dir=tmp_path))) as two:
        login = two.post(
            "/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
        )
        assert login.status_code == 200, login.text
        body = two.get("/api/provision/found").json()
        assert body["devices"] == [] and body["hidden"][0]["key"] == "mac:a0b1c2d3e4f5"
        config = two.get("/api/backup").json()["config"]
        hidden = next(record for record in config if record["id"] == "found_hidden")
        assert hidden["keys"] == ["mac:a0b1c2d3e4f5"]
