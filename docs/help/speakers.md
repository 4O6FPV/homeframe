# Speakers

Speakers in Home Assistant let alarms ring on a speaker, give the TVs resume and pause buttons, and show what is playing on screens.

## Do you need it?

Optional. Alarms ring on screens without one.

## What to install, and where

Add your speakers to Home Assistant: [Sonos](sonos.md), [Google Cast](https://www.home-assistant.io/integrations/cast/), AirPlay devices, or [Music Assistant](music-assistant.md) players. Put each in its room's area.

For alarms on speakers, also add the server's local IP address under Settings → Network: see [An address speakers can reach](speaker-address.md).

## How Homeframe finds it

Every `media_player` entity in a room. Where a room has a Music Assistant player, Homeframe prefers it.

## Common problems

- **The alarm rings on the screen but not the speaker**: the server has no address the speaker can fetch the sound from. See [An address speakers can reach](speaker-address.md).
