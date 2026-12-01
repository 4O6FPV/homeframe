"""Board templates through the window API (api/window.py)."""

from __future__ import annotations

from tests.conftest import AdminClient
from tests.integration.test_window_plan import connected, ha  # noqa: F401 - fixtures


def test_the_templates_are_listed(connected: AdminClient) -> None:  # noqa: F811
    body = connected.get("/api/window/templates").json()
    assert [t["id"] for t in body["templates"]] == [
        "kitchen",
        "bedroom",
        "bedside",
        "living",
        "office",
        "hallway",
        "kids",
        "guest",
    ]


def test_a_room_suggests_its_template_and_shows_its_pick(connected: AdminClient) -> None:  # noqa: F811
    plain = connected.get("/api/window/rooms/kitchen").json()
    assert plain["suggested_template"] == "kitchen" and plain["template"] is None
    templated = connected.get("/api/window/rooms/kitchen?template=kids").json()
    assert templated["template"] == "kids"
    assert [t["key"] for t in templated["pick"]["tiles"]] == [
        "lights",
        "speaker:media_player.kitchen_ma",
    ]
    assert connected.get("/api/window/rooms/kitchen?template=attic").status_code == 422


def test_publishing_from_a_template_alone_builds_the_board_with_its_settings(
    connected: AdminClient,  # noqa: F811
) -> None:
    look = connected.get("/api/appearance").json()
    connected.put("/api/appearance", json={**look, "sleep_entity": "input_select.sleep_state"})
    response = connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [], "scenes": [], "assign": False, "template": "bedroom"},
    )
    assert response.status_code == 200, response.text
    board = connected.get("/api/dashboards/kitchen-window").json()
    config = board["pages"][0]["widgets"][0]["config"]
    assert [t["label"] for t in config["tiles"]] == ["Kitchen lights", "Kitchen speaker"]
    assert config["rest"] == "dark"
    assert config["night"] == {"entity": "input_select.sleep_state", "states": ["drowsy", "asleep"]}
    assert {s["entity"] for s in config["scenes"]} == {"scene.kitchen_relax"}


def test_a_template_has_no_night_until_the_house_names_its_sleep_entity(
    connected: AdminClient,  # noqa: F811
) -> None:
    response = connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [], "scenes": [], "assign": False, "template": "bedroom"},
    )
    assert response.status_code == 200, response.text
    board = connected.get("/api/dashboards/kitchen-window").json()
    assert "night" not in board["pages"][0]["widgets"][0]["config"]


def test_starter_boards_start_from_the_template_a_rooms_name_suggests(
    connected: AdminClient,  # noqa: F811
) -> None:
    assert connected.post("/api/setup/starter-boards").status_code == 200
    board = connected.get("/api/dashboards/kitchen-window").json()
    config = board["pages"][0]["widgets"][0]["config"]
    assert config["rest"] == "photo" and config["glance"] == "full"
    assert config["morning"]["from"] == "05:00"
