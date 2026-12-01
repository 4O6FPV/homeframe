# Using Frigate with Homeframe

[Frigate](https://docs.frigate.video/) is a self-hosted video recorder that watches your cameras and recognizes people, cars, animals and packages.

## What it adds

- Live cameras on screens, tablets, phones and TVs.
- Camera popups: a person or package at the door shows on the screens in rooms where someone is.
- With [face recognition](face-recognition.md), greetings by name and popups that skip the household.

## Do you need it?

Only for camera features. Homeframe does not record or analyze video itself.

## What to install, and where

1. Install Frigate (Docker, or the Home Assistant add-on) and add your cameras. [Frigate's install guide](https://docs.frigate.video/frigate/installation).
2. For popups: turn on Frigate's [MQTT](https://docs.frigate.video/integrations/mqtt/) and point it at the same [broker](mqtt.md) Homeframe uses.
3. Recommended: the [Frigate integration](https://docs.frigate.video/integrations/home-assistant/) in Home Assistant, which gives each camera a `camera.<name>` entity for phone notifications and AI checks.
4. In Homeframe: Settings → Connections → Frigate, with Frigate's address (for example `http://frigate.local:5000`) and, if Frigate asks for one, its sign-in.

## How Homeframe finds it

Homeframe reads Frigate's camera list from its API and tests the address when you save. Camera names in Homeframe are Frigate's camera names.

## Common problems

- **"Camera not found"**: Frigate is not connected, or the camera's name changed in Frigate. Check Settings → Connections → Frigate first.
- **Snapshots instead of live video**: see [go2rtc](go2rtc.md).
- **Popups never fire, but Test works**: the test skips Frigate. Check that Frigate's MQTT is on and uses Homeframe's broker.
- **No cameras on TVs**: TVs reach Frigate and go2rtc directly, without a sign-in. A Frigate or go2rtc that requires one does not work on TVs yet.
