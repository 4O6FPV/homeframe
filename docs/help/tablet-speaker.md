# A tablet as a speaker

A Homeframe tablet can join your house's audio: Music Assistant plays music on it in time with your other speakers, and Home Assistant can play announcements, chimes and links on it.

## What it adds

- **A Music Assistant player**: the tablet shows up in Music Assistant under the screen's name. Group it with other speakers and it plays in sync with them (Music Assistant's Sendspin), or play on it alone.
- **A media player in Home Assistant**: `media_player.homeframe_<screen>_media_player`, for text-to-speech, chimes, doorbell sounds and links from your automations.
- **AirPlay from an iPhone**, through Music Assistant: turn on its AirPlay Receiver plugin, play to Music Assistant from the phone, and send that to the tablet.

The music gets quieter while the tablet's voice assistant listens or speaks, while Home Assistant plays something on it and while the screen chimes for a new message, a kitchen timer or the doorbell, and goes silent during an intercom call or an alarm. It keeps its place, so it stays in time with the other rooms.

## Do you need it?

Only if you want sound from the tablet. A wall tablet's speaker is small: fine for a kitchen radio or announcements, not for a party.

## What to install, and where

1. [Music Assistant](music-assistant.md) 2.11 or later, connected to Homeframe under Settings → Connections. Its Sendspin player provider is on by default.
2. Screens → the tablet → **Speaker** → **Use as a speaker** → Save. The tablet appears in Music Assistant within a few seconds, and the Speaker section says what it is doing: looking for Music Assistant, connected, or playing.
3. For the media player: Home Assistant shows the tablet as a discovered ESPHome device. Add it (or Settings → Devices & services → Add integration → ESPHome, host = the tablet's address, port 6053, no encryption key). If the tablet is already a voice assistant, it is the same device and the media player is already there.

How loud it is: Music Assistant's volume for the player, under the tablet's own volume (the screen's Volume sheet).

## How Homeframe finds it

The tablet connects to Music Assistant itself, at the address of the Music Assistant connected to Homeframe, on Sendspin's port (8927). If Music Assistant uses another port, or runs elsewhere, put its address in the Speaker section (for example `ws://music-assistant.local:8927/sendspin`). With no Music Assistant connected to Homeframe and no address, the tablet looks for it on your network.

## Common problems

- **The tablet is not in Music Assistant**: check that Music Assistant's Sendspin provider is enabled, and that the tablet can reach port 8927 on the Music Assistant machine (a firewall, or a different network). Then set the address by hand.
- **It plays a little ahead of or behind another speaker**: the other speaker may not be a Sendspin player (Sonos and Cast keep their own time). Group Sendspin players with Sendspin players for exact sync.
- **No media player in Home Assistant**: add the ESPHome device as in step 3. Home Assistant and the tablet must be on the same network for it to be discovered.
