"""The ESPHome config Homeframe writes for a small ESP32 touchscreen (#58).

ESPHome's own checker reads the same sample rooms in CI (scripts/esphome-check.sh);
these hold what a checker cannot know: that the room's controls are the ones on
the screen, that the rows fit the panel, and what a name the fonts cannot draw
becomes.
"""

from __future__ import annotations

import pytest
import yaml

from homeframe.esp.boards import BOARDS, ESPHOME_VERSION
from homeframe.esp.config import (
    MAX_LABEL,
    Climate,
    Controls,
    Light,
    Media,
    Scene,
    Spec,
    config_yaml,
    device_name,
    label,
    layout_for,
    needs,
    screen_text,
    secret_name,
    secrets_lines,
    tiles_of,
    valid_server,
)
from homeframe.esp.samples import CASES, FULL, LONG, samples


class _Tagged(str):
    pass


class Loader(yaml.SafeLoader):
    """ESPHome's own tags (`!secret`, `!lambda`), kept as tagged strings."""


def _tag(tag: str):
    def construct(loader, node):
        value = _Tagged(loader.construct_scalar(node))
        value.tag = tag  # type: ignore[attr-defined]
        return value

    return construct


for _name in ("!secret", "!lambda"):
    Loader.add_constructor(_name, _tag(_name))


def load(spec: Spec) -> dict:
    return yaml.load(config_yaml(spec), Loader=Loader)  # noqa: S506 - a SafeLoader subclass


def spec(controls: Controls = FULL, model: str = "guition_4848s040", **over) -> Spec:
    return Spec(**{"id": "kitchen-remote", "name": "Kitchen remote", "model": model,
                   "server": "http://192.0.2.10:8080", "room": "Kitchen",
                   "controls": controls, **over})


def widgets(node, kind: str | None = None) -> list[dict]:
    """Every widget under `node`, as (kind, config) flattened; or those of one kind."""
    out = []
    for item in node.get("widgets") or []:
        for name, config in item.items():
            out.append({"kind": name, **config})
            out += widgets(config)
    return [w for w in out if kind is None or w["kind"] == kind]


def page(config: dict) -> dict:
    return config["lvgl"]["pages"][0]


def ids(config: dict) -> set[str]:
    return {w["id"] for w in widgets(page(config)) if "id" in w}


