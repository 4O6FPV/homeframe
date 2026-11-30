"""Scale and data safety — NFR-7, NFR-10, FR-SEC-7.

NFR-7's criterion is specific: "Load test with 10 simulated panels: one HA WS,
stable memory, no dropped updates." The first and third are directly
observable; memory is checked as "does not grow per panel", which is the
property that actually matters — an absolute number would be measuring this
machine, not the design.
"""

from __future__ import annotations

import gc
import time

import pytest

from homeframe.api.panel_ws import CHROME_DOMAINS
from tests.conftest import AdminClient
from tests.doubles.boards import window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, build_large_state, threaded_mock_ha


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha(state=build_large_state()) as runner:
        yield runner.mock


def board(dashboard_id: str, entity_ids: list[str]) -> dict:
    return window_board(
        dashboard_id,
        name=dashboard_id,
        tiles=[{"kind": "entity", "entity": entity_id} for entity_id in entity_ids],
    )


def set_state(ha: MockHA, entity_id: str, value: str) -> None:
    import asyncio

    loop = ha._server.get_loop()  # noqa: SLF001
    asyncio.run_coroutine_threadsafe(ha.set_state(entity_id, value), loop).result(timeout=5)


# --- NFR-7: ten panels -----------------------------------------------------


def test_ten_panels_share_one_upstream_ha_connection(
    admin_client: AdminClient, ha: MockHA
) -> None:
    """The headline NFR-7 assertion, instrumented at the mock."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})

    shared = ["light.kitchen_main", "sensor.bedroom_temperature"]
    for index in range(10):
        admin_client.put(f"/api/dashboards/panel{index}", json=board(f"panel{index}", shared))
        admin_client.post(f"/api/dashboards/panel{index}/publish")

    sockets = []
    try:
        for index in range(10):
            socket = admin_client.raw.websocket_connect(f"/ws/panel?dashboard_id=panel{index}")
            ws = socket.__enter__()
            ws.receive_json()  # hello
            ws.receive_json()  # states
            sockets.append((socket, ws))

        time.sleep(0.5)
        assert ha.live_connections == 1, "N panels must not mean N HA connections"
    finally:
        for socket, _ws in sockets:
            socket.__exit__(None, None, None)


def test_ten_panels_all_receive_an_update(admin_client: AdminClient, ha: MockHA) -> None:
    """"no dropped updates" — every connected panel sees the change."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})

    shared = ["sensor.bedroom_temperature"]
    for index in range(10):
        admin_client.put(f"/api/dashboards/panel{index}", json=board(f"panel{index}", shared))
        admin_client.post(f"/api/dashboards/panel{index}/publish")

    sockets = []
    try:
        for index in range(10):
            socket = admin_client.raw.websocket_connect(f"/ws/panel?dashboard_id=panel{index}")
            ws = socket.__enter__()
            ws.receive_json()
            ws.receive_json()
            sockets.append((socket, ws))

        time.sleep(0.4)
        set_state(ha, "sensor.bedroom_temperature", "77.7")

        received = 0
        for _socket, ws in sockets:
            for _ in range(10):
                message = ws.receive_json()
                if (
                    message.get("type") == "state_changed"
                    and message["states"].get("sensor.bedroom_temperature", {}).get("state")
                    == "77.7"
                ):
                    received += 1
                    break
        assert received == 10, f"only {received}/10 panels saw the update"
    finally:
        for socket, _ws in sockets:
            socket.__exit__(None, None, None)


