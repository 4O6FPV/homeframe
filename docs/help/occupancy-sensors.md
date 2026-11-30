# Presence sensors (mmWave)

A radar presence sensor notices people even when they sit still, unlike a motion sensor. Homeframe uses it to confirm who is in a room, keep a room occupied while you read, and tell when someone is asleep.

## Do you need it?

Optional. Recommended for rooms with a screen and for bedrooms.

## What to install, and where

For example [Everything Presence One or Lite](https://everythingsmarthome.github.io/everything-presence-one/), Aqara FP2, or an ESPHome board with an LD2410 or LD2450 radar. Add it to Home Assistant and put it in its room's area. Then in Homeframe: Household → Rooms → the room → presence sensors.

A camera's person-occupancy sensor from Frigate works here too.

## How Homeframe finds it

Occupancy, presence or motion binary sensors in the room's area. States on, home, detected and occupied count as someone there.

## Common problems

- **The room stays occupied when empty**: a fan or curtain moving in front of the radar. Set the sensor's zones, or list the fan as interference in the room's sleep settings.
