# Show your photos with Immich

[Immich](https://immich.app/) is a self-hosted photo library, like Google Photos on your own server.

## What it adds

Your own albums on resting screens, TV screensavers and photo frames, and "on this day" memories from past years.

## Do you need it?

No. Without it, screens show the bundled sample photos and anything you upload under Pictures.

## What to install, and where

1. Install Immich ([requirements](https://immich.app/docs/install/requirements)) and upload or sync your photos.
2. In Immich: Account settings → API keys → New API key.
3. In Homeframe: Settings → Connections → Immich, with its address (for example `http://immich.local:2283`) and the key. Then Pictures → Link an Immich album.

## How Homeframe finds it

Homeframe checks the connection by listing your albums each time you open the page.

## Common problems

- **An album shows no photos**: the key's user cannot see the album. Share it with that user, or make the key on the album owner's account.
- **TVs stop getting their settings while Immich is down**: a known problem; Homeframe will be changed to keep the last photos instead.
