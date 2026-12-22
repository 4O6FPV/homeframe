"""The boards a room remote has a ready hardware definition for.

Every pin below is copied from a primary source, named beside it; nothing is
inferred from a similar board. A board whose pins could not be confirmed that
way is not here (docs/ESP32-SCREENS.md lists what was left out and why).
Checked against ESPHome 2026.12.2 on 2026-12-21.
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
    # (id `touch`, without its automations: config.py adds those). The backlight
    # is a setting (`entity_category: config`), so Home Assistant and a room's
    # "Lights" do not take the screen itself for one of the room's lights.
    esp32: str
    buses: str
    backlight: str
    display: str
    touchscreen: str
    sources: tuple[Source, ...]
    note: str = ""
    #: Someone has reported it working on the real board (docs/HARDWARE.md).
    reported: bool = False

    @property
    def rotations(self) -> tuple[int, ...]:
        """How it can be mounted: as it comes, or upside down. A quarter turn
        is not offered, not even on a square board: the touch that goes with it
        was not proven on a real board (docs/ESP32-SCREENS.md)."""
        return (0, 180)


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
    entity_category: config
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
    reported=True,  # #286, 2026-12-20: installs, and the picture is right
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
    entity_category: config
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

# --- ESP32-2432S028R, the "cheap yellow display" (2.8", 320x240, resistive) ----------
#
# One name, three display chips. ESPHome's own mipi_spi models hold each one's
# chip, chip-select and data/command pins; the bus, backlight and touch pins
# are the board's reference pin list (the same on all three). A plain ESP32
# with 4 MB of flash and no PSRAM: the layout is the compact one (config.py).

_CYD_ESP32 = """esp32:
  variant: esp32
  flash_size: 4MB
  framework:
    type: esp-idf
"""

# The display and the touch chip each have their own SPI bus. GPIO12 (the
# display's MISO) is a strapping pin, as the reference list says.
_CYD_BUSES = """spi:
  - id: lcd_spi
    clk_pin: GPIO14
    mosi_pin: GPIO13
    miso_pin:
      number: GPIO12
      ignore_strapping_warning: true
  - id: touch_spi
    clk_pin: GPIO25
    mosi_pin: GPIO32
    miso_pin: GPIO39
"""

_CYD_BACKLIGHT = """output:
  - platform: ledc
    id: backlight_output
    pin: GPIO21

light:
  - platform: monochromatic
    id: display_backlight
    name: Backlight
    entity_category: config
    output: backlight_output
    restore_mode: ALWAYS_ON
    default_transition_length: 500ms
"""

# Resistive touch is calibrated board by board. These are the numbers from
# ESPHome's xpt2046 page, a starting point: the log line below prints the raw
# reading of every touch, so a tester can put their own corners in.
_CYD_TOUCH = """touchscreen:
  - platform: xpt2046
    id: touch
    display: panel
    spi_id: touch_spi
    cs_pin: GPIO33
    interrupt_pin: GPIO36
    update_interval: 50ms
    threshold: 400
    # The panel is turned to landscape, so the touch axes are swapped. If a
    # touch lands mirrored, flip mirror_x or mirror_y; if it lands off by a
    # margin, put the raw corners from the log into the calibration.
    transform:
      swap_xy: true
      mirror_x: false
      mirror_y: false
    calibration:
      x_min: 280
      x_max: 3860
      y_min: 340
      y_max: 3860
    on_touch:
      - logger.log:
          format: "touch raw x=%d y=%d"
          args: [touch.x_raw, touch.y_raw]
"""


def _cyd_display(model: str, landscape: str) -> str:
    # The ILI9341 and the ST7789 are portrait chips, turned a quarter to
    # landscape in the chip itself (LVGL refuses a turned display): the
    # MADCTL bits of each chip's usual landscape. Upside down? Flip both
    # mirrors. The ILI9342 is landscape already.
    return f"""display:
  - platform: mipi_spi
    id: panel
    model: {model}
    spi_id: lcd_spi
{landscape}    update_interval: never
    auto_clear_enabled: false
"""


def _turned(mirror_x: bool) -> str:
    return f"""    dimensions:
      width: 320
      height: 240
    transform:
      swap_xy: true
      mirror_x: {"true" if mirror_x else "false"}
      mirror_y: false
