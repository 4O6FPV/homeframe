"""A board's arrangement in a shared file (#149): by role going out, by key coming in."""

from __future__ import annotations

from homeframe.packages import arrangement, schema

TILES = [
    {"kind": "timer", "entity": "timer.oven"},
    {"kind": "light"},
    {"kind": "camera", "camera": "front_door"},
]
ROLES = {0: "timer", 1: "lights", 2: "camera"}
ARRANGE = {
    "order": ["camera:front_door", "light"],
    "tiles": {
        "light": {"size": "l", "pinned": True},
        "camera:front_door": {"hidden": True},
        "camera:front_door~2": {"size": "l", "when": {"after": "21:00", "before": "06:00"}},
        "timer:timer.oven": {"when": {"entity": "light.porch", "state": "on"}},
    },
    "copies": {"camera:front_door~2": "camera:front_door"},
    "shapes": {"tv": {"tiles": {"light": {"size": "s"}}}},
}


def test_going_out_it_is_roles_and_times_only() -> None:
    shared, left_out = arrangement.share(ARRANGE, TILES, ROLES)
    assert shared == {
        "order": ["camera", "lights"],
        "tiles": {
            "lights": {"size": "l", "pinned": True},
            "camera": {"hidden": True},
            "camera_c1": {"size": "l", "after": "21:00", "before": "06:00"},
        },
        "copies": {"camera_c1": "camera"},
        "shapes": {"tv": {"tiles": {"lights": {"size": "s"}}}},
    }
    assert len(left_out) == 1 and "light.porch" not in left_out[0]


def test_a_tile_not_in_the_file_leaves_its_place_behind() -> None:
    shared, _ = arrangement.share(ARRANGE, TILES, {1: "lights"})
    assert shared is not None and "camera_c1" not in shared["tiles"] and "copies" not in shared


def test_coming_in_it_is_the_importers_own_keys_and_a_valid_document() -> None:
    shared, _ = arrangement.share(ARRANGE, TILES, ROLES)
    mine = [{"kind": "light"}, {"kind": "camera", "camera": "porch"}]
    got = arrangement.adopt(shared, mine, {0: "lights", 1: "camera"})
    assert got is not None
    assert got.order == ["camera:porch", "light"]
    assert got.copies == {"camera:porch~2": "camera:porch"}
    assert got.tiles["camera:porch~2"].when.before == "06:00"
    assert got.shapes["tv"].tiles["light"].size == "s"
    # A role the importer left empty takes its place, and its copies, with it.
    got = arrangement.adopt(shared, [{"kind": "light"}], {0: "lights"})
    assert got is not None and got.copies == {} and "camera:porch" not in got.tiles


def test_the_document_checks_that_the_arrangement_names_its_roles() -> None:
    doc = {
        "kind": "homeframe-board", "version": 1, "id": "den", "name": "Den",
        "roles": {"lights": {"describe": "The room's lights"}},
        "layout": {"tiles": [{"widget": "lights", "bind": "lights"}],
                   "arrange": {"order": ["lights"], "copies": {"lights_c1": "lights"}}},
    }
    assert schema.BoardDoc.model_validate(doc).layout.arrange is not None
    doc["layout"]["arrange"] = {"order": ["somewhere_else"]}
    try:
        schema.BoardDoc.model_validate(doc)
    except ValueError as error:
        assert "not one of the roles" in str(error)
    else:
        raise AssertionError("an unknown name is refused")


def test_roles_find_their_tiles_by_kind_when_nobody_bound_them() -> None:
    # #200: a room's window made from an installed template has picks, not bindings.
    roles = [("timer", "timer"), ("lights", "lights"), ("speaker", "speaker"), ("cam2", "camera")]
    aliases = {"speaker": ("speaker", "player")}
    keys = ["lights", "player:media_player.den", "timer:timer.oven"]
    assert arrangement.roles_by_kind(roles, keys, aliases) == {
        2: "timer",
        0: "lights",
        1: "speaker",
    }
    # The n-th role of a kind is the n-th tile of it; one too many is left out.
    two = [("camera", "camera"), ("camera_2", "camera"), ("camera_3", "camera")]
    assert arrangement.roles_by_kind(two, ["camera:a", "lights", "camera:b"], {}) == {
        0: "camera",
        2: "camera_2",
    }
