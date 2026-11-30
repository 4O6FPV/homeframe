"""Groups — the unit of control.

Two things carry the weight here. Nesting must not be able to hang a wall panel,
which means the cycle case gets more tests than the happy path. And suggestions
must never overwrite something somebody has edited, because the failure mode is
silent: they carefully remove the hallway lamp from "kitchen lights" and find it
back the next morning with no explanation.
"""

from __future__ import annotations

from homeframe.models.group import Group, infer_domain, resolve_members, would_cycle
from tests.conftest import AdminClient, without_session


def put(client: AdminClient, group_id: str, name: str, members: list[str], **extra):
    return client.put(
        f"/api/groups/{group_id}",
        json={"name": name, "members": members, **extra},
    )


# --- the shape of a group --------------------------------------------------


def test_a_group_resolves_to_the_entities_it_controls(admin_client: AdminClient) -> None:
    put(admin_client, "kitchen_lights", "Kitchen lights",
        ["light.pendant_a", "light.pendant_b", "light.under_cab"])
    body = admin_client.get("/api/groups/kitchen_lights").json()

    assert body["entity_ids"] == ["light.pendant_a", "light.pendant_b", "light.under_cab"]
    assert body["member_count"] == 3
    assert body["resolved_domain"] == "light"


def test_a_group_of_groups_flattens_in_the_order_it_was_written(
    admin_client: AdminClient,
) -> None:
    put(admin_client, "pendants", "Pendants", ["light.a", "light.b"])
    put(admin_client, "undercab", "Under-cabinet", ["light.c"])
    put(admin_client, "kitchen", "Kitchen lights",
        ["group:pendants", "light.strip", "group:undercab"])

    body = admin_client.get("/api/groups/kitchen").json()
    assert body["entity_ids"] == ["light.strip", "light.a", "light.b", "light.c"]


def test_an_entity_reachable_twice_is_operated_once(admin_client: AdminClient) -> None:
    # Sending the same service call twice makes a light visibly stutter.
    put(admin_client, "task", "Task", ["light.strip"])
    put(admin_client, "kitchen", "Kitchen", ["light.strip", "group:task"])
    assert admin_client.get("/api/groups/kitchen").json()["entity_ids"] == ["light.strip"]


def test_a_mixed_group_reports_no_domain_rather_than_guessing(
    admin_client: AdminClient,
) -> None:
    # A group holding a light and a lock cannot be dimmed. Saying so lets the
    # card render a list instead of a brightness slider that fails on half its
    # members.
    put(admin_client, "kitchen", "Kitchen", ["light.a", "lock.back_door"])
    assert admin_client.get("/api/groups/kitchen").json()["resolved_domain"] is None


def test_an_explicit_domain_overrides_the_inference(admin_client: AdminClient) -> None:
    put(admin_client, "kitchen", "Kitchen", ["light.a", "switch.b"], domain="light")
    assert admin_client.get("/api/groups/kitchen").json()["resolved_domain"] == "light"


# --- loops -----------------------------------------------------------------


def test_a_group_cannot_contain_itself(admin_client: AdminClient) -> None:
    response = put(admin_client, "kitchen", "Kitchen", ["group:kitchen"])
    assert response.status_code == 422
    assert "cannot contain itself" in response.json()["detail"]


def test_a_longer_loop_is_refused_too(admin_client: AdminClient) -> None:
    put(admin_client, "a", "A", ["light.one"])
    put(admin_client, "b", "B", ["group:a"])
    # Making A contain B closes A → B → A.
    response = admin_client.patch("/api/groups/a", json={"members": ["group:b"]})
    assert response.status_code == 422
    assert "loop" in response.json()["detail"]


def test_a_loop_that_somehow_exists_resolves_instead_of_hanging() -> None:
    # The API refuses to create one, but a hand-edited store or a future bug
    # could. Resolution has to terminate regardless: the alternative is a panel
    # that stops responding and has to be power-cycled off a wall.
    groups = {
        "a": Group(id="a", name="A", members=["light.one", "group:b"]),
        "b": Group(id="b", name="B", members=["light.two", "group:a"]),
    }
    assert resolve_members("a", groups) == ["light.one", "light.two"]


def test_a_group_referring_to_something_that_does_not_exist_is_refused(
    admin_client: AdminClient,
) -> None:
    response = put(admin_client, "kitchen", "Kitchen", ["group:nope"])
    assert response.status_code == 422
    assert "No group called" in response.json()["detail"]


