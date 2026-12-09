"""The backup carries every non-secret collection in the store (api/backup_more.py)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from homeframe.api import backup_more
from homeframe.app import create_app
from homeframe.core.settings import Settings
from homeframe.tv import store as tv_db
from tests.integration.test_scale_and_backup import restore_headers


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir(exist_ok=True)


FEATURE_RECORDS = {
    "sleep": {"id": "bedroom", "enabled": True, "bed_entities": ["binary_sensor.bed"]},
    "alarms": {"id": "weekday", "time": "06:30", "days": [0, 1, 2, 3, 4]},
    "eink_displays": {"id": "hall", "name": "Hall"},
    "cook": {"id": "session", "recipe": "soup"},
}


def test_every_collection_on_disk_is_exported_or_excluded_for_a_reason(admin_client, app):
    ctx = app.state.ctx
    for name, record in FEATURE_RECORDS.items():
        ctx.store.collection(name).put(record["id"], record)
    export = admin_client.get("/api/backup").json()
    assert export["format_version"] == 4
    for name, record in FEATURE_RECORDS.items():
        assert record["id"] in {r["id"] for r in export["collections"][name]}, name
    # Walk the store: whatever directory a feature made, the backup has it.
    for name in backup_more.collection_names(ctx):
        assert (name in backup_more.NAMED or name in backup_more.EXCLUDED
                or name in export["collections"]), f"{name} is in no backup section"
    assert set(backup_more.EXCLUDED) == {"users", "api_tokens", "invites", "oauth_grants"}
    assert "users" not in export["collections"]


def test_a_record_with_a_secret_looking_key_stays_behind(admin_client, app):
    app.state.ctx.store.collection("music_mode").put("x", {"id": "x", "api_key": "k"})
    export = admin_client.get("/api/backup").json()
    assert all(r["id"] != "x" for r in export["collections"].get("music_mode", []))


def test_the_rest_of_the_store_and_the_notes_restore_on_a_fresh_instance(
    admin_client, app, tmp_path, monkeypatch,
):
    ctx = app.state.ctx
    for name, record in FEATURE_RECORDS.items():
        ctx.store.collection(name).put(record["id"], record)
    tv_db.x("insert into notes (id, text, rooms, created, expires) values (?,?,?,?,?)",
            "n1", "Dentist at 4", '["all"]', 1.0, 0)
    export = admin_client.get("/api/backup").json()
    assert [n["text"] for n in export["notes"]] == ["Dentist at 4"]

    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "fresh" / "tv"))
    fresh = create_app(Settings(data_dir=tmp_path / "fresh"))
    with TestClient(fresh) as client:
        response = client.post("/api/backup/restore", json=export,
                               headers=restore_headers(client))
        body = response.json()
        assert body["ok"] is True, body["problems"]
        assert body["restart_needed"] is True
        store = fresh.state.ctx.store
        for name, record in FEATURE_RECORDS.items():
            assert store.collection(name).get(record["id"])["id"] == record["id"]
        assert [r["text"] for r in tv_db.q("select text from notes")] == ["Dentist at 4"]
