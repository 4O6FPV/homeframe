# Bed and sleep sensors

A sensor that knows when someone is in bed, or how long they slept. Homeframe uses it to put bedroom screens to sleep, keep intercom calls out of a sleeping room, and say how you slept in the morning brief.

## Do you need it?

Optional. Without one, night mode follows the clock.

## What to install, and where

Any of:
- a bed pressure sensor (for example a Withings Sleep mat, or an ESPHome pressure strip);
- a presence sensor above or beside the bed (see [Presence sensors](occupancy-sensors.md));
- for how long someone slept: a sleep-duration sensor from the person's phone or watch, through the [Home Assistant app](https://companion.home-assistant.io/docs/core/sensors/) or a sleep-tracker integration.

Then in Homeframe: Household → Rooms → the bedroom → Sleep (bed and presence sensors, and optional extras such as the lights and phones charging); People → the person's brief → sleep duration.

## How Homeframe finds it

From the sensors you pick. Homeframe combines them into a room state: empty, awake, in bed or asleep. With an [MQTT broker](mqtt.md), the state is also published to Home Assistant.

## Common problems

- **Never "asleep"**: the room's lights stay on or a phone is not charging. Check the reasons on the room's sleep page.
