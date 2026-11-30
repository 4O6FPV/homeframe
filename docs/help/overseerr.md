# Seerr, Overseerr and Jellyseerr

A request app where people ask for films and shows to be added to Plex or Jellyfin. Homeframe works with [Seerr](https://docs.seerr.dev/), and with Overseerr and Jellyseerr, the older apps it grew from (they share an API).

## What it adds

- Request a season's missing classic from the TV sofa; the tile then says Requested, then Coming soon.
- A Coming soon tab on TVs (off by default, per TV).
- Search and request on the media centre tile.

## Do you need it?

Optional.

## What to install, and where

1. In Overseerr: Settings → General → copy the **API key**.
2. In Homeframe: Settings → Connections → Overseerr, with its address (for example `http://overseerr.local:5055`) and the key.

## How Homeframe finds it

Homeframe tests the address and key when you save. TVs never hold the key; posters come through Homeframe.

## Common problems

- **"Key rejected"**: the API key was regenerated in Overseerr. Paste the new one.
- **The status still says connected after Overseerr went down**: today the status is set when saved. Save again to re-check.
