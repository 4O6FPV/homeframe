"""Dashboard CRUD, draft/publish, rollback — FR-B-5, FR-B-6, FR-B-10, NFR-10."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import AdminClient
from tests.doubles.boards import lights, window_board, window_pages


def board(dashboard_id: str = "kitchen", **overrides) -> dict:
    base = window_board(dashboard_id, name="Kitchen", tiles=lights("light.kitchen_main"))
    return {**base, **overrides}


# --- profiles --------------------------------------------------------------


def test_default_profiles_are_seeded(admin_client: AdminClient) -> None:
    profiles = admin_client.get("/api/profiles").json()["profiles"]
    assert {p["id"] for p in profiles} == {
        "pi-15in-1080p",
        "small-5in",
        "tv-35in-4k",
        "iphone",
        "ipad",
    }


def test_profile_crud(admin_client: AdminClient) -> None:
    custom = {
        "id": "hallway-5in",
        "name": "Hallway 5 inch",
        "width": 800,
        "height": 480,
        "scale": 1.25,
        "device_class": "pi-hdmi",
    }
    assert admin_client.put("/api/profiles/hallway-5in", json=custom).status_code == 200
    assert admin_client.get("/api/profiles/hallway-5in").json()["width"] == 800
    assert admin_client.delete("/api/profiles/hallway-5in").status_code == 200
    assert admin_client.get("/api/profiles/hallway-5in").status_code == 404


def test_profile_in_use_cannot_be_deleted(admin_client: AdminClient) -> None:
    """Deleting a profile out from under a dashboard would orphan it."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    response = admin_client.delete("/api/profiles/pi-15in-1080p")
    assert response.status_code == 409
    assert "kitchen" in response.json()["detail"]


# --- dashboard CRUD --------------------------------------------------------