def test_subscription_is_the_union_not_the_sum(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """Ten panels showing the same two entities subscribe to two, not twenty —
    the property that makes NFR-7 hold at all."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})

    shared = ["light.kitchen_main", "sensor.bedroom_temperature"]
    for index in range(10):
        admin_client.put(f"/api/dashboards/panel{index}", json=board(f"panel{index}", shared))
        admin_client.post(f"/api/dashboards/panel{index}/publish")

    sockets = []
    try:
        for index in range(10):
            socket = admin_client.raw.websocket_connect(f"/ws/panel?dashboard_id=panel{index}")
            ws = socket.__enter__()
            ws.receive_json()
            ws.receive_json()
            sockets.append((socket, ws))

        time.sleep(0.5)
        # Ten panels, one subscription — the union, not the sum. The chrome's
        # own entities ride along once for all ten, which is the same property
        # stated about a different set.
        subscribed = app.state.ctx.states.subscribed_entities
        assert set(shared) <= subscribed
        # Two things ride along for all ten panels rather than per panel: the
        # chrome's own domains, and whatever the alert rules watch. Both are
        # server-wide by design — one alert clock, not one per panel — so they
        # are part of the union rather than an exception to it.
        watched_by_alerts = app.state.ctx.alert_watcher._watched()
        extra = subscribed - set(shared) - watched_by_alerts
        assert all(e.split(".", 1)[0] in CHROME_DOMAINS for e in extra), extra
        # Still a handful out of 2,199, which is the claim NFR-7 actually makes.
        assert len(subscribed) < 20 + len(watched_by_alerts)
    finally:
        for socket, _ws in sockets:
            socket.__exit__(None, None, None)


@pytest.mark.adversarial
def test_connecting_and_dropping_panels_does_not_leak(
    admin_client: AdminClient, ha: MockHA, app
) -> None:
    """Stable memory, stated as the property that matters: repeated connect and
    disconnect cycles must return to the same subscription state, not
    accumulate."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    admin_client.put("/api/dashboards/p", json=board("p", ["light.kitchen_main"]))
    admin_client.post("/api/dashboards/p/publish")

    for _ in range(15):
        with admin_client.raw.websocket_connect("/ws/panel?dashboard_id=p") as ws:
            ws.receive_json()
            ws.receive_json()

    # Back to the *baseline*, not to empty. Alert rules hold a server-wide
    # subscription that no panel owns and no disconnect should release — there
    # is one alert clock for the house, not one per panel. The property this
    # test is actually about is that repeated cycles return to the same state
    # rather than a growing one, and that is what is asserted.
    baseline = app.state.ctx.alert_watcher._watched()

    deadline = time.monotonic() + 3
    while app.state.ctx.states.subscribed_entities - baseline and time.monotonic() < deadline:
        time.sleep(0.05)

    gc.collect()
    assert app.state.ctx.states.subscribed_entities == baseline
    assert app.state.ctx.states.tracked_count <= len(baseline)
    assert ha.live_connections == 1


# --- NFR-10: backup and restore --------------------------------------------


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    """The TV hub's store (TVs, the picture library) for this instance."""
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir(exist_ok=True)


@pytest.fixture
def fresh_tv(tmp_path, monkeypatch):
    """Point the TV hub's store at the fresh instance's, as its own startup would."""
    def move() -> None:
        monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "fresh" / "tv"))
    return move


def restore_headers(client) -> dict:
    """A fresh instance's admin, created and carrying its CSRF token."""
    created = client.post(
        "/api/setup/admin",
        json={"username": "admin", "display_name": "A",
              "password": "a-sufficiently-long-password"},
    )
    return {"X-CSRF-Token": created.json()["csrf_token"]}


