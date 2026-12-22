# Small ESP32 touchscreens

A $20 to $60 ESP32 touch panel on the wall as a **room remote**: the time, the
date, the weather, the alert of the moment, and the room's main controls.
Homeframe writes the [ESPHome](https://esphome.io) configuration for it, from
the room it already knows; you install it from ESPHome.

Everything below is under **Screens → Add a screen → Small touchscreen** in
the admin. It is the optional feature `esp_touchscreens`
([FEATURES.md](FEATURES.md)), registered the way e-ink displays are: its
**Small touchscreens** tab under Screens shows while the feature is on.

## Status: beta, one board reported working

What has been done so far:

- Every config Homeframe writes is checked by ESPHome's own checker
  (`esphome config`, ESPHome **2026.12.2**) for every board, with a full room,
  a bare room, a room with no lights, long and non-English names, a house in
  Arabic, rooms named in Chinese and Japanese, Hebrew, Arabic and Korean names
  in an English house, and a house without Home Assistant. CI runs the check
  on every change to the generator.
- A full room's config for each board was also **compiled** to firmware with
  ESPHome 2026.11.3 (ESP-IDF 5.5.6) on 2026-12-12: about 1.3 MB, well inside
  the boards' flash. Compiling proves the code builds, not that the panel
  lights up.
- The 2.8" cheap yellow display (all three versions) and the M5Stack Tab5
  were added on 2026-12-13 the same way: checked, and a full room's config
  **compiled, not yet run on a real board** (sizes below).
- All six were compiled again with ESPHome 2026.12.2 on 2026-12-21.
- **The Guition 4" works on a real board**: an owner installed it on
  2026-12-20 (ESPHome 2026.12.1) and the picture, the clock, an alert and the
  buttons draw as they should ([#286](https://github.com/homeframe/homeframe/issues/286)).
- **The LCDwiki ES3C28P's hardware definition was run on a real board** by its
  owner on 2026-12-22 (ESPHome 2026.12.2): the picture, its colors, its
  orientation (USB-C on the left) and touch, which lands under the finger.
  That was a test page with the same display, touch and backlight blocks, not
  yet a full Homeframe room.
- **The others have not been reported yet**, and we do not own any of them.
  The pins are copied from the sources below, not measured.

**Testers wanted.** If you have one of these boards, please install the config
and [file a device report](HARDWARE.md#report-a-device): the board (and its
revision, if it is printed on it), your ESPHome version, a photo of the
screen, and what worked and what did not (the picture, the colors, touch, the
backlight at night, each kind of button). A config that does not compile or a
blank panel is just as useful to hear about. Each board stays "Beta, not yet
reported" in [HARDWARE.md](HARDWARE.md) until someone has.

## The boards

| Board | Panel | Touch | Where the hardware definition comes from (read 2026-12-12) |
|---|---|---|---|
| **Guition ESP32-S3-4848S040** | 4", 480×480, ST7701S | GT911 | [ESPHome device database](https://devices.esphome.io/devices/Guition-ESP32-S3-4848S040) (the SPI, I2C and backlight pins, the PSRAM mode); the display itself is ESPHome's own [`mipi_rgb` model `GUITION-4848S040`](https://esphome.io/components/display/mipi_rgb/), which holds its pins and start-up commands |
| **Sunton ESP32-8048S043C** (capacitive) | 4.3", 800×480 | GT911 | [ESPHome device database](https://devices.esphome.io/devices/Sunton-ESP32-8048S043C) (every pin, the timings, the processor options); ESPHome's [`mipi_rgb` model `ESP32-8048S050`](https://esphome.io/components/display/mipi_rgb/), the 5-inch sibling, has the same display pins and timings |

| **ESP32-2432S028R** "cheap yellow display" (CYD), three versions | 2.8", 320×240: ILI9341 (one micro-USB port), ST7789 or ILI9342 (two USB ports) | XPT2046 (resistive) | ESPHome's own [`mipi_spi` models `ESP32-2432S028`, `-7789` and `-9342`](https://esphome.io/components/display/mipi_spi/) (the chip, its chip-select and data/command pins); the bus, backlight and touch pins from the board's [community pin reference](https://github.com/witnessmenow/ESP32-Cheap-Yellow-Display/blob/main/PINS.md); the touch calibration from ESPHome's [xpt2046 page](https://esphome.io/components/touchscreen/xpt2046/). The ESPHome device database has no page for it. |
| **LCDwiki ES3C28P** (capacitive; the ES3N28P is the same board without touch) | 2.8", 320×240, ILI9341V (IPS) | FT6336G | LCDwiki's [pin table](https://www.lcdwiki.com/2.8inch_ESP32-S3_Display) (every pin: the bus, the backlight, the touch chip's bus, interrupt and reset; read 2026-12-20); the display itself is ESPHome's own [`mipi_spi` model `ES3C28P`](https://esphome.io/components/display/mipi_spi/) (ESPHome 2026.12.0 and later), which holds LCDwiki's start-up commands, its chip-select and data/command pins and its inverted colors; the touch chip is ESPHome's [`ft63x6`](https://esphome.io/components/touchscreen/ft63x6/) |
| **M5Stack Tab5**, first revision | 5", 720×1280, ILI9881C (MIPI-DSI) | GT911 | [ESPHome device database](https://devices.esphome.io/devices/M5Stack-Tab5) (every pin: the ESP32-C6 Wi-Fi co-processor, the regulator, the IO expanders that hold the reset lines and the Wi-Fi power, the touch interrupt, the backlight); ESPHome's [`mipi_dsi` model `M5STACK-TAB5`](https://esphome.io/components/display/mipi_dsi/) |

The Guition and the Sunton are ESP32-S3 boards with 8 MB of PSRAM and 16 MB of
flash; the Tab5 is an ESP32-P4 with 16 MB of flash and PSRAM, and Wi-Fi from
the ESP32-C6 beside it; the ES3C28P is an ESP32-S3 with 8 MB of PSRAM and
16 MB of flash on a 320×240 panel, so it gets the CYD's compact layout without
the CYD's tight memory; the CYD is a plain ESP32 with 4 MB of flash and no
PSRAM. All are built with the ESP-IDF framework. The Guition's relay module,
the Tab5's battery, speaker, microphone and camera, the ES3C28P's speaker,
microphone, RGB LED, battery and card slot, and the CYD's RGB LED, light
sensor and speaker are not in the config.

**The CYD's three versions.** They share a name and their pins, but not the
display chip, so the admin lists each one: the micro-USB board has the
ILI9341; a board with two USB ports has the ST7789 or the ILI9342, and nothing
on the outside says which. If the picture is garbled or its colors are wrong,
install the config of the other one. The ILI9341 and ST7789 are portrait chips
turned to landscape in the chip itself; if the picture is upside down, flip
both `mirror_x` and `mirror_y` under the display's `transform`.

**The CYD's touch is resistive** and is calibrated board by board. The config
starts from the numbers on ESPHome's xpt2046 page and logs the raw reading of
every touch (`touch raw x=… y=…` in ESPHome's log): touch the four edges, put
the smallest and largest readings into `calibration`, and flip `mirror_x` or
`mirror_y` under the touchscreen's `transform` if a touch lands mirrored.

**The Tab5's revisions.** Only the first Tab5 (ILI9881C display, GT911 touch)
is here, because it is the only one the ESPHome device database has a config
for. ESPHome 2026.12.2 has display models for the later ones
(`M5STACK-TAB5-ST7123`, `M5STACK-TAB5-ST7121`) and an `st7123` touch driver,
but no primary source yet gives their touch chip's wiring (its address,
interrupt and reset lines) or says how to tell an ST7123 from an ST7121 from
the outside.

Not in this version, because we could not confirm their wiring from a primary
source (checked again 2026-12-13):

- **Other ESP32-P4 panels** (Guition JC1060P470, Waveshare ESP32-P4 86 panel
  and its WIFI6-Touch-LCD siblings). ESPHome 2026.12.2 has their displays
  (`mipi_dsi` models) and the `esp32_hosted` Wi-Fi co-processor, so nothing
  is missing in ESPHome itself; what is missing is a primary source for each
  board's other pins (the co-processor's SDIO and reset pins, the touch chip's
  bus, interrupt and reset, the backlight). The ESPHome device database has
  no page for any of them; the JC1060P470 also has a second revision (V2)
  with another panel.
- **The later M5Stack Tab5s** (ST7123 or ST7121 display), above.
- **In-wall 86-box panels** other than the Guition above.

A board is added by a definition in `backend/homeframe/esp/boards.py` with its
sources; the layout already sizes itself from the panel's width and height.

## What the screen shows

One fixed layout, so these screens are not in **Design** and there is no board
size to pick for them: the buttons come from the room's own wall board. The
screen's backlight is a setting of the device in Home Assistant, not one of
the room's lights, so **Lights** does not switch the screen off.

On a square or tall panel the clock is on top and the controls below; on a wide one the clock is on the left and the controls on the
right.

**On a 320×240 panel** (the CYD) the layout is the compact one: scaled down,
the big one would have 10-pixel text and 30-pixel buttons. The text stays at
16 pixels and every button at 48 pixels or more: the clock is a narrow column
on the left with the date and the weather under it (each may wrap to two
lines), the controls take the rest, and the thermostat row drops its name
and keeps **−**, the setpoint and **+**.

- **The time**, from the board's own clock (set from Home Assistant, or from
  the internet in a house without it), 12- or 24-hour as the house is.
- **The date, the weather and the alert of the moment**, which the screen asks
  this server for once a minute (`GET /api/esp/device/<id>/state`, with its key
  in an `X-Homeframe-Key` header). The weather is the room's board's; the alert
  is the worst one the room's walls are showing, in a red band (amber when it
  is not critical), scrolling if it is long.
