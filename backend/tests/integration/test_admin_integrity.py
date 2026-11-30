"""The admin API keeps the house consistent (the shore-up audit, 2026-10-30).

Pinned: a refused rename cannot change a password; an id that cannot exist is
a 404, never a 500; null clears a screen's room; boards, rooms and albums that
something still uses are refused, by name; a deleted TV leaves nothing behind;
uploads that are not pictures are said as such; a TV that does not answer is a
502; and every admin change reaches the audit trail.
"""

from __future__ import annotations

import pytest

from homeframe.tv import adb, deploy, devices
from tests.conftest import ADMIN_PASSWORD, ADMIN_USER, without_session
from tests.doubles.boards import window_board


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


def _publish(admin, board_id: str = "kitchen-window") -> None:
    assert admin.put(f"/api/dashboards/{board_id}", json=window_board(board_id)).status_code == 200
    assert (
        admin.post(f"/api/dashboards/{board_id}/publish", params={"force": True}).status_code == 200
    )


def _room(admin, room_id: str = "kitchen") -> None:
    assert (
        admin.put(
            f"/api/rooms/{room_id}", json={"id": room_id, "name": room_id.title()}
        ).status_code
        == 200
    )


# --- the account -------------------------------------------------------------


@pytest.mark.parametrize(("new_username", "code"), [("Alex Smith", 422), ("admin2", 409)])
def test_a_refused_rename_leaves_the_password_alone(admin_client, new_username, code) -> None:
    if code == 409:
        admin_client.post("/api/users", json={"id": "admin2", "name": "Two", "password": "x" * 16})
    response = admin_client.post(
        "/api/auth/password",
        json={"current_password": ADMIN_PASSWORD, "new_password": "a-whole-new-password",
              "new_username": new_username},
    )
    assert response.status_code == code, response.text
    # Still signed in, and the old password still works.
    assert admin_client.get("/api/auth/me").status_code == 200
    with without_session(admin_client) as raw:
        login = raw.post(
            "/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
        )
        assert login.status_code == 200


def test_an_email_at_the_sign_in_box_is_a_wrong_login_not_a_crash(admin_client) -> None:
    with without_session(admin_client) as raw:
        response = raw.post(
            "/api/auth/login", json={"username": "alex@example.com", "password": "x"}
        )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "path", ["/api/dashboards/-x", "/api/profiles/-x", "/api/alerts/-x", "/api/screensavers/nope",
             "/api/users/-x"],
)
def test_an_id_that_cannot_exist_is_not_found(admin_client, path) -> None:
    assert admin_client.delete(path).status_code == 404


# --- screens, boards, rooms ---------------------------------------------------


def test_null_clears_a_screens_room(admin_client) -> None:
    _room(admin_client)
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    admin_client.patch("/api/panels/hall", json={"room_id": "kitchen"})
    cleared = admin_client.patch("/api/panels/hall", json={"room_id": None})
    assert cleared.status_code == 200
    assert admin_client.get("/api/panels/hall").json()["room_id"] is None
    # Fields that were not sent are left alone.
    admin_client.patch("/api/panels/hall", json={"room_id": "kitchen"})
    admin_client.patch("/api/panels/hall", json={"name": "Hall"})
    assert admin_client.get("/api/panels/hall").json()["room_id"] == "kitchen"


def test_a_board_a_screen_shows_cannot_be_deleted(admin_client) -> None:
    _publish(admin_client)
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    admin_client.patch("/api/panels/hall", json={"dashboard_id": "kitchen-window"})
    refused = admin_client.delete("/api/dashboards/kitchen-window")
    assert refused.status_code == 409
    assert "the screen Hallway" in refused.json()["detail"]
    # Its room has no board, so taking the screen's away would blank it.
    assert admin_client.patch("/api/panels/hall", json={"dashboard_id": None}).status_code == 422
    admin_client.delete("/api/panels/hall")
    assert admin_client.delete("/api/dashboards/kitchen-window").status_code == 200


