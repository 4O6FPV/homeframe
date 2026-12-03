# ESPHome

[ESPHome](https://esphome.io/) is how Home Assistant talks to small home-made devices. Homeframe uses it in two places.

## What it adds

- **A Homeframe tablet as a voice assistant**: the tablet appears to Home Assistant as an ESPHome voice device, with an on-device wake word.
- **A Homeframe tablet as a speaker**: the same ESPHome device, with only its media player when the voice is off. See [A tablet as a speaker](tablet-speaker.md).
- **ESPHome e-ink displays**: Homeframe writes the device configuration for supported boards, and you flash it from the ESPHome add-on.

## Do you need it?

Only for those two features. ESPHome also runs [Bluetooth proxies](bluetooth-proxies.md).

## What to install, and where

- The ESPHome integration is part of Home Assistant; it discovers devices by itself.
- For flashing displays: the ESPHome add-on (Home Assistant OS) or ESPHome in Docker. [Getting started](https://esphome.io/guides/getting_started_hassio.html).
- For a tablet: Screens → the tablet → Voice → on. Home Assistant then shows it as discovered; add it, and choose an Assist pipeline for it.

## Common problems

- **The tablet is not discovered**: Home Assistant and the tablet are on different networks, or mDNS is blocked between them. Add the device by the tablet's address, port 6053.
