# Microphone, speaker and camera on a wall screen

A wall screen on a mini PC or a Raspberry Pi can have a USB microphone, a speaker and a camera. Homeframe lists what the screen has, lets you choose which it uses, tests each one from the admin, and can make the screen the room's voice assistant, like a tablet with the Homeframe app.

## What you need

- A screen running Homeframe's own agent: set up from a Homeframe image or with the install line. A tablet has its own settings (**Audio** and the device's console); a screen run by another kiosk app has none.
- Screen software 0.7.0 or newer. Screens update themselves.
- A USB microphone, speaker or camera, or the ones built in. Plug them in at any time; the list follows within a few seconds.
- For the voice assistant: a 64-bit computer (a PC, or a Raspberry Pi 4 or 5 on the 64-bit system) and a voice assistant set up in Home Assistant ([Speech recognition and voice](voice-pipeline.md)). A Raspberry Pi 3 is too small for it.

## Where

**Screens**, the screen, **Device**, the section **Microphone, speaker and camera**.

- **Microphone, Speaker, Camera:** each is **Automatic** unless you pick one. Automatic takes a USB device before a built-in one, and HDMI sound last; the line under the picker says which is in use and that it was chosen automatically. A device you picked that is unplugged falls back to automatic until it returns.
- **Volume:** the speaker's volume and the microphone's level. With no speaker volume chosen (**Standard**) the speaker is set to 80%; the microphone's level is left **As it is** until you choose one. The test sound plays at the same volume as everything else on the screen.
- **The voice assistant's own volume:** with the voice assistant on, its replies have a second volume, the one on the assistant's media player in Home Assistant. A reply plays at that volume and then at the speaker's, so at 50% there a reply is quieter than the screen's other sounds. While it is below 100% the page says so under the speaker's volume, and **Play a test sound** plays at it too, so the test is as loud as a reply. To have one volume only, leave the media player at 100% and use the speaker's volume.
- **Wake word sensitivity** (under the microphone, while the voice assistant is on): **Standard** is each wake word's own setting. **More sensitive** and **Most sensitive** hear the wake word from farther away and wake by mistake more often; **Less sensitive** is the other way. The voice assistant restarts when you change it. The same value is on the device in Home Assistant (Wake Word 1 Sensitivity): one set there later holds until you change this setting again.
- **A microphone array** (Seeed's reSpeaker Flex) is listed once, under its own name: Homeframe listens to its voice channel only, the one the array has already cleaned up, and Automatic prefers it to any other microphone.
- The choice applies to everything on the screen: the board's own sounds, camera Talk, the voice assistant, and a video playing on the screen itself ([Watch on a wall screen](watch-on-a-wall-screen.md)), whose volume slider is this speaker's volume.

## From the screen itself

A wall screen with a speaker or a microphone has **Volume** in its own menu: tap the menu button on the board, then **Volume**. A bedside board has it as the round speaker button beside its alarms.

- **Speaker** and **Microphone** are sliders from 0 to 100%. Lift your finger and the level is set on the screen at once.
- **Mute the microphone** is there while the voice assistant is on. Muted, the assistant stops listening until you turn it back on.
- These are the same settings as on the screen's Device page: a level set on the wall shows in the admin, and one set in the admin moves the wall's sliders within a few seconds, also while the sheet is open.
- A row is shown only for what the screen has. A screen with no speaker and no microphone has no **Volume** in its menu.
- The microphone's level is how much the screen hears. If the assistant misses the wake word from across the room, raise it; if it wakes too easily or not easily enough, set **Wake word sensitivity** on the screen's Device page.

## The tests

Each test runs on the screen and answers in a sentence.

| Test | What it does | What it says |
|---|---|---|
| **Test the microphone** | Listens for 3 seconds. | "Heard sound: the level is good", "…but it is quiet", "…is silent", "…is not sending sound", or "No microphone found". It shows the level over the 3 seconds. |
| **Play a test sound** | Plays two short notes at the volume set, and at the voice assistant's own volume while it runs. | "Played on" and the speaker's name (and the assistant's own volume when it is below 100%), or "No speaker found". |
| **Take one picture** | Takes one still with the camera. While the camera is streaming as a house camera, the stream pauses for a few seconds for the picture and starts again. | The picture, or "The camera did not answer". |

One test runs at a time, and a screen that is not connected cannot be tested.

## Privacy

- Homeframe opens the screen's microphone and camera only for a test you start here, or for a feature you switched on (the voice assistant, camera Talk, intercom calls, [Who's looking with this screen's camera](face-recognition.md), the [house camera](go2rtc.md)). Listing the devices opens neither.
- The microphone test sends back numbers (levels), never the sound. Nothing is recorded or kept.
- The camera test sends one picture to your own Homeframe server, shown to you in the admin and kept only in memory until the next test or a restart. While the screen's camera is streaming as a house camera, the stream stops for the few seconds the picture takes (Frigate sees a short gap) and the green dot stays on the screen; a call on the screen is never interrupted for a test.
- Only an admin can run a test. Each one is written to **Settings → Activity** ("tested the microphone of the screen …") and to the screen's own history.
- The screen's browser may use the microphone and camera only on your Homeframe server's own address.

## The voice assistant

Turn on **Voice assistant on this screen**. The screen then listens for its wake word itself, on the device, and sends nothing until it hears it. After the wake word it sends what you say to Home Assistant's Assist, and plays the answer on the screen's speaker.

1. Turn it on, and choose the wake word (Okay Nabu, Hey Jarvis, Hey Mycroft or Alexa), an optional second one, and the name it has in Home Assistant.
2. A screen from a Homeframe image has the voice software already. Any other screen downloads it now, which takes a few minutes and needs the internet; the line under the switch says "Installing" and then "Running".
3. In Home Assistant, open **Settings → Devices & services**. The screen appears under **Discovered** as an ESPHome device with the name you chose. Press **Add**, and put it in its room's area.
4. Say the wake word. The wall shows the same edge light and "Listening…" pill a tablet shows.

Nothing else needs setting in Home Assistant: the screen runs no Home Assistant actions, so the ESPHome option **Allow the device to perform Home Assistant actions** stays off. Timers you set by voice still ring on the screen, because Home Assistant sends them to it.

It is the same kind of device as a tablet's satellite: Home Assistant gives it a mute switch, a media player and timers, and announcements play on it. **Mute the microphone for the voice assistant** on the screen's Device page mutes it from Homeframe.

While the assistant listens and answers, the board's own sound is turned down, and comes back after.

Turning the voice assistant off stops it and closes the microphone.

## A screen set up before this

A screen already on a wall keeps the sound it had. If the section says its sound is not set up, press **Set up sound on this screen**: the screen installs its sound software (a few minutes, from Debian's own package archive), and the list appears. The browser on the screen restarts once, the next time the screen rests.

The section says how the setup is going: that the screen is setting up sound, then that it was set up and when, or that it did not finish and why (screen software 0.7.3 or newer).

## Intercom calls

Under the voice assistant, **Intercom** has two switches, both off until you turn them on.

- **Intercom calls on this screen:** other screens and phones can call this screen, and it can call them (the board's menu gets **Intercom** within a few minutes). It uses the microphone and speaker chosen above. A call rings until someone answers it on the screen, and a red bar stays on the screen for as long as the call is open. It needs a microphone.
- **Show this screen's camera in calls:** while a call is live, the other end sees this screen's camera. The screen shows its own picture and "Your camera is on" for that long, and **Stop camera** in the red bar closes the camera. The camera is never opened while a call rings. Needs screen software 0.7.25.

If the camera is also a [house camera](go2rtc.md), that stream pauses for the call and starts again after it. A call with no camera, or one the screen cannot open, is a call with sound only. Nothing is recorded. [The intercom](../INTERCOM.md) has the rest.

## Common problems

- **"The screen has not said what it has yet."** It runs older screen software, or it is not connected. Check **Screen updates**.
- **The microphone test says "silent".** Many USB microphones have a mute button; check it. Then raise the microphone's level here.
- **The microphone test says "is not sending sound".** The microphone is there and gives the screen nothing at all. For the microphones Homeframe knows this fault of (boards with the XMOS XVF3800 chip, such as Seeed's reSpeaker, after the computer starts), the screen restarts the microphone itself and tests once more; the test then takes about half a minute. For any other, unplug it and plug it back in, or restart the screen.
- **"Sound setup did not finish: the screen's software is missing its sound files."** Update the screen's software (**Screen updates**), then press **Set up sound on this screen** again.
- **Sound comes out of the monitor, not the USB speaker.** Pick the USB speaker in the picker; automatic prefers USB, but only when the speaker is plugged in when it looks.
- **"This camera can't send a picture Homeframe can show."** The camera has no Motion-JPEG mode. It can still work in the browser for camera features; only the test cannot show it.
- **"The camera is in use by something else."** The board is using it. Close what uses it and try again.
- **Home Assistant does not discover the voice assistant.** The screen and Home Assistant must be on the same network for discovery. Otherwise add it by hand: **Add integration → ESPHome**, the screen's address, port 6053.
- **Home Assistant shows a repair: "<screen name> is not permitted to perform Home Assistant actions".** Screens with agent 0.7.22 or older asked Home Assistant for a timer list each time they connected, and Home Assistant refused. A screen stops asking once it has updated itself to 0.7.23 (the screen's Device page shows its version). You do not need to tick **Allow the device to perform Home Assistant actions**, and can untick it if you did. A repair that is already there goes away when Home Assistant restarts, or choose **Ignore** on it.
- **"Not running: this screen's computer is 32-bit."** The voice assistant needs a 64-bit system.

More: [Voice speakers](voice-satellites.md) · [Mini PC screens](mini-pc.md) · [Raspberry Pi wall screens](raspberry-pi.md) · [Android tablets](android-tablet.md)
