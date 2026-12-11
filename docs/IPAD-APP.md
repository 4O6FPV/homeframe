# The Homeframe app for iPad

> **In development, not yet released.** There is no iPad app to install yet:
> nothing is on the App Store or TestFlight. This page describes what is being
> built, for people who want to follow along or build it themselves from the
> source (`ios-app/`). Today an iPad is a Homeframe screen through Safari: see
> [Add a screen](ADD-A-SCREEN.md).

An iPad app that makes an iPad a room's screen, as the
[tablet app](TABLET-APP.md) does for an Android tablet. It speaks the same
protocol to the server, so the admin shows the iPad beside every other screen,
with its battery and its app version.

## What the first version does

- **Pairs by code.** It finds your Homeframe server on the network (or takes
  its address), shows a code, and you adopt it under **Screens → Add a screen**
  in the admin, exactly as for the Android app.
- **Shows the room's board, full screen**, with no browser around it and the
  status bar hidden, and keeps the iPad from locking.
- **Follows the house.** The server's brightness levels reach the iPad's
  screen, so it dims at night with the other screens, and rests on the faces
  the board draws.
- **Waits out an outage.** When the server cannot be reached it shows a clock
  and tries again by itself.
- **Reports in**: the app's version, the battery and whether it is charging.

## What an iPad cannot do

- **Switch its screen off.** iPadOS gives no app that power. When the house
  asks for the screen off, the app shows black at the lowest brightness; a
  touch wakes it.
- **Be installed or updated by the server.** There is nothing like ADB: the
  app will come from the App Store.

## Keeping it on the board: Guided Access

The app does not lock the iPad to itself; iPadOS does that, with Guided
Access. In the iPad's Settings, open **Accessibility → Guided Access**, turn
it on and set a passcode. Then, with Homeframe open, triple-click the top
button (or the Home button) and choose **Start**. Triple-click again and
enter the passcode to leave.

## The settings

Five taps in the top left corner within three seconds open the app's
settings: the server it is paired to, a reload, and **Unpair this iPad**.
When the screen has an exit PIN (its **Device** page in the admin), the app
asks for it first.

## Not yet

Alarms that ring when the server is away, the voice assistant, the iPad as a
speaker or a camera, intercom calls, the admin's remote view, the app as
someone's own on an iPhone, and scanning the admin's QR code. The Android
tablet app has these; the iPad app starts as a screen.
