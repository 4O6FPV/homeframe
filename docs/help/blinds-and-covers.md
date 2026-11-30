# Blinds, shades and garage doors

Open and close blinds and the garage from a screen, open the blinds with a wake-up alarm, and get an alert when the garage is left open.

## Do you need it?

Only if you have motorised blinds or a garage door opener in Home Assistant.

## What to set up, and where

Add them to Home Assistant with their own integration (for example Somfy, IKEA, Lutron, Shelly, Zigbee or Z-Wave blinds; Meross, ratgdo or MyQ alternatives for a garage), and put each in its room's area. [Cover entities](https://www.home-assistant.io/integrations/cover/).

Set a garage door's device class to **Garage door** in Home Assistant, so Homeframe treats it as a garage and not a blind. Position limits (for a blind that should never close fully) are under Household → Blinds.

## How Homeframe finds it

Every `cover` entity in a room becomes that room's blinds tile. A garage or gate gets its own tile.

## Common problems

- **The garage shows as a blind**: set its device class to Garage door in Home Assistant.
- **The TV cannot open the garage**: by design. TVs can close a garage but never open one.
