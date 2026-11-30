"""Concurrent edits — defined conflict handling, no lost updates.

Closes the P1 left open at the M3 gate. Two admins editing one dashboard was
last-write-wins, which loses work silently: the editor whose save was discarded
gets a success response and no indication anything happened.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import window_board


def board(name: str = "Kitchen", tiles: list | None = None) -> dict:
    return window_board("kitchen", name=name, tiles=tiles)


def tile(entity: str) -> dict:
    return {"kind": "light", "entity": entity}


def test_revision_increments_on_every_write(admin_client: AdminClient) -> None:
    first = admin_client.put("/api/dashboards/kitchen", json=board()).json()
    assert first["revision"] == 1

    second = admin_client.put("/api/dashboards/kitchen", json=board("Renamed")).json()
    assert second["revision"] == 2


def test_save_without_a_revision_still_works(admin_client: AdminClient) -> None:
    """Omitting the check keeps the simple path simple — a single editor, or a
    script, should not have to participate in concurrency control."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    response = admin_client.put("/api/dashboards/kitchen", json=board("Renamed"))
    assert response.status_code == 200


def test_matching_revision_is_accepted(admin_client: AdminClient) -> None:
    created = admin_client.put("/api/dashboards/kitchen", json=board()).json()
    response = admin_client.put(
        "/api/dashboards/kitchen",
        json=board("Renamed"),
        params={"if_revision": created["revision"]},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed"


@pytest.mark.adversarial
def test_stale_save_is_refused_and_loses_nothing(admin_client: AdminClient) -> None:
    """The headline case: two editors load the same document, both save."""
    created = admin_client.put(
        "/api/dashboards/kitchen", json=board(tiles=[tile("light.a")])
    ).json()
    loaded_revision = created["revision"]

    # Editor A saves first and succeeds.
    a = admin_client.put(
        "/api/dashboards/kitchen",
        json=board("Editor A", tiles=[tile("light.a"), tile("light.b")]),
        params={"if_revision": loaded_revision},
    )
    assert a.status_code == 200

    # Editor B, working from the same starting revision, is refused.
    b = admin_client.put(
        "/api/dashboards/kitchen",
        json=board("Editor B", tiles=[tile("light.a")]),
        params={"if_revision": loaded_revision},
    )
    assert b.status_code == 409
    assert "changed since you loaded it" in b.json()["detail"]
    # The response says where to resync from.
    assert b.headers["X-Current-Revision"] == str(loaded_revision + 1)

    # A's work survived intact — this is the "no lost updates" half.
    current = admin_client.get("/api/dashboards/kitchen").json()
    assert current["name"] == "Editor A"
    assert len(current["pages"][0]["widgets"][0]["config"]["tiles"]) == 2


@pytest.mark.adversarial
def test_editor_can_recover_by_reloading(admin_client: AdminClient) -> None:
    """A conflict must be resolvable, not a dead end."""
    created = admin_client.put("/api/dashboards/kitchen", json=board()).json()
    admin_client.put(
        "/api/dashboards/kitchen", json=board("Other"), params={"if_revision": created["revision"]}
    )

    conflict = admin_client.put(
        "/api/dashboards/kitchen", json=board("Mine"), params={"if_revision": created["revision"]}
    )
    assert conflict.status_code == 409

    fresh = admin_client.get("/api/dashboards/kitchen").json()
    retry = admin_client.put(
        "/api/dashboards/kitchen", json=board("Mine"), params={"if_revision": fresh["revision"]}
    )
    assert retry.status_code == 200
    assert admin_client.get("/api/dashboards/kitchen").json()["name"] == "Mine"


@pytest.mark.adversarial
def test_publish_does_not_mask_an_intervening_edit(admin_client: AdminClient) -> None:
    """`version` counts publishes and `revision` counts writes; conflating them
    would let a publish between two edits hide the conflict."""
    created = admin_client.put("/api/dashboards/kitchen", json=board()).json()
    admin_client.post("/api/dashboards/kitchen/publish")

    # A publish bumps `version` and writes the draft, so the revision moved.
    stale = admin_client.put(
        "/api/dashboards/kitchen", json=board("Stale"), params={"if_revision": created["revision"]}
    )
    assert stale.status_code == 409


@pytest.mark.adversarial
def test_conflict_on_a_dashboard_that_does_not_exist_yet(admin_client: AdminClient) -> None:
    """A first save with a revision check must create, not 409 — there is
    nothing to conflict with."""
    response = admin_client.put(
        "/api/dashboards/brand-new",
        json={**board(), "id": "brand-new"},
        params={"if_revision": 0},
    )
    assert response.status_code == 200
