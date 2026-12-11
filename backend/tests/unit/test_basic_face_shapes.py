"""The basic face's own rules (panels/basic_face.py, #77): which tiles an old
iPad's page can show, how each reads, and what a tap may ask for."""

from __future__ import annotations

from homeframe.panels.basic_face import (
    PAGE_FILES,
    PAGES_DIR,
    _tile_line,
    build,
    keyed,
    tile_shape,
    toggle_call,
)


def _state(state: str, **attributes) -> dict:
    return {"state": state, "attributes": attributes}


def test_a_tile_is_a_switch_a_reading_or_left_out() -> None:
    assert tile_shape({"kind": "light", "entity": "light.desk"}) == "toggle"
    assert tile_shape({"kind": "light", "entities": ["light.a", "light.b"]}) == "toggle"
    assert tile_shape({"kind": "fan", "entity": "fan.ceiling"}) == "toggle"
    assert tile_shape({"kind": "entity", "entity": "switch.kettle"}) == "toggle"
    # A blind or a garage door moving unseen, a setpoint: shown, never switched.
    assert tile_shape({"kind": "cover", "entity": "cover.blinds"}) == "cover"
    assert tile_shape({"kind": "garage", "entity": "cover.garage_door"}) == "cover"
    assert tile_shape({"kind": "climate", "entity": "climate.hall"}) == "climate"
    # No plain representation: left out, and counted for the admin.
    assert tile_shape({"kind": "camera", "camera": "porch"}) is None
    assert tile_shape({"kind": "speaker", "entity": "media_player.den"}) is None
    assert tile_shape({"kind": "timer", "entity": "timer.oven"}) is None
    assert tile_shape({"kind": "entity", "entity": "lock.front_door"}) is None
    # A light tile that names something else is not switched as a light.
    assert tile_shape({"kind": "light", "entities": ["light.a", "lock.front_door"]}) is None
    assert tile_shape({"kind": "light", "entity": "not an entity"}) is None


def test_a_tap_asks_for_the_things_own_service() -> None:
    assert toggle_call(["light.a", "light.b"], True) == ("light", "turn_on")
    assert toggle_call(["fan.ceiling"], False) == ("fan", "turn_off")
    assert toggle_call(["light.a", "switch.lamp"], False) == ("homeassistant", "turn_off")


def test_a_tile_says_its_state_in_the_screens_language() -> None:
    states = {
        "light.a": _state("on"),
        "light.b": _state("off"),
        "cover.blinds": _state("open"),
        "climate.hall": _state("heat", current_temperature=20.5),
        "fan.ceiling": _state("unavailable", friendly_name="Ceiling fan"),
    }
    lights = {"kind": "light", "label": "Lights", "entities": ["light.a", "light.b"]}
    assert _tile_line(states, lights, "toggle", "en-US") == {
        "label": "Lights", "on": True, "state": "1 on"}
    assert _tile_line(states, {"entity": "light.b", "label": "Lamp"}, "toggle", "en-US") == {
        "label": "Lamp", "on": False, "state": "Off"}
    assert _tile_line(states, {"entity": "light.b", "label": "Lamp"}, "toggle", "ar")["state"] == (
        "مطفأ")
    assert _tile_line(states, {"entity": "cover.blinds", "label": "Blinds"}, "cover", "en-US") == {
        "label": "Blinds", "on": None, "state": "Open"}
    assert _tile_line(states, {"entity": "climate.hall", "label": "Hall"}, "climate", "en-US")[
        "state"] == "20.5°"
    # Unavailable is said, not guessed at, and is not a button (`on` is None).
    assert _tile_line(states, {"entity": "fan.ceiling"}, "toggle", "en-US") == {
        "label": "Ceiling fan", "on": None, "state": "Unavailable"}


def test_a_tile_keeps_the_arrangements_key() -> None:
    plain = [{"kind": "light", "entity": "light.a"}, {"kind": "light", "entity": "light.a"}]
    keys = [key for key, _ in keyed(plain)]
    assert len(set(keys)) == 2, "two tiles never share a key"
    arranged = [{"kind": "light", "entity": "light.a", "key": "lights#2"}]
    assert keyed(arranged)[0][0] == "lights#2"


def test_the_pages_build_is_its_three_files() -> None:
    assert all((PAGES_DIR / name).is_file() for name in PAGE_FILES)
    assert len(build()) == 12
