# The Plex rows publisher

The TVs' Plex rows (New, Continue watching, This week, Watchlist, Leaving soon, Downloading) come from your Plex server: Homeframe builds them itself from the Plex address and token in Connections → Plex. A publisher is a small program of your own that sends those lists instead. You do not need one.

## Do you need it?

No. Keep one only if you already run it and prefer its lists. With the default setting (Connections → Plex → *Plex rows from*: Automatic), Homeframe leaves the rows to a publisher while it sends them, and builds them itself an hour after it stops.

## What a publisher does

It reads your Plex server and sends each list as JSON to Homeframe with an API token of its own (Settings → Connections → Home Assistant integration → New token). The format is in Homeframe's [Home Assistant guide](../HOME-ASSISTANT.md#plex-on-the-tvs). Artwork comes from Plex through Homeframe, using the Plex details in Connections → Plex.

With a publisher, the New in Plex row reads the publisher's own sensor (the TV's *New in Plex* entity), and Plex search results in TV search, and watched or hide on a poster, need your scripts under [Your own scripts](your-own-scripts.md). Without a script, Homeframe answers those itself.

## How Homeframe finds it

It is working when a publisher sent its rows in the last hour. Connections → Plex says who fills the rows now.

## Common problems

- **The rows are empty**: Plex is not set up in Connections → Plex, or the TV's Plex row is off (Screens → the TV).
- **New in Plex is missing but the other tabs are there**: the TV's *New in Plex* entity names a sensor nobody writes. Clear it, or set it to `sensor.homeframe_plex_new`.
- **A publisher's lists are ignored**: *Plex rows from* is set to Homeframe.
