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
from homeframe.models.dashboard import Arrange, Dashboard, collect_entity_ids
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
