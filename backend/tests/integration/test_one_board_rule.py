"""Which board a screen shows: one rule (Phase 4, 2026-10-30).

A screen's own pick, else its room's board, then that board's presence rules;
every serve path and the admin's "who sees what" give the same answer, with
the reason. A screen is never left with no board, a room's board is a
published window board, and the old fallback field is folded in once.
"""

from __future__ import annotations

from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.models.panel import PANEL_COLLECTION, PANEL_SCHEMA_VERSION
from homeframe.rules import board_migrate
from tests.doubles.boards import window_board


def _publish(admin, board_id: str) -> None:
    assert admin.put(f"/api/dashboards/{board_id}", json=window_board(board_id)).status_code == 200
    assert (
        admin.post(f"/api/dashboards/{board_id}/publish", params={"force": True}).status_code == 200
    )


def _room(admin, room_id: str, **extra):
    return admin.put(
        f"/api/rooms/{room_id}", json={"id": room_id, "name": room_id.title(), **extra}
    )


def _who(admin, screen_id: str) -> dict:
    screens = admin.get("/api/boards/who-sees-what").json()["screens"]
    return next(s for s in screens if s["id"] == screen_id)


def _served(admin, token: str) -> str:
    response = admin.raw.get("/panel", headers={"X-Panel-Token": token}, follow_redirects=False)
    assert response.status_code == 303, response.text
    return response.headers["location"]


def test_a_screen_shows_its_rooms_board_unless_it_picks_its_own(admin_client, app) -> None:
    _publish(admin_client, "kitchen-window")
    _publish(admin_client, "office-window")
    assert _room(admin_client, "kitchen", board_id="kitchen-window").status_code == 200
    token = admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "room_id": "kitchen"}
    ).json()["token"]

    assert _served(admin_client, token).endswith("/dashboards/kitchen-window")
    who = _who(admin_client, "wall")
    assert (who["board_id"], who["source"], who["reason"]) == (
        "kitchen-window",
        "room",
        "its room's board (Kitchen)",
    )
    assert who["matches"] is True

    assert (
        admin_client.patch("/api/panels/wall", json={"dashboard_id": "office-window"}).status_code
        == 200
    )
    assert _served(admin_client, token).endswith("/dashboards/office-window")
    assert _who(admin_client, "wall")["reason"] == "picked for this screen"

    # Clearing its own pick sends it back to the room's board, straight away.
    seen: list[dict] = []
    app.state.ctx.directives.subscribe("wall", seen.append, kind="browser")
    assert admin_client.patch("/api/panels/wall", json={"dashboard_id": None}).status_code == 200
    assert any(
        d.get("dashboard_id") == "kitchen-window" for d in seen if d.get("type") == "reassign"
    )


def test_a_screen_is_never_left_without_a_board(admin_client) -> None:
    _publish(admin_client, "kitchen-window")
    admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "dashboard_id": "kitchen-window"}
    )
    refused = admin_client.patch("/api/panels/wall", json={"dashboard_id": None})
    assert refused.status_code == 422
    assert "room has no board" in refused.json()["detail"]
    assert admin_client.get("/api/panels/wall").json()["dashboard_id"] == "kitchen-window"


def test_a_rooms_board_must_be_a_published_window_and_survives_a_rename(admin_client) -> None:
    assert (
        admin_client.put("/api/dashboards/draft-only", json=window_board("draft-only")).status_code
        == 200
    )
    assert _room(admin_client, "kitchen", board_id="draft-only").status_code == 422
    _publish(admin_client, "kitchen-window")
    assert _room(admin_client, "kitchen", board_id="kitchen-window").status_code == 200
    # The Rooms page renames with id + name only: the board stays.
    assert (
        admin_client.put("/api/rooms/kitchen", json={"id": "kitchen", "name": "Galley"}).status_code
        == 200
    )
    assert admin_client.get("/api/rooms").json()["rooms"][0]["board_id"] == "kitchen-window"


def test_changing_a_rooms_board_moves_the_screens_that_follow_it(admin_client, app) -> None:
    _publish(admin_client, "kitchen-window")
    _publish(admin_client, "office-window")
    _room(admin_client, "kitchen", board_id="kitchen-window")
    token = admin_client.post(
        "/api/panels", json={"id": "wall", "name": "Wall", "room_id": "kitchen"}
    ).json()["token"]
    _served(admin_client, token)
    seen: list[dict] = []
    app.state.ctx.directives.subscribe("wall", seen.append, kind="browser")

    _room(admin_client, "kitchen", board_id="office-window")

    assert any(
        d.get("dashboard_id") == "office-window" for d in seen if d.get("type") == "reassign"
    )


def test_a_rooms_board_cannot_be_deleted_from_under_it(admin_client) -> None:
    _publish(admin_client, "kitchen-window")
    _room(admin_client, "kitchen", board_id="kitchen-window")
    refused = admin_client.delete("/api/dashboards/kitchen-window")
    assert refused.status_code == 409
    assert "the Kitchen room" in refused.json()["detail"]


def test_the_old_fallback_and_shared_room_boards_are_folded_in_once(admin_client, app) -> None:
    ctx = app.state.ctx
    _publish(admin_client, "kitchen-window")
    _publish(admin_client, "office-window")
    _room(admin_client, "kitchen")
    _room(admin_client, "office")
    admin_client.post(
        "/api/panels",
        json={"id": "a", "name": "A", "room_id": "kitchen", "dashboard_id": "kitchen-window"},
    )
    admin_client.post(
        "/api/panels",
        json={"id": "b", "name": "B", "room_id": "kitchen", "dashboard_id": "kitchen-window"},
    )
    admin_client.post(
        "/api/panels",
        json={"id": "c", "name": "C", "room_id": "office", "dashboard_id": "office-window"},
    )
    admin_client.post(
        "/api/panels",
        json={"id": "d", "name": "D", "room_id": "office", "dashboard_id": "kitchen-window"},
    )
    admin_client.post("/api/panels", json={"id": "e", "name": "E"})
    # A record from before: only the fallback set.
    raw = ctx.store.collection(PANEL_COLLECTION, current_version=PANEL_SCHEMA_VERSION)
    raw.put("e", {**raw.get("e"), "dashboard_id": None, "default_dashboard_id": "office-window"})
    # Startup already ran it on an empty house; run it again on this one.
    config = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
    if config.exists(board_migrate.MARKER):
        config.delete(board_migrate.MARKER)

    done = board_migrate.run(ctx)

    assert done == {"folded_fallbacks": ["e"], "room_boards": {"kitchen": "kitchen-window"}}
    assert ctx.panels.get("e").dashboard_id == "office-window"
    assert ctx.panels.get_room("kitchen").board_id == "kitchen-window"
    assert ctx.panels.get("a").dashboard_id is None and ctx.panels.get("b").dashboard_id is None
    # The office's screens disagree: no room board, picks kept.
    assert ctx.panels.get_room("office").board_id is None
    assert ctx.panels.get("c").dashboard_id == "office-window"
    assert _who(admin_client, "a")["reason"] == "its room's board (Kitchen)"
    # Once only.
    assert board_migrate.run(ctx) == done
