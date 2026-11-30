"""ESPHome e-paper displays: the device config the admin hands out, and the two
endpoints that config calls.

The generated YAML (for Home Assistant's ESPHome add-on, or `esphome run`):

  1. wakes, joins Wi-Fi, reads its battery;
  2. asks GET /api/eink/device/<id>/next how long to sleep afterwards
     (eink/refresh.py: slower at night, faster when someone is in the room
     or a critical alert is up, within a budget)
     and says its battery and signal in headers;
  3. downloads GET /api/eink/device/<id>/image.png with ESPHome's
     `online_image`, draws it, waits for the panel to finish;
  4. deep-sleeps for what the server said. A failure anywhere sleeps for the
     default and tries again; `run_duration` is the safety net that ends a
     wake that hangs.

The key travels in an `X-Homeframe-Key` header, from the ESPHome secrets file
(`!secret`), never in a URL. Nothing here pushes a config to a device: the
admin shows it, a person flashes it.

Pins and panel models come from the boards' own documentation: the Seeed
reTerminal E1001 from Seeed's ESPHome cookbook (wiki.seeedstudio.com,
"reTerminal E Series" display basics and the battery/low-power pages); the
Waveshare 7.5" V2 on the Waveshare "e-Paper ESP32 Driver Board" from
Waveshare's pinout and ESPHome's waveshare_epaper docs. Checked against
ESPHome 2026.10.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from homeframe import __version__
from homeframe.core.logging import get_logger
from homeframe.eink.models import EinkDisplay
from homeframe.eink.refresh import battery_percent
from homeframe.eink.service import EinkService

log = get_logger(__name__)

router = APIRouter(tags=["eink-esphome"])

KEY_HEADER = "x-homeframe-key"


@dataclass(frozen=True)
class Board:
    esp32: str
    psram: str
    spi: str
    display: str
    battery: str
    deep_sleep: str
    buffer_size: int


BOARDS: dict[str, Board] = {
    "reterminal_e1001": Board(
        # Arduino, like Seeed's own examples and the configs these units already run: a
        # framework change over Wi-Fi can fail on the new partition layout and then needs a
        # USB cable. No PSRAM block: an 800x480 1-bit picture fits in internal RAM, and a
        # wrong PSRAM mode is a boot loop.
        esp32="""esp32:
  board: esp32-s3-devkitc-1
  framework:
    type: arduino
""",
        psram="",
        spi="""spi:
  clk_pin: GPIO7
  mosi_pin: GPIO9
""",
        display="""display:
  - platform: waveshare_epaper
    id: epaper
    model: 7.50inv2
    cs_pin: GPIO10
    dc_pin: GPIO11
    reset_pin:
      number: GPIO12
      inverted: false
    busy_pin:
      number: GPIO13
      inverted: true
    update_interval: never
    lambda: |-
      // A light pixel is "on" in a BINARY online image; on e-paper COLOR_ON is ink.
      it.image(0, 0, id(face), COLOR_OFF, COLOR_ON);
""",
        battery="""output:
  # The battery divider is switched on only while it is read.
  - platform: gpio
    pin: GPIO21
    id: battery_enable

sensor:
  - platform: adc
    pin: GPIO1
    id: battery_voltage
    attenuation: 12db
    update_interval: never
    filters:
      - multiply: 2.0
  - platform: wifi_signal
    id: wifi_rssi
    update_interval: never
""",
        deep_sleep="""deep_sleep:
  id: deep_sleep_1
  # A safety net: a wake that hangs ends here and tries again later.
  run_duration: 90s
  sleep_duration: 15min
  # The right-hand white button wakes it early for a fresh picture.
  wakeup_pin: GPIO4
  wakeup_pin_mode: INVERT_WAKEUP
""",
        buffer_size=32768,
    ),
    "waveshare_75_esp32": Board(
        esp32="""esp32:
  board: esp32dev
  framework:
    type: esp-idf
""",
        psram="",
        spi="""spi:
  clk_pin: GPIO13
  mosi_pin: GPIO14
""",
        display="""display:
  - platform: waveshare_epaper
    id: epaper
    model: 7.50inv2
    cs_pin: GPIO15
    dc_pin: GPIO27
    reset_pin: GPIO26
    busy_pin:
      number: GPIO25
      inverted: true
    update_interval: never
    lambda: |-
      // A light pixel is "on" in a BINARY online image; on e-paper COLOR_ON is ink.
      it.image(0, 0, id(face), COLOR_OFF, COLOR_ON);
