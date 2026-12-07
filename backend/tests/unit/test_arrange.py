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
