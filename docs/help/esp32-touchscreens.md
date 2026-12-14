# Small ESP32 touchscreens

A cheap ESP32 touchscreen on the wall as a room remote: the time, the date, the weather, the alert of the moment, and buttons for the room's lights, scenes, thermostat and speaker. It is new: ESPHome's own checker and compiler accept the configuration, but nobody has run it on a real board yet. If you try it, please tell us how it went.

## Which boards

- **Guition ESP32-S3-4848S040** (4 inches, 480×480).
- **Sunton ESP32-8048S043C** (4.3 inches, 800×480, the capacitive one).
- **ESP32-2432S028R**, the "cheap yellow display" (2.8 inches, 320×240, resistive touch), in its three versions: one micro-USB port (ILI9341), or two USB ports (ST7789 or ILI9342: if the picture or its colors are wrong, pick the other). It gets a compact layout. If a touch lands in the wrong place, the configuration says how to calibrate it.
- **M5Stack Tab5** (5 inches, 720×1280, ESP32-P4), the first revision only (ILI9881C display).

Other boards are not offered until their wiring can be confirmed.

## What to set up, and where

1. Screens → Add a screen → **Small touchscreen**. Type a name, pick the board and its room.
2. Homeframe shows two lines for ESPHome's secrets and the configuration. Copy or download them.
3. In the [ESPHome](esphome.md) add-on, make a new device, paste the configuration, and install it over USB.
4. In Home Assistant, add the device when it is found, then open Settings → Devices & services → ESPHome, the device's **Configure**, and turn on **Allow the device to perform Home Assistant actions**.

## After you change something

The buttons are written into the configuration. After you change the screen's room, or the room's lights, scenes or theme, download the configuration again from the screen's row and install it again from ESPHome. The date, the weather and alerts need nothing: the screen asks for them every minute.

## Common problems

- **The buttons do nothing**: "Allow the device to perform Home Assistant actions" is off (step 4).
- **No buttons at all**: the house has no Home Assistant, or the room has no lights, scenes, thermostat or speaker on its board.
- **A name reads "Light 1"**: the screen draws Latin, Greek, Cyrillic, Arabic, Hebrew, Chinese, Japanese and Korean letters, but not scripts that need more shaping (Thai, the Indian scripts) or emoji. See [Languages](../ESP32-SCREENS.md#languages).
- **A renamed light shows its old name, or boxes**: the letters are built into the firmware. Download the configuration again and install it.
- **"Setting up" for a long time**: the screen has not reached Homeframe yet. Check the server address in the configuration and the board's Wi-Fi.