- **The room's controls**, from what the room's board shows, in the board's
  order (a room without a board gets what a starter board would pick):
  - **Lights** and a brightness slider, for every light in the room at once;
  - up to six buttons: the room's lights one by one (three at most, when there
    is more than one), its scenes (three at most), and play/pause for the
    room's speaker;
  - the thermostat's setpoint, with **−** and **+**.

  A lit button means the light is on, as Home Assistant says it. Names longer
  than 24 characters are cut with "…".
- **The theme.** The screen wears its room's theme (or the house's): the
  background, the buttons, the text and the accent color, and the corners.
  They are the `substitutions` at the top of the config, so they are easy to
  change by hand too.

### At night

The screen follows the room's night setting, the one the walls use (the
board's night entity, else the house's under **Design → Look → Night**; a
house that has not said when it sleeps: 23:00 to 06:00).

| When | The backlight |
|---|---|
| By day, in use | 85% |
| By day, untouched for 30 seconds | 35% |
| At night, in use | 15% |
| At night, untouched for 30 seconds | off, until the next touch (which only wakes it) |

A critical alert turns it back on. The levels and the 30 seconds are
`substitutions` in the config.

### Languages

The screen speaks the house's language, or the one chosen in the screen's
**Settings**: today English (US or UK) and Arabic, the languages Homeframe
ships (Chinese and Japanese words are in, machine-translated, below). Its own words (the date, the weather, **Lights**, the 12-hour clock's
marks, and "Light 1" for a light whose name it cannot draw) come from the
same words the e-ink displays use.

