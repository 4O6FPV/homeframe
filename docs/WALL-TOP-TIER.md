# What the top tier should enable next

A design note (#234), not a plan of record. The top tier (`max`) is a mini PC wall screen that has measured its own headroom: four or more processor threads, 8 GB of memory, and a browser that decodes video on the graphics card. It already plays Plex and YouTube on its own glass, shows up to 12 live cameras, and plays a camera's full-quality stream when enlarged ([Watch on a wall screen](help/watch-on-a-wall-screen.md)).

Each candidate below is something a Raspberry Pi does badly or not at all. Every one would be a named capability in the server's tier table (`backend/homeframe/models/tiers.py`) that the page checks, off until a person turns it on.

| Candidate | What it is | Recommendation |
|---|---|---|
| Local wake word and voice | The wake word, speech-to-text hand-off and spoken replies run on the screen, with its own microphone and speaker. | **Done since this note was written** ([Microphone, speaker and camera on a wall screen](help/wall-screen-sound.md)). The wake word runs on the screen, and the screen lowers everything its browser plays, a video included, while the assistant listens and answers. |
| Camera wall with detection overlays | A full-screen grid of every camera, live, with Frigate's boxes and labels drawn over the picture. | **Do.** The limits are already raised (12 streams, full-quality on expand). What is missing is the page: a grid that sizes itself to the camera count and an overlay fed by Frigate's events. Low risk, visible payoff. |
| Video intercom | Calls between screens carry the camera as well as sound; the doorbell's two-way talk shows the caller. | **Do, after voice.** The intercom is audio over WebRTC today, and hardware encoding makes video cheap here. It needs a camera on the screen and a clear on-glass sign that it is live. Start between two top-tier screens only; phones later. |
| A screensaver with video | Slow video loops (aerials, a fireplace) as a resting face. | **Do, small.** Hardware decoding makes it nearly free, and the photo frame already plays muted clips. Keep it to files the house owns or a curated free set; no streaming source. Watch the power draw: a screen that never idles its GPU runs warmer. |
| Casting target | Phones send video to the screen (Google Cast or AirPlay). | **Not now.** Receiving Cast needs Google's certified receiver, and AirPlay video has no licensed open implementation; the open projects that imitate them break with phone updates. An honest alternative that fits: "send this link to a screen" from the phone app, which reuses what exists. |
| Paid streaming services | Netflix, Disney+ and the like on the wall. | **No.** They require Widevine copy protection, which Debian's Chromium does not ship and Homeframe cannot redistribute. Say so plainly wherever watching is offered. |
| Games and a kids mode | Simple touch games, drawing, a kid's own home page. | **Later, and not tied to the tier.** Most of this runs on any screen; the top tier would only matter for 3D or emulation, which is far from what a kitchen wall is for. If built, it belongs with the Kid profile work. |
| Picture-in-picture with a camera | The doorbell camera beside a playing film rather than over it. | **Do, cheap.** The player already shrinks to a corner for the doorbell. Splitting the glass instead is a layout change on top of what exists. |
| Multi-room video sync | The same film on the kitchen screen and a TV, in step. | **No.** Plex's own Watch Together covers the real need, and keeping two different players in sync is a project of its own. |

## Order

1. Local wake word and voice (done).
2. Camera wall with overlays; picture-in-picture for the doorbell.
3. A screensaver with video.
4. Video intercom.

## What each would need from the tier rule

Nothing new for 2 and 3: the measured facts behind `max` already cover them. Voice needs a microphone to be present, and video intercom a camera, so those two are capabilities the screen earns from its *devices* as well as its tier; the agent should report what is plugged in the way it reports what the browser accelerates, and the server should decide.
