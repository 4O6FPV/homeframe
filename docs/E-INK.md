# E-ink displays

Battery e-paper screens — a TRMNL, a Seeed reTerminal, a Waveshare panel on an
ESP32 — that show the house at a glance and last weeks on a charge. Homeframe
draws their picture on the server; the display only wakes, downloads it, shows
it and goes back to sleep.

Everything below is under **Screens → E-ink** in the admin. (For a small
ESP32 *touch* panel as a room remote, see [ESP32-SCREENS.md](ESP32-SCREENS.md).)

## What a display shows

The same house its room's wall shows, from the same board (the room's window
board, or one you pick for the display):

- the day and the date, and when the picture was drawn ("Updated 7:40 am": an
  e-ink clock that only changes every quarter of an hour would lie);
- the weather now, with today's high and low;
- under the date, each with its own small picture: the room's OK-to-wake clock
  while it has its say (a moon, a rising sun or a sun, "Still sleep time · up at
  7 am"; a child's clock whose room it is, else a screen's own in that room,
  [ok-to-wake](help/ok-to-wake.md)), the house's next trip, and trash day from
  the evening before and on the day ([trash day](help/trash-day.md)). The
  header grows a line for each beyond the first; a small strip shows the clock
  first, then the calendar, then trash day;
- the next events on the board's calendars (with the house's hidden-event
  filter);
- who is home, the doors and locks that want a look (or "All secure"), and the
  room's own tiles: lights on, the temperature, blinds, what is playing;
- any alert the walls show for that room, as a black band across the top;
- the family note for the room;
- the display's own notes, if it has any: one a day, in turn, centered in
  italics along the bottom (the display's **Settings**: "Notes along the
  bottom", one per line; "Show this note instead" shows one note every day
  until it is cleared). Up to 100 notes of up to 120 characters; none, no band;
- the display's own battery, and anything the server could not read ("Home
  Assistant is not reachable") — a display that wakes to an error has nothing
  else to show until its next wake, so it always gets a picture.

Three layouts, picked by the panel's shape: landscape (7.5" 800×480 and
10.3" 1872×1404), portrait, and a small strip (2.9" 296×128: the date, the
weather and the one thing worth knowing).

### Grays and dithering

A panel shows 2, 4 or 16 grays. Flat gray areas (a cloud) are dithered — an
ordered (Bayer) pattern by default, Floyd–Steinberg if you choose it — so they
read as gray. Text and lines are never dithered: on a black-and-white panel
they are drawn without anti-aliasing, the sharpest text the panel can show; on
a gray panel their edges land on the panel's own grays. A background that text
sits on (the note) is a solid gray the panel has, or an outline on a
black-and-white panel.

Pictures are PNG: 1-bit on a black-and-white panel, otherwise indexed with
the panel's grays (2 or 4 bits a pixel). A 1-bit BMP is there for a display
that needs one, and an 8-bit grayscale PNG for the e-readers.

## How often it wakes

One rule for every display (`backend/homeframe/eink/refresh.py`), worst first:

| When | Sleeps for (default) |
| --- | --- |
| Inside the night window (23:00–06:00) | until it ends, so it wakes once with the morning's face |
| The house is asleep (the board's sleep entity, else the house's: **Design → Look → Night**), outside the window | an hour |
| Someone is in the display's room (the room's occupancy sensors) | 5 minutes |
| Nobody is home | an hour |
| Otherwise | 15 minutes |

A battery below 20% (and not charging) doubles it. The answer is always
between a minute and eight hours. Each display's last answer and its reason
("someone is in the room") are on its row in the admin. The intervals and the
night window are per display.

### Waking early for an alert

