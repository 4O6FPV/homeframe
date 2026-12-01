"""Starter boards (core/starter.py) and "What do you have?" (features/starter_set.py),
against the realistic house (tests/doubles/mock_ha.py `build_house_state`)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from homeframe.models.dashboard import control_scope
from tests.conftest import AdminClient
from tests.doubles.mock_ha import VALID_TOKEN, MockHA, build_house_state, threaded_mock_ha


@pytest.fixture
def house() -> Iterator[MockHA]:
    with threaded_mock_ha(state=build_house_state()) as runner:
        yield runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, house: MockHA) -> AdminClient:
    r = admin_client.post("/api/setup/ha", json={"base_url": house.http_url, "token": VALID_TOKEN})
    assert r.status_code == 200, r.text
    return admin_client


def _config(client: AdminClient, board_id: str) -> dict:
    board = client.get(f"/api/dashboards/{board_id}").json()
    return board["pages"][0]["widgets"][0]["config"]


def test_a_kitchen_starts_with_its_timer_lights_and_speaker(connected: AdminClient) -> None:
    preview = connected.get("/api/starter/rooms/kitchen").json()
    assert preview["state"] == "none" and preview["can_make"] is True
    assert preview["kind"] == "kitchen"
    kinds = [t["kind"] for t in preview["tiles"]]
    assert kinds[:2] == ["timer", "light"], kinds
    assert "media" in kinds, "the room's Cast speaker, though Music Assistant has none here"
    assert "cover" in kinds
    assert set(preview["notes"]) >= {"timers", "recipes_off", "calendar_full", "doors_status"}
    assert preview["house"]["weather"] and preview["house"]["people"] == 2
    assert preview["house"]["calendars"] == 1, "the family calendar"
    assert preview["scenes"], "the room's scenes"


def test_making_it_publishes_the_rooms_board_with_the_doors_read_only(
    connected: AdminClient,
) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"})
    assert made.status_code == 200, made.text
    board_id = made.json()["board_id"]
    room = next(r for r in connected.get("/api/rooms").json()["rooms"] if r["id"] == "kitchen")
    assert room["board_id"] == board_id
    config = _config(connected, board_id)
    assert config["locks"]["read_only"] is True
    assert "lock.front_door" in config["locks"]["entities"]
    assert sorted(config["menu_hide"]) == ["meals", "recipes"], "no Mealie: no recipes"
    published = connected.raw.app.state.ctx.dashboards.get_published(board_id)
    allowed, _pin = control_scope(published)
    assert "lock.front_door" not in allowed, "the server refuses the lock from this board"
    assert "light.kitchen" in allowed
    assert connected.get("/api/starter/rooms/kitchen").json()["state"] == "starter"


def test_asking_twice_changes_nothing(connected: AdminClient) -> None:
    first = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    again = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"})
    assert again.status_code == 200, again.text
    assert again.json()["unchanged"] is True
    assert again.json()["version"] == first["version"]


def test_start_blank_replaces_an_untouched_starter_and_nothing_else(
    connected: AdminClient,
) -> None:
    connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"})
    blank = connected.post("/api/starter/rooms/kitchen", json={"choice": "blank"})
    assert blank.status_code == 200, blank.text
    config = _config(connected, blank.json()["board_id"])
    assert config["tiles"] == [] and config["locks"]["read_only"] is True
    assert config.get("weather"), "a blank board still has the house: time, weather, people"


def test_a_board_somebody_changed_is_never_replaced(connected: AdminClient) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    # Somebody edits it on the room's Tiles & scenes page.
    edit = connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [{"key": "lights"}], "scenes": [], "assign": True},
    )
    assert edit.status_code == 200, edit.text
    before = _config(connected, made["board_id"])
    preview = connected.get("/api/starter/rooms/kitchen").json()
    assert preview["state"] == "edited" and preview["can_make"] is False
    for choice in ("starter", "blank"):
        refused = connected.post("/api/starter/rooms/kitchen", json={"choice": choice})
        assert refused.status_code == 409, refused.text
    assert _config(connected, made["board_id"]) == before


def test_a_bedroom_is_the_bedside_clock(connected: AdminClient) -> None:
    preview = connected.get("/api/starter/rooms/primary_bedroom").json()
    assert preview["kind"] == "bedroom"
    assert {"bedside", "night"} <= set(preview["notes"])
    made = connected.post("/api/starter/rooms/primary_bedroom", json={"choice": "starter"}).json()
    config = _config(connected, made["board_id"])
    assert config["face"] == "bedside" and config["rest"] == "dark"
    assert [t["kind"] for t in config["tiles"]][0] == "light"


def test_a_living_room_leads_with_the_tv_and_becomes_what_is_playing(
    connected: AdminClient,
) -> None:
    preview = connected.get("/api/starter/rooms/living_room").json()
    assert preview["kind"] == "living"
    assert {"media_mode", "watch"} <= set(preview["notes"])
    made = connected.post("/api/starter/rooms/living_room", json={"choice": "starter"}).json()
    config = _config(connected, made["board_id"])
    assert config["tiles"][0]["entity"] == "media_player.living_room_tv"
    assert config["media"]["entity"] in {
        "media_player.living_room_sonos",
        "media_player.living_room_tv",
    }


def test_a_garage_door_is_never_a_starter_tile(connected: AdminClient) -> None:
    preview = connected.get("/api/starter/rooms/garage").json()
    assert all(t["kind"] != "cover" for t in preview["tiles"])
    assert "garage_not_added" in preview["notes"]


def test_a_screen_put_in_a_room_gets_its_starter_board(connected: AdminClient) -> None:
    made = connected.post(
        "/api/panels", json={"id": "kitchen-wall", "name": "Kitchen wall", "room_id": "kitchen"}
    )
    assert made.status_code == 201, made.text
    assert made.json()["starter"]["board_id"] == "kitchen-window"
    panels = connected.get("/api/panels").json()["panels"]
    wall = next(p for p in panels if p["id"] == "kitchen-wall")
    assert wall["board"]["board_id"] == "kitchen-window"
    # Moved to another room without a board: that room's starter.
    connected.patch("/api/panels/kitchen-wall", json={"room_id": "office"})
    panels = connected.get("/api/panels").json()["panels"]
    wall = next(p for p in panels if p["id"] == "kitchen-wall")
    assert wall["board"]["board_id"] == "office-window"


def test_the_house_board_for_a_screen_in_no_room(connected: AdminClient) -> None:
    preview = connected.get("/api/starter/house").json()
    assert preview["scope"] == "house" and preview["state"] == "none"
    assert [t["kind"] for t in preview["tiles"]] == ["climate"]
    connected.post("/api/panels", json={"id": "spare", "name": "Spare"})
    made = connected.post("/api/starter/house", json={"choice": "starter", "panel_id": "spare"})
    assert made.status_code == 200, made.text
    assert made.json()["assigned"] == ["spare"]
    panel = connected.get("/api/panels/spare").json()
    assert panel["dashboard_id"] == "house-window"


# --- existing installs keep their boards -----------------------------------------------


def _boards_on_disk(app) -> str:
    """Every board's draft, published copy and version snapshot, as stored."""
    store = app.state.ctx.dashboards
    out = {
        "drafts": [b.to_record() for b in store.list_drafts()],
        "published": [b.to_record() for b in store.list_published()],
        "versions": store._versions.list_all(),
    }
    return json.dumps(out, sort_keys=True, default=str)