""",
        battery="""sensor:
  - platform: wifi_signal
    id: wifi_rssi
    update_interval: never
""",
        deep_sleep="""deep_sleep:
  id: deep_sleep_1
  # A safety net: a wake that hangs ends here and tries again later.
  run_duration: 90s
  sleep_duration: 15min
""",
        # No PSRAM on this board: download in small pieces.
        buffer_size=4096,
    ),
}


def secret_name(display: EinkDisplay) -> str:
    return "homeframe_eink_key_" + re.sub(r"[^a-z0-9]+", "_", display.id).strip("_")


def device_name(display: EinkDisplay) -> str:
    """ESPHome's node name: lowercase letters, digits and hyphens."""
    return ("homeframe-" + re.sub(r"[^a-z0-9]+", "-", display.id).strip("-"))[:31].rstrip("-")


def valid_server(url: str) -> str:
    """The server address the device fetches from: http(s)://host[:port], no path."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The server address must be http://host:port or https://host")
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
        raise ValueError("The server address is a host and port only")
    if not re.match(r"^[A-Za-z0-9.\-\[\]:]+$", parts.netloc):
        raise ValueError("The server address has characters a device cannot use")
    return f"{parts.scheme}://{parts.netloc}"


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def config_yaml(display: EinkDisplay, server: str) -> str:
    """The display's ESPHome config, its key left as a `!secret`."""
    board = BOARDS.get(display.model)
    if board is None:
        raise ValueError(f"No ESPHome config for {display.model}")
    server = valid_server(server)
    secret = secret_name(display)
    has_battery = "battery_voltage" in board.battery

    def headers(indent: int, *, rssi: bool) -> str:
        pad = " " * indent
        lines = [f"X-Homeframe-Key: !secret {secret}"]
        # A pointer that outlives the call, not a std::string: http_request's headers
        # take `const char *` (a std::string failed to compile, ESPHome 2026.10), and
        # online_image's take a std::string, which a `const char *` makes.
        if has_battery:
            lines.append(
                "X-Battery-Voltage: !lambda 'static std::string v; "
                "v = to_string(id(battery_voltage).state); return v.c_str();'"
            )
        if rssi:
            lines.append(
                "X-RSSI: !lambda 'static std::string v; "
                "v = to_string((int) id(wifi_rssi).state); return v.c_str();'"
            )
        return "\n".join(pad + line for line in lines)

    read_battery = (
        """      - output.turn_on: battery_enable
      - delay: 50ms
      - component.update: battery_voltage
      - output.turn_off: battery_enable
"""
        if has_battery
        else ""
    )
    insecure = "\n  verify_ssl: false" if server.startswith("https://") else ""
    return f"""# Homeframe e-ink display: {display.name}
# Generated by Homeframe {__version__} for the {display.model} profile.
#
# 1. In Home Assistant: ESPHome add-on → New device → skip, then paste this.
# 2. In the ESPHome add-on's Secrets, add (the admin showed the key once):
#      {secret}: "<the display's key>"
#      wifi_ssid / wifi_password: your Wi-Fi, if not there already
#      homeframe_ota_password: any password, for updating it over Wi-Fi
# 3. Install over USB the first time (or over Wi-Fi if it already runs ESPHome with
#    the same framework); it wakes, draws, and sleeps from then on. To update it
#    later, press its button: it stays awake five minutes for the update.
substitutions:
  name: {device_name(display)}
  friendly_name: {_quoted(display.name)}
  homeframe_url: {server}
  display_id: {display.id}

esphome:
  name: ${{name}}
  friendly_name: ${{friendly_name}}
  on_boot:
    # After Wi-Fi and the display are up.
    priority: -100
    then:
      # Woken by anything but its own timer (power on, a reflash, the button): stay up
      # a few minutes so it can be updated over Wi-Fi, instead of sleeping straight away.
      - lambda: |-
          id(maintenance) = esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_TIMER;
      - if:
          condition:
            lambda: 'return id(maintenance);'
          then:
            - deep_sleep.prevent: deep_sleep_1
            - script.execute: maintenance_window
      - wait_until:
          condition: wifi.connected
          timeout: 20s
      - if:
          condition:
            not:
              wifi.connected:
          then:
            - script.execute: sleep_now
          else:
            - script.execute: fetch

{board.esp32}
{board.psram + chr(10) if board.psram else ""}logger:

ota:
  - platform: esphome
    password: !secret homeframe_ota_password
    # An update in progress is never cut off by sleep.
    on_begin:
      then:
        - script.stop: sleep_now
        - deep_sleep.prevent: deep_sleep_1

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  # Straight to the saved network: every second awake is battery.
  fast_connect: true

http_request:
  timeout: 15s{insecure}

globals:
  # Seconds to sleep after this wake; the server's answer replaces it.
  - id: sleep_seconds
    type: int
    restore_value: no
    initial_value: '900'
  # Awake for updates (see on_boot): drawing does not end the wake.
  - id: maintenance
    type: bool
    restore_value: no
    initial_value: 'false'

{board.spi}
{board.battery}
online_image:
  - id: face
    url: ${{homeframe_url}}/api/eink/device/${{display_id}}/image.png
    format: PNG
    type: BINARY
    buffer_size: {board.buffer_size}
    request_headers:
{headers(6, rssi=False)}
    on_download_finished:
      then:
        - component.update: epaper
        - script.execute: sleep_now
    on_error:
      then:
        - script.execute: sleep_now

{board.display}
script:
  - id: fetch
    then:
{read_battery}      - component.update: wifi_rssi
      - http_request.get:
          url: ${{homeframe_url}}/api/eink/device/${{display_id}}/next
          request_headers:
{headers(12, rssi=True)}
          capture_response: true
          max_response_buffer_size: 512
          on_response:
            then:
              - lambda: |-
                  if (response->status_code != 200) return;
                  json::parse_json(body, [](JsonObject root) -> bool {{
                    if (root["sleep_seconds"].is<int>())
                      id(sleep_seconds) = root["sleep_seconds"].as<int>();
                    return true;
                  }});
      - component.update: face
  - id: maintenance_window
    then:
      - delay: 5min
      - lambda: 'id(maintenance) = false;'
      - deep_sleep.allow: deep_sleep_1
      - script.execute: sleep_now
  - id: sleep_now
    mode: single
    then:
      # Awake for updates: maintenance_window sleeps when it ends.
      - if:
          condition:
            lambda: 'return !id(maintenance);'
          then:
            # Let the panel finish its refresh before the power goes.
            - delay: 6s
            - deep_sleep.enter:
                id: deep_sleep_1
                sleep_duration: !lambda 'return (uint32_t) id(sleep_seconds) * 1000;'

{board.deep_sleep}"""


