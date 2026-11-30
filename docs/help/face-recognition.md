# Face recognition

Frigate's face recognition learns the faces of the people you add and labels them by name.

## What it adds

- **Greeting by name**: a screen with a camera facing it says "Hello", with the person's next event, and shows their view for ten minutes.
- Door popups that skip people who live here.
- A tablet's morning brief narrowed to the person looking.
- Another way for [room presence](room-presence.md) to place people.

## Do you need it?

Optional. It needs Frigate 0.16 or later.

## What to install, and where

1. In Frigate, turn on [face recognition](https://docs.frigate.video/configuration/face_recognition/).
2. In Frigate's Face Library, add each person by name with a few clear photos, and keep training it from recent detections.
3. Frigate must send its events over [MQTT](mqtt.md) to the broker Homeframe uses.
4. In Homeframe: People → each person → the name they have in Frigate (it defaults to the Home Assistant person's id). For greetings: Screens → the screen → Who's looking, and pick the camera that faces it.

Homeframe does not train faces and keeps no pictures.

## How Homeframe finds it

From Frigate's config and face list. It is working when at least one Frigate face matches a person in Homeframe.

## Common problems

- **No greeting**: the face's score is below the screen's threshold (0.85 by default), the name in Frigate does not match the person, or MQTT is not connected.
