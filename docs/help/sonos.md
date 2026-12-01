# Sonos

Sonos speakers work with Homeframe through Music Assistant and Home Assistant.

## Do you need it?

Only if you have Sonos speakers. With [Music Assistant](music-assistant.md), Homeframe uses Sonos's own grouping when Music Assistant cannot group them, which makes whole-home music more reliable, and recognizes a Sonos soundbar's TV input.

## What to install, and where

Add the [Sonos integration](https://www.home-assistant.io/integrations/sonos/) in Home Assistant (it is usually discovered by itself), put each speaker in its room's area, and add the Sonos provider in Music Assistant.

## How Homeframe finds it

Home Assistant entities from the Sonos integration, matched to the Music Assistant player for the same speaker.

## Common problems

- **A speaker will not join the group**: Music Assistant may have it under both its Sonos and Sonos S1 providers. Disable the one you do not use.
