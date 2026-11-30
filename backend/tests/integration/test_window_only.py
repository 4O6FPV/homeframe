"""Grid boards are retired: every screen shows a window board.

A window board is one page with the window widget alone on it (api/window.py
builds them from a room). The grid boards before it — pages of tiles a packer
laid out on the panel — can no longer be saved, published, imported, rolled
back to or pointed at a screen, and the runtime no longer lays one out. The
records still on disk are kept and listed as retired: nothing deletes a
household's work behind its back.
"""

from __future__ import annotations

from dataclasses import replace

from homeframe.adminctl import _boards
from homeframe.models.dashboard import GRID_RETIRED, Dashboard, is_window_board
from tests.conftest import AdminClient
from tests.doubles.boards import seed_legacy, window_board

VIEWER_PASSWORD = "a-perfectly-fine-password"


def grid_board(dashboard_id: str = "phone") -> dict:
    return {
        "id": dashboard_id,
        "name": "Phone — Away",
        "profile_id": "iphone",
        "pages": [
            {
                "id": "away",
                "name": "Away",
                "layout": "grid",
                "grid_rows": 4,
                "widgets": [
                    {"id": "lock", "type": "lock", "x": 0, "y": 0, "w": 2, "h": 1,
                     "config": {"entity_id": "lock.front_door"}},
                    {"id": "cam", "type": "camera", "x": 0, "y": 1, "w": 2, "h": 2,
                     "config": {"camera": "frontdoor"}},
                ],
            }
        ],
    }


def publish_window(admin: AdminClient, dashboard_id: str = "kitchen-window", **extra) -> None:
    saved = admin.put(f"/api/dashboards/{dashboard_id}", json=window_board(dashboard_id, **extra))
    assert saved.status_code == 200, saved.text
    published = admin.post(f"/api/dashboards/{dashboard_id}/publish", params={"force": True})
    assert published.status_code == 200, published.text


def refused(response) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == GRID_RETIRED


# --- what a window board is -------------------------------------------------


def test_a_window_board_is_the_window_alone_on_every_page() -> None:
    assert is_window_board(Dashboard.model_validate(window_board()))
    assert not is_window_board(Dashboard.model_validate(grid_board()))
    # The window with tiles beside it is a grid page that happens to hold one.
    mixed = window_board()
    mixed["pages"][0]["widgets"].append(grid_board()["pages"][0]["widgets"][0])
    assert not is_window_board(Dashboard.model_validate(mixed))
    # And a board with no pages is nothing a screen can show.
    assert not is_window_board(Dashboard.model_validate({**window_board(), "pages": []}))


# --- authoring --------------------------------------------------------------


def test_saving_a_grid_board_is_refused(admin_client: AdminClient) -> None:
    refused(admin_client.put("/api/dashboards/phone", json=grid_board()))
    assert admin_client.get("/api/dashboards/phone").status_code == 404


def test_saving_a_window_board_works(admin_client: AdminClient) -> None:
    response = admin_client.put(
        "/api/dashboards/kitchen-window", json=window_board("kitchen-window")
    )
    assert response.status_code == 200, response.text


def test_importing_a_grid_board_is_refused(admin_client: AdminClient) -> None:
    refused(admin_client.post("/api/dashboards/import", json={"dashboard": grid_board()}))


def test_a_grid_board_on_disk_cannot_be_published_even_with_force(
    admin_client: AdminClient, app
) -> None:
    seed_legacy(app.state.ctx, grid_board(), publish=False)
    refused(admin_client.post("/api/dashboards/phone/publish", params={"force": True}))
    assert app.state.ctx.dashboards.get_published("phone") is None


def test_rolling_back_onto_a_grid_version_is_refused(admin_client: AdminClient, app) -> None:
    ctx = app.state.ctx
    old = seed_legacy(ctx, window_board("kitchen-window") | {"pages": grid_board()["pages"]})
    publish_window(admin_client)
    refused(admin_client.post(f"/api/dashboards/kitchen-window/rollback/{old.version}"))
    assert is_window_board(ctx.dashboards.get_published("kitchen-window"))


def test_the_list_says_which_boards_are_retired(admin_client: AdminClient, app) -> None:
    seed_legacy(app.state.ctx, grid_board())
    publish_window(admin_client)
    listed = admin_client.get("/api/dashboards").json()["dashboards"]
    kinds = {row["id"]: row["kind"] for row in listed}
    assert kinds == {"phone": "grid", "kitchen-window": "window"}