def actions(config: dict) -> list[dict]:
    """Every Home Assistant action a widget on the page makes."""
    found = []

    def walk(node) -> None:
        if isinstance(node, dict):
            if "homeassistant.action" in node:
                found.append(node["homeassistant.action"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(page(config))
    return found


# --- every sample is YAML with the same skeleton --------------------------------------


@pytest.mark.parametrize("name", sorted(samples()))
def test_every_sample_is_valid_yaml_with_the_right_shape(name: str) -> None:
    sample = samples()[name]
    config = load(sample)
    board = BOARDS[sample.model]
    assert config["esphome"]["name"] == "${name}"
    assert config["substitutions"]["name"] == device_name(sample.id)
    assert config["substitutions"]["homeframe_url"] == "http://192.0.2.10:8080"
    assert config["esp32"]["framework"]["type"] == "esp-idf"
    # The CYD is a plain ESP32 without PSRAM; the others have it.
    assert config.get("psram", {}).get("mode") == {
        "esp32s3": "octal", "esp32p4": "hex"}.get(config["esp32"]["variant"])
    assert config["display"][0]["id"] == "panel"
    assert config["touchscreen"][0]["platform"] == (
        "xpt2046" if sample.model.startswith("cyd_")
        else "ft63x6" if sample.model == "lcdwiki_es3c28p" else "gt911")
    assert config["touchscreen"][0]["on_release"] == [{"script.execute": "screen_wake"}]
    assert config["light"][0]["id"] == "display_backlight"
    assert config["lvgl"]["displays"] == ["panel"]
    # The state it asks the server for, with its key as a secret, never in the address.
    poll = next(s for s in config["script"] if s["id"] == "fetch_state")
    get = poll["then"][0]["if"]["then"][0]["http_request.get"]
    assert get["url"] == "${homeframe_url}/api/esp/device/${screen_id}/state"
    key = get["request_headers"]["X-Homeframe-Key"]
    assert key.tag == "!secret" and str(key) == secret_name(sample.id)
    assert config["interval"][0]["interval"] == "60s"
    # The clock, the date, the weather and the alert are on every screen.
    assert {"clock_label", "date_label", "weather_label", "alert_box", "alert_label"} <= ids(config)
    # Nothing is wider or taller than the panel.
    for widget in widgets(page(config)):
        assert widget.get("width", 0) <= board.width, widget
        assert widget.get("height", 0) <= board.height, widget


def test_the_guition_uses_esphomes_own_model_and_the_device_pages_pins() -> None:
    config = load(spec())
    assert config["esp32"] == {"variant": "esp32s3", "flash_size": "16MB",
                               "framework": {"type": "esp-idf"}}
    panel = config["display"][0]
    assert (panel["platform"], panel["model"]) == ("mipi_rgb", "GUITION-4848S040")
    assert config["spi"] == [{"id": "lcd_spi", "clk_pin": "GPIO48", "mosi_pin": "GPIO47"}]
    assert config["i2c"][0]["sda"] == "GPIO19"
    assert config["i2c"][0]["scl"] == {"number": "GPIO45", "ignore_strapping_warning": True}
    assert config["output"][0]["pin"] == "GPIO38"


def test_the_sunton_has_the_device_pages_pins_and_timings() -> None:
    config = load(spec(model="sunton_8048s043c"))
    panel = config["display"][0]
    assert panel["dimensions"] == {"width": 800, "height": 480}
    assert (panel["de_pin"], panel["hsync_pin"], panel["vsync_pin"], panel["pclk_pin"]) == (
        "GPIO40", "GPIO39", "GPIO41", "GPIO42")
    assert panel["data_pins"]["red"] == ["GPIO45", "GPIO48", "GPIO47", "GPIO21", "GPIO14"]
    assert panel["data_pins"]["green"] == ["GPIO5", "GPIO6", "GPIO7", "GPIO15", "GPIO16", "GPIO4"]
    assert panel["data_pins"]["blue"] == ["GPIO8", "GPIO3", "GPIO46", "GPIO9", "GPIO1"]
    assert (config["i2c"][0]["sda"], config["i2c"][0]["scl"]) == ("GPIO19", "GPIO20")
    assert config["output"][0]["pin"] == "GPIO2"


@pytest.mark.parametrize(("board", "model", "turned"), [
    ("cyd_2432s028r", "ESP32-2432S028", {"swap_xy": True, "mirror_x": False, "mirror_y": False}),
    ("cyd_2432s028r_st7789", "ESP32-2432S028-7789",
     {"swap_xy": True, "mirror_x": True, "mirror_y": False}),
    ("cyd_2432s028r_ili9342", "ESP32-2432S028-9342", None),
])
def test_the_cyd_has_the_reference_pins_and_esphomes_model(board, model, turned) -> None:
    config = load(spec(model=board))
    assert config["esp32"] == {"variant": "esp32", "flash_size": "4MB",
                               "framework": {"type": "esp-idf"}}
    assert "psram" not in config
    panel = config["display"][0]
    assert (panel["platform"], panel["model"], panel["spi_id"]) == ("mipi_spi", model, "lcd_spi")
    assert panel.get("transform") == turned
    if turned:
        assert panel["dimensions"] == {"width": 320, "height": 240}
    lcd, touch_bus = config["spi"]
    assert (lcd["clk_pin"], lcd["mosi_pin"], lcd["miso_pin"]["number"]) == (
        "GPIO14", "GPIO13", "GPIO12")
    assert (touch_bus["clk_pin"], touch_bus["mosi_pin"], touch_bus["miso_pin"]) == (
        "GPIO25", "GPIO32", "GPIO39")
    touch = config["touchscreen"][0]
    assert (touch["spi_id"], touch["cs_pin"], touch["interrupt_pin"]) == (
        "touch_spi", "GPIO33", "GPIO36")
    assert set(touch["calibration"]) == {"x_min", "x_max", "y_min", "y_max"}
    assert config["output"][0]["pin"] == "GPIO21"


def test_the_es3c28p_has_lcdwikis_pins_and_esphomes_model() -> None:
    config = load(spec(model="lcdwiki_es3c28p"))
    assert config["esp32"]["variant"] == "esp32s3"
    assert config["esp32"]["flash_size"] == "16MB"
    assert config["psram"] == {"mode": "octal", "speed": "80MHz"}
    panel = config["display"][0]
    assert (panel["platform"], panel["model"], panel["spi_id"]) == (
        "mipi_spi", "ES3C28P", "lcd_spi")
    assert panel["dimensions"] == {"width": 320, "height": 240}
    # Measured on a real board, USB-C on the left.
    assert panel["transform"] == {"swap_xy": True, "mirror_x": True, "mirror_y": False}
    (lcd,) = config["spi"]
    assert (lcd["clk_pin"], lcd["mosi_pin"], lcd["miso_pin"]) == ("GPIO12", "GPIO11", "GPIO13")
    assert (config["i2c"][0]["sda"], config["i2c"][0]["scl"]) == ("GPIO16", "GPIO15")
    touch = config["touchscreen"][0]
    assert (touch["platform"], touch["i2c_id"]) == ("ft63x6", "touch_bus")
    assert (touch["interrupt_pin"], touch["reset_pin"]) == ("GPIO17", "GPIO18")
    assert "calibration" not in touch
    assert touch["transform"] == {"swap_xy": True, "mirror_x": False, "mirror_y": True}
    assert config["output"][0]["pin"]["number"] == "GPIO45"


def test_the_es3c28p_gets_the_compact_layout() -> None:
    assert _climate_row(load(spec(model="lcdwiki_es3c28p"))) == ["button", "label", "button"]


def test_the_tab5_is_the_device_pages_first_revision() -> None:
    config = load(spec(model="m5stack_tab5"))
    assert config["esp32"]["variant"] == "esp32p4"
    assert config["psram"] == {"mode": "hex", "speed": "200MHz"}
    hosted = config["esp32_hosted"]
    assert (hosted["variant"], hosted["reset_pin"], hosted["clk_pin"], hosted["cmd_pin"]) == (
        "esp32c6", "GPIO15", "GPIO12", "GPIO13")
    assert [hosted[f"d{i}_pin"] for i in range(4)] == ["GPIO11", "GPIO10", "GPIO9", "GPIO8"]
    assert config["esp_ldo"] == [{"voltage": "2.5V", "channel": 3}]
    panel = config["display"][0]
    assert (panel["platform"], panel["model"]) == ("mipi_dsi", "M5STACK-TAB5")
    assert panel["reset_pin"] == {"pi4ioe5v6408": "pi4ioe1", "number": 4}
    assert (config["i2c"][0]["sda"], config["i2c"][0]["scl"]) == ("GPIO31", "GPIO32")
    touch = config["touchscreen"][0]
    assert (touch["platform"], touch["interrupt_pin"]) == ("gt911", "GPIO23")
    # The Wi-Fi chip's power stays on.
    power = config["switch"][0]
    assert (power["id"], power["restore_mode"], power["pin"]["number"]) == (
        "wifi_power", "ALWAYS_ON", 0)
    assert config["output"][0]["pin"] == "GPIO22"


def _climate_row(config: dict) -> list[str]:
    """The kinds of the thermostat row's widgets, in order."""
    for widget in widgets(page(config)):
        children = [next(iter(c.items())) for c in widget.get("widgets") or []]
        if any(child.get("id") == "climate_label" for _kind, child in children):
            return [kind for kind, _child in children]
    raise AssertionError("no thermostat row")


def test_the_small_layout_keeps_text_and_buttons_usable() -> None:
    lay = layout_for(320, 240, controls=True)
    assert lay.landscape and lay.lines == 2 and lay.body_font == 16
    # The thermostat's name has no room beside its buttons there; the setpoint takes it.
    assert _climate_row(load(spec(model="cyd_2432s028r"))) == ["button", "label", "button"]
    assert _climate_row(load(spec())) == ["label", "button", "label", "button"]


def test_every_board_names_where_its_pins_came_from() -> None:
    for board in BOARDS.values():
        assert board.sources and all(s.url.startswith("https://") for s in board.sources)
    assert ESPHOME_VERSION.count(".") == 2


# --- the room's controls ----------------------------------------------------------------


def test_a_full_room_has_its_lights_scenes_thermostat_and_play_pause() -> None:
    config = load(spec())
    called = {(a["action"], str(a["data"]["entity_id"])) for a in actions(config)}
    everything = ", ".join(light.entity for light in FULL.lights)
    # The Lights button and the slider act on every light in the room, not three.
    assert ("light.toggle", everything) in called
    assert ("light.turn_on", everything) in called
    assert ("light.toggle", "light.living_room_ceiling") in called
    assert ("scene.turn_on", "scene.living_room_movie") in called
    assert ("media_player.media_play_pause", "media_player.living_room") in called
    assert ("climate.set_temperature", "climate.living_room") in called
    # Six tiles at most: three lights, play/pause, and the scenes that still fit.
    lights, scenes, media = tiles_of(FULL)
    assert (len(lights), len(scenes), media is not None) == (3, 2, True)
    assert "scene.living_room_relax" not in {entity for _, entity in called}
    # Their states come from Home Assistant, and the API is on for it.
    assert config["api"]["encryption"]["key"].tag == "!secret"
    watched = [t["entity_id"] for t in config["text_sensor"]]
    assert watched[:4] == [light.entity for light in FULL.lights[:4]]
    assert "media_player.living_room" in watched
    assert config["time"][0]["platform"] == "homeassistant"


def test_one_light_is_the_lights_button_alone() -> None:
    config = load(spec(Controls(lights=(Light("light.hall", "Hall"),))))
    assert {"lights_button", "lights_slider"} <= ids(config)
    assert not [i for i in ids(config) if i.startswith(("light_tile", "scene_tile"))]
    assert {a["action"] for a in actions(config)} == {"light.toggle", "light.turn_on"}


def test_a_room_with_no_lights_has_no_lights_row() -> None:
    _room, controls, _ha, _h12 = CASES["no-lights"]
    config = load(spec(controls))
    assert "lights_button" not in ids(config) and "lights_slider" not in ids(config)
    assert {"scene_tile_0", "media_tile"} <= ids(config)
    assert all(s.get("id") != "ha_brightness" for s in config["sensor"])
    assert all(s["id"] != "show_lights" for s in config["script"])


def test_a_room_with_nothing_is_a_clock() -> None:
    config = load(spec(Controls()))
    assert actions(config) == []
    assert "text_sensor" not in config
    # The clock has the screen to itself, and is larger for it.
    clock = next(f for f in config["font"] if f["id"] == "font_clock")
    full = next(f for f in load(spec())["font"] if f["id"] == "font_clock")
    assert clock["size"] > full["size"]


def test_a_house_without_home_assistant_gets_no_api_and_no_buttons() -> None:
    config = load(spec(home_assistant=False))
    assert "api" not in config and "text_sensor" not in config
    assert actions(config) == []
    assert config["time"][0]["platform"] == "sntp"
    assert [s["platform"] for s in config["sensor"]] == ["wifi_signal"]
    assert "no Home Assistant" in config_yaml(spec(home_assistant=False))


def test_the_thermostat_steps_within_its_range() -> None:
    controls = Controls(climate=Climate("climate.den", "Heat", step=1, low=45, high=95))
    text = config_yaml(spec(controls))
    assert "std::min(95.0f, id(climate_target) + 1.00f)" in text
    assert "std::max(45.0f, id(climate_target) - 1.00f)" in text
    show = next(s for s in load(spec(controls))["script"] if s["id"] == "show_climate")
    assert show["then"][0]["if"]["then"][0]["lvgl.label.update"]["text"]["format"] == "%.0f°"


def test_the_clock_is_12_or_24_hour_as_the_house_is() -> None:
    def fmt(config: dict) -> str:
        show = next(s for s in config["script"] if s["id"] == "show_clock")
        return show["then"][0]["if"]["then"][0]["lvgl.label.update"]["text"]["format"]

    assert fmt(load(spec(hour12=True))) == "%d:%02d %s"
    assert fmt(load(spec(hour12=False))) == "%02d:%02d"
    assert load(spec(timezone="America/Chicago"))["time"][0]["timezone"] == "America/Chicago"
    assert "timezone" not in load(spec(timezone="x; rm"))["time"][0]


def test_night_dims_and_darkens_and_a_touch_wakes() -> None:
    config = load(spec())
    scripts = {s["id"]: s for s in config["script"]}
    rest = scripts["screen_rest"]["then"][0]["if"]
    assert rest["then"] == [{"light.turn_off": "display_backlight"}, {"lvgl.pause": None}]
    assert rest["else"][0]["light.turn_on"]["brightness"] == "${idle_brightness}"
    wake = scripts["screen_wake"]["then"]
    assert "lvgl.is_paused" in wake[0]["if"]["condition"]
    assert "${night_brightness}" in wake[1]["light.turn_on"]["brightness"]
    assert config["lvgl"]["on_idle"][0]["timeout"] == "${idle_timeout}"
    assert float(config["substitutions"]["night_brightness"]) < float(
        config["substitutions"]["day_brightness"])


def test_the_theme_is_the_screens_colors() -> None:
    from homeframe.esp.config import Palette

    config = load(spec(palette=Palette(bg=0xF6F3EC, accent=0x2F6F4F, radius=4)))
    assert config["substitutions"]["bg"] == "0xF6F3EC"
    assert config["substitutions"]["accent"] == "0x2F6F4F"
    assert config["substitutions"]["radius"] == "4"
    assert page(config)["bg_color"] == "${bg}"
    assert config["lvgl"]["style_definitions"][0]["radius"] == "${radius}"


# --- names -------------------------------------------------------------------------------


def test_long_names_are_cut_and_other_alphabets_bring_their_letters() -> None:
    config = load(spec(LONG))
    texts = [w["text"] for w in widgets(page(config), "label")]
    cut = label(LONG.lights[0].label, "Light 1")
    assert len(cut) == MAX_LABEL and cut.endswith("…") and cut in texts
    assert "Крепкий кофе и работа" in texts and "Θερμοστάτης" in texts
    body = next(f for f in config["font"] if f["id"] == "font_body")
    assert body["glyphsets"] == ["GF_Latin_Core", "GF_Greek_Core", "GF_Cyrillic_Core"]
    # An English room does not carry them.
    plain = next(f for f in load(spec())["font"] if f["id"] == "font_body")
    assert plain["glyphsets"] == ["GF_Latin_Core"]


def _tile_label(config: dict, text: str) -> dict:
    return next(w for w in widgets(page(config), "label") if w["text"] == text)


@pytest.mark.parametrize("board", sorted(BOARDS))
def test_a_name_that_wraps_is_cut_after_two_lines(board: str) -> None:
    # Reported on a Guition (#286): three lines, the first and last cut in half.
    long = Controls(lights=(Light("light.a", "BBL X2D Chamber light"), Light("light.b", "Lamp")))
    config = load(spec(long, model=board))
    size = BOARDS[board]
    lay = layout_for(size.width, size.height, controls=True)
    wrapped = _tile_label(config, "BBL X2D Chamber light")
    assert wrapped["long_mode"] == "DOT"
    assert wrapped["height"] == 2 * lay.line_h <= lay.row_h
    # A short one keeps its own height, so it stays in the middle of the button.
    assert "height" not in _tile_label(config, "Lamp")
    assert "height" not in _tile_label(config, "Lights")


def test_the_backlight_is_a_setting_not_one_of_the_rooms_lights() -> None:
    for board in BOARDS:
        assert load(spec(model=board))["light"][0]["entity_category"] == "config", board


def test_text_the_screen_cannot_draw() -> None:
    assert screen_text("  Reading   lamp ") == "Reading lamp"
    assert screen_text("Café “Zoë” – 21°") == "Café “Zoë” – 21°"
    # Arabic, Hebrew and CJK names are drawn now (#270); Thai needs shaping LVGL lacks.
    assert screen_text("مصباح القراءة") == "مصباح القراءة"
    assert screen_text("客厅灯") == "客厅灯"
    assert screen_text("ไฟห้องนั่งเล่น") == ""
    assert label("ไฟห้องนั่งเล่น", "Light 1") == "Light 1"
    # Mostly readable keeps what is readable; an emoji is dropped.
    assert screen_text("Lamp 💡") == "Lamp"
    # ESPHome reads $name in a config as a substitution.
    assert "$" not in screen_text("Costs $5 ${name}")
    assert screen_text("x" * 50, 10) == "x" * 9 + "…"


def test_names_cannot_break_the_yaml() -> None:
    hostile = Controls(
        lights=(Light("light.a", 'Lamp" : [oops]'), Light("light.b", "it's: #1 {x}")),
        scenes=(Scene("scene.a", "- !lambda return 1;"),),
        media=Media("media_player.a", "Speaker"),
    )
    config = load(spec(hostile, name='Den "remote": yes', room="Den # 2"))
    texts = [w["text"] for w in widgets(page(config), "label")]
    assert 'Lamp" : [oops]' in texts and "it's: #1 {x}" in texts and "- !lambda return 1;" in texts
    assert config["substitutions"]["friendly_name"] == 'Den "remote": yes'


def test_ids_and_addresses() -> None:
    assert device_name("kitchen_remote") == "homeframe-kitchen-remote"
    assert len(device_name("a" * 80)) <= 31
    assert secret_name("kitchen-remote") == "homeframe_screen_key_kitchen_remote"
    assert secrets_lines("kitchen-remote", "hfs_k", "QUJD") == (
        'homeframe_screen_key_kitchen_remote: "hfs_k"\n'
        'homeframe_screen_api_kitchen_remote: "QUJD"\n')
    assert secrets_lines("kitchen-remote", "hfs_k", None).count("\n") == 1
    assert valid_server("http://192.0.2.10:8080/") == "http://192.0.2.10:8080"
    for bad in ("ftp://x", "http://x/path", "http://user@x", "http://x?y=1", "x"):
        with pytest.raises(ValueError):
            valid_server(bad)
    with pytest.raises(ValueError):
        config_yaml(spec(model="nope"))
    assert load(spec(server="https://home.example"))["http_request"]["verify_ssl"] is False


# --- the layout adds up -------------------------------------------------------------------


@pytest.mark.parametrize("board", sorted(BOARDS))
@pytest.mark.parametrize("case", sorted(CASES))
def test_the_rows_fit_the_panel(board: str, case: str) -> None:
    _room, controls, with_ha, _h12 = CASES[case]
    controls = controls if with_ha else Controls()
    size = BOARDS[board]
    lay = layout_for(size.width, size.height, controls=bool(controls))
    assert lay.info_needs <= lay.info_h
    assert lay.body_font >= 16
    if not controls:
        return
    rows = needs(controls)
    assert rows <= 4
    assert rows * lay.row_h + (rows - 1) * lay.gap <= lay.pane_h
    # A finger fits a button (UI-STANDARDS: 48 px and up).
    assert lay.row_h >= 48 and lay.tile_w >= 48
    assert 3 * lay.tile_w + 2 * lay.gap <= lay.pane_w
    if lay.landscape:
        assert lay.info_w + lay.pane_w + 2 * lay.pad + lay.gap <= size.width
    else:
        assert lay.info_h + lay.pane_h + 2 * lay.pad + lay.gap <= size.height


# --- mounted upside down (#286) -------------------------------------------------------

def _touch_transform(board_id: str, rotation: int) -> dict:
    spec = Spec(id="s", name="S", model=board_id, server="http://192.0.2.10:8080",
                rotation=rotation)
    doc = yaml.load(config_yaml(spec), Loader=Loader)  # noqa: S506 - a test reading its own YAML
    return doc["touchscreen"][0].get("transform", {})


@pytest.mark.parametrize("board_id", sorted(BOARDS))
def test_upside_down_flips_both_mirrors_of_the_boards_own_transform(board_id: str) -> None:
    own = _touch_transform(board_id, 0)
    flipped = _touch_transform(board_id, 180)
    assert flipped == {
        "swap_xy": own.get("swap_xy", False),
        "mirror_x": not own.get("mirror_x", False),
        "mirror_y": not own.get("mirror_y", False),
    }


@pytest.mark.parametrize("board_id", sorted(BOARDS))
def test_the_rotation_is_lvgls_and_the_default_config_is_untouched(board_id: str) -> None:
    base = Spec(id="s", name="S", model=board_id, server="http://192.0.2.10:8080")
    plain = config_yaml(base)
    assert "rotation" not in plain
    assert BOARDS[board_id].touchscreen in plain
    turned = config_yaml(Spec(**{**base.__dict__, "rotation": 180}))
    assert yaml.load(turned, Loader=Loader)["lvgl"]["rotation"] == 180  # noqa: S506
    # Nothing else changes: the touchscreen block and the rotation line.
    assert len(turned.splitlines()) - len(plain.splitlines()) in (1, 5)


def test_a_quarter_turn_is_not_offered_and_a_bad_rotation_is_refused() -> None:
    from homeframe.esp.models import EspScreen

    assert all(b.rotations == (0, 180) for b in BOARDS.values())
    with pytest.raises(ValueError):
        EspScreen(id="a", name="A", model="guition_4848s040", rotation=90)
    assert EspScreen(id="a", name="A", model="guition_4848s040", rotation=180).rotation == 180