The fonts are bitmaps made when ESPHome builds the firmware, so the config
names every letter the screen may draw, and nothing more:

| Text | Font | What goes in |
|---|---|---|
| Latin, Greek, Cyrillic | Inter | the core sets, Greek and Cyrillic only when a name uses them |
| Arabic | Noto Sans Arabic | in an Arabic house, the whole alphabet in its joined forms (about 150 glyphs, so an alert in any Arabic words shows); elsewhere, only the forms the names use |
| Hebrew | Noto Sans Hebrew | the letters the names use |
| Chinese, Japanese, Korean | Noto Sans SC, TC, JP or KR | only the characters the names use: a name with Hangul is drawn Korean, one with kana Japanese, the rest Chinese (Traditional in Taiwan, Hong Kong and Macau) |

Right-to-left text uses LVGL's own bidi and Arabic joining, which ESPHome
leaves off; the config turns them on (`build_flags`) only when the screen
needs them. In an Arabic house the page is mirrored: the clock on the right
of a wide panel, the lines aligned right, the buttons in right-to-left order.
A right-to-left name in an English house finds its own direction.

Firmware size (the `.bin`, ESPHome 2026.11.3, compiled on 2026-12-12):

| Sample room | Guition 4848S040 | Sunton 8048S043C |
|---|---|---|
| A full room in English (as before) | 1,271,427 bytes | 1,243,679 bytes |
| The same room in an Arabic house (the whole alphabet, bidi and joining on) | 1,298,243 bytes (+26.8 KB) | 1,270,543 bytes (+26.9 KB) |
| Rooms named in Chinese and Japanese (25 characters) | 1,275,715 bytes (+4.3 KB) | 1,247,959 bytes (+4.3 KB) |

