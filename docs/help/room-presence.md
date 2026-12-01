# Room presence: where is everyone

Homeframe works out which room each person is in, so a screen greets the people in its room, the morning brief shows the right person, and rules can say "when Alex is in the kitchen".

## Do you need it?

Optional. It needs a way to tell rooms apart, and works best with several.

## What to install, and where

From most useful to least:

1. **[Bermuda](bermuda.md)** with **[Bluetooth proxies](bluetooth-proxies.md)**: places each person's phone or watch in a room.
2. **[Presence sensors](occupancy-sensors.md)** (mmWave) in each room: confirm someone really is there.
3. **[Face recognition](face-recognition.md)** in Frigate: a recognized face places a person in that camera's room.
4. **A [bed sensor](sleep-sensors.md)**: puts a person in the bedroom at night.

Then in Homeframe: People → each person → their watch's or phone's room sensor; Household → Rooms → each room's presence sensors, floor and cameras.

With an [MQTT broker](mqtt.md), each person's room is also published to Home Assistant as a sensor.

## How Homeframe finds it

Any sensor whose state is an area name works as a person's room sensor; Bermuda's area sensors are the usual one. Household → Where is everyone shows each person's room and the reasons, lane by lane.

## Common problems

- **A person never appears**: nothing is set for them under People. Pick their watch or phone room sensor.
- **A person bounces between rooms**: add presence sensors; Bluetooth alone is noisy through walls.
- **"(no room here)"**: the sensor reports an area that is not a Homeframe room.
