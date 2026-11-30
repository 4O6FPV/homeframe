"""A save made from an old copy is refused — rooms, people, screens, settings.

Dashboards had this first (test_concurrent_edits.py). Everything else the admin
edits was last-write-wins: two tabs open on the same room, both save, and the
later one silently undid the earlier — a rename lost to a board pick sent with
the old name. Each case here is two editors that loaded the same revision.
"""

from __future__ import annotations

import pytest

from homeframe.api.revision import STALE_MESSAGE
from tests.conftest import AdminClient
from tests.doubles.boards import window_board


def _refused(response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == STALE_MESSAGE
    assert int(response.headers["X-Current-Revision"]) >= 1


def _room(admin: AdminClient, name: str, revision: int | None = None):
    return admin.put(
        "/api/rooms/kitchen",
        json={"id": "kitchen", "name": name, "occupancy_sources": []},
        params=None if revision is None else {"if_revision": revision},
    )


@pytest.mark.adversarial
def test_a_room_saved_from_an_old_copy_is_refused(admin_client: AdminClient) -> None:
    loaded = _room(admin_client, "Kitchen").json()["revision"]

    first = _room(admin_client, "Cook room", loaded)
    assert first.status_code == 200
    assert first.json()["revision"] == loaded + 1

    _refused(_room(admin_client, "Galley", loaded))
    # The first save stands.
    rooms = admin_client.get("/api/rooms").json()["rooms"]
    assert [room["name"] for room in rooms] == ["Cook room"]


def test_a_save_without_a_revision_still_counts_as_a_change(admin_client: AdminClient) -> None:
    """A caller that does not send one (a script) is not checked, but its save
    still moves the revision on, so an editor that did load one notices."""
    loaded = _room(admin_client, "Kitchen").json()["revision"]
    assert _room(admin_client, "Renamed").status_code == 200
    _refused(_room(admin_client, "From the old tab", loaded))


@pytest.mark.adversarial
def test_a_person_saved_from_an_old_copy_is_refused(admin_client: AdminClient, app) -> None:
    created = admin_client.patch(
        "/api/people/person_alex",
        json={"entity_id": "person.alex", "display_name": "Alex"},
    ).json()
    loaded = created["revision"]

    ok = admin_client.patch(
        "/api/people/person_alex", json={"display_name": "Al"}, params={"if_revision": loaded}
    )
    assert ok.status_code == 200
    _refused(
        admin_client.patch(
            "/api/people/person_alex",
            json={"display_name": "Lex"},
            params={"if_revision": loaded},
        )
    )
    assert app.state.ctx.people.get("person_alex").display_name == "Al"


@pytest.fixture
def screen(admin_client: AdminClient) -> tuple[AdminClient, str]:
    admin_client.put("/api/dashboards/kitchen", json=window_board("kitchen"))
    admin_client.post("/api/dashboards/kitchen/publish")
    created = admin_client.post(
        "/api/panels", json={"id": "hall", "name": "Hall", "dashboard_id": "kitchen"}
    )
    assert created.status_code == 201, created.text
    return admin_client, created.json()["token"]


@pytest.mark.adversarial
def test_a_screen_saved_from_an_old_copy_is_refused(screen) -> None:
    admin, _token = screen
    loaded = admin.get("/api/panels/hall").json()["revision"]

    ok = admin.patch("/api/panels/hall", json={"name": "Hallway"}, params={"if_revision": loaded})
    assert ok.status_code == 200
    assert ok.json()["revision"] == loaded + 1
    _refused(
        admin.patch("/api/panels/hall", json={"name": "Entry"}, params={"if_revision": loaded})
    )
    assert admin.get("/api/panels/hall").json()["name"] == "Hallway"


def test_a_heartbeat_does_not_make_the_admin_copy_stale(screen) -> None:
    """The screen writes its own record every few seconds. That is not an
    edit, so an open admin page must still be able to save."""
    admin, token = screen
    loaded = admin.get("/api/panels/hall").json()["revision"]
    beat = admin.raw.post(
        "/api/panels/hall/heartbeat",
        json={"memory_mb": 200.0, "fps": 60.0, "screen_state": "on"},
        headers={"X-Panel-Token": token},
    )
    assert beat.status_code == 200, beat.text
    assert admin.get("/api/panels/hall").json()["revision"] == loaded

    ok = admin.patch("/api/panels/hall", json={"name": "Hallway"}, params={"if_revision": loaded})
    assert ok.status_code == 200, ok.text


@pytest.mark.adversarial
def test_appearance_saved_from_an_old_copy_is_refused(admin_client: AdminClient) -> None:
    current = admin_client.get("/api/appearance").json()
    loaded = current["revision"]

    ok = admin_client.put(
        "/api/appearance", json={**current, "hour12": False}, params={"if_revision": loaded}
    )
    assert ok.status_code == 200
    assert ok.json()["revision"] == loaded + 1
    _refused(
        admin_client.put(
            "/api/appearance", json={**current, "hour12": True}, params={"if_revision": loaded}
        )
    )
    assert admin_client.get("/api/appearance").json()["hour12"] is False


@pytest.mark.adversarial
def test_network_settings_saved_from_an_old_copy_are_refused(admin_client: AdminClient) -> None:
    current = admin_client.get("/api/setup/network").json()
    loaded = current.pop("revision")
    current.pop("needs_restart")

    ok = admin_client.put(
        "/api/setup/network",
        json={**current, "trusted_local_cidrs": "10.0.0.0/8"},
        params={"if_revision": loaded},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["revision"] == loaded + 1
    _refused(
        admin_client.put(
            "/api/setup/network",
            json={**current, "trusted_local_cidrs": "172.16.0.0/12"},
            params={"if_revision": loaded},
        )
    )
    saved = admin_client.get("/api/setup/network").json()
    assert saved["trusted_local_cidrs"] == "10.0.0.0/8"