def test_create_and_read_dashboard(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/dashboards/kitchen", json=board()).status_code == 200
    fetched = admin_client.get("/api/dashboards/kitchen").json()
    assert fetched["name"] == "Kitchen"
    assert fetched["schema_version"] == 1
    window = fetched["pages"][0]["widgets"][0]
    assert window["type"] == "window"
    assert window["config"]["tiles"][0]["entity"] == "light.kitchen_main"


def test_list_dashboards_reports_publish_state(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board())
    listed = admin_client.get("/api/dashboards").json()["dashboards"]
    assert listed[0]["published"] is False
    assert listed[0]["widget_count"] == 1

    admin_client.post("/api/dashboards/kitchen/publish")
    listed = admin_client.get("/api/dashboards").json()["dashboards"]
    assert listed[0]["published"] is True


def test_list_dashboards_reports_live_version_and_drift(admin_client: AdminClient) -> None:
    """The list says what the wall shows and whether the draft has moved on.

    Publish re-saves the draft one version ahead, so the comparison has to be
    by content — a freshly published board must read as clean, and only an
    edit after that may mark it as carrying unpublished changes.
    """
    admin_client.put("/api/dashboards/kitchen", json=board())
    row = admin_client.get("/api/dashboards").json()["dashboards"][0]
    assert row["published_version"] is None
    assert row["has_unpublished_changes"] is False
    assert row["pages"] == [{"id": "home", "name": "Home"}]

    admin_client.post("/api/dashboards/kitchen/publish")
    row = admin_client.get("/api/dashboards").json()["dashboards"][0]
    assert row["published_version"] == 1
    assert row["has_unpublished_changes"] is False

    draft = admin_client.get("/api/dashboards/kitchen").json()
    draft["name"] = "Kitchen, renamed"
    assert admin_client.put("/api/dashboards/kitchen", json=draft).status_code == 200
    row = admin_client.get("/api/dashboards").json()["dashboards"][0]
    assert row["published_version"] == 1
    assert row["has_unpublished_changes"] is True


def test_delete_dashboard(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board())
    admin_client.post("/api/dashboards/kitchen/publish")
    assert admin_client.delete("/api/dashboards/kitchen").status_code == 200
    assert admin_client.get("/api/dashboards/kitchen").status_code == 404


def test_id_mismatch_rejected(admin_client: AdminClient) -> None:
    response = admin_client.put("/api/dashboards/kitchen", json=board("bedroom"))
    assert response.status_code == 400


def test_unknown_profile_rejected(admin_client: AdminClient) -> None:
    response = admin_client.put(
        "/api/dashboards/kitchen", json=board(profile_id="does-not-exist")
    )
    assert response.status_code == 422


def test_export_round_trips(admin_client: AdminClient) -> None:
    """NFR-10: full export contains everything needed to restore."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    admin_client.post("/api/dashboards/kitchen/publish")

    export = admin_client.get("/api/export").json()
    assert len(export["dashboards"]) == 1
    assert len(export["published"]) == 1
    assert len(export["profiles"]) == 5
    assert export["schema_version"] == 1


# --- draft / publish (FR-B-6) ---------------------------------------------


def test_editing_a_draft_does_not_change_what_panels_show(
    admin_client: AdminClient, app
) -> None:
    """The headline FR-B-6 criterion."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    admin_client.post("/api/dashboards/kitchen/publish")

    published_before = app.state.ctx.dashboards.get_published("kitchen")
    assert published_before.name == "Kitchen"

    # Edit the draft — heavily.
    admin_client.put(
        "/api/dashboards/kitchen",
        json=board(name="Kitchen WIP", pages=window_pages(lights("light.a", "light.b"))),
    )

    published_after = app.state.ctx.dashboards.get_published("kitchen")
    assert published_after.name == "Kitchen"
    assert published_after.widget_count == 1
    assert app.state.ctx.dashboards.get_draft("kitchen").name == "Kitchen WIP"


def test_publish_then_rollback_restores_prior_version(admin_client: AdminClient, app) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board(name="Version One"))
    first = admin_client.post("/api/dashboards/kitchen/publish").json()["version"]

    admin_client.put("/api/dashboards/kitchen", json=board(name="Version Two"))
    admin_client.post("/api/dashboards/kitchen/publish")
    assert app.state.ctx.dashboards.get_published("kitchen").name == "Version Two"

    rolled = admin_client.post(f"/api/dashboards/kitchen/rollback/{first}")
    assert rolled.status_code == 200
    assert app.state.ctx.dashboards.get_published("kitchen").name == "Version One"


def test_version_history_is_listed(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board(name="One"))
    admin_client.post("/api/dashboards/kitchen/publish")
    admin_client.put("/api/dashboards/kitchen", json=board(name="Two"))
    admin_client.post("/api/dashboards/kitchen/publish")

    versions = admin_client.get("/api/dashboards/kitchen/versions").json()["versions"]
    assert [v["name"] for v in versions] == ["Two", "One"]  # newest first


def test_rollback_moves_version_forward_not_backward(admin_client: AdminClient) -> None:
    """Reusing an old version number would make two documents share a snapshot."""
    admin_client.put("/api/dashboards/kitchen", json=board(name="One"))
    v1 = admin_client.post("/api/dashboards/kitchen/publish").json()["version"]
    admin_client.put("/api/dashboards/kitchen", json=board(name="Two"))
    v2 = admin_client.post("/api/dashboards/kitchen/publish").json()["version"]

    restored = admin_client.post(f"/api/dashboards/kitchen/rollback/{v1}").json()
    assert restored["version"] > v2


def test_version_snapshot_keeps_its_dashboard_identity(admin_client: AdminClient, app) -> None:
    """Regression: snapshots are stored as `<id>--v<n>`, and the record store
    forces `id` to match the filename. If that storage key leaks out as the
    dashboard's identity, rollback writes a phantom `kitchen--v1` dashboard and
    the real one silently never changes."""
    admin_client.put("/api/dashboards/kitchen", json=board(name="One"))
    admin_client.post("/api/dashboards/kitchen/publish")

    snapshot = app.state.ctx.dashboards.get_version("kitchen", 1)
    assert snapshot.id == "kitchen"

    # And no phantom dashboard was ever created by a rollback.
    admin_client.put("/api/dashboards/kitchen", json=board(name="Two"))
    admin_client.post("/api/dashboards/kitchen/publish")
    admin_client.post("/api/dashboards/kitchen/rollback/1")
    assert [d["id"] for d in admin_client.get("/api/dashboards").json()["dashboards"]] == [
        "kitchen"
    ]