def secrets_lines(display: EinkDisplay, key: str) -> str:
    return f'{secret_name(display)}: "{key}"\n'


# --- the device's endpoints ------------------------------------------------------


def service(request: Request) -> EinkService:
    return request.app.state.eink


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _float(value: str | None) -> float | None:
    try:
        number = float(value) if value else None
    except ValueError:
        return None
    return number if number is not None and math.isfinite(number) else None


def _authed(request: Request, display_id: str) -> EinkDisplay | Response:
    eink = service(request)
    display = eink.store.get(display_id)
    if display is not None and display.protocol != "esphome":
        display = None
    if not eink.store.check_key(display, request.headers.get(KEY_HEADER)):
        if not eink.failures.check(_client(request)):
            return JSONResponse({"detail": "Too many attempts"}, status_code=429)
        log.warning("eink_esphome_refused", display_id=display_id, client=_client(request))
        return JSONResponse({"detail": "Unknown display or wrong key"}, status_code=401)
    assert display is not None
    voltage = _float(request.headers.get("x-battery-voltage"))
    rssi = _float(request.headers.get("x-rssi"))
    return eink.store.touch(
        display,
        battery_voltage=voltage,
        battery_percent=battery_percent(voltage),
        rssi=int(rssi) if rssi is not None else None,
    )


@router.get("/api/eink/device/{display_id}/next")
async def next_wake(display_id: str, request: Request) -> Response:
    display = _authed(request, display_id)
    if isinstance(display, Response):
        return display
    eink = service(request)
    from homeframe.eink.data import gather

    gathered = await gather(eink.ctx, display, eink.now())
    refresh = eink.refresh_for(display, gathered)
    eink.told(display, refresh)
    return JSONResponse({"sleep_seconds": refresh.seconds, "reason": refresh.reason})


@router.get("/api/eink/device/{display_id}/image.{ext}")
async def device_image(display_id: str, ext: str, request: Request) -> Response:
    if ext not in ("png", "bmp"):
        return Response(status_code=404)
    display = _authed(request, display_id)
    if isinstance(display, Response):
        return display
    if ext == "bmp" and display.levels != 2:
        return JSONResponse({"detail": "BMP is for 1-bit displays"}, status_code=400)
    data, media_type, _gathered = await service(request).face_image(display, fmt=ext)
    return Response(data, media_type=media_type, headers={"Cache-Control": "no-store"})
