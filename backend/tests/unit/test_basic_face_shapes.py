"""The basic face's own rules (panels/basic_face.py, #77): which tiles an old
iPad's page can show, how each reads, and what a tap may ask for."""

from __future__ import annotations

from homeframe.panels.basic_face import (
    PAGE_FILES,
    PAGES_DIR,
    _tile_line,
    build,
    keyed,
    scene_of,
    scenes_of,
    sensor_class,
    sensor_reading,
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


def test_the_boards_scenes_are_its_scene_tiles_then_the_rooms_own() -> None:
    """#264: each scene once, labeled as the board labels it."""
    assert scene_of({"kind": "scene", "entity": "scene.movie"}) == "scene.movie"
    assert scene_of({"kind": "entity", "entity": "scene.movie"}) == "scene.movie"
    assert scene_of({"kind": "light", "entity": "light.desk"}) is None
    assert scene_of({"kind": "scene", "entities": ["scene.a", "scene.b"]}) is None
    assert tile_shape({"kind": "scene", "entity": "scene.movie"}) is None, "not a tile"
    tiles = [{"kind": "scene", "label": "Movie", "entity": "scene.movie"},
             {"kind": "light", "entity": "light.desk"}]
    config = {"scenes": [{"entity": "scene.relax", "label": " Relax "}, "scene.bright",
                         {"entity": "scene.movie", "label": "Again"},
                         {"entity": "light.desk"}, {"entity": "scene.not an id"}, 7, None]}
    assert scenes_of(config, tiles) == [
        ("scene.movie", "Movie"), ("scene.relax", "Relax"), ("scene.bright", "")]
    assert scenes_of({}, []) == []


def test_a_sensor_tile_is_a_reading_when_its_class_is_one_the_page_can_say() -> None:
    """#264: temperature, humidity, battery, and a door or window's contact."""
    assert tile_shape({"kind": "entity", "entity": "sensor.hall_temperature"}) == "sensor"
    assert tile_shape({"entity": "binary_sensor.front_door"}) == "sensor"
    assert tile_shape({"kind": "entity", "entities": ["sensor.a", "sensor.b"]}) is None
    assert tile_shape({"kind": "camera", "entity": "binary_sensor.porch_motion"}) is None

    def said(entity: str, state: str, locale: str = "en-US", **attributes) -> str | None:
        return sensor_reading(entity, _state(state, **attributes), locale)

    assert said("sensor.t", "68.44", device_class="temperature") == "68.4°"
    assert said("sensor.t", "-3", device_class="temperature") == "-3°"
    assert said("sensor.h", "45.6", device_class="humidity") == "46%"
    assert said("sensor.b", "9", device_class="battery") == "9%"
    assert said("binary_sensor.d", "on", device_class="door") == "Open"
    assert said("binary_sensor.w", "off", device_class="window") == "Closed"
    assert said("binary_sensor.b", "on", device_class="battery") == "Low"
    assert said("binary_sensor.b", "off", device_class="battery") == "Normal"
    assert said("binary_sensor.d", "on", "ar", device_class="door") == "مفتوح"
    assert said("sensor.h", "45", "ar", device_class="humidity") != "45%", "its own digits"
    # Not a reading: text where a number goes, a state still starting, another class.
    assert said("sensor.t", "unknown", device_class="temperature") is None
    assert said("sensor.t", "nan", device_class="temperature") is None
    assert said("binary_sensor.d", "unknown", device_class="door") is None
    for entity, cls in (("sensor.p", "power"), ("sensor.x", None), ("binary_sensor.m", "motion"),
                        ("sensor.d", "door"), ("binary_sensor.t", "temperature")):
        assert sensor_class(entity, _state("1", device_class=cls)) is None, entity
    assert sensor_class("sensor.t", None) is None


def test_a_sensor_tile_is_never_a_switch_and_says_unavailable() -> None:
    states = {"sensor.t": _state("unavailable", device_class="temperature"),
              "binary_sensor.d": _state("on", device_class="door", friendly_name="Front door")}
    assert _tile_line(states, {"entity": "sensor.t", "label": "Hall"}, "sensor", "en-US") == {
        "label": "Hall", "on": None, "state": "Unavailable"}
    assert _tile_line(states, {"entity": "binary_sensor.d"}, "sensor", "en-US") == {
        "label": "Front door", "on": None, "state": "Open"}