def test_draft_save_does_not_reset_the_version_counter(admin_client: AdminClient, app) -> None:
    """Regression: `version` is server state. Honouring the client's copy reset
    it to 1 on every save, so two publishes wrote the same snapshot id and
    destroyed history."""
    admin_client.put("/api/dashboards/kitchen", json=board(name="One"))
    admin_client.post("/api/dashboards/kitchen/publish")
    admin_client.put("/api/dashboards/kitchen", json=board(name="Two"))
    admin_client.post("/api/dashboards/kitchen/publish")

    versions = app.state.ctx.dashboards.list_versions("kitchen")
    assert [v.version for v in versions] == [2, 1]
    assert [v.name for v in versions] == ["Two", "One"]


def test_publish_missing_dashboard_404s(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/dashboards/ghost/publish").status_code == 404


def test_rollback_to_unknown_version_404s(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board())
    admin_client.post("/api/dashboards/kitchen/publish")
    assert admin_client.post("/api/dashboards/kitchen/rollback/999").status_code == 404


# --- validation (FR-B-10, FR-HA-9) ----------------------------------------


def test_validate_flags_dead_entities(admin_client: AdminClient, app) -> None:
    from homeframe.ha.registry import build_snapshot

    app.state.ctx.registry._snapshot = build_snapshot(  # noqa: SLF001
        [{"entity_id": "light.kitchen_main", "original_name": "Kitchen Main"}], [], []
    )

    admin_client.put(
        "/api/dashboards/kitchen",
        json=board(pages=window_pages(lights("light.kitchen_main", "light.was_deleted"))),
    )

    result = admin_client.get("/api/dashboards/kitchen/validate").json()
    assert result["ok"] is False
    dead = [i for i in result["issues"] if i["code"] == "dead_entity"]
    assert [i["entity_id"] for i in dead] == ["light.was_deleted"]
    assert result["widget_count"] == 1
    assert result["entity_count"] == 2


def test_validate_reports_cost_telemetry(admin_client: AdminClient, app) -> None:
    """FR-B-10: the editor shows a 'weight' (widget + stream count)."""
    from homeframe.ha.registry import build_snapshot

    app.state.ctx.registry._snapshot = build_snapshot(  # noqa: SLF001
        [{"entity_id": "camera.front_door"}, {"entity_id": "light.a"}], [], []
    )
    admin_client.put(
        "/api/dashboards/kitchen",
        json=board(
            background={"kind": "camera", "value": "camera.front_door"},
            pages=window_pages(lights("light.a")),
        ),
    )
    result = admin_client.get("/api/dashboards/kitchen/validate").json()
    assert result["widget_count"] == 1
    assert result["stream_count"] == 1  # the camera background
    assert result["ok"] is True


def test_validate_warns_when_registry_unavailable(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board())
    result = admin_client.get("/api/dashboards/kitchen/validate").json()
    assert any(i["code"] == "registry_unavailable" for i in result["issues"])


# --- adversarial: malformed documents ------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "bad",
    [
        {"pages": [{"id": "p", "name": "P", "widgets": [
            {"id": "a", "type": "light", "x": 0, "y": 0, "w": 4, "h": 2},
            {"id": "a", "type": "light", "x": 4, "y": 0, "w": 4, "h": 2},
        ]}]},                                                    # duplicate widget ids
        {"pages": [{"id": "same", "name": "A"}, {"id": "same", "name": "B"}]},  # dup pages
        {"name": ""},                                            # empty name
        {"pages": "not-a-list"},                                 # wrong type
        {"pages": [{"id": "p", "name": "P", "widgets": [
            {"id": "w", "type": "light", "x": 0, "y": 0, "w": 99999, "h": 2}]}]},  # huge
        {"type": "not-a-real-type"},
    ],
)
def test_malformed_dashboards_rejected_safely(admin_client: AdminClient, bad: dict) -> None:
    response = admin_client.put("/api/dashboards/kitchen", json=board(**bad))
    assert response.status_code == 422
    # And nothing was written.
    assert admin_client.get("/api/dashboards/kitchen").status_code == 404


