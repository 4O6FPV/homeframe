# Rooms and Home Assistant areas

Homeframe's rooms are your Home Assistant areas, by the same name. A screen in a room shows that room's board, its buttons control that room's lights, and alerts for that room appear on its screens.

## Do you need it?

Yes, for useful boards. Without areas every device is in "No room".

## What to set up, and where

In Home Assistant: Settings → **Areas, labels & zones**. Add an area for each room, then open each device and set its area. [Home Assistant's guide to areas](https://www.home-assistant.io/docs/organizing/areas/).

Floors in Home Assistant are not used yet. Homeframe has its own floor setting per room, used by room presence.

## How Homeframe finds it

Rooms are read from Home Assistant when it connects and whenever an area changes. In Household → Rooms you can leave an area out; that choice is kept.

## Main screen for voice

A room with two or more screens (wall screens, tablets, TVs) can have one picked as its main screen for voice: in Household → Rooms, open the room's **Sensors** and pick it under **Main screen for voice**. "Show the weather" said in that room without naming a screen then goes only to that screen. "On the screen" said there goes to it when it is a wall screen or tablet, and "on the TV" when it is a TV; otherwise they go to every screen or every TV in the room. Left on **Every screen in the room**, it goes to all of them, as it always did. Naming a screen or the room ("on the kitchen screen", "in the kitchen") still works as before, and a camera asked for that way still pops on the room's wall screen when the main screen is its TV. Photo frames are not offered: they show photos only.

## Common problems

- **A room's board is empty**: its devices are in Home Assistant but not in that area. Entities follow their device's area unless you set one on the entity.
- **A room I deleted came back**: delete or rename the area in Home Assistant, or untick it in Homeframe.