def test_an_existing_install_keeps_every_board(connected: AdminClient, app) -> None:
    """The upgrade: a house with its own boards on its rooms and screens. Nothing
    the starter work does (the checklist, the previews, a new screen, a move)
    changes one of them, and a starter is refused over each."""
    for room in ("kitchen", "living_room", "primary_bedroom"):
        r = connected.put(
            f"/api/window/rooms/{room}",
            json={"tiles": [{"key": "lights"}], "scenes": [], "assign": True},
        )
        assert r.status_code == 200, r.text
    connected.post("/api/panels", json={"id": "wall-1", "name": "Wall", "room_id": "kitchen"})
    snapshot = _boards_on_disk(app)
    assert snapshot.count("kitchen-window") > 0

    connected.get("/api/features")
    connected.get("/api/setup/have")
    for room in ("kitchen", "living_room", "primary_bedroom"):
        preview = connected.get(f"/api/starter/rooms/{room}").json()
        assert preview["state"] == "own" and preview["can_make"] is False
        assert (
            connected.post(f"/api/starter/rooms/{room}", json={"choice": "starter"}).status_code
            == 409
        )
        assert (
            connected.post(f"/api/starter/rooms/{room}", json={"choice": "blank"}).status_code
            == 409
        )
    made = connected.post(
        "/api/panels", json={"id": "wall-2", "name": "Wall 2", "room_id": "living_room"}
    )
    assert "starter" not in made.json()
    connected.patch("/api/panels/wall-1", json={"room_id": "primary_bedroom"})
    assert _boards_on_disk(app) == snapshot