Each board has an 8 MB app partition, so even the Arabic one uses about 16% of it.

The boards added on 2026-12-13 (ESPHome 2026.11.3, compiled that day):

| Sample room | CYD ILI9341 | CYD ST7789 | CYD ILI9342 | M5Stack Tab5 |
|---|---|---|---|---|
| A full room in English | 1,191,520 bytes | 1,191,520 bytes | 1,191,536 bytes | 1,366,592 bytes |
| The same room in an Arabic house | 1,210,224 bytes (+18.7 KB) | not compiled | not compiled | 1,415,760 bytes (+49.2 KB) |

The CYD's 4 MB of flash gives each of its two app partitions 1.75 MB, so the
Arabic config uses about 66% of one; the Tab5 has 7.75 MB, about 17% used.
The CYD has no PSRAM: LVGL's draw buffer (a quarter of the screen, 38 KB) and
everything else live in its 320 KB of internal RAM. It compiles, but whether
it runs smoothly with Wi-Fi, the Home Assistant API and HTTP at once is
something only a real board can say.

What the screen's graphics library (LVGL 9.6 in that ESPHome) cannot do, and
so the screen does not try:

- **Arabic-Indic digits**, drawn but not by LVGL's rules. LVGL's bidi takes
  them for Arabic letters and would print a number backwards, so Homeframe
  sends each number back to front and LVGL's reversal puts it right. A house
  that writes them (Egypt, Saudi Arabia and the other regions where Arabic
  uses ٠١٢٣, or a language setting with `-u-nu-arab`) gets them in the date,
  the weather, an alert and the clock (٢:٠٥ م); every config of an Arabic
  house carries their glyphs. Names, the light and scene numbers and a
  thermostat's target stay in Western digits (the thermostat's number is
  written by the screen itself). Persian digits become Western ones. In Arabic
  the weather says the high and the low in words ("العظمى ٧٥° الصغرى ٦٠°").
- **Full Arabic shaping.** LVGL swaps each letter for its joined form and
  makes the lam-alef ligature; it places no vowel marks, so the harakat,
  shadda, sukun, the dagger alef and the Quranic marks are stripped before
  the text reaches the screen (their presentation forms too), and the
  letters under them stay. There are no other ligatures. Persian letters
  join; letters outside LVGL's table (some Urdu ones) show unjoined.
- **Hebrew points** and cantillation are stripped the same way; a letter
  written with its point as one character (שׁ, U+FB2A) keeps its letter.
- **Chinese and Japanese as the house's language**: the words are in
  `eink/words.py` for Simplified Chinese (`zh`), Traditional Chinese (`zh-TW`,
  `zh-HK`, `zh-MO` or the Hant script) and Japanese (`ja`), with dates as
  10月31日 and the 12-hour clock mark first (下午2:05, 午後2:05). **These are
  machine translations** that no native speaker has read yet; corrections are
  welcome (docs/TRANSLATING.md, "Machine-translated languages"). The config
  carries the fixed characters of the house's language (days, 月 and 日, the
  weather, the screen's own labels: about 45 to 50 characters) in the house's
  Noto Sans, beside the names'. A house can choose them (the screens' catalogs
  for them are machine translations too); the e-ink faces keep
  saying English for them, because the e-ink renderer's fonts have no CJK
  glyphs. Korean has no words yet (names only). An alert whose words the
  screen's fonts do not hold shows as "Alert" (or "警报", "警告"), because only
  the room's names and the fixed words were known when the config was written.
