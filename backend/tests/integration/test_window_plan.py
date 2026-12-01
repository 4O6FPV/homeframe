"""A room's window, worked out from Home Assistant and published from the admin (api/window.py)."""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import seed_legacy
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, threaded_mock_ha


def _state(eid: str, state: str, **attributes) -> dict:
    return {
        "entity_id": eid,
        "state": state,
        "attributes": attributes,
        "last_changed": "2026-10-28T00:00:00+00:00",
        "last_updated": "2026-10-28T00:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


@pytest.fixture
def ha() -> MockHA:
    with threaded_mock_ha() as runner:
        server = runner.mock
        server.state.entity_registry.extend(
            [
                {
                    "entity_id": "light.kitchen_group",
                    "original_name": "Kitchen lights",
                    "area_id": "kitchen",
                },
                {
                    "entity_id": "media_player.kitchen_ma",
                    "original_name": "Kitchen",
                    "area_id": "kitchen",
                },
                {
                    "entity_id": "scene.kitchen_relax",
                    "original_name": "Kitchen Relax",
                    "area_id": "kitchen",
                },
            ]
        )
        server.state.states.update(
            {
                "light.kitchen_group": _state(
                    "light.kitchen_group",
                    "on",
                    entity_id=["light.kitchen_main"],
                    friendly_name="Kitchen lights",
                ),
                "media_player.smart_tv": _state(
                    "media_player.smart_tv",
                    "idle",
                    mass_player_type="player",
                    friendly_name="Smart TV",
                ),
                "media_player.kitchen_ma": _state(
                    "media_player.kitchen_ma",
                    "idle",
                    mass_player_type="player",
                    friendly_name="Kitchen",
                ),
                "scene.kitchen_relax": _state(
                    "scene.kitchen_relax", "scening", friendly_name="Kitchen Relax"
                ),
                "scene.kitchen_energize": _state(
                    "scene.kitchen_energize", "scening", friendly_name="Kitchen Energize"
                ),
                "input_select.sleep_state": _state("input_select.sleep_state", "awake"),
                "lock.front_door": _state("lock.front_door", "locked", friendly_name="Front door"),
                "person.alex": _state("person.alex", "home", friendly_name="Alex"),
            }
        )
        yield server


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    admin_client.post("/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN})
    return admin_client


def test_a_room_proposes_its_own_window_from_home_assistant(connected: AdminClient) -> None:
    body = connected.get("/api/window/rooms/kitchen").json()
    assert body["room"]["name"] == "Kitchen"
    assert body["board_id"] == "kitchen-window"
    assert body["exists"] is False
    by_key = {c["key"]: c for c in body["candidates"]}
    lights = by_key["lights"]
    assert lights["entity"] == "light.kitchen_group", "the group leads the tile"
    assert "light.kitchen_main" in lights["entities"], "and its members are the rows"
    assert by_key["speaker:media_player.kitchen_ma"]["kind"] == "media"
    assert {s["entity"] for s in body["scenes"]} >= {
        "scene.kitchen_relax",
        "scene.kitchen_energize",
    }
    assert {s["label"] for s in body["scenes"]} >= {"Relax", "Energize"}, (
        "the room's name is not repeated"
    )
    picked = [p["key"] for p in body["pick"]["tiles"]]
    assert picked[0] == "lights" and "speaker:media_player.kitchen_ma" in picked


def test_publishing_a_pick_builds_the_window_and_moves_the_rooms_panels(
    connected: AdminClient,
) -> None:
    connected.post("/api/panels", json={"id": "kitchen-wall", "name": "Kitchen wall"})
    connected.patch("/api/panels/kitchen-wall", json={"room_id": "kitchen"})
    # The house's sleep entity (Setup → Look → Night) becomes the window's night.
    look = connected.get("/api/appearance").json()
    connected.put("/api/appearance", json={**look, "sleep_entity": "input_select.sleep_state"})
    plan = connected.get("/api/window/rooms/kitchen").json()
    pick = {
        "tiles": [{"key": "speaker:media_player.kitchen_ma", "label": "Music"}, {"key": "lights"}],
        "scenes": ["scene.kitchen_relax"],
        "assign": True,
    }
    response = connected.put("/api/window/rooms/kitchen", json=pick)
    assert response.status_code == 200, response.text
    out = response.json()
    assert out["board_id"] == "kitchen-window"
    # Put in the kitchen, the screen got the room's starter board at once
    # (core/starter.py), so publishing over it moves nothing: it is there already.
    assert out["assigned"] == []
    panels = connected.get("/api/panels").json()["panels"]
    wall = next(p for p in panels if p["id"] == "kitchen-wall")
    assert wall["board"]["board_id"] == "kitchen-window"
    board = connected.get("/api/dashboards/kitchen-window").json()
    window = board["pages"][0]["widgets"][0]
    assert window["type"] == "window"
    tiles = window["config"]["tiles"]
    assert [t["label"] for t in tiles] == ["Music", "Kitchen lights"], "the admin's order and names"
    assert window["config"]["scenes"] == [{"entity": "scene.kitchen_relax", "label": "Relax"}]
    # The doors a wall acts on: the lock, and the garage door that opens.
    assert window["config"]["locks"]["entities"] == ["lock.front_door", "cover.garage_door"]
    # A Music Assistant player that is no room's (a TV MA exposes) is not a speaker.
    assert "media_player.smart_tv" not in window["config"]["speakers"]["entities"]
    assert "media_player.kitchen_ma" in window["config"]["speakers"]["entities"]
    assert window["config"]["night"] == {"entity": "input_select.sleep_state", "states": ["asleep"]}
    assert board["background"]["kind"] == "album"
    # Asked again, the room shows what it now has.
    again = connected.get("/api/window/rooms/kitchen").json()
    assert again["exists"] is True
    assert [p["key"] for p in again["pick"]["tiles"]] == [
        "speaker:media_player.kitchen_ma",
        "lights",
    ]
    assert plan["candidates"]


def test_an_unknown_room_is_404(connected: AdminClient) -> None:
    assert connected.get("/api/window/rooms/attic").status_code == 404


def test_a_hand_tuned_tile_ha_cannot_explain_is_kept_not_dropped(connected: AdminClient) -> None:
    """The kitchen's blinds are the living room's in HA; the kitchen window had them."""
    first = {"tiles": [{"key": "lights"}], "scenes": [], "assign": False}
    assert connected.put("/api/window/rooms/kitchen", json=first).status_code == 200
    board = connected.get("/api/dashboards/kitchen-window").json()
    board["pages"][0]["widgets"][0]["config"]["tiles"].append(
        {
            "kind": "cover",
            "label": "Blinds",
            "entity": "cover.garage_door",
            "entities": ["cover.garage_door"],
        }
    )
    connected.put("/api/dashboards/kitchen-window", json=board)
    connected.post("/api/dashboards/kitchen-window/publish?force=true", json={})
    plan = connected.get("/api/window/rooms/kitchen").json()
    assert plan["unmatched"] == []
    assert [p["key"] for p in plan["pick"]["tiles"]] == ["lights", "kept:1"]
    again = connected.put("/api/window/rooms/kitchen", json={**plan["pick"], "assign": False})
    assert again.status_code == 200
    tiles = connected.get("/api/dashboards/kitchen-window").json()["pages"][0]["widgets"][0][
        "config"
    ]["tiles"]
    assert tiles[1]["entities"] == ["cover.garage_door"]


def test_republishing_keeps_a_tiles_hand_chosen_members(connected: AdminClient) -> None:
    """The office's lights tile named three lamps; the area has more. Republishing
    through the planner must not swap the hand-chosen list for the area's."""
    assert (
        connected.put(
            "/api/window/rooms/kitchen",
            json={"tiles": [{"key": "lights"}], "scenes": [], "assign": False},
        ).status_code
        == 200
    )
    board = connected.get("/api/dashboards/kitchen-window").json()
    board["pages"][0]["widgets"][0]["config"]["tiles"][0]["entities"] = ["light.kitchen_main"]
    connected.put("/api/dashboards/kitchen-window", json=board)
    connected.post("/api/dashboards/kitchen-window/publish?force=true", json={})
    plan = connected.get("/api/window/rooms/kitchen").json()
    assert (
        connected.put(
            "/api/window/rooms/kitchen", json={**plan["pick"], "assign": False}
        ).status_code
        == 200
    )
    tiles = connected.get("/api/dashboards/kitchen-window").json()["pages"][0]["widgets"][0][
        "config"
    ]["tiles"]
    assert tiles[0]["entities"] == ["light.kitchen_main"]


def test_republishing_keeps_the_boards_own_settings(connected: AdminClient) -> None:
    """The generator owns the window page only. Built from scratch, a republish wiped
    the idle screen (calendars, night buttons), the night phase and the speakers."""
    pick = {"tiles": [{"key": "lights"}], "scenes": [], "assign": False}
    assert connected.put("/api/window/rooms/kitchen", json=pick).status_code == 200
    board = connected.get("/api/dashboards/kitchen-window").json()
    board["ambient"]["calendars"] = ["calendar.family"]
    board["phases"] = ["day", "evening", "night"]
    board["media_players"] = ["media_player.kitchen_ma"]
    board["theme"] = "auto"
    connected.put("/api/dashboards/kitchen-window", json=board)
    connected.post("/api/dashboards/kitchen-window/publish?force=true", json={})
    plan = connected.get("/api/window/rooms/kitchen").json()
    assert (
        connected.put("/api/window/rooms/kitchen", json={**plan["pick"], "assign": False})
        .status_code
        == 200
    )
    again = connected.get("/api/dashboards/kitchen-window").json()
    assert again["ambient"]["calendars"] == ["calendar.family"]
    assert again["phases"] == ["day", "evening", "night"]
    assert again["media_players"] == ["media_player.kitchen_ma"]
    assert again["theme"] == "auto"
    assert again["pages"][0]["widgets"][0]["type"] == "window"


def test_a_new_window_starts_from_the_board_its_room_is_on(connected: AdminClient, app) -> None:
    pick = {"tiles": [{"key": "lights"}], "scenes": [], "assign": False}
    assert connected.put("/api/window/rooms/kitchen", json=pick).status_code == 200
    source = connected.get("/api/dashboards/kitchen-window").json()
    source.update(id="bedroom-old", name="Bedroom (old)", phases=["day", "evening", "night"])
    source["ambient"]["calendars"] = ["calendar.family"]
    source["pages"][0]["widgets"] = []
    # The room's panel on a grid board from before the window: retired, so it is
    # written to the store, and the panel put on it, the way they got there.
    seed_legacy(app.state.ctx, source)
    connected.post("/api/panels", json={"id": "bedside", "name": "Bedside"})
    app.state.ctx.panels.update("bedside", {"room_id": "bedroom", "dashboard_id": "bedroom-old"})
    assert (
        connected.put(
            "/api/window/rooms/bedroom", json={"tiles": [], "scenes": [], "assign": False}
        ).status_code
        == 200
    )
    made = connected.get("/api/dashboards/bedroom-window").json()
    assert made["ambient"]["calendars"] == ["calendar.family"]
    assert made["phases"] == ["day", "evening", "night"]


def test_republishing_keeps_the_windows_hand_set_choices(connected: AdminClient) -> None:
    """glance, rest and the curated camera names survive a republish; a camera Frigate
    added since is appended. Rebuilt from scratch, all three were lost."""
    pick = {"tiles": [{"key": "lights"}], "scenes": [], "assign": False}
    assert connected.put("/api/window/rooms/kitchen", json=pick).status_code == 200
    board = connected.get("/api/dashboards/kitchen-window").json()
    config = board["pages"][0]["widgets"][0]["config"]
    config["glance"] = "full"
    config["rest"] = "photo"
    config["cameras"] = [{"camera": "frontdoor", "label": "Front door"}]
    connected.put("/api/dashboards/kitchen-window", json=board)
    connected.post("/api/dashboards/kitchen-window/publish?force=true", json={})
    plan = connected.get("/api/window/rooms/kitchen").json()
    assert (
        connected.put("/api/window/rooms/kitchen", json={**plan["pick"], "assign": False})
        .status_code
        == 200
    )
    again = connected.get("/api/dashboards/kitchen-window").json()["pages"][0]["widgets"][0][
        "config"
    ]
    assert again["glance"] == "full" and again["rest"] == "photo"
    # The board's order; the names are the house's (none set here: Frigate's, readable).
    assert again["cameras"][0]["camera"] == "frontdoor"


def test_camera_names_are_the_houses_everywhere(connected: AdminClient) -> None:
    """One list: the cameras endpoint, a new window's cameras and its camera tiles
    all say what the household calls each camera."""
    from tests.doubles.mock_frigate import mock_frigate

    with mock_frigate() as frigate:
        connected.post("/api/frigate/config", json={"base_url": frigate.base_url})
        _camera_names_check(connected)


def _camera_names_check(connected: AdminClient) -> None:
    assert connected.put(
        "/api/frigate/camera-names", json={"names": {"frontdoor": "Patio"}}
    ).status_code == 200
    cams = connected.get("/api/frigate/cameras").json()["cameras"]
    assert {c["name"]: c["label"] for c in cams}["frontdoor"] == "Patio"
    plan = connected.get("/api/window/rooms/kitchen").json()
    assert any(c.get("camera") == "frontdoor" and c["label"] == "Patio" for c in plan["candidates"])
    pick = {"tiles": [{"key": "lights"}], "scenes": [], "assign": False}
    assert connected.put("/api/window/rooms/kitchen", json=pick).status_code == 200
    config = connected.get("/api/dashboards/kitchen-window").json()["pages"][0]["widgets"][0][
        "config"
    ]
    assert {"camera": "frontdoor", "label": "Patio"} in config["cameras"]


def test_setup_gives_every_room_without_a_board_a_starter_one(connected: AdminClient) -> None:
    """A new install's first screen must not come up "has no board": the
    guided setup makes each room the board its Window page would propose."""
    out = connected.post("/api/setup/starter-boards")

    assert out.status_code == 200, out.text
    assert "kitchen" in [room["id"] for room in out.json()["made"]]
    rooms = {r["id"]: r for r in connected.get("/api/rooms").json()["rooms"]}
    assert rooms["kitchen"]["board_id"] == "kitchen-window"
    board = connected.get("/api/dashboards/kitchen-window").json()
    assert board["pages"][0]["widgets"][0]["type"] == "window"

    again = connected.post("/api/setup/starter-boards").json()
    assert "kitchen" not in [room["id"] for room in again["made"]], (
        "a room with a board is left alone"
    )


def test_without_a_house_sleep_entity_a_window_goes_by_its_clock(connected: AdminClient) -> None:
    """A helper that happens to be called sleep_state is not taken as the house's night."""
    response = connected.put("/api/window/rooms/kitchen", json={"tiles": [{"key": "lights"}]})
    assert response.status_code == 200, response.text
    board = connected.get("/api/dashboards/kitchen-window").json()
    assert "night" not in board["pages"][0]["widgets"][0]["config"]


def test_a_bedroom_is_night_from_drowsy_on_by_its_name(connected: AdminClient) -> None:
    look = connected.get("/api/appearance").json()
    connected.put("/api/appearance", json={**look, "sleep_entity": "input_select.sleep_state"})
    connected.put("/api/window/rooms/kitchen", json={"tiles": [{"key": "lights"}]})
    kitchen = connected.get("/api/dashboards/kitchen-window").json()
    assert kitchen["pages"][0]["widgets"][0]["config"]["night"]["states"] == ["asleep"]
    # Chosen as a bedroom (the template), the same room's night starts at drowsy.
    connected.put(
        "/api/window/rooms/kitchen", json={"tiles": [{"key": "lights"}], "template": "bedroom"}
    )
    bedroom = connected.get("/api/dashboards/kitchen-window").json()
    assert bedroom["pages"][0]["widgets"][0]["config"]["night"]["states"] == ["drowsy", "asleep"]