"""


_CYD_SOURCES = (
    Source(
        "ESP32 Cheap Yellow Display community reference: pins",
        "https://github.com/witnessmenow/ESP32-Cheap-Yellow-Display/blob/main/PINS.md",
    ),
    Source(
        "ESPHome mipi_spi display, models ESP32-2432S028, -7789 and -9342",
        "https://esphome.io/components/display/mipi_spi/",
    ),
    Source(
        "ESPHome xpt2046 touchscreen",
        "https://esphome.io/components/touchscreen/xpt2046/",
    ),
)
_CYD_NOTE = (
    "Resistive touch: if a touch lands in the wrong place, the config says how to "
    "calibrate it. Two USB ports means the ST7789 or the ILI9342 version; if the "
    "picture or its colors are wrong, try the other."
)


def _cyd(board_id: str, chip: str, model: str, landscape: str) -> Board:
    usb = "micro-USB" if chip == "ILI9341" else "two USB ports"
    return Board(
        id=board_id,
        name=f'ESP32-2432S028R "cheap yellow display" (2.8", 320x240, {usb}, {chip})',
        width=320,
        height=240,
        esp32=_CYD_ESP32,
        buses=_CYD_BUSES,
        backlight=_CYD_BACKLIGHT,
        display=_cyd_display(model, landscape),
        touchscreen=_CYD_TOUCH,
        sources=_CYD_SOURCES,
        note=_CYD_NOTE,
    )


_CYD_ILI9341 = _cyd("cyd_2432s028r", "ILI9341", "ESP32-2432S028", _turned(mirror_x=False))
_CYD_ST7789 = _cyd("cyd_2432s028r_st7789", "ST7789", "ESP32-2432S028-7789",
                   _turned(mirror_x=True))
_CYD_ILI9342 = _cyd("cyd_2432s028r_ili9342", "ILI9342", "ESP32-2432S028-9342", "")


# --- M5Stack Tab5, first revision (5", 720x1280, ESP32-P4) ------------------------------
#
# Everything below is the ESPHome device database's own Tab5 config, cut to
# what a room remote uses. That page covers only the first revision (an
# ILI9881C display and a GT911 touch chip); the later ST7123 and ST7121 ones
# are not in it, so they are not here either. The P4 has no radio: Wi-Fi is
# the ESP32-C6 beside it (esp32_hosted), powered through an IO expander.
_TAB5 = Board(
    id="m5stack_tab5",
    name='M5Stack Tab5 (5", 720x1280, ESP32-P4, first revision)',
    width=720,
    height=1280,
    esp32="""esp32:
  variant: esp32p4
  flash_size: 16MB
  framework:
    type: esp-idf
    advanced:
      enable_idf_experimental_features: true

psram:
  mode: hex
  speed: 200MHz

esp32_hosted:
  variant: esp32c6
  clk_pin: GPIO12
  cmd_pin: GPIO13
  d0_pin: GPIO11
  d1_pin: GPIO10
  d2_pin: GPIO9
  d3_pin: GPIO8
  reset_pin: GPIO15
  slot: 1

# The display's MIPI-DSI interface runs from this regulator.
esp_ldo:
  - voltage: 2.5V
    channel: 3
""",
    # Two IO expanders hold the display's and the touch chip's reset lines and
    # the Wi-Fi chip's power, which must stay on.
    buses="""i2c:
  - id: touch_bus
    sda: GPIO31
    scl: GPIO32
    frequency: 400kHz

pi4ioe5v6408:
  - id: pi4ioe1
    i2c_id: touch_bus
    address: 0x43
  - id: pi4ioe2
    i2c_id: touch_bus
    address: 0x44

switch:
  - platform: gpio
    id: wifi_power
    pin:
      pi4ioe5v6408: pi4ioe2
      number: 0
    restore_mode: ALWAYS_ON
""",
    backlight="""output:
  - platform: ledc
    id: backlight_output
    pin: GPIO22
    frequency: 1000Hz

light:
  - platform: monochromatic
    id: display_backlight
    name: Backlight
    entity_category: config
    output: backlight_output
    restore_mode: ALWAYS_ON
    default_transition_length: 500ms
""",
    display="""display:
  - platform: mipi_dsi
    id: panel
    model: M5STACK-TAB5
    dimensions:
      width: 720
      height: 1280
    reset_pin:
      pi4ioe5v6408: pi4ioe1
      number: 4
    update_interval: never
    auto_clear_enabled: false
""",
    touchscreen="""touchscreen:
  - platform: gt911
    id: touch
    display: panel
    i2c_id: touch_bus
    interrupt_pin: GPIO23
    update_interval: never
    reset_pin:
      pi4ioe5v6408: pi4ioe1
      number: 5
    calibration:
      x_min: 0
      x_max: 720
      y_min: 0
      y_max: 1280