- **Scripts that need real shaping** (Thai, the Indian scripts and others)
  and emoji are not supported: LVGL has no shaper for them, so a name in them
  becomes "Light 1", "Scene 2".

After a room's names change, download and install the config again: the new
letters have to be built into the firmware.

## Add one

You need the [ESPHome add-on](help/esphome.md) (or `esphome` on a computer)
and a USB cable for the first install.

1. **Screens → Add a screen → Small touchscreen.** Type a name, pick the board
   and its room, and check the server address the screen will use.
2. Homeframe shows, **once**, two lines for ESPHome's `secrets.yaml` (the
   screen's key for this server, and its Home Assistant API key) and the
   config, which you can copy or download. It also says what will be on the
   screen. The secrets file also needs `wifi_ssid`, `wifi_password` and
   `homeframe_ota_password` (any password) if they are not there yet.
3. In ESPHome, make a new device, paste the config, and install it over USB.
4. Home Assistant finds the device. Add it, then open **Settings → Devices &
   services → ESPHome**, the device's **Configure**, and turn on **Allow the
   device to perform Home Assistant actions**. **Until this is on, the buttons
   do nothing**: Home Assistant ignores what the screen asks for.

The config is written from the room as it is at that moment. After you change
the room's lights, scenes, board or theme, get the config again from the
screen's row (**Config** or **Download config**; its keys stay `!secret`) and
install it again, over Wi-Fi this time. A screen's **Settings** change its
room and its language; both are written into the config (the buttons, the
clock's 12- or 24-hour format), so the page says to download and install it
again. **New key** retires the old key.
Nothing on this page sends anything to a device.

### Mounted upside down

A screen's **Settings** also has **Mounted**: the usual way up, or upside down
(for a case where the connector ends up at the top). Upside down writes
`rotation: 180` under `lvgl:` (ESPHome's own option, which also rotates the
picture on the board's display driver) and flips `mirror_x` and `mirror_y` in
the touchscreen's transform, keeping the board's `swap_xy`, so a touch lands
under the finger. This was worked out on a real 4848S040 (#286); on the other
boards the config compiles but the touch is unproven. Quarter turns are not
offered: they change the layout's size and the touch for them is not proven.

### Without Home Assistant

An ESPHome device can only call Home Assistant, so in a house without it the
screen has no buttons: it shows the time, the date, the weather and the alert
of the moment, larger. The admin says this before you add one, and the config
has no `api:` block.

## Health

The screen checks in once a minute, so it is listed with the other screens
under **Screens** and on Home:

- **Setting up** until its first check-in;
- **Working** while it checks in;
- **Needs attention** when its Wi-Fi is weak (−80 dBm or worse);
- **Offline** after five minutes of silence.

Its row shows its Wi-Fi signal and its ESPHome version. Its key is checked the
way every device key is: only a hash is stored, and it never travels in an
address.

## For developers

`backend/homeframe/esp/`: `boards.py` (the hardware definitions and their
sources), `config.py` (the config, a function of a `Spec`; every size in
pixels), `controls.py` (the room's controls from its board), `state.py` (the
once-a-minute answer, from the same `gather` the e-ink faces use), `models.py`
and `store.py` (records in the `esp_screens` collection, `kind: "esp"`),
`samples.py` (the made-up rooms). The routes are `api/esp_screens.py`.

Check the configs with ESPHome's own checker (docker, python3 and the network):

```sh
scripts/esphome-check.sh                                  # esphome config, every sample
scripts/esphome-check.sh --compile full-guition-4848s040  # and build one (several GB, many minutes)
scripts/esphome-check.sh --keep /tmp/samples              # leave the configs to read
```

It runs ESPHome's container at the version in `boards.py` (`ESPHOME_VERSION`).
When ESPHome changes its LVGL or display schema, raise that version, run the
check, and fix what it names. CI runs the same script (step `esphome-config`)
when anything under `backend/homeframe/esp/` or the script changes.
