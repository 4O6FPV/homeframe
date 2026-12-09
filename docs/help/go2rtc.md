# go2rtc: live camera streams

go2rtc is the streaming server inside Frigate. It turns camera feeds into smooth live video that browsers and TVs can play.

## What it adds

Live video (WebRTC, the smoothest) instead of still pictures, and a way to turn a Homeframe tablet's front camera, or a wall screen's camera, into a Frigate camera.

## Do you need it?

Recommended with Frigate. It comes with Frigate, so the work is configuring streams.

## What to install, and where

In Frigate's config, add each camera under `go2rtc: streams:` and use it for the camera's live view. [Frigate's live view guide](https://docs.frigate.video/configuration/live/).

For WebRTC from your screens, Frigate's WebRTC port (8555, TCP and UDP) must be reachable from them, and go2rtc's `webrtc: candidates:` should include the server's local address.

For a tablet camera: add an empty stream for the tablet in go2rtc, give its RTSP publish address to the tablet in Homeframe (Screens → the tablet → Camera), and add that stream to Frigate as a camera.

## A wall screen's camera as a house camera

A Raspberry Pi or mini PC screen with a USB camera can send it to Frigate the same way, always or only when nobody is home. It is off until you turn it on for that screen.

What you set up, once per screen:

1. In Frigate's config, add an empty go2rtc stream for the screen, and (recommended) a login for go2rtc's RTSP server:

   ```yaml
   go2rtc:
     rtsp:
       username: "cam"
       password: "a-long-password"
     streams:
       kitchen_screen:
   ```

2. Add that stream to Frigate as a camera, reading from go2rtc on the same machine (with the login, if you set one):

   ```yaml
   cameras:
     kitchen_screen:
       ffmpeg:
         inputs:
           - path: rtsp://cam:a-long-password@localhost:8554/kitchen_screen
             roles: [detect, record]
   ```

3. In Homeframe, open Screens → the screen → **Security camera**, enter `rtsp://cam:a-long-password@your-server:8554/kitchen_screen`, and choose **Always** or **Only when nobody is home**. Port 8554 must be reachable from the screen.

What Homeframe does: keeps the address as a secret, sends it only to that screen, opens the camera, makes the video (the camera's own H.264 when it has it, the machine's video hardware when it can, otherwise a light software encoder), sends it, restarts it when it fails, and says under the setting whether it is live or why not. It does not change your Frigate or go2rtc config.

Good to know:

- The section appears only on a screen that reports a camera, and the screen needs screen software 0.7.4 or newer. A screen set up before this feature needs **Set up sound on this screen** on its Device page once, which also installs the camera software.
- A green dot shows in the corner of the screen while the camera may be open for the stream.
- The video and the login travel unencrypted on your home network, as most cameras' do. Keep port 8554 off the internet.
- While the stream is on, **Take one picture** pauses the stream for the few seconds its picture takes (the green dot stays, and Frigate sees a short gap), and [Who's looking with this screen's camera](face-recognition.md) pauses: choose the screen's Frigate camera as its face camera instead.
- The default is 1280x720 at 5 pictures a second, which is enough for detection and easy on a Pi.

## How Homeframe finds it

Through Frigate's API. Screens try WebRTC first, then MSE (relayed by Homeframe), then a slow picture stream. Weaker screens skip straight to the picture stream.

## Common problems

- **Live video works at home, not away**: away from home, phones fall back to MSE through Homeframe, which is expected.
- **The wall screen's stream says "the server asked for a login" or "refused"**: the user and password in the address do not match go2rtc's `rtsp:` login, or the stream's name is not under `streams:`.
- **It says another program is using the camera**: something else on the screen has the camera open. Close it, or restart the screen.
- **TV cameras are blank**: go2rtc's RTSP server (port 8554) asks for a password. TVs cannot send one yet.
