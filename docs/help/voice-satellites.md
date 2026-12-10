# Voice speakers

Home Assistant voice speakers ("satellites"), such as the Home Assistant Voice Preview Edition or an ESPHome voice board, listen in a room and answer.

## What it adds

- Search by voice: press the microphone on a TV or screen, and the room's speaker listens.
- Intercom messages on voice speakers, walkie-talkie style.

## Do you need it?

Optional.

## What to install, and where

1. Set up a voice assistant in Home Assistant ([Home Assistant voice](https://www.home-assistant.io/voice_control/)), local or Home Assistant Cloud. See [Speech recognition and voice](voice-pipeline.md).
2. Add the speaker and **put it in its room's area**. Homeframe picks the speaker by area.
3. For intercom messages: add the server's local IP address under Settings → Network ([why](speaker-address.md)).

## How Homeframe finds it

Every `assist_satellite` entity with an area. A Homeframe tablet that is also a voice speaker is used only when the room has no other. A wall screen with a microphone and a speaker can be one too: [Microphone, speaker and camera on a wall screen](wall-screen-sound.md).

## A wall screen's repair in Home Assistant

A wall screen that is a voice speaker asks Home Assistant for its timer list each time it connects. Home Assistant blocks that by default and shows the repair "<screen name> is not permitted to perform Home Assistant actions". To allow it: Settings → Devices & services → ESPHome → the screen's entry → Configure → tick **Allow the device to perform Home Assistant actions**. The repair goes away. More in [Microphone, speaker and camera on a wall screen](wall-screen-sound.md). A Homeframe tablet does not ask, so it shows no repair.

## Common problems

- **No microphone button**: the room has no voice speaker in Home Assistant, or the speaker has no area.
- **"Nothing heard"**: the speaker stopped listening too early. Speak right after the chime.