def test_a_room_with_screens_in_it_cannot_be_deleted(admin_client) -> None:
    assert admin_client.delete("/api/rooms/nowhere").status_code == 404
    _room(admin_client)
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    admin_client.patch("/api/panels/hall", json={"room_id": "kitchen"})
    admin_client.post("/api/tv-hub/tvs", json={"id": "office", "room": "kitchen", "name": "Office"})
    refused = admin_client.delete("/api/rooms/kitchen")
    assert refused.status_code == 409
    assert "Hallway, Office are in this room" in refused.json()["detail"]


# --- TVs, albums, uploads -------------------------------------------------------


def test_a_tv_needs_a_real_id_and_a_name(admin_client) -> None:
    for body in ({"id": "../x y", "room": "x", "name": "X"}, {"id": "ok", "room": "x", "name": ""}):
        assert admin_client.post("/api/tv-hub/tvs", json=body).status_code == 422


def test_a_deleted_tv_leaves_the_update_queue(admin_client) -> None:
    assert admin_client.delete("/api/tv-hub/tvs/nope").status_code == 404
    admin_client.post("/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office"})
    deploy._idle_queue.add("office")
    try:
        assert admin_client.delete("/api/tv-hub/tvs/office").status_code == 200
        assert "office" not in deploy._idle_queue
    finally:
        deploy._idle_queue.discard("office")


def test_an_album_a_screensaver_shows_cannot_be_deleted(admin_client) -> None:
    assert admin_client.delete("/api/tv-hub/albums/nope").status_code == 404
    album = admin_client.post("/api/tv-hub/albums", json={"name": "Family"}).json()["id"]
    saver = admin_client.post("/api/screensavers", json={"name": "Walls", "albums": [album]})
    assert saver.status_code == 201, saver.text
    refused = admin_client.delete(f"/api/tv-hub/albums/{album}")
    assert refused.status_code == 409
    assert "the Walls screensaver" in refused.json()["detail"]


def test_files_that_are_not_pictures_are_said_as_such(admin_client) -> None:
    album = admin_client.post("/api/tv-hub/albums", json={"name": "Family"}).json()["id"]
    upload = admin_client.post(
        f"/api/tv-hub/albums/{album}/images",
        files=[("files", ("clip.mov", b"not a picture", "video/quicktime"))],
    )
    assert upload.status_code == 422
    assert "clip.mov" in upload.json()["detail"]
    icon = admin_client.post(
        "/api/tv-hub/icons/com.example", files={"file": ("x.png", b"nope", "image/png")}
    )
    assert icon.status_code == 422
    apk = admin_client.post(
        "/api/tv-hub/apk", files={"file": ("x.apk", b"not a zip", "application/octet-stream")}
    )
    assert apk.status_code == 422


def test_a_tv_that_does_not_answer_is_a_bad_gateway(admin_client, monkeypatch) -> None:
    admin_client.post("/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office"})

    async def target(*_args, **_kwargs):
        return "192.0.2.1:5555"

    async def timed_out(*_args, **_kwargs):
        raise adb.AdbError("adb shell timed out")

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(adb, "shell", timed_out)
    response = admin_client.post("/api/tv-hub/tvs/office/remote/key", json={"key": "home"})
    assert response.status_code == 502
    assert "did not answer" in response.json()["detail"]


# --- the audit trail ------------------------------------------------------------


def test_every_admin_change_reaches_the_audit_trail(admin_client) -> None:
    admin_client.post("/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office"})
    admin_client.delete("/api/tv-hub/tvs/nope")
    entries = admin_client.get("/api/backup/audit").json()["entries"]
    actions = {(e["action"], e["target"], e["outcome"]) for e in entries}
    assert ("POST /api/tv-hub/tvs", None, "ok") in actions
    assert ("DELETE /api/tv-hub/tvs/{tv_id}", "nope", "failed 404") in actions
    # A route that writes its own entry is not written twice.
    _room(admin_client)
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    admin_client.patch("/api/panels/hall", json={"name": "Hall"})
    entries = admin_client.get("/api/backup/audit").json()["entries"]
    assert [e["action"] for e in entries].count("panel.update") == 1
    assert not any(e["action"] == "PATCH /api/panels/{panel_id}" for e in entries)