@pytest.mark.adversarial
def test_garbage_json_body_rejected(admin_client: AdminClient) -> None:
    response = admin_client.raw.put(
        "/api/dashboards/kitchen",
        content=b"{not json",
        headers={"Content-Type": "application/json", "X-CSRF-Token": admin_client.csrf_token},
    )
    assert response.status_code == 422


@pytest.mark.adversarial
def test_dashboard_endpoints_require_admin(app) -> None:
    with TestClient(app) as anon:
        assert anon.get("/api/dashboards").status_code == 401
        assert anon.get("/api/dashboards/kitchen").status_code == 401
        assert anon.get("/api/profiles").status_code == 401
        assert anon.get("/api/export").status_code == 401
        assert anon.put("/api/dashboards/kitchen", json=board()).status_code in (401, 403)


@pytest.mark.adversarial
def test_dashboard_mutations_require_csrf(admin_client: AdminClient) -> None:
    response = admin_client.raw.put("/api/dashboards/kitchen", json=board())
    assert response.status_code == 403


@pytest.mark.adversarial
def test_path_traversal_dashboard_id_rejected(admin_client: AdminClient) -> None:
    for bad_id in ["../evil", "..%2Fevil", "with space"]:
        response = admin_client.get(f"/api/dashboards/{bad_id}")
        assert response.status_code in (404, 422), bad_id


# --- single-dashboard export / import (#116) --------------------------------
#
# Export is `GET /api/dashboards/{id}` — the record it returns is the file the
# admin downloads, and it is exactly what `POST /api/dashboards/import` takes.


def test_dashboard_export_import_round_trip(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/dashboards/kitchen", json=board()).status_code == 200
    exported = admin_client.get("/api/dashboards/kitchen").json()

    assert admin_client.delete("/api/dashboards/kitchen").status_code == 200
    response = admin_client.post("/api/dashboards/import", json={"dashboard": exported})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["warnings"] == []

    back = admin_client.get("/api/dashboards/kitchen").json()
    for field in ("id", "name", "profile_id", "pages", "version"):
        assert back[field] == exported[field]


def test_dashboard_import_refuses_to_clobber_without_overwrite(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/dashboards/kitchen", json=board()).status_code == 200
    exported = admin_client.get("/api/dashboards/kitchen").json()

    response = admin_client.post("/api/dashboards/import", json={"dashboard": exported})
    assert response.status_code == 409
    assert "kitchen" in response.json()["detail"]

    response = admin_client.post(
        "/api/dashboards/import", json={"dashboard": exported, "overwrite": True}
    )
    assert response.status_code == 200


def test_dashboard_import_warns_about_a_missing_profile(admin_client: AdminClient) -> None:
    record = board(profile_id="no-such-profile")
    response = admin_client.post("/api/dashboards/import", json={"dashboard": record})
    assert response.status_code == 200
    assert any("no-such-profile" in warning for warning in response.json()["warnings"])


def test_dashboard_import_rejects_a_file_that_is_not_a_dashboard(
    admin_client: AdminClient,
) -> None:
    response = admin_client.post(
        "/api/dashboards/import", json={"dashboard": {"pages": "not-a-list"}}
    )
    assert response.status_code == 422
    assert "Not a valid dashboard export" in response.json()["detail"]


def test_dashboard_import_requires_admin(admin_client: AdminClient) -> None:
    from tests.conftest import without_session

    with without_session(admin_client) as anon:
        response = anon.post("/api/dashboards/import", json={"dashboard": board()})
        assert response.status_code in (401, 403)
