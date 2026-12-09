# Plex and Seasons

[Plex](https://www.plex.tv/) serves your own films and shows. Homeframe reads it for the Plex rows and seasonal rows on the TVs, Plex artwork, and Watch on TV.

## What it adds

- **Seasons**: "For Halloween" and "Christmas films" rows on the TVs while each season is on, matched in your library by collection, label, genre and title.
- **Plex rows**: the TVs' New, Continue watching, This week, Watchlist and Leaving soon, built by Homeframe; a [publisher](plex-rows-publisher.md) of your own is optional.
- **Watch on TV**: pick a film on a tablet; it starts on the room's TV.
- **Play on this screen**: on a capable mini PC wall screen, the film plays on the screen itself. See [Watch on a wall screen](watch-on-a-wall-screen.md).
- With Home Assistant's Plex integration: the media center tile, and Watch on TV for TVs without the Homeframe app.

## Do you need it?

Only for these films-and-TV features.

## What to install, and where

1. Your Plex Media Server's address (for example `http://plex.local:32400`) and a Plex token. [Finding your Plex token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).
2. In Homeframe: Settings → Connections → Plex.
3. Optional: the [Plex integration](https://www.home-assistant.io/integrations/plex/) in Home Assistant.

The built-in seasons are US holidays. Re-date them, turn them off or add your own under Screens → Seasons.

## How Homeframe finds it

Homeframe checks the address and token when you save, and scans the library every 20 hours and when a season starts. TVs never hold the Plex token; artwork comes through Homeframe. A wall screen that plays a film itself does not hold it either: the film reaches it through your Homeframe server.

## Common problems

- **A season's row is empty**: no titles match. Add a Plex collection or label with the season's name.
- **"Plex is not set up on this server"** on Watch on TV: connect Plex under Screens → Seasons.