def test_deleting_a_group_removes_it_from_its_parents(admin_client: AdminClient) -> None:
    # A dangling reference resolves safely but shows in the editor as a member
    # that is not there.
    put(admin_client, "pendants", "Pendants", ["light.a"])
    put(admin_client, "kitchen", "Kitchen", ["group:pendants", "light.b"])
    admin_client.delete("/api/groups/pendants")

    kitchen = admin_client.get("/api/groups/kitchen").json()
    assert kitchen["members"] == ["light.b"]


def test_nesting_deeper_than_the_cap_stops_rather_than_recursing() -> None:
    groups = {
        str(n): Group(id=str(n), name=str(n), members=[f"light.l{n}", f"group:{n + 1}"])
        for n in range(12)
    }
    resolved = resolve_members("0", groups)
    assert "light.l0" in resolved
    # Bounded, and it terminated — which is the whole assertion.
    assert len(resolved) < 12


def test_a_member_that_is_neither_an_entity_nor_a_group_is_refused(
    admin_client: AdminClient,
) -> None:
    response = put(admin_client, "kitchen", "Kitchen", ["not-an-entity"])
    assert response.status_code == 422


# --- suggestions -----------------------------------------------------------


AREAS = [{"area_id": "kitchen", "name": "Kitchen"}, {"area_id": "hall", "name": "Hallway"}]
ENTITIES = [
    {"entity_id": "light.pendant_a", "area_id": "kitchen"},
    {"entity_id": "light.pendant_b", "area_id": "kitchen"},
    {"entity_id": "cover.blind_a", "area_id": "kitchen"},
    {"entity_id": "cover.blind_b", "area_id": "kitchen"},
    {"entity_id": "light.hall", "area_id": "hall"},
    {"entity_id": "sensor.kitchen_temp", "area_id": "kitchen"},
    {"entity_id": "light.no_area", "area_id": None},
]


def test_areas_become_the_groups_somebody_would_have_built(app) -> None:
    store = app.state.ctx.groups
    suggestions = {group.id: group for group in store.suggest(AREAS, ENTITIES)}

    assert suggestions["kitchen_light"].name == "Kitchen lights"
    assert suggestions["kitchen_light"].members == ["light.pendant_a", "light.pendant_b"]
    assert suggestions["kitchen_cover"].name == "Kitchen blinds"


def test_a_group_of_one_is_not_suggested(app) -> None:
    # An area with a single light needs a light card, not a group card.
    # Suggesting one fills the builder with noise that has to be deleted first.
    suggestions = {g.id for g in app.state.ctx.groups.suggest(AREAS, ENTITIES)}
    assert "hallway_light" not in suggestions


def test_domains_with_no_bulk_action_are_not_suggested(app) -> None:
    # A group of thermostats is a list, not a control.
    suggestions = {g.id for g in app.state.ctx.groups.suggest(AREAS, ENTITIES)}
    assert not any(s.endswith("_sensor") for s in suggestions)


def test_an_entity_with_no_area_is_left_alone(app) -> None:
    for group in app.state.ctx.groups.suggest(AREAS, ENTITIES):
        assert "light.no_area" not in group.members


def test_a_disabled_entity_is_not_suggested(app) -> None:
    entities = [
        {"entity_id": "light.a", "area_id": "kitchen"},
        {"entity_id": "light.b", "area_id": "kitchen"},
        {"entity_id": "light.c", "area_id": "kitchen", "disabled": True},
    ]
    groups = app.state.ctx.groups.suggest(AREAS, entities)
    assert groups[0].members == ["light.a", "light.b"]


def test_an_existing_group_is_not_suggested_again(app) -> None:
    store = app.state.ctx.groups
    store.save(Group(id="kitchen_light", name="Mine", members=["light.x"]))
    assert not any(g.id == "kitchen_light" for g in store.suggest(AREAS, ENTITIES))


def test_accepting_suggestions_never_overwrites_hand_made_work(app) -> None:
    # The silent failure this prevents: somebody removes the hallway lamp from
    # "kitchen lights" and finds it back the next morning.
    store = app.state.ctx.groups
    mine = store.save(Group(id="kitchen_light", name="Mine", members=["light.only_this"]))
    store.accept([
        Group(id="kitchen_light", name="Kitchen lights", members=["light.a", "light.b"]),
    ])
    assert store.get("kitchen_light").members == mine.members


def test_editing_a_suggested_group_makes_it_yours(admin_client: AdminClient) -> None:
    put(admin_client, "kitchen_light", "Kitchen lights", ["light.a", "light.b"])
    body = admin_client.patch(
        "/api/groups/kitchen_light", json={"members": ["light.a"]}
    ).json()
    assert body["source"] == "manual"


# --- who may do what -------------------------------------------------------


