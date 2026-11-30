# Connecting Home Assistant

Homeframe shows and controls what Home Assistant knows: every light, lock, speaker, sensor, area and person. It is the one thing Homeframe needs.

## Do you need it?

Yes. Homeframe does not talk to devices on its own.

## What to install, and where

- **Home Assistant 2024.4 or later** (any install type). The Homeframe integration in HACS needs 2025.2 or later. [Install Home Assistant](https://www.home-assistant.io/installation/).
- **Running Homeframe as a Home Assistant add-on?** It connects itself. Nothing to paste.
- **Running Homeframe in Docker?** Homeframe needs Home Assistant's address (for example `http://homeassistant.local:8123`) and a long-lived access token:
  1. In Home Assistant, open your profile (bottom left) → **Security**.
  2. Under **Long-lived access tokens**, press **Create token**, name it "Homeframe" and copy it. It is shown once.
  3. Paste it in Homeframe's setup, or later under Settings → Connections → Home Assistant.

Use a token from an **administrator** account. Homeframe reads the list of areas, devices and entities, which Home Assistant only gives to administrators.

## How Homeframe finds it

Homeframe looks for Home Assistant on your network and fills in its address when it finds one. It tests the address and token before saving and tells you which part is wrong. Homeframe keeps one connection to Home Assistant for all your screens; the token stays on the server, encrypted, and never reaches a screen.

## Common problems

- **"Not Home Assistant"**: the address points at something else. Check the port (usually 8123).
- **"Token rejected"**: the token was deleted or mistyped. Make a new one.
- **Rooms or people are empty after connecting**: the token belongs to a non-administrator account, or your devices are not in areas yet.
- **HTTPS errors**: if Home Assistant uses a self-signed certificate, use its local `http://` address instead.
