"""A panel reads its own boards' entities and nobody else's — security-5.

The more-info endpoints sit behind `require_viewer` because a kiosk must open
a dialog without admin rights. That let a device token read *any* entity's
history, logbook, statistics, state and picture — a lock's comings and
goings, a person's avatar — not just its board's. `entity_scope` resolves a
panel to its boards (assigned, default, and whatever presence has it showing
now) plus the chrome, and the endpoints answer 403 outside it. A signed-in
session stays unscoped, the way the admin's picker always was.
"""

from __future__ import annotations

import time

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import lights, window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha

TOKEN_HEADER = "X-Panel-Token"  # noqa: S105 - header name, not a credential


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        yield runner.mock


def board(dashboard_id: str, entity_id: str) -> dict:
    return window_board(dashboard_id, tiles=lights(entity_id))


@pytest.fixture
def provisioned(admin_client: AdminClient, ha: MockHA) -> tuple[AdminClient, dict[str, str]]:
    """The kitchen board on the kitchen panel; a second board nobody is on."""
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    for dashboard_id, entity_id in (("kitchen", "light.kitchen_main"),
                                    ("other", "switch.kitchen_kettle")):
        assert admin_client.put(
            f"/api/dashboards/{dashboard_id}", json=board(dashboard_id, entity_id)
        ).status_code in (200, 201)
        assert admin_client.post(f"/api/dashboards/{dashboard_id}/publish").status_code == 200
    created = admin_client.post(
        "/api/panels", json={"id": "kitchen-panel", "name": "Kitchen", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text
    for _ in range(100):
        if admin_client.get("/api/ha/status").json().get("registry_synced"):
            break
        time.sleep(0.05)
    return admin_client, {TOKEN_HEADER: created.json()["token"]}


ENDPOINTS = ["/api/ha/history", "/api/ha/logbook", "/api/ha/statistics", "/api/ha/state"]


@pytest.mark.adversarial
@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_a_panel_cannot_read_an_entity_off_its_board(provisioned, endpoint: str) -> None:
    admin, headers = provisioned
    with without_session(admin) as panel:
        response = panel.get(endpoint, params={"entity_id": "lock.front_door"}, headers=headers)
    assert response.status_code == 403, response.text
    assert "not on this panel" in response.json()["detail"]


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_a_panel_reads_its_own_boards_entities(provisioned, endpoint: str) -> None:
    admin, headers = provisioned
    with without_session(admin) as panel:
        response = panel.get(endpoint, params={"entity_id": "light.kitchen_main"}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["entity_id"] == "light.kitchen_main"


@pytest.mark.parametrize("entity_id", ["light.kitchen_main", "lock.front_door"])
def test_an_admin_session_reads_everything(provisioned, entity_id: str) -> None:
    admin, _headers = provisioned
    assert admin.get("/api/ha/history", params={"entity_id": entity_id}).status_code == 200


def test_the_chrome_is_readable_too(provisioned) -> None:
    """The dock and the resting screen open more-info on speakers and people
    no tile names; those are in the panel's chrome, so they answer."""
    admin, headers = provisioned
    with without_session(admin) as panel:
        speaker = panel.get(
            "/api/ha/state", params={"entity_id": "media_player.living_room"}, headers=headers
        )
        person = panel.get("/api/ha/state", params={"entity_id": "person.sam"}, headers=headers)
    assert (speaker.status_code, person.status_code) == (200, 200)


def test_the_board_presence_has_the_panel_showing_counts(provisioned, app) -> None:
    """A presence rule can put the kitchen on another board without touching
    `panel.dashboard_id`; what the glass shows is what it may read."""
    admin, headers = provisioned
    with without_session(admin) as panel:
        before = panel.get(
            "/api/ha/state", params={"entity_id": "switch.kitchen_kettle"}, headers=headers
        )
        app.state.ctx.presence.note_shown("kitchen-panel", "other")
        after = panel.get(
            "/api/ha/state", params={"entity_id": "switch.kitchen_kettle"}, headers=headers
        )
    assert (before.status_code, after.status_code) == (403, 200)


@pytest.mark.adversarial
def test_the_picture_relay_is_scoped_the_same_way(provisioned, app) -> None:
    """A person's photo is as private as their history: 403 before the
    picture is even looked up, and an on-board entity reaches the lookup."""
    admin, headers = provisioned
    app.state.ctx.states._on_entities_event(  # noqa: SLF001
        {"a": {"lock.front_door": {"s": "locked", "a": {"entity_picture": "/api/x.jpg"}}}}
    )
    with without_session(admin) as panel:
        off_board = panel.get(
            "/api/ha/picture", params={"entity_id": "lock.front_door"}, headers=headers
        )
        on_board = panel.get(
            "/api/ha/picture", params={"entity_id": "light.kitchen_main"}, headers=headers
        )
    assert off_board.status_code == 403
    # No picture on the light: the honest 404 the relay always gave, which is
    # the point — the scope gate is the only thing that says 403.
    assert on_board.status_code == 404
