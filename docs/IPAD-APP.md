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
   The address can be an IP address or a hostname, over plain HTTP (App
   Transport Security allows any address for this app and its widgets).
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
- **Rings its alarms**, and **holds intercom calls**, with its camera if the
  household wants: the two sections below.
- **Plays sleep sounds** through the night.
- **Is a voice satellite and a media player** for Home Assistant, and **can
  be looked at from the admin**: the sections after those.

Someone's personal app does neither by itself, as on Android: there the board
rings and calls the way it does in any browser, while it is open.

## Alarms on a screen for a room

An alarm set for the screen rings on its board, as
on every screen. The app adds what the Android app adds: its own copy of the
next rings, so an alarm still rings when the board cannot ring it.

- **With the app in front** (a room's screen always is, and Guided Access
  keeps it there): at the alarm's time the board rings it. If the server
  cannot be reached, or the board stays silent for eight seconds, the app
  rings it itself: its own screen with the time, the alarm's words, **Snooze**
  and **Dismiss**, and a sound that rises from quiet. A press made while the
  server is away is kept and sent when it is back; a snooze rings again on
  the device either way. An alarm answered on another screen stops here too.
- **Longer than two days without the server:** the app works the next rings
  out from each alarm's days and time, in the house's time zone, for as long
  as the server stays away.
- **With the app not in front** (someone pressed Home, on a device without
  Guided Access): iOS runs no timer for an app it has put aside. Each ring
  ahead also waits as a notification, so iOS shows the alarm and plays a
  sound **once, for up to 30 seconds**. It does not ring on, it is silent
  when the device is muted or a Focus hides it, and it needs the
  notification permission, which iOS asks for when the screen first has an
  alarm. Opening the app rings the alarm properly. **For an alarm you rely
  on, keep the screen in Guided Access.**
- **An app that was closed** (swiped away, or the device restarted and the
  app not opened): only the notifications are left.
- **Snooze and Dismiss on the notification.** Press and hold the alarm's
  notification (or pull it down) for the two buttons. The press is sent to
  the server without opening the app, and kept for later when the server is
  away; a snooze waits as a notification of its own.
- **The sound.** The app plays the alarm's own sound from the server. With
  the server away it plays its own copy of the 22 sounds that come with
  Homeframe (AAC copies in the app, all CC0); a sound you uploaded yourself
  has no copy in the app, and falls back to two beeps a second. The
  notification plays the alarm's own sound too (its first 29 seconds; iOS
  allows no more): the server's file when iOS can read it, else the app's
  copy, else the beeps. (The board's ring is the board's business and is not
  changed by this.) Heard by nobody yet: the simulator only showed the
  notification carrying the sound file.
- **How loud.** It rings with the ring/silent switch on silent, at up to the
  alarm's volume as a share of the device's own volume. An app cannot turn
  the device's volume up: set it once, with the buttons.

## Intercom on a screen for a room

A room's screen with the microphone allowed is an [intercom](INTERCOM.md) end
like an Android tablet: it can be called, by room or with everyone, and can
call from its board's menu. The board shows the call; the app does the sound,
with iOS's echo cancellation, through the speaker.

- **The microphone.** iOS asks for it once, when the app first runs as a
  room's screen. Refused, the screen is not offered as somebody to call, and
  has no Intercom entry. Change it in the device's **Settings → Homeframe**.
- **A message to a room's voice speaker** is recorded in the app (up to 20
  seconds) and sent, and the spoken reply is read out.
- **The camera in a call.** Turn on **Show this device’s camera in calls**
  on the device's page in the admin, as for a tablet. Then, while a call is
  live (never while it rings, and never on a call that answered itself), the
  other end sees the front camera: about eight small pictures a second,
  upright, not mirrored. The board shows the device's own picture and "Your
  camera is on", and **Stop camera** there stops it. iOS asks for the camera
  the first time a call needs it; refused, the call is sound only and the
  board says why, naming the iPhone's or the iPad's Settings (the app tells
  the page which it is). Only while the app is open in front: iOS gives the camera
  to no app that is not. Nothing is kept.
