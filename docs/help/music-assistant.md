# What Music Assistant adds and how to connect it

[Music Assistant](https://www.music-assistant.io/) is a self-hosted music server. It plays Spotify, Apple Music, Tidal, local files, radio and more on almost any speaker (Sonos, Google Cast, AirPlay and others) and groups them.

## What it adds

- **Music on screens**: search, browse and play on a room's speaker.
- **Whole-home music**: one queue in any set of rooms, each at its own volume, with TVs playing along in rooms without a speaker.
- **The TV's music card**: what is playing, add or remove this room, and move the music here.
- **Guest music**: guests see the queue and add songs, nothing else. See [Guest music](guest-music.md).
- **Tablets as speakers**: a Homeframe tablet becomes a Music Assistant player that plays in sync with the rest. See [A tablet as a speaker](tablet-speaker.md).

## Do you need it?

Only for music features.

## What to install, and where

1. Install Music Assistant: the Home Assistant add-on, or Docker. [Installation](https://www.music-assistant.io/installation/). Version 2.9 or later.
2. Add your music services and speakers in Music Assistant.
3. Add the [Music Assistant integration](https://www.home-assistant.io/integrations/music_assistant/) in Home Assistant, and put each player in its room's area. Homeframe uses this to find each speaker's room, and the TVs use it to play.
4. In Music Assistant: Settings → Profile → create a long-lived token.
5. In Homeframe: Settings → Connections → Music Assistant, with its address (for example `http://music-assistant.local:8095`) and the token. Then Household → Music for rooms, speakers and volumes.

## How Homeframe finds it

Homeframe connects to Music Assistant directly and lists its players; it re-checks the connection whenever you open the page.

## Common problems

- **"Token rejected"**: Music Assistant 2.9 and later need a token.
- **A room has no speaker**: the player has no area in Home Assistant. Set it, or pick the speaker in Household → Music.
- **A TV in another network part is not found for TV audio**: add it to Music Assistant's Chromecast provider by address.
