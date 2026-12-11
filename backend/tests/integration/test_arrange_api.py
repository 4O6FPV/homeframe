"""Arrange mode (#121) through the API: the layer is saved, published, kept in the
history and rolled back with the board; regenerating the tiles keeps it; the
admin's helpers (what a rule can name, a copy of the board)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, build_house_state, threaded_mock_ha

TILES = [
    {"kind": "timer", "entity": "timer.oven", "label": "Timer"},
    {"kind": "light", "entity": "light.kitchen_main", "label": "Lights"},
    {"kind": "camera", "camera": "front_door", "label": "Front door"},
]
LAYER = {
    "order": ["camera:front_door", "light", "timer:timer.oven"],
    "tiles": {
        "camera:front_door": {"size": "l", "pinned": True},
        "timer:timer.oven": {"hidden": True},
        "light": {"size": "s", "when": {"after": "17:00", "before": "23:30"}},
    },
}


def _save(admin: AdminClient, board_id: str = "kitchen", **extra) -> dict:
    current = admin.get(f"/api/dashboards/{board_id}")
    body = current.json() if current.status_code == 200 else window_board(board_id, tiles=TILES)
    body.update(extra)
    saved = admin.put(f"/api/dashboards/{board_id}", json=body)
    assert saved.status_code == 200, saved.text
    return saved.json()


def _publish(admin: AdminClient, board_id: str = "kitchen") -> int:
    published = admin.post(f"/api/dashboards/{board_id}/publish", params={"force": True})
    assert published.status_code == 200, published.text
    return published.json()["version"]


def test_a_board_without_an_arrangement_says_none(admin_client: AdminClient) -> None:
    saved = _save(admin_client)
    assert saved["arrange"] is None


def test_the_arrangement_is_saved_published_and_rolled_back(admin_client: AdminClient, app) -> None:
    _save(admin_client)
    first = _publish(admin_client)
    saved = _save(admin_client, arrange=LAYER)
    assert saved["arrange"]["tiles"]["camera:front_door"] == {
        "size": "l", "pinned": True, "hidden": False, "when": None,
    }
    second = _publish(admin_client)
    published = app.state.ctx.dashboards.get_published("kitchen")
    assert published.arrange is not None and published.arrange.order[0] == "camera:front_door"
    # Back to the version before it: the arrangement goes with it.
    rolled = admin_client.post(f"/api/dashboards/kitchen/rollback/{first}")
    assert rolled.status_code == 200, rolled.text
    assert app.state.ctx.dashboards.get_published("kitchen").arrange is None
    assert second > first


def test_a_bad_arrangement_is_refused(admin_client: AdminClient) -> None:
    body = window_board("kitchen", tiles=TILES)
    body["arrange"] = {"tiles": {"light": {"size": "huge"}}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 422


# --- a tile shown twice (#149) ------------------------------------------------------

COPIES = {
    "order": [],
    "tiles": {
        "camera:front_door": {"size": "s"},
        "camera:front_door~2": {"size": "l", "when": {"after": "21:00", "before": "06:00"}},
    },
    "copies": {"camera:front_door~2": "camera:front_door"},
}


def test_a_copy_is_saved_published_and_read_back(admin_client: AdminClient, app) -> None:
    saved = _save(admin_client, arrange=COPIES)
    assert saved["arrange"]["copies"] == {"camera:front_door~2": "camera:front_door"}
    _publish(admin_client)
    published = app.state.ctx.dashboards.get_published("kitchen")
    assert published.arrange is not None
    assert published.arrange.copies == {"camera:front_door~2": "camera:front_door"}
    assert published.arrange.tiles["camera:front_door~2"].size == "l"
    assert published.arrange.tiles["camera:front_door"].size == "s"
    # Read again, as the admin does after a reload.
    again = admin_client.get("/api/dashboards/kitchen").json()
    assert again["arrange"]["copies"] == COPIES["copies"]
    # Without the copy, the original is what it was: the copy never touched it.
    kept = {"order": [], "tiles": {"camera:front_door": {"size": "s"}}}
    saved = _save(admin_client, arrange=kept)
    assert "copies" not in saved["arrange"]
    assert saved["arrange"]["tiles"]["camera:front_door"]["size"] == "s"


def test_an_arrangement_without_copies_is_stored_without_the_field(
    admin_client: AdminClient, app
) -> None:
    _save(admin_client, arrange=LAYER)
    stored = app.state.ctx.dashboards.get_draft("kitchen").to_record()
    assert set(stored["arrange"]) == {"order", "tiles"}


def test_too_many_copies_and_a_copy_of_a_copy_are_refused(admin_client: AdminClient) -> None:
    body = window_board("kitchen", tiles=TILES)
    body["arrange"] = {"copies": {f"light~{n}": "light" for n in range(2, 11)}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 422
    body["arrange"] = {"copies": {"light~2": "light", "light~3": "light~2"}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 422
    body["arrange"] = {"copies": {f"light~{n}": "light" for n in range(2, 10)}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 200


def test_sharing_a_board_carries_its_arrangement_by_role(admin_client: AdminClient) -> None:
    """A shared file has roles, not the sharer's tile keys: the copy, the sizes and a
    time of day travel; what a rule watches stays home (#149)."""
    _save(admin_client)
    before = admin_client.post("/api/packages/export", json={"board": "kitchen"}).json()
    assert before["document"]["layout"].get("arrange") is None
    layer = {
        **COPIES,
        "tiles": {
            **COPIES["tiles"],
            "light": {"size": "m", "when": {"entity": "light.kitchen_main", "state": "on"}},
            "timer:timer.oven": {
                "when": {"after": "06:00", "presence": "home", "people": ["person.sam"]}
            },
        },
        "shapes": {"phone": {"tiles": {"camera:front_door": {"size": "l"}}}},
    }
    _save(admin_client, arrange=layer)
    out = admin_client.post("/api/packages/export", json={"board": "kitchen"})
    assert out.status_code == 200, out.text
    shared = out.json()["document"]["layout"]["arrange"]
    assert shared["copies"] == {"camera_c1": "camera"}
    assert shared["tiles"]["camera"]["size"] == "s"
    assert shared["tiles"]["camera_c1"]["size"] == "l"
    assert shared["tiles"]["camera_c1"]["after"] == "21:00"
    assert shared["tiles"]["timer"]["after"] == "06:00"
    assert shared["tiles"]["lights"]["size"] == "m"
    assert shared["shapes"]["phone"]["tiles"]["camera"]["size"] == "l"
    text = json.dumps(out.json()["document"])
    for private in ("light.kitchen_main", "person.sam", "front_door"):
        assert private not in text
    assert any("only show when" in line for line in out.json()["privacy"]["left_out"])
    assert any(line.startswith("Arrangement:") for line in out.json()["privacy"]["included"])


def test_a_board_comes_back_with_its_arrangement_in_the_dashboard_export(
    admin_client: AdminClient,
) -> None:
    """Export and import of a board record (the backup) keep copies and a shape's own layer."""
    layer = {**COPIES, "shapes": {"tv": {"tiles": {"light": {"size": "l"}}, "order": ["light"]}}}
    _save(admin_client, arrange=layer)
    record = admin_client.get("/api/dashboards/kitchen").json()
    exported = admin_client.get("/api/export").json()
    assert exported["dashboards"][0]["arrange"]["shapes"]["tv"]["tiles"]["light"]["size"] == "l"
    assert exported["dashboards"][0]["arrange"]["copies"] == COPIES["copies"]
    imported = admin_client.post(
        "/api/dashboards/import", json={"dashboard": {**record, "id": "kitchen-2"}}
    )
    assert imported.status_code == 200, imported.text
    arrange = admin_client.get("/api/dashboards/kitchen-2").json()["arrange"]
    assert arrange["copies"] == COPIES["copies"]
    assert arrange["shapes"]["tv"]["order"] == ["light"]


def test_duplicating_the_board_takes_its_copies_along(admin_client: AdminClient) -> None:
    _save(admin_client, arrange=COPIES)
    made = admin_client.post("/api/dashboards/kitchen/duplicate")
    assert made.status_code == 200, made.text
    assert made.json()["arrange"]["copies"] == COPIES["copies"]


def test_a_rules_dead_entity_is_flagged_by_validate(admin_client: AdminClient, app) -> None:
    layer = {"tiles": {"light": {"when": {"entity": "input_boolean.nowhere", "state": "on"}}}}
    _save(admin_client, arrange=layer)
    if not app.state.ctx.registry.is_synced:
        pytest.skip("no registry to check against in this setup")
    issues = admin_client.get("/api/dashboards/kitchen/validate").json()["issues"]
    assert any(i.get("entity_id") == "input_boolean.nowhere" for i in issues)


def test_duplicate_copies_the_draft_arrangement_and_all(admin_client: AdminClient) -> None:
    _save(admin_client, arrange=LAYER)
    copy = admin_client.post("/api/dashboards/kitchen/duplicate", json={})
    assert copy.status_code == 200, copy.text
    body = copy.json()
    assert body["id"] == "kitchen-copy" and body["name"].endswith("(copy)")
    assert body["arrange"]["order"] == LAYER["order"]
    assert body["version"] == 1
    # Unpublished: a copy shows on no screen until somebody puts it there.
    versions = admin_client.get("/api/dashboards/kitchen-copy/versions").json()["versions"]
    assert versions == []
    again = admin_client.post("/api/dashboards/kitchen-copy/duplicate", json={"name": "Phone"})
    assert again.json()["id"] == "kitchen-copy-2" and again.json()["name"] == "Phone"


def test_duplicate_of_nothing_is_404(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/dashboards/nowhere/duplicate", json={}).status_code == 404


# --- against a house ----------------------------------------------------------------


@pytest.fixture
def house() -> Iterator[MockHA]:
    with threaded_mock_ha(state=build_house_state()) as runner:
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, house: MockHA) -> AdminClient:
    r = admin_client.post("/api/setup/ha", json={"base_url": house.http_url, "token": VALID_TOKEN})
    assert r.status_code == 200, r.text
    return admin_client


def _arrange_published(admin: AdminClient, board_id: str, layer: dict) -> None:
    body = admin.get(f"/api/dashboards/{board_id}").json()
    body["arrange"] = layer
    saved = admin.put(f"/api/dashboards/{board_id}", json=body)
    assert saved.status_code == 200, saved.text
    _publish(admin, board_id)


def test_an_arranged_starter_stays_a_starter_and_making_it_again_keeps_the_arrangement(
    connected: AdminClient, app
) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    board_id = made["board_id"]
    layer = {"order": ["light"], "tiles": {"light": {"size": "l", "pinned": True}}}
    _arrange_published(connected, board_id, layer)
    preview = connected.get("/api/starter/rooms/kitchen").json()
    assert preview["state"] == "starter" and preview["can_make"] is True
    # Brought up to date (here: made blank): the tiles are generated again, the
    # arrangement is the household's and stays.
    again = connected.post("/api/starter/rooms/kitchen", json={"choice": "blank"})
    assert again.status_code == 200, again.text
    for board in (
        app.state.ctx.dashboards.get_draft(board_id),
        app.state.ctx.dashboards.get_published(board_id),
    ):
        assert board.arrange is not None and board.arrange.tiles["light"].size == "l"


def test_republishing_the_rooms_tiles_keeps_the_arrangement(connected: AdminClient, app) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    board_id = made["board_id"]
    _arrange_published(connected, board_id, {"tiles": {"light": {"hidden": True}}})
    edit = connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [{"key": "lights"}], "scenes": [], "assign": True},
    )
    assert edit.status_code == 200, edit.text
    published = app.state.ctx.dashboards.get_published(board_id)
    assert published.arrange is not None and published.arrange.tiles["light"].hidden is True


