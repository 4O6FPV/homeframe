# Privacy policy

*Homeframe for TV (`app.homeframe.tv`), Homeframe Wall Panel
(`app.homeframe.tablet`) and the Homeframe server. Last updated 2026-12-01.*

Homeframe is open-source software you run yourself. **The people who make
Homeframe do not receive, collect, store or sell any data from your apps,
your server or your home.** There is no Homeframe account, no Homeframe cloud,
no analytics, no advertising and no tracking.

## Where your data goes

The apps talk only to:

- **your own Homeframe server**, on your own network (or wherever you run it);
- **your own Home Assistant**, at the address your server gives them;
- the **addresses you configure** in the Homeframe admin, such as your camera
  recorder or photo library.

Nothing goes anywhere else. Data the apps send to your server stays on your
server, under your control.

One optional feature is an exception, and it is off until you turn it on for a
screen: **YouTube on a wall screen** (docs/help/watch-on-a-wall-screen.md).
While a YouTube video plays there, that screen's browser loads YouTube's
embedded player from `youtube-nocookie.com`, and Google receives what any
embedded YouTube video sends it: the screen's internet address and the video
played. Your Homeframe server sends YouTube nothing, with one exception that
is also off until you set it up: **YouTube search**
(docs/help/youtube-on-wall-screens.md). If you turn on "YouTube on wall
screens" and add your own YouTube Data API key, your server sends the words
you search for to YouTube's API, with your key, and nothing else. Your
server also fetches each result's small picture from YouTube's picture
address (`i.ytimg.com`) for the device showing the results, so that device
does not contact YouTube until a video plays; Google sees your server's
internet address and which pictures it fetched. When a video is sent to a
screen, your server asks YouTube with your key whether the video has
captions, so the player can hide its **CC** button for one without. That part
of Homeframe uses YouTube API Services: the
[YouTube Terms of Service](https://www.youtube.com/t/terms) apply to it, and
what Google does with what it receives is described in the
[Google Privacy Policy](https://policies.google.com/privacy). The videos
played recently are kept on your server for the Watch page's row (an id, a
title and a channel name; dropped after 30 days, cleared at once from the
Watch page or the admin), and Homeframe never downloads or keeps a video.

## Community gallery (server, optional)

Off until you turn on **Community gallery** under Features. While it is on,
opening Design → Gallery makes your server read one list of shared boards and
themes, and their pictures, from the Homeframe website on GitHub Pages; installing
an entry downloads that one file. The server sends nothing with these requests:
no account, no name, nothing about your home or your screens, only what any web
request carries (your internet address). Turn it off and the server never asks.

## What the apps send to your server

| | TV app | Tablet app |
| --- | --- | --- |
| Device details: model, Android and app version, battery and temperature (tablet), IP address on your network | yes | yes |
| What is on screen: screen on or off, the home screen or another app in front, touches (tablet) | yes | yes |
| Crash messages, so your admin can show what went wrong | yes | yes |
| A screenshot of the panel, only when someone in your admin asks for one | — | yes |
| Alarms set or snoozed on the panel | — | yes |

## Camera (tablet app, optional)

Off until you turn on a feature that uses it in the Homeframe admin **and**
allow the camera on the tablet.

- **Wake on approach** and **room occupancy**: the tablet looks at the front
  camera's picture **on the tablet itself**. No picture is stored or sent; only
  the result (someone is here; how many people or dogs) goes to your server.
- **Camera stream**: if you turn it on, the tablet sends video to the address
  you set (your own server or recorder), only in the mode you choose (for
  example, only while everyone is out).

## Microphone (tablet app, optional)

Off until you turn on the voice assistant or the intercom **and** allow the
microphone.

- **Voice assistant**: the wake word is recognized on the tablet. What you say
  after it is streamed to your own Home Assistant, as a smart speaker does.
  The app does not record or keep it.
- **Intercom**: calls between your own screens go through your own server.
  A call is not recorded. A missed call (who called, and when) is kept on your
  server for a day.

## Microphone and camera on a wall screen (optional)

A Raspberry Pi or mini PC screen with a microphone, a speaker or a camera
plugged in.

- **Nothing opens them on its own.** Homeframe lists the devices by name
  without opening them. The microphone and camera are opened only by a test an
  admin starts, or by a feature you turned on for that screen.
- **Tests** (admin only, each written to the activity log): the microphone test
  listens for 3 seconds and sends your server loudness numbers, never the
  sound. The camera test sends one picture to your server, shown to the admin
  and kept in memory only until the next test or a restart.
- **Voice assistant**: the wake word is recognized on the screen. What you say
  after it is streamed to your own Home Assistant. Homeframe does not record
  or keep it.
- **Intercom calls** (off until you turn them on for that screen): the
  screen's microphone is open only during a call, which rings first and shows
  a red bar for as long as it is open. With **Show this screen's camera in
  calls** also on, the camera is open only while a call is live (never while
  it rings, never on a call that answered itself), the screen shows its own
  picture and "Your camera is on" for that long, and anyone there can stop
  it. Sound and pictures go through your own server to the other end and are
  not recorded or kept.
- **Who's looking with the screen's own camera** (off until you turn it on
  for that screen): the screen compares small pictures with each other, on
  the screen, and sends your server one picture when something moves. Your
  server asks your own Frigate whose face it is. No picture is stored, on the
  screen, in Homeframe or in Frigate.
- **Camera stream** (off until you turn it on for that screen, under
  Security camera): the screen sends its camera's video to the address you
  set, your own go2rtc or recorder, in the mode you choose (always, or only
  while everyone is out). Facts:
  - The screen connects out to that address. Nothing on the screen listens
    for connections.
  - The video is **not encrypted** on your home network unless the address
    you set starts with `rtsps://` (go2rtc itself does not offer that). The
    tablet's stream is the same.
  - The sign-in is the user and password in the address you set. Your server
    keeps that address encrypted and shows it to admins masked. On the screen
    it is held in memory and in one file only the screen's own software can
    read, in memory-backed storage that is emptied at a restart and when the
    stream is turned off. It is never written to a log.
  - A green dot shows in the corner of the screen while the stream may have
    the camera open.
  - "Only while everyone is out" is decided by your server. A screen that
    stops hearing from the server stops streaming within 3 minutes.
  - Homeframe stores no video. What your recorder keeps is up to its settings.
- The screen's browser is allowed the microphone and camera only for your own
  Homeframe server's address.


## Looking inside a screen (admin only)

A Raspberry Pi or mini PC screen, from its Device page
([help](help/look-inside-a-screen.md)).

- **The device report** is made only when an admin asks. The screen leaves
  out its key, Wi-Fi names and passwords, your server's address, network and
  hardware addresses, its network name and account names; the server then
  replaces the names of your people, rooms and screens. The latest report per
  screen is kept in the server's memory only, until it restarts. It goes
  nowhere else unless you copy or download it.
- **Remote access (SSH)** is off unless an admin turns it on, for a set time.
  The server keeps neither the one-time password nor the public key. Who
  turned it on and off is written to the activity log.

## Household report (admin only, optional)

Off unless an admin turns it on (**Settings**, then **System**, then
**Household report**; [help](help/household-report.md)).

- While it is off, nothing is counted and nothing is kept.
- While it is on, your server keeps one small record a day, for 90 days: for
  each shared screen, how much of the day it was online, how many times it
  recovered by itself and whether its updates worked; and for each feature,
  roughly how often it was used that day. No names, no people, no times of
  day, nothing about what was played, said or shown, and no phone that is one
  person's own.
- It stays on your server. Homeframe never sends it anywhere. You can
  download it as a file; nothing happens to that file unless you share it.
- **Delete the report data** removes every day that was kept, at once.

## Special access

The apps may ask for Android's usage access (to know which app is in front, so
the panel never covers a system question), display over other apps (to come
back to the front), alarms and reminders, notifications, and battery
settings. Each is explained in the app before you are asked, and each is
optional.

## Children

The apps are made for adults setting up their own home. They are not directed
at children.

## Deleting your data

Everything the apps send is on your own server:

- **Remove a screen** in the Homeframe admin (Screens → the screen → Remove)
  to delete its records on the server.
- **Uninstall the app** (or clear its storage) to delete everything it kept on
  the device: the server address, its key, cached settings.
- Removing the Homeframe server, or its data folder, deletes the rest.

## Security

The apps keep their keys in app-private storage (the TV's encrypted with the
Android Keystore). Talking to your server over plain HTTP on your home network
is the default; set up HTTPS for your server to encrypt it
([HTTPS and a domain](help/https-and-domain.md)). Report a security problem
privately: [Security](security.md).

## Changes

Changes to this policy are made in the open, in this file, and dated above.

## Contact

Open an issue or a discussion on the project's GitHub repository.