""",
    sources=(
        Source(
            "ESPHome device database: M5Stack Tab5",
            "https://devices.esphome.io/devices/M5Stack-Tab5",
        ),
        Source(
            "ESPHome mipi_dsi display, model M5STACK-TAB5",
            "https://esphome.io/components/display/mipi_dsi/",
        ),
    ),
    note=(
        "Only the first Tab5, with the ILI9881C display. Later ones (ST7123 or ST7121 "
        "display) need settings nobody has confirmed yet. Its battery, speaker and "
        "camera are not in this config."
    ),
)

# --- LCDwiki ES3C28P (2.8", 320x240, ESP32-S3, capacitive) ------------------------------
#
# ESPHome's own mipi_spi model ES3C28P holds the ILI9341V's start-up commands (LCDwiki's
# own, whose power and VCOM values keep the generic ILI9341 model's afterimage off this
# panel), its chip-select and data/command pins and the inverted colors of its IPS
# panel. The bus, backlight and touch pins are LCDwiki's pin table. The panel has no
# reset pin of its own: it shares the board's EN line. The ES3N28P is the same board
# without the touch panel. An ESP32-S3 with 8 MB of PSRAM, so its draw buffer and Wi-Fi
# have room; the layout is the compact one (config.py), as the CYD's.
_ES3C28P = Board(
    id="lcdwiki_es3c28p",
    name='LCDwiki ES3C28P (2.8", 320x240, ESP32-S3, capacitive)',
    width=320,
    height=240,
    # ESP32-S3R8: 8 MB of octal PSRAM in the chip, 16 MB of QSPI flash (LCDwiki).
    esp32="""esp32:
  variant: esp32s3
  flash_size: 16MB
  framework:
    type: esp-idf

psram:
  mode: octal
  speed: 80MHz
""",
    # The touch chip shares its I2C bus with the audio codec (not in this config).
    buses="""spi:
  - id: lcd_spi
    clk_pin: GPIO12
    mosi_pin: GPIO11
    miso_pin: GPIO13

i2c:
  - id: touch_bus
    sda: GPIO16
    scl: GPIO15
""",
    # High turns the backlight on (LCDwiki). GPIO45 is a strapping pin (the flash
    # voltage); the board's pull-down holds it low at start-up.
    backlight="""output:
  - platform: ledc
    id: backlight_output
    pin:
      number: GPIO45
      ignore_strapping_warning: true

light:
  - platform: monochromatic
    id: display_backlight
    name: Backlight
    entity_category: config
    output: backlight_output
    restore_mode: ALWAYS_ON
    default_transition_length: 500ms
""",
    # A portrait chip turned to landscape in the chip itself, as the CYD's is. Measured
    # on a real board (USB-C on the left): without mirror_x the picture is mirrored.
    display="""display:
  - platform: mipi_spi
    id: panel
    model: ES3C28P
    spi_id: lcd_spi
    dimensions:
      width: 320
      height: 240
    transform:
      swap_xy: true
      mirror_x: true
      mirror_y: false
    update_interval: never
    auto_clear_enabled: false
""",
    # FT6336G at 0x38, ESPHome's ft63x6 default. Capacitive: no calibration. The
    # transform was measured on a real board: a touch lands under the finger.
    touchscreen="""touchscreen:
  - platform: ft63x6
    id: touch
    display: panel
    i2c_id: touch_bus
    interrupt_pin: GPIO17
    reset_pin: GPIO18
    transform:
      swap_xy: true
      mirror_x: false
      mirror_y: true
""",
    sources=(
        Source(
            "LCDwiki: 2.8inch ESP32-S3 Display (ES3C28P), its pin table",
            "https://www.lcdwiki.com/2.8inch_ESP32-S3_Display",
        ),
        Source(
            "ESPHome mipi_spi display, model ES3C28P",
            "https://esphome.io/components/display/mipi_spi/",
        ),
        Source(
            "ESPHome ft63x6 touchscreen",
            "https://esphome.io/components/touchscreen/ft63x6/",
        ),
    ),
    note=(
        "Capacitive touch, no calibration. The ES3N28P is the same board without touch. "
        "Its speaker, microphone, RGB LED, battery and card slot are not in this config."
    ),
)

BOARDS: dict[str, Board] = {b.id: b for b in (
    _GUITION_4848S040, _SUNTON_8048S043C, _CYD_ILI9341, _CYD_ST7789, _CYD_ILI9342, _TAB5,
    _ES3C28P,
)}
#: The ESPHome version the configs were last checked with (scripts/esphome-check.sh).
ESPHOME_VERSION = "2026.12.2"
