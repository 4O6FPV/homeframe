# The Homeframe app for Apple TV

> **In development, not released.** There is no Apple TV app to install:
> nothing is on the App Store or TestFlight, and so far it has only run in
> Xcode's Apple TV simulator, never on a real Apple TV. This page describes
> the first version, for people who want to follow along or build it from the
> source (`ios-app/`). The TV app you can use today is the one for Android TV
> and Google TV: see [Add a TV](ADD-A-TV.md).

A native app for Apple TV (tvOS 17 or later), driven with the Siri Remote. It
pairs with the server by a code, the way the Android TV app does, and the
admin lists it beside the other TVs as an Apple TV.

## What an Apple TV cannot do

Read this first: an Apple TV is a more limited Homeframe screen than an
Android TV, and no later version can change these.

- **No doorbell over what you are watching.** tvOS does not let an app draw
  over another app. The Android TV app shows the doorbell camera on top of a
  show; on an Apple TV the doorbell, alerts and messages appear only while
  Homeframe is the app on screen.
- **Connected only while it is open.** tvOS stops an app soon after you leave
  it. The admin then shows the Apple TV as asleep ("Homeframe isn't open on
  it"), not as a fault, and anything sent to it waits for nothing: it is not
  delivered later.
- **It is not the home screen.** The Android TV app replaces the TV's home
  screen and starts your other apps. On an Apple TV, Homeframe is one app
  among the others.
- **The server cannot install it, update it, wake the TV or switch it off.**
  There is nothing like ADB. The app will come from the App Store, and the
  admin says so instead of offering those buttons.
- **No web pages.** tvOS has no web view, so every screen is drawn by the
  app. Boards made for wall screens do not appear on an Apple TV.

## What the first version does

- **Home.** The time and date, the weather, the next events on the calendar,
  who is home and which doors are open, what the room's speaker is playing,
  and tiles for the room's lights, its scenes and the other screens.
- **Lights and scenes.** The room's lights switch on and off, with buttons to
  dim and brighten; scenes and the quick actions set for the TV in the admin
  run from the home screen.
- **Cameras.** A grid of the cameras, and one camera full screen. These are
  **still pictures, refreshed** (about every 4 seconds in the grid, every
  second full screen), not live video: the server offers its cameras to TVs
  as RTSP, which tvOS cannot play. The screen says so, and marks a picture
  that has stopped updating.
- **Music.** What is playing, play and pause, next and previous, and the
  volume. With Homeframe's music mode it shows the full-screen player, with
  shuffle, repeat and the rooms the music plays in. The Siri Remote's
  Play/Pause button works on these screens.
- **The morning brief.** The greeting, the weather, today's events and the
  rest of what the brief carries, when opened from the home screen or sent
  from the server.
- **The Top Shelf.** With Homeframe in the top row of the Apple TV Home
  Screen, the shelf shows what is playing, the next events and the cameras'
  last pictures **as the app last saw them**. tvOS gives the shelf no way to
  keep a connection to the house, so it is as old as the last time the app
  was open, and each camera picture carries its time.

Not in this version: searching the music library or editing the queue,
changing anything about a camera, the photo screensaver, intercom, voice, and
the sensors' details beyond people and doors.

## Setting it up

1. Open Homeframe on the Apple TV. It looks for the server on the network; if
   it does not find it, type the server's address.
2. The TV shows a code. In the admin, under **Screens**, the Apple TV appears
   in the waiting list as "The Homeframe app (Apple TV)": choose its room.
3. The TV shows the home screen. **Settings** on the TV shows the server and
   the room, and has the button that unpairs it.

The TV reaches the server on the TV port (8520 unless `HOMEFRAME_TV_PORT`
changes it), the same one Android TVs use.

## How proven it is

- Unit tests cover the app's logic against fake servers, and run with the
  iPhone and iPad app's tests (`ios-app/scripts/test.sh`).
- The app was paired by code with a demo server in the tvOS 26 simulator and
  driven with the simulator's remote: the home screen, a light switched and
  dimmed through the server, the cameras, the speaker paused from the remote,
  the morning brief and the Top Shelf. Music mode was driven against a
  stand-in for the server's TV listener, because the demo has no music
  server.
- **Nothing is proven on a real Apple TV**, with a real Siri Remote, on a real
  network or against a real house. Signing, the App Store and tvOS 17 and 18
  are untried.

## For developers

The app is the `HomeframeTV` target in `ios-app/Homeframe.xcodeproj`, with a
Top Shelf extension (`HomeframeTVTopShelf`). It shares the pairing and
networking code with the iPhone and iPad app (`ios-app/Common`). Build
commands, the folders and the debug arguments are in
[ios-app/README.md](../ios-app/README.md#the-apple-tv-app).

To the server it is a TV: `POST /api/pair/start` with `kind: tv` and
`platform: tvos`, then the TV socket (`/api/tv/ws`) with `platform: tvos` in
its hello. The server keeps the platform (`backend/homeframe/tv/platform.py`)
and leaves out everything that needs ADB.