def test_a_presence_rule_into_a_grid_board_is_a_validation_error(
    admin_client: AdminClient, app
) -> None:
    seed_legacy(app.state.ctx, grid_board("phone-home"))
    rules = [{"when": {"viewer_home": True}, "dashboard_id": "phone-home"}]
    admin_client.put(
        "/api/dashboards/phone-window", json=window_board("phone-window", presence_rules=rules)
    )
    issues = admin_client.get("/api/dashboards/phone-window/validate").json()["issues"]
    assert "retired_target" in {issue["code"] for issue in issues}
    assert admin_client.post("/api/dashboards/phone-window/publish").status_code == 422


# --- assignment -------------------------------------------------------------


def test_a_panel_cannot_be_put_on_a_grid_board(admin_client: AdminClient, app) -> None:
    seed_legacy(app.state.ctx, grid_board())
    hall = {"id": "hall", "name": "Hall"}
    refused(admin_client.post("/api/panels", json={**hall, "dashboard_id": "phone"}))
    assert admin_client.post("/api/panels", json=hall).status_code == 201
    refused(admin_client.patch("/api/panels/hall", json={"dashboard_id": "phone"}))
    refused(
        admin_client.put(
            "/api/rooms/hall", json={"id": "hall", "name": "Hall", "board_id": "phone"}
        )
    )

    publish_window(admin_client)
    moved = admin_client.patch("/api/panels/hall", json={"dashboard_id": "kitchen-window"})
    assert moved.status_code == 200, moved.text


def test_a_phone_account_cannot_be_given_a_grid_board(admin_client: AdminClient, app) -> None:
    seed_legacy(app.state.ctx, grid_board())
    sam = {"id": "sam", "name": "Sam", "password": VIEWER_PASSWORD}
    refused(admin_client.post("/api/users", json={**sam, "dashboard_id": "phone"}))
    created = admin_client.post("/api/users", json=sam)
    assert created.status_code == 201, created.text
    refused(admin_client.patch("/api/users/sam", json={"dashboard_id": "phone"}))


def test_the_guest_board_cannot_be_a_grid_board(admin_client: AdminClient, app) -> None:
    seed_legacy(app.state.ctx, grid_board())
    refused(admin_client.put("/api/access", json={"guest_dashboard_id": "phone"}))


def test_a_rule_cannot_switch_a_screen_to_a_grid_board(admin_client: AdminClient, app) -> None:
    seed_legacy(app.state.ctx, grid_board())
    rule = {
        "id": "away",
        "name": "Away",
        "trigger": {"type": "entity_state", "entity_id": "binary_sensor.x", "to": "on"},
        "action": {"type": "switch_dashboard", "dashboard_id": "phone"},
        "scope": {"kind": "global"},
    }
    refused(admin_client.put("/api/rules/away", json=rule))
    publish_window(admin_client)
    rule["action"]["dashboard_id"] = "kitchen-window"
    assert admin_client.put("/api/rules/away", json=rule).status_code == 200


# --- what production still has ------------------------------------------------


def test_the_boards_listing_names_what_still_points_at_a_retired_board(
    admin_client: AdminClient, app, capsys
) -> None:
    ctx = app.state.ctx
    seed_legacy(ctx, grid_board())
    publish_window(admin_client)
    admin_client.post(
        "/api/panels", json={"id": "kitchen", "name": "Kitchen", "dashboard_id": "kitchen-window"}
    )
    # A phone account set before the retirement keeps its record; the listing
    # is how it is found before the deploy that would show it a retired board.
    created = admin_client.post(
        "/api/users", json={"id": "alex", "name": "Alex", "password": VIEWER_PASSWORD},
    )
    assert created.status_code == 201
    ctx.users.save(replace(ctx.users.get("alex"), dashboard_id="phone"))

    assert _boards(ctx) == 0
    # The listing's rows are the tab-separated lines (the log shares stdout).
    lines = capsys.readouterr().out.splitlines()
    rows = dict(line.split("\t", 1) for line in lines if "\t" in line)
    assert rows["phone"] == "grid (retired)\tv1\tuser alex"
    assert rows["kitchen-window"] == "window\tv1\tpanel kitchen"
    # Nothing was changed by looking.
    assert ctx.users.get("alex").dashboard_id == "phone"
    assert ctx.dashboards.get_published("phone") is not None
