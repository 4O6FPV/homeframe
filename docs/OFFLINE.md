# What keeps working offline

A screen in the house should behave like an appliance: when the Homeframe
server, Home Assistant or the Wi-Fi goes away, it keeps the time, rings its
alarms, says calmly that it is reconnecting, and catches up by itself when
things come back. This page says what each kind of screen does.

## When the Homeframe server is away

| | Wall screen in a browser | Raspberry Pi kiosk | Tablet app | TV app | E-ink display |
|---|---|---|---|---|---|
| **The page or picture** | The last board stays up, with its last values | The last board stays up. A Pi that starts while the server is away shows its own offline page instead of the browser's error page | The last board stays up. If the page itself cannot load, the app shows its offline face | The last home screen, from its own cache | The last picture stays on the glass (e-paper needs no power to hold it) |
| **What it says** | A quiet "Reconnecting…" after 5 seconds, "Reconnecting… · as of 2:04 PM" after 15 seconds; after 2 minutes the board dims and says "Offline since 2:04 PM" | The same as the browser; the offline page says "Reconnecting to Homeframe…" | The same as the browser; the offline face says "Reconnecting to Homeframe…" | "TV hub offline · settings may be out of date" after 15 seconds | Every picture carries its "Updated 7:40 AM" time |
| **The clock** | Keeps time | Keeps time, on the board or the offline page | Keeps time, on the board or the offline face | Keeps time | Shows the time it was drawn |
| **Alarms** | Ring at their time on a screen they belong to, from the last alarms the page heard (kept across a reload), and past two days from each alarm's rule | Ring on the board; the offline page rings them too, past two days from each alarm's rule | Ring natively even with the page or the server gone, for as long as the server stays away: weeks if need be (see below) | Not an alarm screen | Not an alarm screen |
| **Snooze and Dismiss** | Work at once; sent to the server, with the time they were pressed, when it is back | The same | The same | — | — |
| **Photos** | The current photo stays; new ones wait for the server | The same | The same | Photos it has shown before come from its cache | — |
| **When the server is back** | Reconnects by itself, takes the current board and state, sends the presses it kept, and loads the new code if the server was updated | The same; the offline page goes to the board as soon as the server answers | The same; it retries at once when the network comes back | Reconnects with backoff (2 to 15 seconds) | Takes a fresh picture at its next wake |

### How long an offline tablet keeps its alarms

For as long as it stays offline. The tablet app keeps two things from the
server: the exact rings of the next two days, and each alarm as you set it
(its time, its days, whether it is on, a skipped next ring, its sound and
volume). When the two days run out it works out the following rings itself, so
a weekday alarm still rings on weekdays three weeks into an outage, at the same
time by the clock on the wall after the clocks change, and after the tablet
restarts. A one-time alarm rings once, an alarm that is off stays silent, and a
skipped ring is skipped once.

What the tablet cannot know by itself:

- **Changes made while it was offline.** An alarm changed, added or deleted on
  another screen reaches the tablet when it reconnects; the server's alarms then
  replace what the tablet had planned, at once. Until then it rings the alarms
  as it last heard them.
- **Who is home.** "Skip when away" is decided by the server. For the first two
  days offline the tablet rings what the server last listed; after that it
  rings the alarm whether or not anyone is home, because an alarm that fails
  to ring is worse than one that rings in an empty room.
- **The time, if its own clock is wrong.** The tablet rings by its own clock.

A server that answers but cannot work out the alarms at that moment leaves
them out of its answer, and the tablet (and a Pi kiosk) keeps the alarms it
has. Only an answer that says there are none clears them.

This needs the tablet app and a server from the same release or later. With an
older server, or an older app, the tablet keeps the next two days of rings as
before.