@pytest.fixture
def populated(admin_client: AdminClient, app) -> AdminClient:
    """One of everything a house accumulates, so an export that forgets a
    collection is an export this fixture catches."""
    from tests.integration.test_people_api import png_bytes

    ctx = app.state.ctx
    admin_client.put("/api/dashboards/kitchen", json=board("kitchen", ["light.kitchen_main"]))
    admin_client.post("/api/dashboards/kitchen/publish")
    admin_client.post(
        "/api/panels",
        json={"id": "kitchen-panel", "name": "Kitchen",
              "screen": {"wake_on": ["binary_sensor.kitchen_motion"]}},
    )
    admin_client.put(
        "/api/rooms/kitchen",
        json={"id": "kitchen", "name": "Kitchen",
              "occupancy_sources": ["binary_sensor.kitchen_motion"]},
    )
    admin_client.put(
        "/api/rules/motion",
        json={
            "id": "motion",
            "name": "Motion",
            "trigger": {"type": "entity_state", "entity_id": "binary_sensor.kitchen_motion",
                        "to": "on"},
            "action": {"type": "toast", "message": "Motion"},
            "scope": {"kind": "global"},
        },
    )
    # The collections the first export forgot.
    admin_client.put(
        "/api/alerts/freezer_open",
        json={"name": "Freezer open", "entity_ids": ["binary_sensor.freezer"],
              "states": ["on"], "delay_seconds": 300},
    )
    admin_client.put(
        "/api/groups/kitchen_lights",
        json={"name": "Kitchen lights", "members": ["light.kitchen_main", "light.kitchen_pendant"]},
    )
    admin_client.post(
        "/api/people/person_alex/photo",
        files={"file": ("face.png", png_bytes(), "image/png")},
        data={"entity_id": "person.alex"},
    )
    # The picture library and the TVs, merged in from the hub.
    album = admin_client.post("/api/tv-hub/albums", json={"name": "Holiday"}).json()["id"]
    admin_client.post(
        f"/api/tv-hub/albums/{album}/images", files=[("files", ("h.png", png_bytes(), "image/png"))]
    )
    admin_client.post("/api/screensavers", json={"name": "Trips", "albums": [album]})
    admin_client.post(
        "/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office TV"}
    )
    admin_client.put("/api/tv-hub/tvs/office/config", json={"layout": "frame"})
    appearance = admin_client.get("/api/appearance").json()
    admin_client.put("/api/appearance", json={**appearance, "hour12": False})
    # Integration URLs live in the config collection; their credentials do not.
    ctx.mealie_config.save("http://mealie.lan:9000", token="mealie-secret-token")
    from homeframe.mqtt.config import MqttConnection

    ctx.mqtt_config.save(
        MqttConnection(host="broker.lan", username="homeframe"), "mqtt-secret-password"
    )
    return admin_client


def test_export_contains_everything_needed_to_rebuild(populated: AdminClient) -> None:
    export = populated.get("/api/backup").json()
    assert export["format_version"] == 4
    assert len(export["dashboards"]) == 1
    assert len(export["published"]) == 1
    assert len(export["profiles"]) == 5
    assert len(export["rules"]) == 1
    assert len(export["panels"]) == 1
    assert len(export["rooms"]) == 1
    # The collections the first export forgot: each one is here, by content.
    assert "freezer_open" in {rule["id"] for rule in export["alerts"]}
    assert [group["id"] for group in export["groups"]] == ["kitchen_lights"]
    assert [person["id"] for person in export["people"]] == ["person_alex"]
    assert [album["name"] for album in export["albums"]] == ["Holiday"]
    assert len(export["album_photos"]) == 1
    assert [saver["name"] for saver in export["screensavers"]] == ["Trips"]
    assert [(tv["id"], tv["config"]["layout"]) for tv in export["tvs"]] == [("office", "frame")]
    config = {record["id"]: record for record in export["config"]}
    assert config["appearance"]["hour12"] is False
    assert config["mealie"]["base_url"] == "http://mealie.lan:9000"
    assert config["mqtt"]["host"] == "broker.lan"
    # The bytes are not carried, but the export says what the volume backup
    # has to bring.
    assert [entry["file"] for entry in export["media"]["people"]] == ["person_alex.png"]
    assert len(export["media"]["pictures"]) == 2  # the hd and 4k copies of one photo
    assert all(entry["size_bytes"] > 0 for kind in export["media"].values() for entry in kind)