Nothing can wake a sleeping display, so an alert shows at its next wake —
the banner itself costs nothing. For an alert that matters (by default only a
**critical** one; the display's **Settings** → "Wake early for alerts") two
things bring that wake forward:

- while the alert is up, the display sleeps 5 minutes instead of its usual
  interval, so the face keeps up and the alert's end shows soon ("urgent:
  Front door is jammed" on its row; "all clear" on the wake that finds it gone);
- a rule alert still counting down its delay (an **Alerts** rule like "front
  door unlocked for 10 minutes", severity critical) wakes it just after it is
  due, so it shows then rather than up to an interval later.

Battery comes first, so it is a budget: 3 early wakes for one alert (then its
usual pace, the alert still on the face) and 12 a day in all. At night, or
with the house asleep, only a critical alert wakes it early; below the low
battery level nothing does. An alert only ever makes a display wake sooner,
never later. The ESPHome config needs no change for any of this: the board
already sleeps for whatever `/next` says.

## A TRMNL display

Homeframe speaks TRMNL's device API ("bring your own server"), as of TRMNL
firmware **v1.8.18**: `GET /api/setup`, `GET /api/display`, `POST /api/log`.
Any display running TRMNL's firmware can use it — a TRMNL, a TRMNL X, or a
board flashed with the firmware.

1. Start the display's Wi-Fi setup (it opens a "TRMNL" Wi-Fi network; join it
   from a phone). Pick your Wi-Fi, and in the custom-server field type this
   server's address as the display will reach it, for example
   `http://192.0.2.20:8080`.
2. The display registers and shows a six-letter code.
3. In the admin, **Screens → E-ink → Add a TRMNL display**: type the code,
   name it, pick its room (and a board, if not the room's). It shows the house
   at its next wake (within a minute).

A display can only be added by somebody signed in to the admin: one that
registers and is never added is forgotten after a week, and at most ten wait
at a time. A display that is reset and sets up again waits for a new code; it
keeps its name and room.

Its key is made at setup and sent to the display once; Homeframe keeps only a
hash, as with every other device key, and never writes a key to a log or puts
one in a URL. The picture's download link is a one-off for that picture.

## A Kindle or Kobo

An e-reader that can run a TRMNL client shows the house like any other e-ink
display. **No reader has run this yet**: it is built from the three clients'
own source, read on 2026-12-12, and tested against the requests they make.
If you try it, please [file a device report](HARDWARE.md#report-a-device).

| Client | For | It needs | Read at |
|---|---|---|---|
| [TRMNL for Kindle](https://github.com/usetrmnl/trmnl-kindle) | Kindles | A jailbreak and KUAL | `zip_example/TRMNL.sh`, commit 3a5653b |
| [TRMNL for Kobo](https://github.com/usetrmnl/trmnl-kobo) | Kobos | NickelMenu and NiLuJe's Kobostuff | v1.1.0, `src/TRMNL/trmnlloop.sh` |
| [TRMNL for KOReader](https://github.com/usetrmnl/trmnl-koreader) | Anything KOReader runs on | KOReader (a Kindle needs a jailbreak for it) | `trmnl.koplugin/main.lua`, commit 07ddc6a |

1. **Screens → E-ink → Add a Kindle or Kobo**: a name, the reader, its room,
   and this server's address as the reader reaches it.
2. Homeframe shows its key **once**, as the files the client reads: for a
   Kindle `apikey.txt` and a `BASE_URL` line for `TRMNL_config.sh`; for a Kobo
   its `config.json`; for KOReader `apikey.txt` and the plugin's Base URL
   setting. Nothing is sent to the reader from the admin.
3. Start the client on the reader. It shows the house at its next wake.

These clients never register themselves (they do not call `/api/setup`), which
is why the reader is added first. A Kindle says its own network address as its
`ID`, which nobody typed: Homeframe knows a reader by its key the first time,
and by that address from then on. Only e-readers are found by key; a TRMNL's
key works only with the address it registered with.

What each client is served, and why:

- **The picture** is a PNG of the reader's own pixels, upright (for example
  1072×1448), in 16 grays, 8 bits a pixel with no palette. A Kindle draws it
  with `eips` at the top left corner with no scaling, and a Kobo holds its
  panel upright for a PNG, so the size has to be the panel's. That is read
  from the two scripts, not seen on a device. KOReader says its screen's size
  as it is turned (`png-width`, `png-height`) and scales the picture, so it is
  drawn at the size it says.
- **Turned**, in the display's **Settings**: a quarter turn for a reader that
  lies on its side (the face is drawn wide and turned), or upside down.
- **The answer** has no spaces (`"image_url":"…"`): the Kindle client finds
  the address with `sed`. `filename` changes with every picture: KOReader
  skips the download when it has not. `refresh_rate` is seconds; the Kindle
  client never sleeps less than 300.
- **Battery**: `percent-charged` (an older Kindle client's `battery-percent`
  too) and `battery-charging`. A Kobo's `Battery-Voltage` is made up from the
  percentage by the client and is not used when the percentage is there.
- A Kobo can post its log to `/api/log`; it shows on the display's row.

The sizes are from TRMNL's own model table
([usetrmnl.com/api/models](https://usetrmnl.com/api/models), the same day),
turned upright. Readers whose entry there does not match their panel (Kindle
2024, Paperwhite 6th generation, Kobo Glo and Aura H2O) are under "Another
Kindle" or "Another Kobo", with the size set in Settings. The Kindle Scribe
is "Another Kindle" at 1860×2480: the renderer draws up to 2560 a side, so it
gets its own pixels, not a scaled picture (time and memory at that size are
held by a test).

Known limits: KOReader's plugin stops asking while the reader is suspended; a
Kobo Libra Colour is drawn in grays; a jailbreak is at its owner's risk.

**Not yet checked on a real reader:** the picture fills the screen upright
with nothing cut off (Kindle, Kobo); the grays are clean (an 8-bit PNG is
what `eips` and FBInk take); a quarter turn reads the right way on a reader on
its side; the reader wakes again after the time it was told; the battery on
its row matches the reader's.

## An ESPHome display

For an ESP32 e-paper board you flash from Home Assistant's ESPHome add-on.
Two boards have a ready config:

- **Seeed reTerminal E1001** (7.5" black and white, ESP32-S3 with PSRAM, a
  battery). Pins from Seeed's ESPHome cookbook; the right-hand white button
  wakes it early for a fresh picture.
- **Waveshare 7.5" V2 on the Waveshare e-Paper ESP32 Driver Board** (no
  battery reading, no PSRAM; the picture downloads in small pieces).

1. **Screens → E-ink → Add an ESPHome display**: a name, the board, its room,
   and the server address the board will use.
2. Homeframe shows its key **once**, as a line for ESPHome's `secrets.yaml`,
   and its config. In the ESPHome add-on, add the secrets line (and
   `wifi_ssid`, `wifi_password`, `homeframe_ota_password` if they are not
   there), then make a new device and paste the config.
3. Install it over USB the first time. From then on it wakes, asks
   `GET /api/eink/device/<id>/next` how long to sleep, downloads
   `/api/eink/device/<id>/image.png` with its key in an `X-Homeframe-Key`
   header, draws it and deep-sleeps.

The config can be shown again from the display's row (its key stays a
`!secret`). **New key** retires the old one: the board needs the new line in
its secrets before its next wake. Nothing on this page sends anything to a
device.

## Preview

Every display's row has **Preview**: the picture it would get now. The
**Preview** box draws any size and grays for a room or board before a display
exists, or a made-up household before Home Assistant is connected.

## For developers

`backend/homeframe/eink/`: `face.py` (what a display shows, as data),
`data.py` (a face from the house), `render.py` and `dither.py` (drawing),
`refresh.py`, `models.py` and `store.py` (records in the `eink_displays`
collection, `kind: "eink"`), `trmnl.py`, `readers.py` (the e-reader clients:
what each sends and reads, the models), `esphome.py`, `admin.py`. The renderer
is pure Pillow with the Inter typeface (SIL Open Font License,
`eink/fonts/OFL.txt`); its tests compare against golden images in
`backend/tests/eink_golden/` (redraw them with `HOMEFRAME_EINK_GOLDEN=write`
after a deliberate change, and look at them before committing).

E-ink displays keep their own records rather than joining the panels: a panel
is a screen that is awake and listening (directives, liveness alerts, an MQTT
device with a screen switch), and an e-ink display is asleep almost all the
time.