A wall screen in a browser and a Pi kiosk's offline page work the same way
(#187): they ring a repeating alarm from its time and days in the house's time
zone after the two days run out, and each morning's ring needs its own Dismiss.
They need a server and, on a Pi, an agent from the same release or later; with
an older one they ring from the last alarms they heard, which cover about two
days.

## When Home Assistant is away (the server is up)

Every screen stays connected to Homeframe. Tiles keep their last values, and
after 20 seconds the screen says **Home Assistant isn't answering · as of
2:04 PM**.

At the same moment, everything that needs Home Assistant goes gray with a
dashed edge and the same words on it, **Home Assistant isn't answering**, so
you can see it will not work before you press it:

- **Tiles** for lights, blinds, thermostats, scenes, speakers, and anything
  else that is a device of Home Assistant's. A small tile says **Not
  answering**.
- **Sheets** that were open or that you open: a light's, a room's, the doors',
  a speaker's, Heating & cooling. The words are at the top; Back and Close
  still work.
- **The house menu:** Heating & cooling and Rooms go gray under one line that
  says why. The rest of the menu works.
- **Classic tiles and the buttons inside them**, and the car's sheet.
- **On a phone:** the Security, Rooms, Climate, Lights and car cards, and the
  player bar at the foot.

A screen reader hears each as unavailable, with the same words. Pressing
anything gray says "Home Assistant isn't answering" and does nothing else;
nothing spins.

The doors' pill does not go on saying **All secure**: nobody can know that
while Home Assistant is silent. It says **Doors unknown** until Home Assistant
is back, then the truth again. A classic doors tile says **Unknown** the same
way.

Some things stay usable because Homeframe does them itself: **Music** and
**Music mode** (Homeframe talks to the music server directly), **Sleep
sounds** and **Volume** (the tablet plays and sets them), and searching or
requesting in **Watch**. Watch says at its top that playing on a TV needs Home
Assistant.

What Homeframe serves itself is not grayed and keeps working: a page tile, a
camera Homeframe reads from Frigate, Homeframe's own calendars, lists and
weather, and alarms, the clock, messages, timers and photos.

A restart of Home Assistant that takes less than 20 seconds grays nothing.
When Home Assistant is back, everything returns to normal by itself, at once,
with no reload. The TV app says "Home Assistant offline · as of 2:04 PM". An
e-ink picture is drawn with the time, alerts and notes, and the line "Home
Assistant is not reachable".

## When the Wi-Fi is away

The same as the server being away, and:

- **Raspberry Pi:** a Wi-Fi keeper checks once a minute, reconnects, and turns
  the radio off and on after five minutes without a connection. Wi-Fi power
  saving is off.
- **Tablet app:** it notices the network coming back and reconnects at once,
  rather than waiting for its next retry. Retries back off to 10 seconds for
  the page and 30 seconds for the server's directives, with jitter.
- **TV app:** reconnects with backoff, and looks for the server again after
  two minutes away.

## When a screen itself gets stuck

| | What notices | What it does | Reported to the server as |
|---|---|---|---|
| **Raspberry Pi** | The agent checks the page answers and draws every few seconds; systemd watches the agent and the browser | Restarts the browser after 90 seconds without proof the page is alive; reboots after two restarts that did not help; after three reboots in two hours it goes into safe mode | `restarts` (kiosk, reboot, agent, Wi-Fi) and `last_restart`, shown under the screen's health in the admin |
| **Tablet app** | Android's renderer events and a painting check on every heartbeat | Replaces a crashed or hung page; reloads a page that stopped drawing for a minute, then replaces it; after a crash, brings the app back to the front | `restarts` (app, renderer, hang, frozen) and `last_restart`, plus `crashes` |
| **TV app** | Its crash handler | Restarts, and goes into safe mode after three crashes in ten minutes | `crashes` and `safe_mode` |

A restart is logged on the server as `screen_restarted_itself` and listed in
the screen's events.

## How it is tested

- The runtime's tests (`frontend/src/runtime/alarm-ring.test.js`) ring an
  alarm with the server away, after a reload, and send the Dismiss later.
- The outage checks (`scripts/uiqa-outage.sh`, [CI](CI.md)) stop the real
  server under a screen in Chromium, wait for an alarm to ring, start the
  server again and check the screen catches up, then do the same with Home
  Assistant.
- The tablet app's and the Pi agent's unit tests cover the watchdogs, the
  backoff and what is reported.
- The tablet app's unit tests (`AlarmRulesTest`) work out an offline tablet's
  rings from the alarms' rules for two months: weekly patterns, the clocks
  going forward and back, month and year ends, a skipped ring, an alarm that is
  off, a one-time alarm, and the server's alarms taking over on reconnect.
  The server's tests (`test_alarms_service.py`) cover what it sends.
- On a real screen, `python3 -m tools.uiqa.drill` cuts the network under a
  panel and judges what the glass said.