@pytest.mark.adversarial
def test_export_carries_no_credentials(populated: AdminClient) -> None:
    """An export is meant to be safe in git or a cloud backup, so it must not
    quietly contain a working panel credential — nor, now that the integration
    records are exported, the token or password that sits beside their URL."""
    raw = populated.get("/api/backup").text
    assert "token_hash" not in raw
    assert "ha.token" not in raw
    assert "mealie-secret-token" not in raw
    assert "mqtt-secret-password" not in raw
    export = populated.get("/api/backup").json()
    for panel in export["panels"]:
        assert "token_hash" not in panel
    for record in export["config"]:
        for key in record:
            assert not any(word in key.lower() for word in ("token", "password", "secret")), (
                record["id"], key
            )


@pytest.mark.adversarial
def test_a_config_record_that_grew_a_secret_is_left_out(populated: AdminClient, app) -> None:
    """The config stores keep credentials in the secret store by design. The
    export does not trust that silently: a record that carries a secret-looking
    key is skipped and named, so a future store that gets it wrong cannot leak
    through the backup."""
    from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

    store = app.state.ctx.store
    collection = store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
    collection.put("leaky", {"id": "leaky", "base_url": "http://x", "api_key": "hunter2"})

    export = populated.get("/api/backup").json()
    assert "hunter2" not in populated.get("/api/backup").text
    assert "leaky" not in {record["id"] for record in export["config"]}


