"""A room's controls for a small touchscreen, read off its board (#58)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from homeframe.api.esp_screens import palette_of
from homeframe.core import screen_status as ss
from homeframe.eink.face import Weather
from homeframe.esp.config import Palette
from homeframe.esp.controls import backlights, climate_of, from_config
from homeframe.esp.samples import ARABIC_WORDS
from homeframe.esp.state import by_the_clock, weather_line


def states(*items: tuple[str, str, dict]) -> dict:
    return {entity: {"entity_id": entity, "state": state, "attributes": attrs}
            for entity, state, attrs in items}


HOUSE = states(
    ("light.kitchen_ceiling", "on", {"friendly_name": "Kitchen ceiling"}),
    ("light.kitchen_counter", "off", {"friendly_name": "Kitchen counter"}),
    ("light.reading", "off", {"friendly_name": "مصباح القراءة"}),
    ("scene.kitchen_cooking", "scening", {"friendly_name": "Kitchen cooking"}),
    ("climate.kitchen", "heat", {"friendly_name": "Kitchen", "min_temp": 7, "max_temp": 30,
                                 "target_temp_step": 0.5}),
    ("media_player.kitchen", "idle", {"friendly_name": "Kitchen speaker"}),
)


def test_the_boards_tiles_become_the_controls_in_its_order() -> None:
    config = {
        "tiles": [
            {"kind": "media", "entity": "media_player.kitchen", "label": "Music"},
            {"kind": "light", "entity": "light.kitchen_ceiling", "label": "Lights",
             "entities": ["light.kitchen_ceiling", "light.kitchen_counter", "switch.kettle",
                          "light.kitchen_ceiling"]},
            {"kind": "climate", "entity": "climate.kitchen", "label": "Heat"},
            {"kind": "cover", "entity": "cover.blind", "label": "Blind"},
            {"kind": "camera", "camera": "porch"},
        ],
        "scenes": [{"entity": "scene.kitchen_cooking", "label": "Cooking"},
                   "scene.kitchen_cooking", {"entity": "script.not_a_scene"}],
    }
    controls = from_config(config, HOUSE, "Kitchen")
    # The room's own name is not said again on every button; a switch is not a light.
    assert [(x.entity, x.label) for x in controls.lights] == [
        ("light.kitchen_ceiling", "Ceiling"), ("light.kitchen_counter", "Counter")]
    assert [(x.entity, x.label) for x in controls.scenes] == [
        ("scene.kitchen_cooking", "Cooking"), ("scene.kitchen_cooking", "Cooking")]
    assert controls.climate is not None and controls.climate.entity == "climate.kitchen"
    assert (controls.climate.step, controls.climate.low, controls.climate.high) == (0.5, 7, 30)
    assert controls.media is not None and controls.media.label == "Music"


def test_a_displays_backlight_is_not_one_of_the_rooms_lights() -> None:
    """#286: "Lights" on the panel would have switched the panel itself off."""
    def light(platform: str, device: str | None, category: str | None = None,
              unique_id: str = "") -> SimpleNamespace:
        return SimpleNamespace(platform=platform, device_name=device, entity_category=category,
                               unique_id=unique_id)

    entities = {
        "light.office_panel_backlight": light("esphome", "Office Panel"),
        "light.hall_remote_backlight": light("esphome", "Hall remote", "config"),
        "light.cyd_display_backlight": light("esphome", "CYD"),
        "light.tv_backlight": light("esphome", "TV strip"),
        "light.kitchen_ceiling": light("hue", "Office panel"),
        "sensor.office_panel_wifi": light("esphome", "Office Panel"),
        # Renamed since it was installed: the old entity id and device name (#286).
        "light.old_name_backlight": light(
            "esphome", "Old name", unique_id="AA:BB:CC:DD:EE:FF-light-backlight"),
    }
    skip = backlights(entities, ["Office panel"])
    assert skip == {"light.office_panel_backlight", "light.hall_remote_backlight",
                    "light.cyd_display_backlight", "light.old_name_backlight"}
    config = {"tiles": [{"kind": "light", "entities": [
        "light.office_panel_backlight", "light.kitchen_ceiling", "light.kitchen_counter"]}]}
    controls = from_config(config, HOUSE, "Kitchen", skip=skip)
    assert [x.entity for x in controls.lights] == ["light.kitchen_ceiling", "light.kitchen_counter"]


