"""Saving in the admin has to reach the wall.

Reported directly: "when we make changes in the admin side it should update the
frontend dashboards immediately... once you 'save' the layout or change or add
whatever."

`DirectiveEngine.reload` has carried the docstring "sent on publish so panels
pick up a new dashboard version" since it was written, and nothing ever sent it.
The store changed, the panel kept showing the previous version, and the only
recovery was a power cycle — which is indistinguishable from the save not having
worked. The user hit this twice in one session: the desk board still showing only
lights, and the Tesla still in the dock, both already fixed server-side.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import lights, window_board


def board(dashboard_id: str = "kitchen", profile_id: str = "pi-15in-1080p") -> dict:
    return window_board(dashboard_id, profile_id=profile_id, tiles=lights("light.kitchen_main"))


@pytest.fixture
def panel_on(admin_client: AdminClient, app):
    """A panel pointed at a published dashboard, with a fake socket attached.

    Subscribing directly rather than opening a real WebSocket: what is under test
    is whether the handler *sends*, and a live socket would make the test about
    delivery instead.
    """

    def attach(panel_id: str, board_id: str, **panel_extra):
        admin_client.put(f"/api/dashboards/{board_id}", json=board(board_id))
        admin_client.post(f"/api/dashboards/{board_id}/publish")
        created = admin_client.post(
            "/api/panels",
            json={"id": panel_id, "name": panel_id, **panel_extra},
        )
        assert created.status_code == 201, created.text

        seen: list[dict] = []
        engine = app.state.ctx.directives
        engine.subscribe(panel_id, seen.append, kind="browser")
        return seen

    return attach


def test_publishing_reloads_the_panels_showing_that_dashboard(
    admin_client: AdminClient, panel_on
) -> None:
    seen = panel_on("kitchen-panel", "kitchen", dashboard_id="kitchen")

    response = admin_client.post("/api/dashboards/kitchen/publish")

    assert response.status_code == 200, response.text
    assert response.json()["panels_reloaded"] == 1
    assert {"type": "reload", "by": "person"} in seen


def test_publishing_leaves_a_panel_on_another_dashboard_alone(
    admin_client: AdminClient, panel_on
) -> None:
    """A wall in the bedroom must not blink because the kitchen was republished."""
    seen = panel_on("bedroom-panel", "bedroom", dashboard_id="bedroom")
    admin_client.put("/api/dashboards/kitchen", json=board("kitchen"))

    response = admin_client.post("/api/dashboards/kitchen/publish")

    assert response.json()["panels_reloaded"] == 0
    assert seen == []


def test_a_panel_showing_its_rooms_board_is_reloaded_too(
    admin_client: AdminClient, panel_on
) -> None:
    """A panel with no board of its own shows its room's, so the room's board
    is what it is actually showing and what has to be refreshed."""
    seen = panel_on("hall-panel", "kitchen", room_id="hall")
    saved = admin_client.put(
        "/api/rooms/hall", json={"id": "hall", "name": "Hall", "board_id": "kitchen"}
    )
    assert saved.status_code == 200, saved.text

    response = admin_client.post("/api/dashboards/kitchen/publish")

    assert response.json()["panels_reloaded"] == 1
    assert {"type": "reload", "by": "person"} in seen


def test_editing_a_profile_reloads_the_dashboards_that_use_it(
    admin_client: AdminClient, panel_on
) -> None:
    """A profile decides the grid, the scale and whether the device scrolls, so
    editing one relays out every board targeting it — on panels nobody is
    republishing."""
    seen = panel_on("kitchen-panel", "kitchen", dashboard_id="kitchen")
    profile = admin_client.get("/api/profiles/pi-15in-1080p").json()

    response = admin_client.put("/api/profiles/pi-15in-1080p", json=profile)

    assert response.status_code == 200, response.text
    assert response.json()["panels_reloaded"] == 1
    assert {"type": "reload", "by": "person"} in seen


def test_changing_the_ignore_list_reloads_every_panel(
    admin_client: AdminClient, panel_on
) -> None:
    """The ignore list is one house-wide record that the dock derives its
    contents from, and the runtime caches it for the life of the page. Hiding the
    Tesla and watching it stay on the wall is what made this look broken."""
    kitchen = panel_on("kitchen-panel", "kitchen", dashboard_id="kitchen")
    bedroom = panel_on("bedroom-panel", "bedroom", dashboard_id="bedroom")

    response = admin_client.put(
        "/api/ignored", json={"entity_ids": ["media_player.car_media_player"]}
    )

    assert response.status_code == 200, response.text
    assert response.json()["panels_reloaded"] == 2
    assert {"type": "reload", "by": "person"} in kitchen
    assert {"type": "reload", "by": "person"} in bedroom


def test_rolling_back_reloads_the_panel(
    admin_client: AdminClient, panel_on
) -> None:
    """Undoing a bad layout that leaves the bad layout on the wall is not an undo."""
    seen = panel_on("kitchen-panel", "kitchen", dashboard_id="kitchen")
    admin_client.put("/api/dashboards/kitchen", json=board("kitchen"))
    admin_client.post("/api/dashboards/kitchen/publish")
    versions = admin_client.get("/api/dashboards/kitchen/versions").json()["versions"]
    target = min(v["version"] for v in versions)
    seen.clear()

    response = admin_client.post(f"/api/dashboards/kitchen/rollback/{target}")

    assert response.status_code == 200, response.text
    assert {"type": "reload", "by": "person"} in seen