def test_restore_on_a_fresh_instance(populated: AdminClient, tmp_path, fresh_tv) -> None:
    """NFR-10's literal criterion: "Full export restores on a fresh instance"."""
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    export = populated.get("/api/backup").json()

    fresh_tv()
    fresh = create_app(Settings(data_dir=tmp_path / "fresh"))
    with TestClient(fresh) as client:
        headers = restore_headers(client)
        response = client.post("/api/backup/restore", json=export, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["ok"] is True, body["problems"]
        assert body["restored"]["dashboards"] == 1
        assert body["restored"]["rules"] == 1
        assert body["panels_need_reprovisioning"] is True

        restored = client.get("/api/dashboards/kitchen").json()
        assert restored["name"] == "kitchen"
        assert len(restored["pages"][0]["widgets"]) == 1
        assert len(client.get("/api/rules").json()["rules"]) == 1
        # The panel is back but unprovisioned — a token is never restored.
        panel = client.get("/api/panels/kitchen-panel").json()
        assert panel["has_token"] is False

        # And everything the boards refer to came with them.
        assert "freezer_open" in {r["id"] for r in client.get("/api/alerts").json()["alerts"]}
        assert [g["id"] for g in client.get("/api/groups").json()["groups"]] == ["kitchen_lights"]
        assert [p["id"] for p in client.get("/api/people").json()["people"]] == ["person_alex"]
        albums = client.get("/api/tv-hub/albums").json()
        assert [a["name"] for a in albums if a["kind"] != "bundled"] == ["Holiday"]
        assert [s["name"] for s in client.get("/api/screensavers").json()["screensavers"]] == [
            "Trips"
        ]
        tvs = client.get("/api/tv-hub/tvs").json()
        assert [(tv["id"], tv["config"]["layout"]) for tv in tvs] == [("office", "frame")]
        assert client.get("/api/appearance").json()["hour12"] is False
        ctx = fresh.state.ctx
        assert ctx.mealie_config.credentials().base_url == "http://mealie.lan:9000"
        assert ctx.mqtt_config.get().host == "broker.lan"
        # The credentials beside those URLs are the operator's to re-enter.
        assert ctx.mealie_config.get_token() is None
        assert ctx.mqtt_config.get_password() is None


def test_a_restore_re_derives_what_the_scheduler_watches(
    populated: AdminClient, tmp_path, fresh_tv
) -> None:
    """A restored panel's `wake_on` entity has to be acquired now, not at the
    next server restart: under scoped subscriptions an unacquired entity never
    streams a change, so presence-wake for that panel would simply never fire."""
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    export = populated.get("/api/backup").json()
    fresh_tv()
    fresh = create_app(Settings(data_dir=tmp_path / "fresh"))
    with TestClient(fresh) as client:
        ctx = fresh.state.ctx
        assert "binary_sensor.kitchen_motion" not in ctx.screens._watched  # noqa: SLF001
        response = client.post("/api/backup/restore", json=export, headers=restore_headers(client))
        assert response.status_code == 200, response.text
        assert "binary_sensor.kitchen_motion" in ctx.screens._watched  # noqa: SLF001


def test_a_restore_names_the_media_files_it_could_not_find(
    populated: AdminClient, app, tmp_path, fresh_tv
) -> None:
    """The bytes are the volume backup's to bring. A record promising a picture
    that is not there is named in the reply, not painted as a broken frame on a
    wall; once the directories are copied in, a second restore reports none."""
    import shutil

    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings
    from homeframe.pictures import library

    export = populated.get("/api/backup").json()
    source = app.state.ctx.settings.data_dir
    source_pictures = library.img_dir()
    fresh_dir = tmp_path / "fresh"
    fresh_tv()
    fresh = create_app(Settings(data_dir=fresh_dir))
    with TestClient(fresh) as client:
        headers = restore_headers(client)
        first = client.post("/api/backup/restore", json=export, headers=headers).json()
        assert first["ok"] is True, first["problems"]
        assert len(first["media_missing"]) == 2, first["media_missing"]
        assert "people/person_alex.png" in first["media_missing"]
        assert any(name.startswith("pictures/") for name in first["media_missing"])

        shutil.copytree(source / "people", fresh_dir / "people", dirs_exist_ok=True)
        shutil.copytree(source_pictures, library.img_dir(), dirs_exist_ok=True)
        second = client.post(
            "/api/backup/restore", json={**export, "replace": True}, headers=headers
        ).json()
        assert second["ok"] is True, second["problems"]
        assert second["media_missing"] == []
        # And the export from the restored instance now lists the same files.
        assert client.get("/api/backup").json()["media"] == export["media"]


def test_export_restore_export_is_symmetric(populated: AdminClient, tmp_path, fresh_tv) -> None:
    """A restored instance exports the same backup it was restored from.

    This is the round-trip property behind #116: if the exporter includes a
    store the restorer does not write (or vice versa), the second export
    differs and this fails naming the section. Volatile fields are the two
    `save_draft` deliberately owns (`revision` counts writes, `updated_at` is
    the write's timestamp), every other record's `revision` (it counts edits,
    and the restore is one), plus the envelope's own `exported_at`. The media
    manifest is not a store: it lists bytes the JSON does not carry, so it is
    compared in its own test once the directories have been copied.
    """
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    def normalized(export: dict) -> dict:
        out = {
            key: value
            for key, value in export.items()
            if key not in ("exported_at", "note", "media")
        }
        out["dashboards"] = [
            {k: v for k, v in record.items() if k not in ("revision", "updated_at")}
            for record in out["dashboards"]
        ]
        for section, value in out.items():
            if isinstance(value, list):
                out[section] = sorted(
                    (
                        {k: v for k, v in record.items() if k != "revision"}
                        if isinstance(record, dict) else record
                        for record in value
                    ),
                    key=lambda record: record["id"],
                )
        return out

    first = populated.get("/api/backup").json()

    fresh_tv()
    fresh = create_app(Settings(data_dir=tmp_path / "fresh"))
    with TestClient(fresh) as client:
        response = client.post(
            "/api/backup/restore", json=first, headers=restore_headers(client)
        )
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True, response.json()["problems"]

        second = client.get("/api/backup").json()

    assert normalized(second) == normalized(first)


@pytest.mark.adversarial
def test_restore_refuses_to_clobber_a_populated_instance(populated: AdminClient) -> None:
    """The common mistake is restoring onto the wrong box."""
    export = populated.get("/api/backup").json()
    response = populated.post("/api/backup/restore", json=export)
    assert response.status_code == 409
    assert "already has" in response.json()["detail"]


def test_restore_with_replace_overwrites(populated: AdminClient) -> None:
    export = populated.get("/api/backup").json()
    response = populated.post("/api/backup/restore", json={**export, "replace": True})
    assert response.status_code == 200


def test_a_restore_replaces_rather_than_merges(populated: AdminClient) -> None:
    """Restoring last week's export has to give you last week. A record that
    grew since — a stray board, an alert somebody added, a group — is not in
    the export, so it goes; the first version kept it, which made "restore"
    a merge nobody had asked for. A section the export does not speak about
    (an older, format-1 file) is left alone, which is the other half of the
    same promise."""
    export = populated.get("/api/backup").json()

    populated.put("/api/dashboards/stray", json=board("stray", ["light.a"]))
    populated.put(
        "/api/alerts/stray_alert",
        json={"name": "Stray", "entity_ids": ["binary_sensor.x"], "states": ["on"]},
    )
    populated.put("/api/groups/stray_group", json={"name": "Stray", "members": ["light.a"]})

    response = populated.post("/api/backup/restore", json={**export, "replace": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True, body["problems"]
    assert body["restored"]["deleted"] >= 3
    assert populated.get("/api/dashboards/stray").status_code == 404
    assert "stray_alert" not in {r["id"] for r in populated.get("/api/alerts").json()["alerts"]}
    assert "stray_group" not in {g["id"] for g in populated.get("/api/groups").json()["groups"]}

    # A format-1 file has only the six original sections: the alert and the
    # group it says nothing about survive it.
    populated.put(
        "/api/alerts/stray_alert",
        json={"name": "Stray", "entity_ids": ["binary_sensor.x"], "states": ["on"]},
    )
    populated.put("/api/groups/stray_group", json={"name": "Stray", "members": ["light.a"]})
    older = {
        key: export[key]
        for key in ("dashboards", "published", "profiles", "rules", "panels", "rooms")
    }
    response = populated.post(
        "/api/backup/restore", json={**older, "format_version": 1, "replace": True}
    )
    assert response.status_code == 200, response.text
    assert "stray_alert" in {r["id"] for r in populated.get("/api/alerts").json()["alerts"]}
    assert "stray_group" in {g["id"] for g in populated.get("/api/groups").json()["groups"]}


@pytest.mark.adversarial
def test_a_newer_backup_format_is_refused(populated: AdminClient) -> None:
    """Downgrading must refuse rather than silently drop unknown fields."""
    export = populated.get("/api/backup").json()
    response = populated.post(
        "/api/backup/restore", json={**export, "format_version": 99, "replace": True}
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_a_partial_restore_reports_what_failed(admin_client: AdminClient) -> None:
    """The operator needs to know which dashboard did not come back."""
    response = admin_client.post(
        "/api/backup/restore",
        json={
            "format_version": 1,
            "dashboards": [
                board("good", ["light.a"]),
                {"id": "broken", "name": ""},  # invalid
            ],
        },
    )
    body = response.json()
    assert body["ok"] is False
    assert body["restored"]["dashboards"] == 1
    assert any("broken" in problem for problem in body["problems"])


@pytest.mark.adversarial
def test_backup_endpoints_require_admin(populated: AdminClient) -> None:
    from tests.conftest import without_session

    with without_session(populated) as anon:
        assert anon.get("/api/backup").status_code == 401
        assert anon.post("/api/backup/restore", json={}).status_code in (401, 403)


# --- FR-SEC-7: the audit trail ---------------------------------------------


def test_audit_trail_is_readable(populated: AdminClient) -> None:
    entries = populated.get("/api/backup/audit").json()["entries"]
    actions = {entry["action"] for entry in entries}
    assert "panel.create" in actions
    assert "rule.save" in actions
    # Newest first.
    assert entries == sorted(entries, key=lambda entry: entry["at"], reverse=True)


def test_audit_records_who_and_when(populated: AdminClient) -> None:
    entry = next(
        entry
        for entry in populated.get("/api/backup/audit").json()["entries"]
        if entry["action"] == "rule.save"
    )
    assert entry["actor"] == "admin"
    assert entry["target"] == "motion"
    assert entry["at"]
