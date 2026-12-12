# E-ink displays

A battery e-ink display shows a calm picture of the day (weather, the week's events, who is home, open doors, the note) and wakes a few times an hour, so it runs for weeks.

## Which displays

- **TRMNL firmware** displays: TRMNL OG (800×480), TRMNL X, and other boards running TRMNL's open firmware. No coding: type Homeframe's address in the display's Wi-Fi setup.
- **ESPHome** boards: the Seeed reTerminal E1001, and a Waveshare 7.5-inch panel on its ESP32 driver board. Homeframe writes the configuration; you flash it from the [ESPHome](esphome.md) add-on.

- **Kindle and Kobo e-readers** that can run a TRMNL client (TRMNL's own for Kindle, Kobo or KOReader). A Kindle needs a jailbreak. Not yet run on a real reader: Screens → E-ink → **Add a Kindle or Kobo** shows the key and address to put in the client's files.

## What to set up, and where

Screens → Add a screen → **E-ink**, and follow the steps for your display. A TRMNL display shows a code; type it in Homeframe. [TRMNL's bring-your-own-server guide](https://docs.usetrmnl.com/go/diy/byos).

## How often it refreshes

Slower at night and when nobody is home, faster when someone is in the room, and half as often on a low battery. An alert can wake it early.

## Common problems

- **"Home Assistant is not reachable"** on the picture: Homeframe drew it while Home Assistant was down; it fixes itself on the next refresh.
