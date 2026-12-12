# The Homeframe app for iPhone and iPad

> **In development, not yet released.** There is no iPhone or iPad app to
> install yet: nothing is on the App Store or TestFlight. This page describes
> what is being built, for people who want to follow along or build it
> themselves from the source (`ios-app/`). Today an iPhone or iPad is a
> Homeframe screen through Safari: see [Add a screen](ADD-A-SCREEN.md).

One app for iPhone and iPad, made first of all for **the old device in a
drawer**: an iPhone 6s or SE, an iPad Air 2 or mini 4, anything that runs iOS
or iPadOS 15 or later. It does what the [Android app](TABLET-APP.md) does,
speaks the same protocol to the server, and the admin shows it beside every
other screen as an iPhone or an iPad.

## Two ways to use it

The first screen asks **How will you use this device?** It is the Android
app's question, with the same two answers. An iPhone is offered the first, an
iPad the second; either device can be either.

- **As my personal app.** Your own board, opened when you want it and closed
  like any app: the status bar stays, the phone locks when it always does,
  and nothing is dimmed or kept awake. Links that leave your house open in
  Safari. Away from home it reaches the house through its public address, if
  you have set one under **Settings → Network**.
- **As a screen for a room** (kiosk mode). Always on and full screen: the
  room's board, the status bar hidden, the device kept from locking, night
  dimming with the rest of the house, and a hidden exit behind a PIN. Right
  for a wall tablet, or an old phone on a nightstand or a kitchen shelf.

The board lays itself out for the screen it gets: a phone gets the phone
arrangement, in either use.

**Switching** never pairs again. In the app: **Settings → Use**. In the
admin: the screen's page. The server keeps which it is (`use`), so the admin
always shows the mode a device is in.

## Setting it up

1. Open the app and answer the first question.
2. It finds your Homeframe server on the network. If it cannot, type the
   address you open the admin at, or tap **Scan a code** and point the camera
   at the QR code on the admin's **Add a screen** page. The camera is used
   only while scanning.
3. It shows a code. In the admin, open **Screens → Add a screen**, choose the
   device under **Found on your network** or enter the code. For a personal
   app, also choose whose it is.

## Locking it to the board: Guided Access

**The app cannot lock an iPhone or iPad by itself.** iOS allows no app to do
that. A room's screen without Guided Access is always on and full screen, but
anyone can leave it with the Home button or a swipe. The lock is iOS's own:

1. In the device's Settings, open **Accessibility → Guided Access**, turn it
   on and set a passcode.
2. Open Homeframe, triple-click the side or top button (the Home button on
   older devices), and tap **Start**.
3. To leave, triple-click again and enter the passcode.

The app sees whether Guided Access is running, says so in its settings, and
reports it, so the screen's page in the admin shows **Guided Access on** or
**Guided Access off**. (Devices managed by an organization can use Single
App Mode instead; that is set up in the management tool, not in the app.)

## The settings

- **A screen for a room:** five taps in the top left corner within three
  seconds, then the screen's exit PIN. Set the PIN on the screen's **Device**
  page in the admin. With no PIN set there is no way in, exactly as on the
  Android app, and the app says so. A screen removed in the admin offers
  **Pair again** by itself.
- **A personal app:** the board's **⋮** menu → **App settings**.

There: the server it is paired to, a reload, the switch between the two uses,
the Guided Access steps, and **Unpair this device**.

## What it does as a screen for a room

- **Follows the house.** The server's brightness levels reach the screen, so
  it dims at night with the other screens, and rests on the faces the board
  draws.
- **Waits out an outage.** When the server cannot be reached it shows a clock
  and tries again by itself.
- **Reports in**: the app's version, the battery, whether it is charging, and
  whether Guided Access is on.

## Old devices

- **iOS and iPadOS 15.4 and later** show the full boards.
- **iOS and iPadOS 15.0 to 15.3** run the app, and their older web engine gets
  the [basic view](BASIC-FACE.md) (the time, the weather, the room's lights and
  scenes). Updating to 15.8 in **Settings → General → Software Update** gets
  the full boards; every device that runs 15.0 can.
- **iOS 12 to 14** (iPhone 5s and 6, iPad Air, iPad mini 2 and 3): the app
  does not install. These still work as a screen in Safari, on the basic
  view: [Add a screen](ADD-A-SCREEN.md).

## What an iPhone or iPad cannot do

- **Switch its screen off.** iOS gives no app that power. When the house asks
  for the screen off, the app shows black at the lowest brightness; a touch
  wakes it.
- **Be installed or updated by the server.** There is nothing like ADB: the
  app will come from the App Store.

## Not yet

Notifications for your messages while the app is closed, home-screen widgets
and Lock Screen controls, alarms that ring when the server is away, the voice
assistant, the device as a speaker or a camera, intercom calls, and the
admin's remote view. The Android app has these.
