"""Board templates (core/board_templates.py): ways of picking, never a house's entities."""

from __future__ import annotations

import json
import re

from homeframe.core import board_templates
from homeframe.core.board_templates import TEMPLATES, apply_settings, pick, suggest


def test_the_templates_exist() -> None:
    assert [t.id for t in TEMPLATES] == [
        "kitchen", "bedroom", "bedside", "living", "office", "hallway", "kids", "guest",
    ]
    for template in TEMPLATES:
        assert template.name and template.description and template.tiles


def test_no_template_names_an_entity() -> None:
    text = json.dumps([t.__dict__ for t in TEMPLATES], default=list)
    assert not re.search(
        r"\b(light|switch|cover|media_player|camera|climate|sensor|scene|input_select)\.[a-z0-9_]+",
        text,
    )


def test_a_rooms_name_suggests_its_template() -> None:
    assert suggest("Kitchen") == "kitchen"
    assert suggest("Primary bedroom") == "bedroom"
    assert suggest("Guest bedroom") == "guest", "the particular word wins"
    assert suggest("Kids' room") == "kids"
    assert suggest("Nursery") == "kids"
    assert suggest("Front hall") == "hallway"
    assert suggest("Entryway") == "hallway"
    assert suggest("Living room") == "living"
    assert suggest("Family room") == "living"
    assert suggest("Lounge") == "living"
    assert suggest("Office", "office") is None


CANDIDATES = [
    {"key": "lights", "kind": "light", "label": "Den lights"},
    {"key": "blinds", "kind": "cover", "label": "Blinds"},
    {"key": "speaker:media_player.a", "kind": "media", "label": "Den speaker", "default": True},
    {"key": "speaker:media_player.b", "kind": "media", "label": "Den speaker", "default": False},
    {"key": "timer:timer.den", "kind": "timer", "label": "Timer"},
    {"key": "camera:porch", "kind": "camera", "label": "Porch", "default": False},
    {"key": "camera:den", "kind": "camera", "label": "Den", "default": True},
    {"key": "climate:climate.house", "kind": "climate", "label": "Heat", "default": False},
    {"key": "fan:fan.den", "kind": "fan", "label": "Fan"},
]
SCENES = [
    {"entity": "scene.den_relax", "label": "Relax"},
    {"entity": "scene.den_nightlight", "label": "Nightlight"},
    {"entity": "scene.den_bright", "label": "Bright"},
]


def test_a_template_picks_from_the_rooms_own_candidates_in_its_order() -> None:
    kitchen = pick(board_templates.get("kitchen"), CANDIDATES, SCENES)
    assert [t["key"] for t in kitchen["tiles"]] == [
        "timer:timer.den", "lights", "speaker:media_player.a", "blinds", "camera:den",
    ], "the room's own speaker and camera, not every one in the house"
    assert kitchen["scenes"] == ["scene.den_bright", "scene.den_relax"]

    kids = pick(board_templates.get("kids"), CANDIDATES, SCENES)
    assert [t["key"] for t in kids["tiles"]] == [
        "lights",
        "fan:fan.den",
        "speaker:media_player.a",
        "blinds",
    ]
    assert kids["scenes"][0] == "scene.den_nightlight"


def test_at_most_six_tiles() -> None:
    many = [{"key": f"fan:fan.{i}", "kind": "fan", "label": "Fan"} for i in range(10)]
    assert len(pick(board_templates.get("bedroom"), many, [])["tiles"]) == 6


def test_settings_are_laid_over_the_generated_window() -> None:
    config = {"tiles": [], "night": {"entity": "input_select.sleep_state", "states": ["asleep"]},
              "morning": {"leave_by": {"entities": ["sensor.x_leave_by"]}}}
    bedroom = apply_settings(board_templates.get("bedroom"), config)
    assert bedroom["night"]["states"] == ["drowsy", "asleep"] and bedroom["rest"] == "dark"
    kitchen = apply_settings(board_templates.get("kitchen"), config)
    assert kitchen["morning"] == {
        "leave_by": {"entities": ["sensor.x_leave_by"]},
        "from": "05:00",
        "until": "10:00",
    }
    assert kitchen["night"]["states"] == ["asleep"], "a template without night states leaves them"


def test_the_bedside_template_is_the_bedroom_with_the_clock_face() -> None:
    bedside = board_templates.get("bedside")
    bedroom = board_templates.get("bedroom")
    assert bedside.tiles == bedroom.tiles and bedside.night_states == bedroom.night_states
    config = {"tiles": [], "night": {"entity": "input_select.sleep_state", "states": ["asleep"]}}
    applied = apply_settings(bedside, config)
    assert applied["face"] == "bedside" and applied["rest"] == "dark"
    assert applied["job"] == "bedside"
    # A bedroom's More menu has no kitchen in it.
    assert applied["menu_hide"] == ["recipes", "meals", "shopping", "chores"]
    assert applied["night"]["states"] == ["drowsy", "asleep"]
    assert suggest("Bedroom") == "bedroom", "a bedroom still suggests the bedroom board"


def test_a_republish_keeps_the_bedside_face() -> None:
    from homeframe.core.window_plan import build_config

    config = build_config(
        candidates=[], picks=[], scenes=[], context={},
        keep={"face": "bedside", "rest": "dark", "tiles": [{"kind": "light"}]},
    )
    assert config["face"] == "bedside", "face is the board's choice, not generated"
    assert config["tiles"] == [], "the tiles are still generated"