def test_the_arrange_context_names_the_people_and_the_rooms_sensors(
    connected: AdminClient,
) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    context = connected.get(f"/api/dashboards/{made['board_id']}/arrange")
    assert context.status_code == 200, context.text
    body = context.json()
    people = [p["entity_id"] for p in body["people"]]
    assert people and all(p.startswith("person.") for p in people)
    assert [r["id"] for r in body["rooms"]] == ["kitchen"]


# --- a shape's own arrangement (#149) -------------------------------------------------

SHAPED = {
    **LAYER,
    "shapes": {
        "phone": {
            "order": ["timer:timer.oven", "light"],
            "tiles": {"camera:front_door": {"hidden": True}},
        },
        "tv": {"order": [], "tiles": {"camera:front_door": {"size": "l"}}},
    },
}


@pytest.fixture
def small_house() -> Iterator[MockHA]:
    with threaded_mock_ha() as runner:
        yield runner.mock


@pytest.fixture
def lit(admin_client: AdminClient, small_house: MockHA) -> AdminClient:
    r = admin_client.post(
        "/api/setup/ha", json={"base_url": small_house.http_url, "token": VALID_TOKEN}
    )
    assert r.status_code == 200, r.text
    return admin_client


def _hello_arrange(admin: AdminClient, board_id: str, query: str = "") -> dict | None:
    with admin.raw.websocket_connect(f"/ws/panel?dashboard_id={board_id}{query}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        return hello["dashboard"]["arrange"]


def test_shapes_are_saved_published_and_stored_beside_the_boards_layer(
    admin_client: AdminClient, app
) -> None:
    saved = _save(admin_client, arrange=SHAPED)
    assert set(saved["arrange"]["shapes"]) == {"phone", "tv"}
    assert saved["arrange"]["order"] == LAYER["order"]
    _publish(admin_client)
    published = app.state.ctx.dashboards.get_published("kitchen")
    assert published.arrange.shapes["phone"].order == ["timer:timer.oven", "light"]
    # Removing the last shape: stored as it was before there were any.
    _save(admin_client, arrange=LAYER)
    stored = app.state.ctx.dashboards.get_draft("kitchen").to_record()
    assert set(stored["arrange"]) == {"order", "tiles"}


def test_a_shape_nobody_arranges_for_is_refused(admin_client: AdminClient) -> None:
    body = window_board("kitchen", tiles=TILES)
    body["arrange"] = {"shapes": {"eink": {"order": ["light"]}}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 422
    body["arrange"] = {"shapes": {"phone": {"tiles": {"light": {"size": "huge"}}}}}
    assert admin_client.put("/api/dashboards/kitchen", json=body).status_code == 422


def test_a_screen_is_handed_the_layer_its_shape_draws(lit: AdminClient) -> None:
    """The hello resolves: a wall gets the board's layer, a board made for a
    phone the phones' own, one made for a TV the TVs', and none carries `shapes`."""
    made_for = (("kitchen", "pi-15in-1080p"), ("den", "tv-35in-4k"), ("mine", "iphone"))
    for board_id, profile_id in made_for:
        body = window_board(board_id, tiles=TILES, profile_id=profile_id)
        body["arrange"] = SHAPED
        assert lit.put(f"/api/dashboards/{board_id}", json=body).status_code == 200
        _publish(lit, board_id)

    wall = _hello_arrange(lit, "kitchen")
    assert wall is not None and "shapes" not in wall
    assert wall["order"] == LAYER["order"] and wall["tiles"]["camera:front_door"]["pinned"] is True

    on_tv = _hello_arrange(lit, "den")
    assert on_tv is not None and "shapes" not in on_tv
    assert on_tv["order"] == [] and set(on_tv["tiles"]) == {"camera:front_door"}
    assert on_tv["tiles"]["camera:front_door"]["size"] == "l"

    on_phone = _hello_arrange(lit, "mine")
    assert on_phone is not None and "shapes" not in on_phone
    assert on_phone["order"] == ["timer:timer.oven", "light"]
    assert on_phone["tiles"]["camera:front_door"]["hidden"] is True


def test_a_tablet_is_handed_the_tablets_own_layer(lit: AdminClient) -> None:
    """#240: a board made for a tablet draws the tablets' arrangement; a wall
    showing the same arrangement keeps the board's."""
    own = {"order": ["light"], "tiles": {"light": {"size": "l"}}}
    shaped = {**LAYER, "shapes": {"tablet": own}}
    for board_id, profile_id in (("kitchen", "pi-15in-1080p"), ("held", "ipad")):
        body = window_board(board_id, tiles=TILES, profile_id=profile_id)
        body["arrange"] = shaped
        assert lit.put(f"/api/dashboards/{board_id}", json=body).status_code == 200
        _publish(lit, board_id)
    stored = lit.get("/api/dashboards/held").json()["arrange"]
    assert stored["shapes"]["tablet"]["order"] == ["light"]

    on_tablet = _hello_arrange(lit, "held")
    assert on_tablet is not None and "shapes" not in on_tablet
    assert on_tablet["order"] == ["light"] and on_tablet["tiles"]["light"]["size"] == "l"
    wall = _hello_arrange(lit, "kitchen")
    assert wall is not None and wall["order"] == LAYER["order"] and "shapes" not in wall


def test_a_wall_board_in_a_phones_browser_is_handed_the_phones_layer(lit: AdminClient) -> None:
    """#240: a browser on a phone-sized glass says so (`glass=phone`) and draws
    the phones' arrangement of a wall's board; any other glass, and any other
    word, draws the board's. A paired screen is what it paired as, whatever its
    page says."""
    body = window_board("kitchen", tiles=TILES, profile_id="pi-15in-1080p")
    body["arrange"] = SHAPED
    assert lit.put("/api/dashboards/kitchen", json=body).status_code == 200
    _publish(lit)

    in_phone = _hello_arrange(lit, "kitchen", "&glass=phone")
    assert in_phone is not None and "shapes" not in in_phone
    assert in_phone["order"] == ["timer:timer.oven", "light"]
    for query in ("", "&glass=wall", "&glass=tablet", "&glass="):
        on_wall = _hello_arrange(lit, "kitchen", query)
        assert on_wall is not None and on_wall["order"] == LAYER["order"], query

    token = lit.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "kitchen"}
    ).json()["token"]
    with without_session(lit) as anon:
        url = f"/ws/panel?dashboard_id=kitchen&glass=phone&token={token}"
        with anon.websocket_connect(url) as ws:
            hello = ws.receive_json()
    assert hello["type"] == "hello" and hello["dashboard"]["arrange"]["order"] == LAYER["order"]