- **Not yet:** an own level for a call's sound (the device's volume buttons
  set it).

**What has been proven where.** All of this ran in the iOS simulator against
a demo server (iOS 26.2 and 16.0): the alarms end to end, a call ringing,
connecting and ending. The simulator has no camera: the camera in a call ran
there with a drawn test picture in place of the camera (a debug build's
`-hf.debug.fakeCamera YES`), so the socket, the pictures reaching the other
end and the board's "Your camera is on" are proven, and the real camera
(opening it, which way up its pictures are) is not. No real iPhone or iPad has run it yet, so the sound
itself is unproven: how the alarm sounds and rises, a notification's sound,
the microphone and the echo cancellation in a call (the simulator's host has
no microphone, so the app only listened), and the behavior under a real
Guided Access session.

## Sleep sounds on a screen for a room

Rain, a fan, the sea: started from the board's bedside face or the admin, as
on every screen, and played by the app itself, as the Android app does, so
a reload of the board does not stop the rain at 2 a.m.

- **The same sounds and the same timer.** The sound, its level and its timer
  are the server's; the app fades it out over the last seconds of the timer,
  and over two minutes before an alarm on the same screen. A stop fades out
  over six seconds rather than cutting off.
- **With the screen locked, or the app put aside.** iOS lets an app that is
  playing go on playing: the sound goes on with the device locked, and with
  the ring/silent switch on silent. A phone call or a FaceTime call
  interrupts it; it goes on after.