def test_a_panel_can_read_groups_but_not_change_them(admin_client: AdminClient) -> None:
    # A panel resolves membership to know what to subscribe to and operate.
    put(admin_client, "kitchen", "Kitchen", ["light.a", "light.b"])
    created = admin_client.post("/api/panels", json={"id": "k", "name": "K"}).json()
    headers = {"X-Panel-Token": created["token"]}

    with without_session(admin_client) as anon:
        read = anon.get("/api/groups", headers=headers)
        write = anon.put("/api/groups/new", headers=headers,
                         json={"name": "New", "members": []})

    assert read.status_code == 200
    assert len(read.json()["groups"]) == 1
    assert write.status_code in (401, 403)


# --- the pure helpers ------------------------------------------------------


def test_infer_domain() -> None:
    assert infer_domain(["light.a", "light.b"]) == "light"
    assert infer_domain(["light.a", "cover.b"]) is None
    assert infer_domain([]) is None


def test_would_cycle_sees_a_chain() -> None:
    groups = {
        "b": Group(id="b", name="B", members=["group:c"]),
        "c": Group(id="c", name="C", members=["light.x"]),
    }
    assert would_cycle("a", ["group:b"], groups) is False
    groups["c"] = Group(id="c", name="C", members=["group:a"])
    assert would_cycle("a", ["group:b"], groups) is True


# --- what a panel actually receives ----------------------------------------


def test_a_dashboard_referring_to_a_group_reaches_a_panel_expanded(app) -> None:
    # The subscription scope is computed by walking widget config, so a widget
    # that names only a group would subscribe to nothing and never update.
    from homeframe.models.dashboard import Dashboard, collect_entity_ids

    ctx = app.state.ctx
    ctx.groups.save(Group(id="kitchen", name="Kitchen lights",
                          members=["light.a", "light.b"], domain="light"))
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "entity-group", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"group_id": "kitchen"}},
        ]}],
    })

    expanded = ctx.groups.expand_dashboard(board)
    config = expanded.pages[0].widgets[0].config
    assert config["entity_ids"] == ["light.a", "light.b"]
    assert config["name"] == "Kitchen lights"
    assert collect_entity_ids(expanded) == {"light.a", "light.b"}


def test_expanding_does_not_write_the_membership_back_into_the_dashboard(app) -> None:
    # Persisting the expansion is exactly the drift that storing a reference
    # exists to prevent.
    from homeframe.models.dashboard import Dashboard

    ctx = app.state.ctx
    ctx.groups.save(Group(id="kitchen", name="Kitchen", members=["light.a"]))
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "entity-group", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"group_id": "kitchen"}},
        ]}],
    })

    ctx.groups.expand_dashboard(board)
    assert "entity_ids" not in board.pages[0].widgets[0].config


def test_a_widget_pointing_at_a_deleted_group_renders_empty_rather_than_vanishing(
    app,
) -> None:
    from homeframe.models.dashboard import Dashboard

    ctx = app.state.ctx
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "entity-group", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"group_id": "gone"}},
        ]}],
    })
    ctx.groups.save(Group(id="other", name="Other", members=["light.x"]))

    expanded = ctx.groups.expand_dashboard(board)
    assert expanded.pages[0].widgets[0].config["entity_ids"] == []


def test_a_name_set_on_the_widget_beats_the_group_name(app) -> None:
    from homeframe.models.dashboard import Dashboard

    ctx = app.state.ctx
    ctx.groups.save(Group(id="kitchen", name="Kitchen lights", members=["light.a"]))
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "entity-group", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"group_id": "kitchen", "name": "Overheads"}},
        ]}],
    })
    expanded = ctx.groups.expand_dashboard(board)
    assert expanded.pages[0].widgets[0].config["name"] == "Overheads"


def test_changing_a_group_changes_every_dashboard_without_republishing(app) -> None:
    from homeframe.models.dashboard import Dashboard

    ctx = app.state.ctx
    ctx.groups.save(Group(id="kitchen", name="Kitchen", members=["light.a"]))
    board = Dashboard.model_validate({
        "id": "d", "name": "D", "profile_id": "pi-15in-1080p",
        "pages": [{"id": "home", "name": "Home", "widgets": [
            {"id": "w1", "type": "entity-group", "x": 0, "y": 0, "w": 4, "h": 2,
             "config": {"group_id": "kitchen"}},
        ]}],
    })
    assert ctx.groups.expand_dashboard(board).pages[0].widgets[0].config["entity_ids"] == [
        "light.a"
    ]

    ctx.groups.save(Group(id="kitchen", name="Kitchen", members=["light.a", "light.b"]))
    assert ctx.groups.expand_dashboard(board).pages[0].widgets[0].config["entity_ids"] == [
        "light.a", "light.b",
    ]