def test_a_board_without_shapes_is_handed_its_arrangement_as_before(lit: AdminClient) -> None:
    body = window_board("mine", tiles=TILES, profile_id="iphone")
    body["arrange"] = LAYER
    assert lit.put("/api/dashboards/mine", json=body).status_code == 200
    _publish(lit, "mine")
    stored = lit.get("/api/dashboards/mine").json()["arrange"]
    assert _hello_arrange(lit, "mine") == stored
    assert "shapes" not in stored


def test_the_draft_preview_hears_an_unsaved_rules_entity_and_a_wall_never_does(
    lit: AdminClient,
) -> None:
    """Arrange mode's preview asks for the entities an unsaved rule reads
    (`preview_watch`): answered on the editor's draft socket, ignored on any other."""
    body = window_board("kitchen", tiles=[{"kind": "light", "entity": "light.kitchen_main"}])
    assert lit.put("/api/dashboards/kitchen", json=body).status_code == 200
    _publish(lit)
    ask = {"type": "preview_watch", "entity_ids": ["switch.kitchen_kettle", "not an id", 7]}

    with lit.raw.websocket_connect("/ws/panel?dashboard_id=kitchen&draft=1") as ws:
        assert ws.receive_json()["type"] == "hello"
        first = ws.receive_json()
        assert first["type"] == "states" and "switch.kitchen_kettle" not in first["states"]
        ws.send_json(ask)
        for _ in range(20):
            message = ws.receive_json()
            if message.get("type") == "state_changed":
                break
        else:
            raise AssertionError("no state_changed after preview_watch")
        assert set(message["states"]) == {"switch.kitchen_kettle"}

    with lit.raw.websocket_connect("/ws/panel?dashboard_id=kitchen") as ws:
        assert ws.receive_json()["type"] == "hello"
        assert ws.receive_json()["type"] == "states"
        ws.send_json(ask)
        ws.send_json({"type": "ping", "id": 1})
        for _ in range(20):
            message = ws.receive_json()
            assert message.get("type") != "state_changed" or (
                "switch.kitchen_kettle" not in message["states"]
            )
            if message.get("type") == "pong":
                break
        else:
            raise AssertionError("no pong")
