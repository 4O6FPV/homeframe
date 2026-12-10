# MQTT broker

An MQTT broker is a small message server that Home Assistant, Frigate and other systems use to talk to each other. Homeframe uses the same one.

## What it adds

- Each wall screen and tablet appears in Home Assistant with a screen switch, brightness, a screensaver switch, a touch sensor, battery and status. A tablet running the Homeframe app also has charging, the room's light level (if it has a light sensor), motion (as a sensor, and as an event each time it starts) and proximity (if it has a proximity sensor).
- **Camera popups and greetings by name**: Homeframe hears what Frigate sees over MQTT. Without it, those rules never fire.
- Each person's room, each room's occupancy and sleep, alarms, chore points and a TV's on/off state as Home Assistant sensors.

## Do you need it?

Recommended. More features need it than anything else besides Home Assistant.

## What to install, and where

- **Home Assistant OS**: install the **Mosquitto broker** app (Settings → Apps; older versions call it an add-on), start it, and add the [MQTT integration](https://www.home-assistant.io/integrations/mqtt/) when Home Assistant offers it. Create a Home Assistant user for Homeframe to sign in with.
- **Otherwise**: run [Mosquitto](https://mosquitto.org/) in Docker and add the MQTT integration in Home Assistant.

Then in Homeframe: Settings → Connections → MQTT broker: host, port (1883), username and password. If Frigate uses the same broker, leave Frigate's topic as `frigate` unless you changed it in Frigate.

## How Homeframe finds it

Homeframe connects to the broker and shows whether it is connected. Home Assistant finds the screens through MQTT discovery.

## Common problems

- **"Saved, but the broker did not answer"** right after saving: wait a few seconds and reload; the first connection can take a moment.
- **Camera popups never fire**: Frigate and Homeframe are on different brokers, or Frigate's MQTT is off.
- **Screens do not appear in Home Assistant**: the MQTT integration is not added in Home Assistant, or discovery is turned off there.