# --- what do you have? ---------------------------------------------------------------


def test_the_checklist_ticks_what_home_assistant_shows(connected: AdminClient) -> None:
    body = connected.get("/api/setup/have").json()
    found = {i["id"]: i for i in body["items"]}
    for yes in ("cameras", "plex", "music", "calendars", "tvs"):
        assert found[yes]["detected"] and found[yes]["chosen"], yes
    for no in ("photos", "tablets", "walls", "recipes"):
        assert not found[no]["detected"] and not found[no]["chosen"], no
    assert {b["id"] for b in body["basics"]} >= {"lights", "climate", "covers", "people", "locks"}
    assert body["saved"] is False


def test_answering_turns_on_a_starter_set_and_never_turns_one_off(
    connected: AdminClient,
) -> None:
    features = {f["id"]: f for f in connected.get("/api/features").json()["features"]}
    assert not features["music"]["enabled"], "a fresh install starts with only the core"
    connected.put("/api/features/intercom", json={"enabled": True})
    result = connected.put("/api/setup/have", json={"chosen": ["music", "calendars", "nonsense"]})
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["chosen"] == ["music", "calendars"]
    assert body["steps"] == ["music"]
    on = {f["id"] for f in connected.get("/api/features").json()["features"] if f["enabled"]}
    assert {"music", "music_mode", "calendar", "weather", "thermostat", "blinds", "alarms"} <= on
    assert "intercom" in on, "an answer never turns a feature off"
    assert "cameras" not in on, "not ticked: still opt in"
    again = connected.get("/api/setup/have").json()
    assert again["saved"] is True
    assert {i["id"] for i in again["items"] if i["chosen"]} == {"music", "calendars"}


def test_editing_a_starter_board_keeps_its_doors_read_only(connected: AdminClient) -> None:
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [{"key": "lights"}], "scenes": [], "assign": True},
    )
    assert _config(connected, made["board_id"])["locks"]["read_only"] is True


def test_a_board_the_rooms_screens_already_show_is_the_households(
    connected: AdminClient,
) -> None:
    """A room with no board of its own, whose screen shows a window board it
    picked: that board is the one a starter would write, and it is kept."""
    r = connected.put(
        "/api/window/rooms/kitchen",
        json={"tiles": [{"key": "lights"}], "scenes": [], "assign": False},
    )
    assert r.status_code == 200, r.text
    preview = connected.get("/api/starter/rooms/kitchen").json()
    assert preview["state"] == "own" and preview["can_make"] is False
    before = _config(connected, "kitchen-window")
    made = connected.post(
        "/api/panels",
        json={"id": "k", "name": "K", "room_id": "kitchen", "dashboard_id": "kitchen-window"},
    )
    assert made.status_code == 201, made.text
    assert (
        connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).status_code == 409
    )
    assert _config(connected, "kitchen-window") == before


