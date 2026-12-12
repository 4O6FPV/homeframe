"""The boards a room remote has a ready hardware definition for.

Every pin below is copied from a primary source, named beside it; nothing is
inferred from a similar board. A board whose pins could not be confirmed that
way is not here (docs/ESP32-SCREENS.md lists what was left out and why).
Checked against ESPHome 2026.11.3 on 2026-12-12.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    title: str
    url: str


@dataclass(frozen=True)
class Board:
    id: str
    name: str
    width: int
    height: int
    # The `esp32:` and `psram:` blocks, the buses, the backlight (a light with
    # the id `display_backlight`), the display (id `panel`) and its touchscreen
    # (id `touch`, without its automations: config.py adds those).
    esp32: str
    buses: str
    backlight: str
    display: str
    touchscreen: str
    sources: tuple[Source, ...]
    note: str = ""


_GUITION_4848S040 = Board(
    id="guition_4848s040",
    name='Guition ESP32-S3-4848S040 (4", 480x480)',
    width=480,
    height=480,
    # ESP32-S3 with 16 MB flash and 8 MB octal PSRAM (the device page's spec table).
    esp32="""esp32:
  variant: esp32s3
  flash_size: 16MB
  framework:
    type: esp-idf

psram:
  mode: octal
  speed: 80MHz
""",
    # The SPI bus only carries the ST7701S's start-up commands; the picture
    # goes over the RGB pins, which ESPHome's GUITION-4848S040 model holds.
    buses="""spi:
  - id: lcd_spi
    clk_pin: GPIO48
    mosi_pin: GPIO47

i2c:
  - id: touch_bus
    sda: GPIO19
    scl:
      number: GPIO45
      ignore_strapping_warning: true
""",
    backlight="""output:
  - platform: ledc
    id: backlight_output
    pin: GPIO38
    frequency: 150Hz
    min_power: 0.01
    zero_means_zero: true

light:
  - platform: monochromatic
    id: display_backlight
    name: Backlight
    output: backlight_output
    restore_mode: ALWAYS_ON
    default_transition_length: 500ms
""",
    display="""display:
  - platform: mipi_rgb
    id: panel
    model: GUITION-4848S040
    spi_id: lcd_spi
    update_interval: never
    auto_clear_enabled: false
""",
    touchscreen="""touchscreen:
  - platform: gt911
    id: touch
    display: panel
    i2c_id: touch_bus
""",
    sources=(
        Source(
            "ESPHome device database: Guition ESP32-S3-4848S040",
            "https://devices.esphome.io/devices/Guition-ESP32-S3-4848S040",
        ),
        Source(
            "ESPHome mipi_rgb display, model GUITION-4848S040",
            "https://esphome.io/components/display/mipi_rgb/",
        ),
    ),
    note="Sold with or without a relay module; the relays are not in this config.",
)

_SUNTON_8048S043C = Board(
    id="sunton_8048s043c",
    name='Sunton ESP32-8048S043C (4.3", 800x480, capacitive)',
    width=800,
    height=480,
    # The device page's own settings (its 240 MHz as `cpu_frequency`, which is
    # how ESPHome now asks for it): the cache and PSRAM options are what keeps
    # an RGB panel from tearing while Wi-Fi is busy.
    esp32="""esp32:
  board: esp32-s3-devkitc-1
  variant: esp32s3
  flash_size: 16MB
  cpu_frequency: 240MHZ
  framework:
    type: esp-idf
    sdkconfig_options:
      CONFIG_ESP32S3_DATA_CACHE_64KB: "y"
      CONFIG_ESP32S3_DATA_CACHE_LINE_64B: "y"
      CONFIG_SPIRAM_FETCH_INSTRUCTIONS: "y"
      CONFIG_SPIRAM_RODATA: "y"

psram:
  mode: octal
  speed: 80MHz
""",
    buses="""i2c:
  - id: touch_bus
    sda: GPIO19
    scl: GPIO20
""",
    backlight="""output:
  - platform: ledc
    id: backlight_output
    pin: GPIO2

light:
  - platform: monochromatic
    id: display_backlight
    name: Backlight
    output: backlight_output
    restore_mode: ALWAYS_ON
    default_transition_length: 500ms
""",
    # The device page's pins and timings; ESPHome's own ESP32-8048S050 model
    # (the 5-inch sibling) has the same ones.
    display="""display:
  - platform: mipi_rgb
    id: panel
    model: RPI
    dimensions:
      width: 800
      height: 480
    color_order: RGB
    de_pin: GPIO40
    hsync_pin: GPIO39
    vsync_pin: GPIO41
    pclk_pin: GPIO42
    pclk_inverted: true
    pclk_frequency: 16MHz
    hsync_front_porch: 8
    hsync_pulse_width: 4
    hsync_back_porch: 8
    vsync_front_porch: 8
    vsync_pulse_width: 4
    vsync_back_porch: 8
    data_pins:
      red: [GPIO45, GPIO48, GPIO47, GPIO21, GPIO14]
      green: [GPIO5, GPIO6, GPIO7, GPIO15, GPIO16, GPIO4]
      blue: [GPIO8, GPIO3, GPIO46, GPIO9, GPIO1]
    update_interval: never
    auto_clear_enabled: false
""",
    touchscreen="""touchscreen:
  - platform: gt911
    id: touch
    display: panel
    i2c_id: touch_bus
""",
    sources=(
        Source(
            "ESPHome device database: Sunton-ESP32-8048S043C",
            "https://devices.esphome.io/devices/Sunton-ESP32-8048S043C",
        ),
        Source(
            "ESPHome mipi_rgb display, model ESP32-8048S050 (the same pins and timings)",
            "https://esphome.io/components/display/mipi_rgb/",
        ),
    ),
    note="The capacitive (C) version. The resistive one has another touch chip.",
)

BOARDS: dict[str, Board] = {b.id: b for b in (_GUITION_4848S040, _SUNTON_8048S043C)}
#: The ESPHome version the configs were last checked with (scripts/esphome-check.sh).
ESPHOME_VERSION = "2026.11.3"
