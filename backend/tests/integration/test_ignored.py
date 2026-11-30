"""The ignore list.

Narrow on purpose: it hides an entity from the surfaces that derive their own
contents and from nothing else. Placing a tile is an explicit statement that you
want to see the thing, and a setting that silently overrode that would be a
mystery rather than a preference.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session

TESLA = "media_player.car"


def test_an_unconfigured_install_ignores_nothing(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/ignored").json()["entity_ids"] == []


def test_it_remembers_what_it_was_told(admin_client: AdminClient) -> None:
    admin_client.put("/api/ignored", json={"entity_ids": [TESLA]})
    assert admin_client.get("/api/ignored").json()["entity_ids"] == [TESLA]


def test_the_list_is_sorted_and_deduplicated(admin_client: AdminClient) -> None:
    # So it stays readable in the admin, and two saves of the same set produce
    # the same record.
    admin_client.put("/api/ignored", json={"entity_ids": ["light.b", "light.a", "light.b"]})
    assert admin_client.get("/api/ignored").json()["entity_ids"] == ["light.a", "light.b"]


def test_something_that_is_not_an_entity_is_refused(admin_client: AdminClient) -> None:
    response = admin_client.put("/api/ignored", json={"entity_ids": ["not an entity"]})
    assert response.status_code == 422


def test_an_ignored_entity_is_left_out_of_group_suggestions(admin_client: AdminClient, app) -> None:
    # Otherwise the Tesla comes back as a group every time somebody opens the
    # builder.
    admin_client.put("/api/ignored", json={"entity_ids": ["light.pendant_b"]})
    store = app.state.ctx.groups
    areas = [{"area_id": "kitchen", "name": "Kitchen"}]
    entities = [
        {"entity_id": "light.pendant_a", "area_id": "kitchen"},
        {"entity_id": "light.pendant_b", "area_id": "kitchen"},
    ]
    hidden = set(app.state.ctx.ignored.get().entity_ids)
    visible = [e for e in entities if e["entity_id"] not in hidden]
    # One light left, and a group of one is not a group.
    assert store.suggest(areas, visible) == []


def test_ignoring_does_not_touch_a_dashboard(admin_client: AdminClient, app) -> None:
    # Placing a card says you want to see it. The ignore list is about surfaces
    # that work out their own contents.
    from homeframe.models.dashboard import Dashboard, collect_entity_ids

    admin_client.put("/api/ignored", json={"entity_ids": [TESLA]})
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "media", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"entity_id": TESLA}},
        ]}],
    })
    assert TESLA in collect_entity_ids(board)


def test_a_panel_can_read_the_list_but_not_change_it(admin_client: AdminClient) -> None:
    # A panel filters its own chrome, because the dock is built on the panel.
    admin_client.put("/api/ignored", json={"entity_ids": [TESLA]})
    created = admin_client.post("/api/panels", json={"id": "k", "name": "K"}).json()
    headers = {"X-Panel-Token": created["token"]}

    with without_session(admin_client) as anon:
        read = anon.get("/api/ignored", headers=headers)
        write = anon.put("/api/ignored", headers=headers, json={"entity_ids": []})

    assert read.status_code == 200
    assert read.json()["entity_ids"] == [TESLA]
    assert write.status_code in (401, 403)