- **The sounds that come with Homeframe** are in the app as AAC copies (the
  server's are Ogg, which iOS does not play; all CC0). A sound you uploaded
  yourself is fetched from the server once: an MP3, AAC or WAV plays, an Ogg
  does not.
- **The voice assistant** turns it down while it listens and speaks.
- **How loud.** At the sleep sound's own level, as a share of the device's
  volume. The app cannot turn the device's volume up.

Nobody has heard it yet: the simulator ran it with its sound turned off.

## Voice on a screen for a room

Turn it on under **Screens → the iPhone or iPad → Voice assistant**. The app
is then the same kind of device the Android tablet app is: Home Assistant
finds it on the network as an ESPHome device, you add it there once, and it
gets an Assist satellite. Announcements, timers, follow-up questions and the
words on the board ("Listening…", what was heard, the answer) work as on the
tablet. A Kid or Guest screen is held to what its profile allows by the same
rule as a tablet.

What is different on iOS, plainly:

- **It listens for the wake word, on the device, only while the app is in
  front.** The wake words are the tablet's: Okay Nabu, Hey Jarvis, Hey
  Mycroft and Alexa, the same models and the same detector (microWakeWord),
  up to two at once, chosen in the admin or in Home Assistant's wake word
  select. The **wake word sensitivity** beside them is the tablet's
  (Standard is each model's own cutoff; Less, More and Most work from it
  with the Pi's satellite's math), and the app takes a change at once,
  without starting again. Nothing of what it hears leaves the device until
  the wake word. The models run on a queue of their own, never on the main
  thread, so the board stays smooth while it listens. A tap on the microphone button in the bottom corner starts
  a run too, and a second tap stops it.
- **Only while the app is in front.** iOS closes an app's network listener
  and microphone when it is put aside, and **iOS allows no wake word in the
  background or with the screen locked**: an app cannot listen from behind
  another app or the lock screen (only Siri can). Home Assistant shows the
  satellite as unavailable until the app is open again. Keep the screen in
  Guided Access. The first time Home Assistant connects, iOS asks for the
  microphone if nobody has answered yet.
- **The microphone is open while it listens for the wake word**, so iOS
  shows its orange dot whenever the app is in front and Home Assistant is
  connected. Turn `switch.<name>_mute_microphone` on to close it.
- **It does not listen for the wake word while the app plays something of
  its own** (Music Assistant's music, the media player, a sleep sound):
  iOS's voice processing would turn that sound down. A tap still works,
  and the wake word comes back when the sound stops (within a second).
- **Proven in the simulator only.** Unit tests feed recorded speech (a
  synthesized "Okay Nabu" and "Hey Jarvis", other speech, silence) through
  the detector on iOS 16.0 and 26.2: the wake word wakes it once, other
  speech and silence never do, even at "most". The model runner matches
  TensorFlow Lite's reference numbers to the bit. No real iPhone or iPad
  has heard a person say it yet, so how well it hears across a room, and
  its battery and heat over a day, are not known.
- **An alarm or an intercom call wins.** While either has the device, the
  button answers "busy".
- **Not someone's own app.** A personal app is never a satellite.
- **The tablet's two switches**, with the same names:
  `switch.<name>_mute_microphone` (on: the microphone stays closed; a tap on
  the button says it is muted, and a follow-up question or an announcement
  that wants an answer opens nothing) and `switch.<name>_enable_wake_sound`
  (off: a run listens at once, without the "go ahead" sound). Both are kept
  on the device and the report's `muted` follows the first. Unit-tested in the
  simulator (iOS 16.0 and 26.2) only; no real Home Assistant has switched them.

### The media player

Home Assistant also gets a media player on the same device, as with the
Android tablet: **play** a link (a song, a radio stream's MP3 or AAC, a
spoken message from `tts.speak`), **pause**, **resume**, **stop**,
**volume** and **mute**, and Home Assistant sees which it is doing (playing,
paused, announcing, idle).

What is different on iOS, plainly:

- **Its volume is the app's own.** iOS lets no app read or set the device's
  volume. Home Assistant's slider and mute set how loud the app plays, as a
  share of the device's own volume, which only the device's buttons change.
  The level is kept, and also applies to the assistant's replies and
  announcements (as the tablet's media volume does); the alarms, a call and
  the sleep sound keep their own levels.
- **Only while the app is in front**, as the satellite: put aside, what it
  plays stops and Home Assistant sees the device go.
- **A call or a ringing alarm stops it**, and it starts nothing while either
  has the sound. The voice assistant turns it down while it listens and
  speaks.
- **Formats:** MP3, AAC, WAV and FLAC. A long song is fine, up to about
  32 MB of file.
- **For music in sync with the house's other speakers**, use the Music
  Assistant speaker below (Sendspin): this media player keeps no time with
  the others.

Run against the client library Home Assistant uses, in the simulator with
its sound off: nobody has heard it, and no real Home Assistant has used it.
- **Replies start at once.** A spoken reply starts playing while it is still
  downloading; a format that cannot be played in pieces plays when the whole
  file is in.

**Not yet proven on a real device.** This was built on a Mac without a
microphone: the protocol was run against the library Home Assistant itself
uses to talk to ESPHome devices, in the iOS simulator, with a generated tone
as the voice. Nobody has spoken to it, heard a reply from its speaker, or
added it to a real Home Assistant yet.

## A Music Assistant speaker on a screen for a room

As the Android tablet: Music Assistant plays on the iPhone or iPad in sync
with the house's other speakers, over Music Assistant's own protocol,
Sendspin. Off until an admin turns it on: **Screens → the device → Audio →
Speaker → Use as a speaker** (the same setting, route and fields as a
tablet's: `tablet_speaker`, served as `speaker` with the screen's name as
the player's). The device shows up in Music Assistant under the screen's
name, and the Speaker section says what it is doing (looking for Music
Assistant, connected, playing), from the app's report.

- **The same player as the tablet's** (`Speaker/`, a line-for-line port of
  the tablet's `speaker/`): it dials the Sendspin server (the address set, else
  the Music Assistant connection's host on port 8927, else the first
  `_sendspin-server._tcp` found on the network) and keeps dialing, 2 s to
  60 s apart; the Noise `KKpsk2` handshake (`25519_AESGCM_SHA256`, all from
  Apple's CryptoKit); unpaired access, so Music Assistant plays to it at once
  as a guest; the pairing-PSK method offered and a pairing kept (keys in the
  keychain); one format, PCM 48 kHz 16-bit stereo; the spec's clock filter;
  volume, mute and the output delay from the server, kept across restarts.
- **In sync:** an `AVAudioEngine` source node asks for each block at the
  server time it will be heard (the render's host time plus the hardware's
  output latency), with the tablet's corrections: a frame dropped or
  repeated per block for a small error, a jump for a large one.
- **Sharing the sound**, as the tablet: the music goes to 20% while the
  voice assistant listens or speaks, while Home Assistant plays on the media
  player, and for a few seconds when the page chimes (the server's
  `speaker_duck`); it goes silent during an intercom call or an alarm; the
  sleep sound plays over it. It keeps its place on the timeline throughout.
- **Its volume is Music Assistant's, under the device's own.** iOS lets no
  app set the device's volume: the device's buttons do.

What iOS allows, plainly:

- **Playing goes on with the screen locked or the app put aside** (the app
  declares background audio), until the music stops. Then iOS suspends the
  app within seconds, the connection drops, and Music Assistant no longer
  lists the device until the app is open again (it reconnects at once when it
  is). A screen for a room is normally kept in front, so this matters only to
  a device somebody uses for other things. The app does not play silence to
  stay awake: Apple does not allow it.
- **No Home Assistant media player of its own.** The tablet runs its ESPHome
  media player whenever it is a speaker; the iOS app has one only while its
  voice assistant is on (above), and only while the app is in front.
- **Looking on the network** (no address set and no Music Assistant
  connection) uses Bonjour and the local network permission iOS asks for
  once.

**What has been proven where.** In the iOS simulator (iPad, iOS 26.2), paired
to a demo Homeframe server, against a Sendspin server built from Music
Assistant's own library (aiosendspin 13.1, in a container, streaming a
tone): turned on in the admin, the app connected, was approved as a guest,
played 41 seconds within half a millisecond of the server's clock with no
underrun, followed the server's volume and mute, reported playing then
connected, kept dialing while the server was away and came back with its
volume kept, and stopped when turned off. The simulator's sound was off.
Not proven: a real Music Assistant, sync against other speakers by ear,
Bonjour discovery, any real iPhone or iPad (the output latency there), and
the background behavior.

## The admin's remote view

**Screens → the iPhone or iPad → Refresh screen** shows what a room's screen
shows, and a click on that picture presses the board there, as for a Pi
screen. Admins only, and each look and tap is in the audit log, as for every
screen.

- **The screen says so.** Each time, a red notice on the device reads "This
  screen is being viewed from the Homeframe admin", from just before the
  picture is taken until ten seconds after the last look or tap. The notice
  is in the picture.
- **Only the app's own board.** iOS lets an app capture itself and nothing
  else: never another app, the Home Screen or a notification. With the app
  not in front nothing is taken and nothing is sent.
- **A tap presses the board's page only**: not the app's own buttons, its
  settings or the keyboard. On a screen that is black, ringing or waiting
  for the server it only wakes the screen.
- **Not someone's own app.** A personal app cannot be looked at or tapped.
## What it does as a personal app

Everything here is **built and run in the iOS simulator only**. None of it
has run on a real iPhone or iPad yet: that needs a signed build.

### Notifications

When someone sends you a message in Homeframe and it comes to your phone
([Messages](MESSAGES.md)), the app shows it as a notification with a **Got
it** button. A tap opens your board and marks the message seen everywhere;
**Got it** does the same without opening anything.

Right after pairing the app asks whether it may notify, in its own words,
before iOS asks. **Settings → Notifications** in the app has the switch, and
says so when notifications are off in the device's own Settings.

**How fast a message arrives.** The app asks your own server: when you open
it, every minute while it is open, and in the background when iOS lets it
(Background App Refresh). iOS decides when that is: often within the hour for
an app you use daily, rarely for one you do not, and never when Background
App Refresh or Low Power Mode says no. So a message can take a while to reach
a closed app. For one that arrives at once, use the Home Assistant app or
ntfy for that person ([Messages](MESSAGES.md), "Notifications on their
phone"), exactly as with the Android app; a tap on those opens the Homeframe
app too.

**Push through Apple (not ready).** The instant path on iOS is Apple Push
Notification service (APNs). The app and the server both have it written: the
app gives the server its device token (`POST /api/agent/personal/push`), and
a server that has an APNs key sends each message once, with its words, and
takes it off the phone when it is seen elsewhere. It is **off and unproven**:
there is no Apple signing and no APNs key yet, so no notification has ever
gone through Apple. To try it with your own Apple Developer account:

1. Build the app with `Config/HomeframePush.entitlements`
   (`ios-app/Config/Local.xcconfig.example`).
2. Make an APNs key (developer.apple.com, Keys) and give the server its
   `.p8` file, its key id and your team id: `HOMEFRAME_APNS_KEY_FILE`,
   `HOMEFRAME_APNS_KEY_ID`, `HOMEFRAME_APNS_TEAM_ID`, and
   `HOMEFRAME_APNS_TOPIC` when your bundle id is not `app.homeframe.ios`.
3. Add the `h2` package to the server (`pip install 'httpx[http2]'`): Apple
   takes HTTP/2 only, and the server's image does not include it yet.

A message's words then pass through Apple's servers on the way to the phone.

### The household inbox

When something shared to the household inbox (as on the [tablet app](TABLET-APP.md)) proposes
things for you to decide, the phone says so once: "3 things from the school
flyer". A tap opens the inbox in the app at that item, where each proposal is
approved, changed then approved (name, day, time, place, calendar or list,
"only once" for one that repeats) or rejected. The server says what you may
approve: on a Kid's phone an event says to ask an adult. It also opens from
the app's settings, **Household inbox**. The notification follows the
**Notifications** switch, and comes again only when the item proposes more.

### Quick add

The plus in the corner of the board adds an event, a task, a list item or a
meal in two taps: today, the next half hour, your own calendar, the list you
used last. It offers only what your profile may add. With no connection it
waits in the app (listed in the settings) and is added once, when the server
answers again; if the server then refuses it, a notification says so.
`homeframe://quick` (or `/event`, `/task`, `/todo`, `/meal`) opens it from a
Shortcut.

Not yet: Share to Homeframe (the share sheet), which needs an extension of
its own and a signed build to share its key.

Run in the iOS simulator on iOS 16.0 and 26.2 against a demo server: the
inbox's notification, the tap into the inbox, an approval; a list item from
quick add. Not on a real device.

### Widgets

Four, the Android app's own, with the same data from your server:

| Widget | Home Screen | Lock Screen (iOS 16 and later) |
| --- | --- | --- |
| **Next event**: your next event today, from your own calendars | small | rectangular, and the line beside the date |
| **Your chores**: your chores today, then **Up for grabs** and **Pets** (#136) | medium, large | a circle with how many are left |
| **Household**: who's home, anything open, your next event | medium | rectangular |
| **Messages**: your latest messages from the last week, seen or not | medium (two), large (three) | rectangular, the newest |

On the messages widget a message not seen yet is bold; a tap on it opens your
board and marks it seen everywhere, as its notification does. Any other tap
opens the app.

On iOS 17 and later a chore is ticked on the widget itself; on iOS 15 and 16
a tap opens the app. A widget asks your server by itself (iOS decides how
often; about every twenty minutes at best) and shows what it last knew when
the server cannot be reached. On a device that is a screen for a room, or not
set up, it says **Open Homeframe to set up**.

Under your chores (#136), **Up for grabs** lists chores for anyone and those
of someone away: on iOS 17 and later a tap claims one (`kind: "claim"`), and
it shows at once as yours, ticked, with its points on the chart. **Pets**
shows when each pet was last fed and by whom; a tap on one not fed for this
meal marks it fed by you (`kind: "fed"`). A pet already fed can't be tapped
there: feeding twice or taking it back is the board's. Same poll fields as
Android (`grabs`, `pets`), same queue. Checked in an iPhone 16 Pro simulator
(iOS 26.2) against the demo: placed, a chore claimed (the chart gave Sam its 4
points) and a pet fed ("Fed 12:21 PM · Sam"). Unit tests pass on iOS 26.2 and
16.0. Not on a real device, not on iPad, and no widget placed on iOS 16.

A tick made with no connection shows at once and waits in the app group; it
is sent once when the server answers again (by the app or the widget). It
loses, and is dropped, when the chore has moved on since: ticked elsewhere,
a later tick of the same chore, or another day.

**iOS 16:** the extension draws every size, the Lock Screen's included (iOS
16.0 simulator logs), but the simulator's widget gallery is empty for every
app on 16.0, Apple's own too, and its Lock Screen cannot be customized, so no
widget was placed there. Placed and used on iOS 26.2 only; the Lock Screen
widgets are unproven until a real device.

### A button in Control Center (iOS 18 and later)

The Android app's quick-settings tile. Add the **Homeframe scene** control to
Control Center or the Lock Screen, or give it to the Action button, and choose
what it runs under **Settings → Control Center button** in the app: one scene
or script (for example Goodnight). The server runs it and refuses anything
that locks, opens the garage or sets the alarm.

A second control, **Homeframe Quick add** (the Android app's Quick add tile),
opens Quick add over your board (`homeframe://quick`). Its intent
(`OpenQuickAddIntent`, `Shared/QuickAddIntent.swift`) is built into both the
app and the widgets, because iOS runs a control's intent in the app; the app
opens the link itself (a bare `OpenURLIntent` did nothing in the simulator).

**What was checked for the messages widget and Quick add (#241):** in an iOS
26.2 simulator (iPhone 16) paired as a person's own app with a demo server,
the Messages widget was placed on the Home Screen (medium) and showed two
messages, the new one bold with its sender, time and **Urgent**; a tap on the
new row opened the board, the server marked it seen, and the row was no longer
bold. The Quick add control was added to Control Center and pressed with the
app closed: Quick add opened. Not checked: the large size, the Lock Screen
widget and control, the Action button, iOS 16 to 17 (the 16.0 simulator's
gallery is empty), and any real device.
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

- **Set the device's volume.** No app can, for Home Assistant or for an
  alarm: the device's buttons do.
- **Switch its screen off.** iOS gives no app that power. When the house asks
  for the screen off, the app shows black at the lowest brightness; a touch
  wakes it.
- **Be installed or updated by the server.** There is nothing like ADB: the
  app will come from the App Store.

## Not yet

Share to Homeframe, the "stop" word (the tablet stops a ringing timer or a
reply when it hears "stop"; here a tap does), and a Home Assistant media
player for a speaker whose voice assistant is off. The Android app has these.

## For developers: build and tests

`ios-app/scripts/test.sh` builds the app for the iOS simulator and runs its
unit tests on a Mac (no signing, Xcode 16 or later); GitHub runs the same
script on a macOS runner whenever `ios-app/` changes. The tests cover the
app's logic against a fake server, in the simulator only; nothing here is
proven on a real iPhone or iPad. See [ios-app/README.md](../ios-app/README.md).

The same project holds a first version of an app for Apple TV, also
unreleased. It shares this app's pairing and networking code
(`ios-app/Common`), and the script builds and tests it too when the Mac has
an Apple TV simulator. See [The Homeframe app for Apple TV](APPLE-TV.md).
