"""Arrange mode (#121): the layer, its rules and the records from before it (core/arrange.py).

The cases in tests/fixtures/arrange_cases.json are the screens' too
(frontend/src/core/arrange.test.js): the server and the walls decide alike.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from homeframe.core import arrange
from homeframe.eink.data import states_from
from homeframe.models.dashboard import (
    MAX_TILE_COPIES,
    MAX_TILES,
    Arrange,
    Dashboard,
    collect_entity_ids,
)
from tests.doubles.boards import window_board

CASES = json.loads((Path(__file__).parent.parent / "fixtures" / "arrange_cases.json").read_text())


def _at(hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime(2026, 12, 2, hour, minute)


@pytest.mark.parametrize("case", CASES["keys"])
def test_tile_keys(case: dict) -> None:
    assert arrange.tile_keys(case["tiles"]) == case["keys"]


@pytest.mark.parametrize("case", CASES["apply"], ids=lambda c: c["name"])
def test_apply(case: dict) -> None:
    out = arrange.apply(case["tiles"], case["arrange"])
    assert [t["label"] for t in out] == case["labels"]
    if "sizes" in case:
        assert [t.get("size") for t in out] == case["sizes"]
    if "whens" in case:
        assert [t.get("when") for t in out] == case["whens"]
    if "keys" in case:
        assert [t["key"] for t in out] == case["keys"]
    if "copy_ofs" in case:
        assert [t.get("copy_of") for t in out] == case["copy_ofs"]


@pytest.mark.parametrize("case", CASES["decide"], ids=lambda c: c["name"])
def test_decide(case: dict) -> None:
    assert arrange.decide(case["when"], case["states"], _at(case["now"])) is case["decide"]


@pytest.mark.parametrize("case", CASES["resolve"], ids=lambda c: c["name"])
def test_resolve(case: dict) -> None:
    layer = arrange.resolve(case["arrange"], case["shape"])
    assert layer == case["layer"]
    if "tiles" in case:
        assert [t["label"] for t in arrange.apply(case["tiles"], layer)] == case["labels"]


@pytest.mark.parametrize(
    "case", CASES["shape_of"], ids=lambda c: f"{c['form']}/{c['device_class']}/{c['glass']}"
)
def test_shape_of(case: dict) -> None:
    assert (
        arrange.shape_of(form=case["form"], device_class=case["device_class"], glass=case["glass"])
        == case["shape"]
    )


def test_no_layer_leaves_the_tiles_themselves() -> None:
    tiles = [{"kind": "light", "entity": "light.a", "label": "Lights"}]
    assert arrange.apply(tiles, None) == tiles
    assert "key" not in arrange.apply(tiles, None)[0]


# --- the model -------------------------------------------------------------------


def test_a_board_from_before_arrange_loads_and_has_none() -> None:
    record = window_board("kitchen", tiles=[{"kind": "light", "entity": "light.a"}])
    record["schema_version"] = 1
    board = Dashboard.model_validate(record)
    assert board.arrange is None
    assert "arrange" in board.to_record() and board.to_record()["arrange"] is None


def test_an_arrangement_round_trips() -> None:
    layer = {
        "order": ["camera:door", "light"],
        "tiles": {
            "light": {"size": "s", "pinned": True},
            "camera:door": {"hidden": False, "when": {"after": "22:00", "before": "06:00"}},
        },
    }
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": layer})
    again = Dashboard.model_validate(board.to_record())
    assert again.arrange == board.arrange
    assert again.arrange is not None and again.arrange.tiles["light"].size == "s"


@pytest.mark.parametrize(
    "bad",
    [
        {"tiles": {"light": {"size": "xl"}}},
        {"tiles": {"light": {"when": {"after": "25:00"}}}},
        {"tiles": {"light": {"when": {"presence": "home", "people": ["device_tracker.phone"]}}}},
        {"tiles": {"light": {"when": {"entity": "not an entity"}}}},
        {"order": ["bad\nkey"]},
    ],
)
def test_a_bad_arrangement_is_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Arrange.model_validate(bad)


def test_a_repeated_key_in_the_order_counts_once() -> None:
    assert Arrange.model_validate({"order": ["light", "light", "timer:t"]}).order == [
        "light",
        "timer:t",
    ]


# --- copies (#149): a tile shown a second time -------------------------------------


def test_a_copy_is_its_tile_again_under_its_own_key() -> None:
    tiles = [{"kind": "camera", "camera": "front_door", "label": "Front door"}]
    layer = {"copies": {"camera:front_door~2": "camera:front_door"}}
    assert arrange.has_layer(layer)
    assert arrange.expand(tiles, layer) == [
        ("camera:front_door", tiles[0], None),
        ("camera:front_door~2", tiles[0], "camera:front_door"),
    ]
    first, second = arrange.apply(tiles, layer)
    assert (first["key"], second["key"]) == ("camera:front_door", "camera:front_door~2")
    assert "copy_of" not in first and second["copy_of"] == "camera:front_door"
    # The same content, and the board's own tile is never written on.
    assert {k: v for k, v in second.items() if k not in ("key", "copy_of")} == tiles[0]
    assert "key" not in tiles[0]


def test_copies_round_trip_and_a_board_without_them_is_stored_as_before() -> None:
    plain = {"order": ["light"], "tiles": {"light": {"size": "s"}}}
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": plain})
    assert "copies" not in board.to_record()["arrange"]
    assert set(board.to_record()["arrange"]) == {"order", "tiles"}
    layer = {
        **plain,
        "copies": {"camera:front_door~2": "camera:front_door"},
    }
    layer["tiles"] = {**plain["tiles"], "camera:front_door~2": {"size": "l"}}
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": layer})
    record = board.to_record()
    assert record["arrange"]["copies"] == {"camera:front_door~2": "camera:front_door"}
    again = Dashboard.model_validate(record)
    assert again.arrange == board.arrange
    assert again.arrange is not None
    assert again.arrange.tiles["camera:front_door~2"].size == "l"


@pytest.mark.parametrize(
    "bad",
    [
        # Itself.
        {"copies": {"light": "light"}},
        # A copy of a copy: copy the tile.
        {"copies": {"light~2": "light", "light~3": "light~2"}},
        {"copies": {"bad\nkey": "light"}},
        {"copies": {"light~2": ""}},
        {"copies": {"light~2": 3}},
        # More than a board may have.
        {"copies": {f"light~{n}": "light" for n in range(2, 2 + MAX_TILE_COPIES + 1)}},
    ],
)
def test_bad_copies_are_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Arrange.model_validate(bad)


def test_as_many_copies_as_a_board_may_have_are_accepted() -> None:
    copies = {f"light~{n}": "light" for n in range(2, 2 + MAX_TILE_COPIES)}
    assert len(Arrange.model_validate({"copies": copies}).copies) == MAX_TILE_COPIES


def test_a_copys_rule_is_in_the_boards_subscription() -> None:
    layer = {
        "tiles": {"light~2": {"when": {"entity": "input_boolean.guests", "state": "on"}}},
        "copies": {"light~2": "light"},
    }
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": layer})
    assert "input_boolean.guests" in collect_entity_ids(board)


def test_the_rules_entities_are_in_the_boards_subscription() -> None:
    layer = {
        "tiles": {
            "light": {"when": {"entity": "input_boolean.guests", "state": "on"}},
            "timer:timer.oven": {
                "when": {"presence": "room", "room": "kitchen", "sensors": ["binary_sensor.k"]}
            },
            "camera:door": {"when": {"presence": "home", "people": ["person.alex"]}},
        }
    }
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": layer})
    assert {"input_boolean.guests", "binary_sensor.k", "person.alex"} <= collect_entity_ids(board)


# --- e-ink: the server draws what the walls show ----------------------------------


def test_eink_states_follow_the_rules() -> None:
    tiles = arrange.apply(
        [
            {"kind": "light", "entity": "light.a", "label": "Lights"},
            {"kind": "fan", "entity": "fan.f", "label": "Fan"},
        ],
        {"tiles": {"fan:fan.f": {"when": {"after": "18:00", "before": "23:00"}}}},
    )
    states = {"light.a": {"state": "on"}, "fan.f": {"state": "on"}}
    by_day = [s.label for s in states_from(states, {"tiles": tiles}, now=_at("12:00"))]
    by_night = [s.label for s in states_from(states, {"tiles": tiles}, now=_at("19:00"))]
    assert "Fan" not in by_day and "Lights" in by_day
    assert "Fan" in by_night


# --- a shape's own arrangement (#149) ---------------------------------------------

SHAPED = {
    "order": ["light", "timer:timer.oven"],
    "tiles": {"light": {"size": "l"}},
    "shapes": {
        "phone": {
            "order": ["timer:timer.oven"],
            "tiles": {"light": {"when": {"entity": "input_boolean.guests", "state": "on"}}},
            "copies": {"light~2": "light"},
        },
        "tv": {"order": [], "tiles": {"timer:timer.oven": {"hidden": True}}},
    },
}

#: Arrangements as boards stored them before shapes: (what is on disk, the tiles in order).
STORED_BEFORE_SHAPES = [
    None,
    {"order": ["light", "timer:timer.oven"], "tiles": {}},
    {
        "order": [],
        "tiles": {
            "light": {"size": "s", "pinned": True, "hidden": False, "when": None},
            "timer:timer.oven": {
                "size": None, "pinned": False, "hidden": False,
                "when": {
                    "after": "18:00", "before": "23:00", "presence": None, "people": [],
                    "sensors": [], "room": None, "entity": None, "state": None, "invert": False,
                },
            },
        },
    },
    {
        "order": ["timer:timer.oven~2", "light"],
        "tiles": {
            "timer:timer.oven~2": {"size": "l", "pinned": False, "hidden": False, "when": None}
        },
        "copies": {"timer:timer.oven~2": "timer:timer.oven"},
    },
]


@pytest.mark.parametrize("stored", STORED_BEFORE_SHAPES)
def test_an_arrangement_stored_before_shapes_loads_and_is_stored_unchanged(stored) -> None:
    """Stored-data compatibility: a record from before `shapes` loads, has no
    shape of its own, is written back as it was, and every shape of screen
    draws it exactly as before."""
    tiles = [
        {"kind": "timer", "entity": "timer.oven", "label": "Timer"},
        {"kind": "light", "entity": "light.a", "label": "Lights"},
    ]
    board = Dashboard.model_validate({**window_board("kitchen", tiles=tiles), "arrange": stored})
    record = board.to_record()["arrange"]
    if stored is None:
        assert board.arrange is None and record is None
    else:
        assert board.arrange is not None and board.arrange.shapes == {}
        assert "shapes" not in record
        assert set(record) == set(stored)
        assert record["order"] == stored["order"]
        assert record.get("copies") == stored.get("copies")
        assert set(record["tiles"]) == set(stored["tiles"])
    before = arrange.apply(tiles, stored)
    for shape in (None, "phone", "tv", "tablet"):
        layer = arrange.resolve(record, shape)
        assert layer is record
        assert arrange.apply(tiles, layer) == before


def test_shapes_round_trip_each_stored_as_a_layer() -> None:
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": SHAPED})
    assert board.arrange is not None
    record = board.to_record()["arrange"]
    assert set(record["shapes"]) == {"phone", "tv"}
    # A shape without copies is stored without the field, like the board's own layer.
    assert record["shapes"]["phone"]["copies"] == {"light~2": "light"}
    assert "copies" not in record["shapes"]["tv"] and "copies" not in record
    assert Dashboard.model_validate({**window_board("kitchen"), "arrange": record}).arrange == (
        board.arrange
    )


@pytest.mark.parametrize(
    "bad",
    [
        # Not a shape a board can arrange for.
        {"shapes": {"eink": {"order": []}}},
        {"shapes": {"watch": {}}},
        # A shape's layer is checked like the board's.
        {"shapes": {"phone": {"tiles": {"light": {"size": "huge"}}}}},
        {"shapes": {"phone": {"copies": {"light": "light"}}}},
        {"shapes": {"tv": {"order": ["bad\nkey"]}}},
        {"shapes": {"phone": []}},
    ],
)
def test_bad_shapes_are_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        Arrange.model_validate(bad)


def test_a_shapes_own_layer_has_no_shapes_of_its_own() -> None:
    nested = {"order": ["light"], "shapes": {"tv": {}}}
    layer = Arrange.model_validate({"shapes": {"phone": nested}})
    assert "shapes" not in layer.model_dump(mode="json")["shapes"]["phone"]


def test_a_shapes_rules_are_in_the_boards_subscription() -> None:
    board = Dashboard.model_validate({**window_board("kitchen"), "arrange": SHAPED})
    assert "input_boolean.guests" in collect_entity_ids(board)
    assert arrange.rule_entities(SHAPED) == {"input_boolean.guests"}


def test_eink_draws_the_boards_own_layer_never_a_shapes() -> None:
    tiles = [
        {"kind": "timer", "entity": "timer.oven", "label": "Timer"},
        {"kind": "light", "entity": "light.a", "label": "Lights"},
    ]
    out = arrange.apply(tiles, arrange.resolve(SHAPED, None))
    assert [t["label"] for t in out] == ["Lights", "Timer"]
    assert out[0]["size"] == "l" and "when" not in out[0]


def test_the_six_tile_row_is_said_once_on_each_side() -> None:
    # #200: the server's limit and the screens' are the same number, and
    # nothing else on the server keeps a six of its own.
    import re

    from homeframe.core import board_templates
    from homeframe.models import board_proposal
    from homeframe.packages import schema

    source = Path(__file__).parents[3] / "frontend" / "src" / "core" / "arrange.js"
    said = re.search(r"^export const WALL_ROW = (\d+);", source.read_text(), re.MULTILINE)
    assert said is not None and int(said.group(1)) == MAX_TILES
    assert board_templates.MAX_TILES is MAX_TILES
    assert board_proposal.MAX_TILES is MAX_TILES
    assert schema.MAX_TILES is MAX_TILES
