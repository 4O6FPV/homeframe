"""Soft delete and Activity (storage/trash.py, api/activity.py): a deleted screen,
room, rule or board is kept and can be put back; Activity says what changed in
plain sentences. Made-up names throughout.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.storage import trash as trash_module
from tests.doubles.boards import window_board

RULE = {
    "id": "door-rule",
    "name": "Front door open",
    "trigger": {"type": "entity_state", "entity_id": "binary_sensor.x", "to": "on"},
    "action": {"type": "toast", "message": "hi"},
    "scope": {"kind": "global"},
}


def _undo(admin_client, sentence):
    items = admin_client.get("/api/activity").json()["items"]
    item = next(i for i in items if i["sentence"] == sentence)
    assert item["undo"], item
    return item["undo"]["restore"]


def test_a_deleted_screen_comes_back_but_pairs_again(admin_client) -> None:
    made = admin_client.post("/api/panels", json={"id": "hall", "name": "Hall screen"}).json()
    assert admin_client.delete("/api/panels/hall").status_code in (200, 204)
    assert admin_client.get("/api/panels/hall").status_code == 404

    entry = _undo(admin_client, "Admin deleted the screen “Hall screen”.")
    restored = admin_client.post(f"/api/activity/restore/{entry}")
    assert restored.status_code == 200, restored.text
    assert restored.json()["sentence"] == (
        "Put back the screen “Hall screen”. Pair it again to bring it back on."
    )
    assert admin_client.get("/api/panels/hall").json()["name"] == "Hall screen"
    # The delete said its key stops working: a screen put back never comes
    # back signed in with it (a missing tablet).
    with_token = admin_client.raw.post(
        "/api/panels/hall/heartbeat", json={}, headers={"X-Panel-Token": made["token"]}
    )
    assert with_token.status_code in (401, 403)
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "Admin put back the screen “Hall screen”." in sentences
    assert "Admin added the screen “Hall screen”." in sentences


def test_a_deleted_rule_and_board_come_back(admin_client) -> None:
    admin_client.put("/api/rules/door-rule", json=RULE)
    admin_client.delete("/api/rules/door-rule")
    admin_client.post(
        f"/api/activity/restore/{_undo(admin_client, 'Admin deleted the rule “Front door open”.')}"
    )
    assert admin_client.get("/api/rules/door-rule").json()["name"] == "Front door open"

    admin_client.put("/api/dashboards/den", json=window_board("den", name="Den board"))
    admin_client.post("/api/dashboards/den/publish")
    assert admin_client.delete("/api/dashboards/den").status_code == 200
    admin_client.post(
        f"/api/activity/restore/{_undo(admin_client, 'Admin deleted the board “Den board”.')}"
    )
    assert admin_client.get("/api/dashboards/den").json()["name"] == "Den board"
    listed = {d["id"]: d for d in admin_client.get("/api/dashboards").json()["dashboards"]}
    assert listed["den"]["published_version"] is not None


def test_restoring_over_something_new_is_refused_in_words(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall screen"})
    admin_client.delete("/api/panels/hall")
    entry = _undo(admin_client, "Admin deleted the screen “Hall screen”.")
    admin_client.post("/api/panels", json={"id": "hall", "name": "New hall"})
    refused = admin_client.post(f"/api/activity/restore/{entry}")
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("A new one has taken its place")


def test_a_screen_is_kept_7_days_and_a_board_30(admin_client, monkeypatch) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall screen"})
    admin_client.delete("/api/panels/hall")
    admin_client.put("/api/dashboards/den", json=window_board("den", name="Den board"))
    admin_client.delete("/api/dashboards/den")
    later = datetime.now(UTC) + timedelta(days=8)
    monkeypatch.setattr(trash_module, "_now", lambda: later)
    sentences = [
        i["sentence"] for i in admin_client.get("/api/activity").json()["items"] if i["undo"]
    ]
    assert sentences == ["Admin deleted the board “Den board”."]


def test_the_admin_stream_sends_the_status_and_says_when_activity_moves(admin_client) -> None:
    with admin_client.raw.websocket_connect("/ws/admin") as ws:
        first = ws.receive_json()
        assert first["type"] == "status"
        assert first["status"]["counts"]["total"] == 0
        admin_client.post("/api/panels", json={"id": "hall", "name": "Hall screen"})
        ws.send_text("ping")
        seen = {ws.receive_json()["type"], ws.receive_json()["type"]}
        assert seen == {"status", "activity"}


def test_the_admin_stream_is_for_admins_only(admin_client) -> None:
    import pytest
    from starlette.websockets import WebSocketDisconnect

    admin_client.raw.cookies.clear()
    with pytest.raises(WebSocketDisconnect):
        with admin_client.raw.websocket_connect("/ws/admin") as ws:
            ws.receive_json()


def test_the_admin_stream_ends_when_the_session_does(admin_client) -> None:
    import pytest
    from starlette.websockets import WebSocketDisconnect

    with admin_client.raw.websocket_connect("/ws/admin") as ws:
        assert ws.receive_json()["type"] == "status"
        admin_client.post("/api/auth/logout-everywhere")
        ws.send_text("ping")
        with pytest.raises(WebSocketDisconnect):
            for _ in range(3):
                ws.receive_json()


def test_theme_changes_are_said_by_name_never_by_id(admin_client) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hall screen"})
    admin_client.put("/api/rooms/den", json={"id": "den", "name": "Den", "occupancy_sources": []})
    fork = admin_client.post("/api/themes/linen/fork").json()["theme"]
    admin_client.put(f"/api/themes/{fork['id']}", json={**fork, "name": "Our linen"})
    def assign(scope, target, theme):
        body = {"scope": scope, "target": target, "theme": theme}
        assert admin_client.put("/api/themes/assignments", json=body).status_code == 200

    assign("house", None, "paper")
    assign("room", "den", fork["id"])
    assign("screen", "hall", "cinema")
    admin_client.post("/api/themes/assignments/revert", json={"scope": "screen", "target": "hall"})
    assign("room", "den", None)
    admin_client.post(f"/api/themes/{fork['id']}/revert")
    admin_client.delete(f"/api/themes/{fork['id']}")

    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    for said in (
        "Admin customized the theme “Linen” as “Linen (custom)”.",
        "Admin changed the theme “Our linen”.",
        "Admin chose the theme “Paper” for the house.",
        "Admin chose a theme for the room “Den”.",
        "Admin chose the theme “Cinema” for the screen “Hall screen”.",
        "Admin put back the theme the screen “Hall screen” wore before.",
        "Admin set the room “Den” to follow the house.",
        "Admin put the theme “Our linen” back to its original.",
        "Admin deleted the theme “Our linen”.",
    ):
        assert said in sentences, (said, sentences)
    assert not any(fork["id"] in s for s in sentences)
