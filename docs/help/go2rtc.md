# go2rtc: live camera streams

go2rtc is the streaming server inside Frigate. It turns camera feeds into smooth live video that browsers and TVs can play.

## What it adds

Live video (WebRTC, the smoothest) instead of still pictures, and a way to turn a Homeframe tablet's front camera into a Frigate camera.

## Do you need it?

Recommended with Frigate. It comes with Frigate, so the work is configuring streams.

## What to install, and where

In Frigate's config, add each camera under `go2rtc: streams:` and use it for the camera's live view. [Frigate's live view guide](https://docs.frigate.video/configuration/live/).

For WebRTC from your screens, Frigate's WebRTC port (8555, TCP and UDP) must be reachable from them, and go2rtc's `webrtc: candidates:` should include the server's local address.

For a tablet camera: add an empty stream for the tablet in go2rtc, give its RTSP publish address to the tablet in Homeframe (Screens → the tablet → Camera), and add that stream to Frigate as a camera.

## How Homeframe finds it

Through Frigate's API. Screens try WebRTC first, then MSE (relayed by Homeframe), then a slow picture stream. Weaker screens skip straight to the picture stream.

## Common problems

- **Live video works at home, not away**: away from home, phones fall back to MSE through Homeframe, which is expected.
- **TV cameras are blank**: go2rtc's RTSP server (port 8554) asks for a password. TVs cannot send one yet.