def test_a_room_with_no_tiles_has_no_controls() -> None:
    assert not from_config({}, HOUSE, "Kitchen")
    assert not from_config({"tiles": [{"kind": "cover", "entity": "cover.blind"}]}, HOUSE, "Den")


def test_a_name_the_screen_cannot_draw_gets_a_plain_one() -> None:
    # Arabic is drawn now (#270); Thai is not, and its stand-in is in the screen's language.
    controls = from_config(
        {"tiles": [{"kind": "light", "entity": "light.reading"}]}, HOUSE, "غرفة المعيشة")
    assert controls.lights[0].label == "مصباح القراءة"
    thai = states(("light.thai", "off", {"friendly_name": "ไฟอ่านหนังสือ"}))
    tiles = {"tiles": [{"kind": "light", "entity": "light.thai"}],
             "scenes": [{"entity": "scene.x", "label": "ฉาก"}]}
    controls = from_config(tiles, thai, "Den")
    assert controls.lights[0].label == "Light 1" and controls.scenes[0].label == "Scene 1"
    controls = from_config(tiles, thai, "Den", ARABIC_WORDS)
    assert controls.lights[0].label == "ضوء 1" and controls.scenes[0].label == "مشهد 1"


def test_a_thermostat_in_fahrenheit_steps_by_whole_degrees() -> None:
    house = states(("climate.den", "heat", {"min_temp": 45, "max_temp": 95}))
    climate = climate_of("climate.den", "Heat", house)
    assert (climate.step, climate.low, climate.high) == (1.0, 45, 95)
    # Nonsense from a device keeps the defaults.
    odd = states(("climate.den", "heat", {"min_temp": "x", "max_temp": None,
                                          "target_temp_step": 50}))
    climate = climate_of("climate.den", "Heat", odd)
    assert (climate.step, climate.low, climate.high) == (0.5, 7.0, 35.0)


def test_the_weather_line_and_a_missing_weather() -> None:
    assert weather_line(None) == ""
    assert weather_line(Weather("11°", "Rainy", "rainy", "14°", "6°")) == "Rainy 11° • 14° / 6°"
    assert weather_line(Weather("11°", "Rainy")) == "Rainy 11°"
    # A line mostly in letters the screen has none of is left out whole.
    assert weather_line(Weather("11°", "ممطر")) == ""


def test_night_by_the_clock() -> None:
    assert by_the_clock(datetime(2026, 12, 12, 23, 30))
    assert by_the_clock(datetime(2026, 12, 12, 5, 59))
    assert not by_the_clock(datetime(2026, 12, 12, 6, 0))
    assert not by_the_clock(datetime(2026, 12, 12, 14, 0))


def test_a_theme_becomes_six_colors_and_a_corner() -> None:
    assert palette_of(None) == Palette()
    theme = {
        "base": {"--hd-radius": "4px"},
        "stages": {"day": {
            "--hd-bg": "#f6f3ec", "--hd-surface": "#E7E1D4", "--hd-text": "#1d1b16ff",
            "--hd-text-dim": "nonsense", "--hd-accent": "#2f6f4f",
            "--hd-alert": "oklch(100% 0 0)",
        }},
    }
    palette = palette_of(theme)
    assert (palette.bg, palette.surface, palette.text) == (0xF6F3EC, 0xE7E1D4, 0x1D1B16)
    # A color the screen cannot read keeps the house's.
    assert palette.dim == Palette().dim
    assert (palette.accent, palette.radius) == (0x2F6F4F, 4)
    # Themes say their colors in OKLCH.
    assert palette.alert == 0xFFFFFF


def test_every_shipped_theme_gives_a_palette() -> None:
    from homeframe.themes.derive import catalog_fixture

    for theme_id, theme in catalog_fixture().items():
        palette = palette_of(theme)
        assert palette.bg != palette.text, theme_id
        assert 0 <= palette.radius <= 24


def test_health_states() -> None:
    from datetime import UTC, timedelta

    now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    def seen(seconds: int) -> str:
        return (now - timedelta(seconds=seconds)).isoformat()

    assert ss.esp_status({"last_seen": None}, now).state == "setup"
    assert ss.esp_status({"last_seen": seen(40), "rssi": -61}, now).state == "working"
    weak = ss.esp_status({"last_seen": seen(40), "rssi": -84}, now)
    assert weak.state == "attention" and "-84 dBm" in weak.detail
    gone = ss.esp_status({"last_seen": seen(301)}, now)
    assert gone.state == "offline" and gone.tone == "alert"
