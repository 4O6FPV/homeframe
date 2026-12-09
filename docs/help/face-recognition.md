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

## A wall screen with its own camera

A Raspberry Pi or mini PC screen with a camera plugged in needs no Frigate camera pointed at it. Under Screens → the screen → Who's looking, turn it **On** and tick **This screen's camera**. The choice appears only on a screen that reports a camera, and it is off until you tick it; while it is off the screen never opens its camera for this.

- The screen takes a small picture every few seconds and compares it with the one before, on the screen. Nothing is sent while nothing moves, or in a dark room.
- When something moves it sends one picture to your Homeframe server, which asks Frigate whose face it is. Frigate does the recognizing, with the faces you already added; nothing is recognized on the screen.
- No picture is kept: not on the screen, not by Homeframe, and Frigate does not store a picture it is asked about this way.
- The greeting, the score, how often one person is greeted and the night rule are the same as with a Frigate camera.
- A camera with an activity light blinks every few seconds while this is on.

If the screen's camera is also a house camera ([go2rtc](go2rtc.md), a wall screen's camera), the stream has the camera: this choice pauses, and you name the screen's Frigate camera as the face camera instead, as for a tablet.

It needs screen software with this feature (screens update themselves) and the screen's camera tools; if Who's looking says they are not installed, use **Set up sound on this screen** on its Device page.

## How Homeframe finds it

From Frigate's config and face list. It is working when at least one Frigate face matches a person in Homeframe.

## Common problems

- **No greeting**: the face's score is below the screen's threshold (0.85 by default), the name in Frigate does not match the person, or MQTT is not connected.
- **No greeting from a screen's own camera**: the line under Who's looking says what the camera is doing (watching, too dark, in use, no camera). A second line says how the last picture went (no face in it, a face Frigate has no name for, a score under the one this screen asks for, a name that is on nobody in People) and updates while the page is open, so you can stand at the screen and watch it. Stand facing the screen in good light. Frigate must be reachable from Homeframe.