def test_a_garage_filed_as_a_blind_is_not_a_starter_button(
    house: MockHA, connected: AdminClient
) -> None:
    # A garage door with no class, in the kitchen (HA files it with the blinds).
    house.state.entity_registry.append(
        {
            "entity_id": "cover.garage_opener",
            "unique_id": "uid_go",
            "platform": "myq",
            "name": None,
            "original_name": "Garage opener",
            "device_id": None,
            "area_id": "kitchen",
            "device_class": None,
            "original_device_class": None,
            "disabled_by": None,
            "hidden_by": None,
            "entity_category": None,
        }
    )
    house.state.states["cover.garage_opener"] = {
        "entity_id": "cover.garage_opener",
        "state": "closed",
        "attributes": {"friendly_name": "Garage opener"},
        "last_changed": "2025-07-25T12:00:00+00:00",
        "last_updated": "2025-07-25T12:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }
    connected.post("/api/setup/ha", json={"base_url": house.http_url, "token": VALID_TOKEN})
    preview = connected.get("/api/starter/rooms/kitchen").json()
    assert "garage_not_added" in preview["notes"]
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"}).json()
    covers = [t for t in _config(connected, made["board_id"])["tiles"] if t["kind"] == "cover"]
    assert covers, "the kitchen's own blind stays"
    for tile in covers:
        assert "cover.garage_opener" not in [tile.get("entity"), *(tile.get("entities") or [])]


def test_a_first_account_made_through_home_assistant_starts_with_only_the_core(app) -> None:
    from homeframe.auth.ingress import linked_account
    from homeframe.features.gates import FeatureGates
    from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

    ctx = app.state.ctx
    assert linked_account(ctx, "ha-user-1", "owner", "Owner") is not None
    gates = FeatureGates(ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION))
    assert gates.migrated() == "fresh"
    assert not any(gates.switches().values())


def test_an_empty_room_says_where_its_buttons_come_from(
    house: MockHA, connected: AdminClient
) -> None:
    house.state.area_registry.append(
        {"area_id": "attic", "name": "Attic", "floor_id": None, "aliases": []}
    )
    connected.post("/api/setup/ha", json={"base_url": house.http_url, "token": VALID_TOKEN})
    connected.put(
        "/api/rooms/attic", json={"id": "attic", "name": "Attic", "occupancy_sources": []}
    )
    preview = connected.get("/api/starter/rooms/attic").json()
    assert preview["tiles"] == [] and "room_empty" in preview["notes"]


def _add(house: MockHA, eid: str, platform: str, name: str = "", **attrs: object) -> None:
    house.state.entity_registry.append(
        {
            "entity_id": eid,
            "unique_id": f"uid_{eid}",
            "platform": platform,
            "name": None,
            "original_name": eid,
            "device_id": None,
            "area_id": "kitchen",
            "device_class": None,
            "original_device_class": None,
            "disabled_by": None,
            "hidden_by": None,
            "entity_category": None,
        }
    )
    house.state.states[eid] = {
        "entity_id": eid,
        "state": "scening",
        "attributes": {"friendly_name": name or eid, **attrs},
        "last_changed": "2025-07-25T12:00:00+00:00",
        "last_updated": "2025-07-25T12:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


def test_no_starter_scene_reaches_a_lock_a_door_or_the_alarm(
    house: MockHA, connected: AdminClient
) -> None:
    unsafe = {
        "scene.kitchen_leaving": ["light.kitchen", "lock.front_door"],
        "scene.kitchen_unload": ["light.kitchen", "cover.garage_door"],
        "scene.kitchen_away": ["alarm_control_panel.house"],
        "scene.kitchen_chain": ["script.goodnight"],
    }
    # Each named with a word the kitchen's template picks scenes by, so only the
    # check keeps them off the board.
    words = iter(["Energize", "Concentrate", "Dimmed", "Bright evening"])
    for eid, members in unsafe.items():
        _add(house, eid, "homeassistant", f"Kitchen {next(words)}", entity_id=members)
    # Says nothing of what it sets, from an integration that is not lights-only.
    _add(house, "scene.kitchen_mystery", "somehub", "Kitchen Relax more")
    connected.post("/api/setup/ha", json={"base_url": house.http_url, "token": VALID_TOKEN})
    made = connected.post("/api/starter/rooms/kitchen", json={"choice": "starter"})
    assert made.status_code == 200, made.text
    scenes = {s["entity"] for s in _config(connected, made.json()["board_id"])["scenes"]}
    assert not scenes & set(unsafe), scenes
    assert "scene.kitchen_mystery" not in scenes, "when in doubt, left out"
    # The room's Hue scenes (an integration whose scenes only set lights) stay.
    assert {"scene.kitchen_bright", "scene.kitchen_relax"} <= scenes
    for scene in scenes:
        assert scene.startswith("scene."), "never a script"
