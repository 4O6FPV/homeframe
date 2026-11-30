# Universal remote hubs

A hub such as Logitech Harmony or Sofabaton turns the TV, receiver and streaming box on together. In Home Assistant it is a `remote` with activities.

## Do you need it?

Only if your TV setup is switched on by a hub. Music mode (TV audio in a room) and Watch on TV can start the right activity; without a hub, Homeframe wakes the TV box over the network.

## What to install, and where

Add the hub's integration to Home Assistant, for example [Harmony](https://www.home-assistant.io/integrations/harmony/). Then in Homeframe pick the room's remote and activity (Household → Music for TV audio rooms).

## How Homeframe finds it

Any `remote` entity, and the activities it reports.

## Common problems

- **The TV comes on with the wrong input**: pick the activity that sets the input, not only power.
