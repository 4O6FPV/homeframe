# Add a screen

All of these start in the admin under **Screens → Add a screen**. For a TV, see
[ADD-A-TV.md](ADD-A-TV.md).

**Boards.** A screen shows a board: its own, or its room's. The guided setup
gives every room a starter board when it reaches **First screen**; change one
under **Rooms & people → Rooms → Window**. A room added later gets one the same
way (open its **Window**, press **Create and publish**).

**Board templates.** Kitchen, Bedroom, Hallway, Kids' room and Guest room are
starting points on a room's **Window** page (and when pairing a screen into a
room that has no board yet). A template picks from what Home Assistant says
the room has — which kinds of tile lead (the kitchen's timer and music, the
bedroom's blinds and fan), which scenes, what the resting screen shows, the
kitchen's morning brief, a bedroom's earlier night — and never names an entity
of its own. The room's name suggests one ("Guest bedroom" → Guest room); the
starter boards use that suggestion. Everything stays editable afterwards.

## By its code (any screen with a browser — the quickest)

Section: **Enter the code on the screen**, at the top of **Add a screen**.

1. On the new screen, open `http://<your-server>:8080/pair` in its browser (a
   Raspberry Pi's kiosk, a tablet's browser, Fully Kiosk, a laptop). It shows
   a code like `ACD-3FG`. It has no letters that look alike, works for ten
   minutes, and the page fetches a new one by itself when it runs out.
2. In the admin, type the code and press **Find the screen**. It says what is
   waiting (a browser, the tablet app, the TV app), what it calls itself, and
   its address.
3. Choose **A new screen** — a name, its room, and its board (empty: the
   room's; a room without one gets one from the template you pick) — or
   **Replace a screen**, which gives that screen a new key (whatever showed it
   before stops). Press **Pair**.

Nothing to type, usually: a browser, the Homeframe app or the TV app showing a
code is listed at the top of **Found on your network** within a couple of
seconds, as a card with its code ("Homeframe app on moto g play - 2024 · code
XKN-KF6 · **Set it up**"). Set it up opens this section with the code filled
in; check the device shows the same code. A Raspberry Pi is listed under
**Waiting to be set up** instead, without its code, which you read off its
screen. Someone's own app is named after its person once you choose them:
"Sam's phone", or "Sam's tablet".

**The app can't find the server?** Announcements (mDNS) stay on the network
they are made on, so a phone on another Wi-Fi network or VLAN than the server
hears nothing. The Homeframe app then tries the server it was last paired to,
`homeframe.local`, `homeframe`, and `homeframe.<your network's domain>` (from
DHCP), all on port 8080. Failing that it says so, and offers two ways in: type
the address you open the admin at, or tap **Scan a code** and scan the QR code
under **Scan with the Homeframe app** on Add a screen. That code holds this
server's address and a one-time invite (ten minutes, one use); the device that
scanned it shows up beside the code, ready to set up. The app asks for the
camera only when Scan a code is tapped, uses it only while scanning, and never
once it is set up.

**No app on the phone yet?** **Download the app** on Add a screen is a link
and a QR code to the Homeframe app this server holds (`/app/homeframe.apk`,
the tablet build uploaded in the tablet guide). Scan it with the phone's
camera and install the file. It needs no sign-in on the house's own network
(the trusted networks, as for a pairing code) and a signed-in account from
outside it. Someone's personal app then keeps itself up to date from the
server (docs/TABLET-APP.md, "Updates without ADB").

The screen opens its board straight away. Its key never appears on either
screen, in an address or in a log: the server hands it to the waiting screen
over the screen's own connection. A code works once; wrong codes are limited
(ten per person in ten minutes, thirty for the whole server), and a screen
can ask for ten codes in ten minutes. A screen on the internet side of a
reverse proxy (outside **Settings → Network & sign-in**'s trusted networks, when those are
set) cannot ask for one.

## A small ESP32 touchscreen (a room remote)

Section: **Small touchscreen**, among the devices on **Add a screen**. A cheap
ESP32 touch panel (the Guition ESP32-S3-4848S040, the Sunton ESP32-8048S043C, the
2.8" ESP32-2432S028R, the M5Stack Tab5)
shows the time, the weather, the alert of the moment and the room's main
controls. Pick the board and its room; Homeframe writes the ESPHome config and
you install it from ESPHome. It is new and not yet run on real hardware:
[ESP32-SCREENS.md](ESP32-SCREENS.md) has the steps, the boards and their
sources.

## A Frame (photos only, nothing to touch)

An old monitor, a TV in art mode, a lobby or office display: a **Frame** shows
the house's photos full screen with an optional quiet corner (the time, date,
weather, next event and a caption), and nothing to press: no buttons, no
cursor. It is added like any other screen:

- by its code: open `/pair` in the display's browser, type the code under
  **Enter the code on the screen**, and under **What it shows** choose
  **A Frame** (no board is needed);
- a Raspberry Pi from the image or the Pi guide below, then **Frame → Make
  this screen a Frame** on its page. A Pi that already starts a desktop at boot
  can be made **a Homeframe screen only** in the guide's check step: its
  desktop is turned off at boot (kept; `sudo hadash-restore-desktop` on the Pi
  puts it back) and Homeframe's own kiosk runs, as on a new Pi.

Its photos, transition, shape, corner, night, dim and presence are set on its
page; [Frames](help/frames.md) explains each.

**Why a setting on the screen, not a board.** A Frame's settings are about the
device (which photos, which corner, when it dims), and it has nothing to press,
so they live on the screen (`Panel.frame`, `models/frame.py`). Every Frame
loads one built-in board, `frame`, whose single `frame` widget the server fills
from that screen's settings when it connects (`core/frames.py`); it is not
listed under Boards and cannot be assigned. Pairing, the agent, the picture
library, night and presence are the ones every screen uses.

Its controls are one automation action, `frame` (scope `screens`: next,
previous, pause, resume, album; [AUTOMATION-API.md](AUTOMATION-API.md)), which
Home Assistant's Frame entities call through `/api/integration/v1/frame`; the
admin's Frame page uses `/api/panels/{id}/frame/...`.

## Found on your network

Section: **Found on your network**. The server lists Android TVs and Google
TVs, Cast devices with a screen (not speakers), Android devices with Wireless
debugging (or ADB on port 5555) on, tablets running Fully Kiosk, computers that
take SSH and are named like a screen (a freshly flashed Pi), and ESPHome
displays. Each row says what it probably is, how it was found, and has one
button into the guide that sets it up — **Set up as a TV**, **Set up as a
tablet** (with the debugging address filled in), **Set up as a wall screen**
(the Pi guide, from finding it). Screens and TVs this server already has are
marked as set up. E-ink displays are listed with no guide yet.

Above them, at once (the server's own list, not the look across the network):
the Homeframe app, the TV app or a browser showing a pairing code, each with
its code and **Set it up** (see "By its code" above). A phone on another
network never answers a knock or an announcement, so this is how it is listed.

It finds them two ways at once, and a device found both ways is one row:

- **Announced** — devices announcing themselves (mDNS). Announcements stay on
  the network they are made on: only devices on the server's own network are
  heard, and only when the server can hear that network at all (see below).
- **Answered a knock** — the server tries a plain TCP connection to the ports
  that say "this is a screen": Cast (8008/8009, then asks the device its name),
  Android TV Remote (6466/6467), ADB (5555), SSH (22), ESPHome (6053, then its
  web page for its name) and Fully Kiosk (2323). Nothing is sent to those ports
  and nothing is changed. It knocks on the server's own network, the network
  around every address a screen or TV of this server was last seen at, and the
  networks under **Settings → Network & sign-in → Networks to look for screens on**:
  private networks only (10.x, 172.16–31.x, 192.168.x), each a /22 or smaller,
  up to four. Never anything public.

So a server on one network (say 192.0.2.0/24) with its screens on another
(198.51.100.0/24, a separate VLAN reached through the router) still finds
them: the note above the list says announcements don't cross networks and
which networks were looked on directly. Add the screens' network under Settings →
Network & sign-in the first time; after that the screens' own addresses keep it on the
list.

What a knock cannot tell: Wireless debugging (Android 11+) listens on a random
port, which is not scanned — a Google TV is recognized by its Cast and remote
ports instead, and the tablet guide finds the debugging port itself. A computer
that takes SSH is listed only when its DNS name looks like a screen (or it is
already one of this server's), since many networks give no names at all.

The list is kept for a minute; **Scan again** looks now (a few times a minute
at most, one scan at a time). A scan of a /24 takes about five seconds.

Hearing announcements needs the server on the host's network, as the standard
`docker-compose.yml` and the Home Assistant add-on run it: a container on
Docker's own (bridge) network cannot hear devices announce themselves, and the
section says so — the knocking still works from there, on the screens'
networks. Pairing by code and typing an address work either way.

A server that must stay bridged (behind a reverse proxy on its own Docker
network, say) can still list them: run the announce service
(`python -m homeframe.announce`) on the host's network, give both containers
the same `HOMEFRAME_SCAN_SOCKET` path in a folder they both mount, and the
announce service answers the server's scans on that Unix socket. Nothing new
listens on the network.

### For app developers: the pairing protocol

What the Pi agent's first boot, the tablet app's first screen and the TV
app's first run use (the `/pair` page is its browser client,
`backend/homeframe/pages/pair.js`). All are `POST` with a JSON body; nothing
secret is ever in a URL.

- `POST /api/pair/start` `{"kind": "agent" | "tablet" | "tv" | "browser", "label": "<model>"}`
  → `{"pair_id", "secret", "code", "expires_in", "invited"}`. Show `code`; keep `secret`
  in memory only. 429 with `Retry-After` when asked too often, 403 from
  outside the trusted networks. The Homeframe app adds `"use"` (`room` or
  `personal`), `"form"` (`phone` or `tablet`), `"platform"` (`ios` from the
  [iPhone and iPad app](IPAD-APP.md); left out, or a word the server does not know, is
  the Android app) and, after scanning the admin's
  QR code (`<server>/pair?invite=<token>`), `"invite": "<token>"`: used once,
  it marks the device for the admin's page that showed the code, and lets a
  start through from outside the trusted networks. An unknown, used or
  expired invite is ignored (`"invited": false`).
- `POST /api/pair/wait` `{"pair_id", "secret"}` — held up to 25 s. Answers
  `{"status": "waiting"}` (ask again), `{"status": "expired"}` (start again),
  or once, `{"status": "paired", …}`:
  - `agent`, `tablet`: `"panel_id"`, `"token"` (the panel's device key, sent
    as `X-Panel-Token`) and `"discovery_secret"` (the proof a server found on
    the network must give, core/discovery.py);
  - `tv`: `"tv_id"`, `"room"`, `"token"` (the TV's device key on the TV port);
  - `browser`: no key in the body — it arrives as the panel cookie, with
    `"next": "/panel"`.
- `POST /api/pair/cancel` `{"pair_id", "secret"}` when the app gives up.

**A screen with no server key yet (the Homeframe images)** adds a setup key
(backend `panels/setupkey.py`, agent `setup.py`; one shared test vector):
`start` carries `"setup": {"nonce", "url", "src", "commit"}`. `url` is the
address it dialed, `src` is its own IPv4 address on that route, and
`commit` = HMAC(d, "commit\0" url "\0" src), where d = scrypt(setup key,
"homeframe-setup-v1\0" nonce, N=2^15, r=8). The 8-character setup key is
shown on the screen and never sent. Adopt asks for it, and asks the admin to
confirm when the start came from an address other than `src`. The `paired`
answer then has `"update_key"`, `"pin_tag"` = HMAC(d, "pin\0" raw-key url) and
`"sealed"` (the token and the discovery secret, encrypted and MACed under d)
in place of the plain token. The screen keeps the adoption and pins the key
only when both check out.

**How that screen finds the server, and why none of it is trusted.** It
listens for the server's `_homeframe._tcp` announcement; for a *relayed* one,
made on its own network by a screen that is already adopted (agent `relay.py`)
or by Home Assistant (the integration's `relay.py`), which carries `relay=1`
and the server's address in `url=`; it asks DNS for `homeframe`,
`homeframe.<search domain>` and `homeframe.local`; and it takes a typed
address ("Type the address instead", there from the first moment). Relays are
on by default (Settings → System → Wall screens → **Help new screens
find Homeframe**).

Every one of these yields a *candidate address* and nothing else. mDNS has no
authentication, so anybody on the network could always announce a server;
a relayed announcement gives them no more than that, and skips no check:

- only an `http`/`https` URL with a plain host, an optional port and path is
  read from `url=` (no credentials, query or fragment; never this machine's
  own loopback or link-local address, never a number dressed as a name), and
  a relay record without one is dropped rather than read as the announcer's
  own address;
- each candidate must answer `/healthz` before it is offered or used;
- the screen then starts the setup-key exchange above with it. A false
  server can show a code, and can even "adopt" the screen in its own admin,
  but it was never told the setup key on the screen, so it cannot make
  `pin_tag` or `sealed`: the screen keeps nothing it sent, forgets it, does
  not pick it again, and asks. **Not this Homeframe** on the screen does the
  same by hand;
- a relaying screen announces only the server it is adopted by and has just
  talked to with its own key, never something it heard announced, so relays
  do not chain; it stops when its server stops answering or its pairing is
  revoked.

An adopted screen whose server moved follows the same candidates, and there
the discovery secret decides (`GET /api/agent/identity`, a proof bound to the
address dialed); root's update helper asks for a signature by the pinned
update key. Neither takes a relay's word either.

The tablet app and the TV app speak it on their first screen: a TV or tablet
nobody has set up looks for the server on the network (`_homeframe._tcp`, then
`_hadash._tcp`), or takes a typed address, and shows a code (`kind: "tablet"`
or `"tv"`). A TV's `paired` answer also carries `"hub_url"` (empty: the paired
host on the announced `tv_port`), `"ha_url"`, `"ha_token"` and
`"discovery_secret"`: everything the ADB deploy hands it. The tablet then asks,
one by one and each with what it is for, for the camera, the microphone and
the special access the ADB guide grants. What protects the TV's Home Assistant token and the discovery secret in
that answer: the server hands it over only after an admin adopted the code,
only to the holder of the start's `secret` (32 random bytes the app keeps in
memory; a wrong one gets `expired` and changes nothing), and only once. The
setup-key sealing above is not used: it needs a key the screen was made with
(an image's), and an app from a store has none. So, as with the ADB deploy
over network ADB, the answer crosses the home network in plain HTTP unless
the server has HTTPS: someone already listening on that network could read
it, and could equally read the TV's own later requests to Home Assistant,
which carry the same token. Give the server HTTPS
([HTTPS and a domain](help/https-and-domain.md)) where that matters. The ADB guides still work and are the
only way to the extras that need ADB (device owner on a tablet, the remote's
volume keys in other apps on a TV). The Pi agent is set up by the Pi guide. A screen waiting with a
code may also announce `_homeframe-screen._tcp` so it appears under **Found
on your network**.

## A Raspberry Pi wall screen (recommended)

Section: **Add a wall screen (Raspberry Pi)**. A step-by-step guide; about
twenty minutes, mostly waiting, and you never need a keyboard on the Pi.

1. **What you need** — a Pi 4 or 5 (a Pi 3 works, with lighter visuals), an
   HDMI screen or touchscreen, the Pi's own power supply, a 16 GB+ microSD card
   from a known brand, and a computer with Raspberry Pi Imager.
2. **Prepare the card** — pick the room; the guide suggests a name for the Pi
   (for example `kitchen-screen`). In Raspberry Pi Imager choose
   *Raspberry Pi OS Lite (64-bit)*, and under *Edit settings* set that hostname,
   a username and password, your Wi-Fi, your time zone, and on *Services* tick
   *Enable SSH* with password authentication.
3. **Plug it in and switch it on** — the guide looks for the Pi by name. If it
   does not find it, type the Pi's IP address (your router's list of devices
   shows it).
4. **Sign in to the Pi** — the username and password from Imager, once. The
   server leaves its own key on the Pi and never needs the password again; the
   password is not stored.
5. **Check the Pi** — model, screen and touch, read without changing anything.
   You choose which way up the screen hangs.
6. **Which room, and what it shows** — the room, the **Board** (pick the one
   you made if the room has none yet) and a name.
7. **Install** — the server installs the kiosk and the screen agent, makes it
   start at boot, and restarts a new Pi once.
8. **Check the screen** — the guide waits for the Pi to report in and shows a
   picture of what is on its screen. Press **Yes, it is working**.

It resumes if you leave the page, and running it again on a Pi that is already
set up is safe. The same guide is behind a screen's **Install agent** /
**Reinstall agent** action in the Screens list.

More detail, troubleshooting and the manual (terminal) way:
[PI-SETUP.md](PI-SETUP.md).

## An Android tablet with the Homeframe app (recommended)

Section: **Add an Android tablet (Homeframe app, recommended)**, above the Fully one. The
Homeframe tablet app replaces Fully Kiosk: no license, nothing typed on the
tablet, and the server installs and updates it
([TABLET-APP.md](TABLET-APP.md)). The app needs Android 9 or newer; this
guide pairs over Wireless debugging, so it needs Android 11 or newer. On
Android 9 or 10, install the app by hand and pair it with the code it shows
(as on a [Fire tablet](TABLET-APP.md#fire-tablets)). About ten
minutes with the tablet in your hand; the guide resumes if you leave the page.

1. **Name the tablet** — an **Id**, a **Name** and its room.
2. **What you need** — the tablet on a network the server can reach (the same
   one, or another the router passes between), plugged in.
3. **Turn on Wireless debugging** — *Settings → About tablet*, tap *Build
   number* seven times; then *Settings → System → Developer options →
   Wireless debugging*.
4. **Pair** — type the *IP address & Port* the Wireless debugging screen
   shows, then press *Pair device with pairing code* and type the address and
   the six-digit code from that box. The guide checks it can reach the tablet.
5. **Install** — the newest tablet app on the server. A release image carries
   one; otherwise upload the `.apk` in this step (it is kept apart from the TV
   app's builds).
6. **Connect the app to this server** — the server hands the app its own
   address, the screen's key and the discovery secret over the same
   connection, and waits for the app's first report. The key is never shown.
7. **Make it the home screen** — and grant what it needs on a wall (writing
   settings, drawing over other apps, the battery-optimization exemption, the
   camera); the server also stops Android forgetting it after seven days.
8. **Lock it down (optional)** — make the app the *device owner*: no status
   bar, no way out without the panel's admin PIN, and self-updates. Android
   only allows this on a tablet with no accounts and one user; the guide
   checks first and says what to remove (or reset the tablet). Without it the
   app is still the home screen and comes back whenever something else opens.
9. **Check the screen** — a picture of what the tablet shows.

On the screen's **Screen & history**: battery, charging, temperature, battery
health, lockdown and the app version; **Update app** (now), **Update when
idle** (once nobody has touched it for five minutes and its screen is
resting), **Reinstall** (the guide again), the **Exit PIN** behind the app's
hidden exit (five taps in a corner; the tablet gets it with its next check-in,
and it is never shown again here), and **battery care**: a Home
Assistant switch for the charger's smart plug (for example
`switch.tablet_charger`) and the band to keep the charge in — the plug goes
off at the top (80% by default) and on at the bottom (40%). The **Tablet
battery** alert says when a tablet is hot (45 °C or more), not charging for ten
minutes while its plug is on, or reports poor battery health.

**Security camera** (off by default) sends the tablet's front camera to your
go2rtc server as a live H.264 stream over RTSP, even with the screen off;
nothing is recorded on the tablet. Give it go2rtc's RTSP address and a stream
name, for example `rtsp://192.0.2.10:8554/hall_tablet` (a user and password
may go in it; the address is shown masked from then on), then add that stream
to Frigate as a camera to detect, record and recognize faces. By default it
runs only while the tablet is plugged in, and it stops at 42 °C until the
tablet has cooled; the screen's facts say whether it is streaming and, if not,
why.

### Switching a Fully tablet to the app

On a Fully tablet's row menu (or its **Screen & history**), **Switch to the
Homeframe app** runs the same guide on the same screen: its id, room, board and
screen settings stay. When the app first reports, the screen stops being
driven through Fully. Fully stays installed with its password kept.

To go back: on the screen's **Screen & history**, **Switch back to Fully**. The
server gives the screen a new key and points Fully at it (the app stops
working), and on the tablet you choose Fully as the home app again
(*Settings → Apps → Default apps → Home app*).

## A screen that already runs a kiosk app

**Screens → Add a screen → Another screen app** adopts a tablet or Pi that runs
FreeKiosk, Kiosk Satellite, Panel Assistant, TouchKio, WallPanel or Fully
Kiosk, without reinstalling it. What was found on the MQTT broker and in Home Assistant is
listed first, with **Adopt**; any other is chosen by app and topic. **Test**
asks the app how it is, then **Add screen** sends the app the screen's own
page, which pairs it. What each app cannot do is listed before it is added.
[ADOPT-KIOSKS.md](ADOPT-KIOSKS.md) is the design, and each app has a help
article ([FreeKiosk](help/freekiosk.md), [Kiosk Satellite](help/kiosk-satellite.md),
[Panel Assistant](help/panel-assistant.md),
[TouchKio](help/touchkio.md), [WallPanel](help/wallpanel.md)).

To move such a screen to the Homeframe app, pair the app onto it with
**Replace a screen**: it keeps its room, board and schedule.

## A device you already own

**Screens → Add a screen → A device you already own** is a guide for wall
panels (Sonoff NSPanel Pro, Shelly Wall Display), Frameo-class photo frames
and e-readers. Choose the device: it says how the device is added (the tablet
app over ADB from Android 9, a browser otherwise, a TRMNL client on an
e-reader), what it cannot do, the steps, and where each was read, before
anything is started. Then it hands over to one of the flows on this page.
Nobody has run any of these devices yet; [ADOPT-DEVICES.md](ADOPT-DEVICES.md)
says what is known, with its sources.

A wall panel's own relay and buttons are linked on the screen's page
(**Device → Its own controls**) as the Home Assistant entities its integration
made; the room's board then offers them as tiles.

## An Android tablet with Fully Kiosk Browser (compatibility)

For a tablet that already runs Fully Kiosk (it needs Fully's Plus license),
or one the Homeframe app does not suit. Everything works the same from the
admin; a tablet can move between Fully and the app either way.

Section: **Add a Fully Kiosk tablet (compatibility)**. On the tablet, install Fully Kiosk
Browser and turn on its *Remote Administration* with a password. Then in the
admin give the tablet an **Id** and **Name**, its **Address** (the tablet's IP;
port 2323 unless you changed it) and the **Remote admin password**. Press
**Test connection**, then **Add device**. The server points the tablet at its
board and turns its screen on and off from then on.

## Who's looking (any screen, with Frigate)

A screen can greet whoever is in front of it. It needs Frigate's face
recognition, a Frigate camera that sees the screen's viewer (a tablet's own
stream, or a room camera facing a wall panel), and MQTT set up under
**Settings → Connections** on the broker Frigate publishes to.

1. On the screen's **Screen & history**, under **Who's looking**: turn it on,
   type the Frigate camera's name, and press **Save**. **Min score** (0.85) is
   how sure Frigate must be; **Greet again after** (10 minutes) is how often
   one person is greeted at this screen.
2. Under **Rooms & people → People**, check each person's **Face name in
   Frigate**: empty means their Home Assistant name (`person.alex` is matched
   as `alex`). **Their calendar** is what their greeting reads; empty, it
   reads the screen's calendars.

A recognized household member wakes the screen and gets a small card, "Hello
Alex", with their next event today or tomorrow, a family note that starts with
their name ("Alex: …"), or else the weather. For ten minutes they are the
screen's viewer: board presence rules for that person apply, and Home
Assistant shows them in `sensor.<screen>_viewer`. At night nothing wakes and
no card is shown; the viewer is still recorded. Frigate's topic prefix is
assumed to be `frigate` (`frigate_prefix` on the MQTT connection if yours
differs).

## Any browser (by hand)

Pairing by code (above) does the same without a URL to copy. Section: **Add a browser screen**. Give it an **Id** and a **Name** and press
**Add screen**. The **kiosk URL** is shown **once** — press **Copy URL** and
open it on the device, full screen. It contains the screen's key; if you lose
it, issue a **New token** from the screen's menu in the Screens list.

Then, in the **Screens** list, choose its room and what it shows.

## Phones

Phones are people, not screens. Under **Rooms & people → Accounts** (or the
guided setup's **People** step) give someone a sign-in; they scan the invite on
their phone and choose their own password.

Or install the Homeframe app on their phone and choose **As my personal app**
on its first screen: it pairs by a code like any screen, to the person rather
than a room, and adds notifications for messages to them, a widget and a
quick-settings tile ([The app on your phone](help/phone-app.md)). Everything
below applies to it too.

### A home board and an away board

Each person has two picks on their row: a **Home board** and an **Away
board**. Their phone shows the away board while *their own* person in Home
Assistant is away, and the home board otherwise. It is per person: if one of
you leaves, only that phone changes; if you are both out, each of you sees your
own away board. Leave the away board unset to use the home board everywhere.

- **Unknown is home.** If Home Assistant is down or the person shows
  `unknown`/`unavailable`, the phone keeps the home board rather than guessing
  that you have left.
- **It switches live.** An open phone moves within a few seconds of the person
  changing. A person flapping at the edge of a geofence moves the phone at
  most once per settled state (a short debounce and a per-phone cooldown).
- **It never takes a sheet away from you.** If a sheet is open (a camera, the
  lights, a thermostat) when you leave, the phone says *"You've left home —
  your away board opens when you close this"* and waits; it moves when the
  sheet closes, or not at all if you came back first. After a move, one line
  says why (*"You're away — this is your away board"*). On a phone the move is
  one cross-fade.
- **A phone that was in a pocket** asks again when it comes back after five
  minutes, so it opens on the right board rather than jumping after a moment.
- The away board is a board like any other: build it under **Boards**,
  publish it, then pick it. Its own presence rules (if any) still apply.
  **Boards → Who sees what** shows which of the two each person gets right now
  and why.

### What a phone shows

A phone does not draw the wall face (no clock, weather or calendar: the phone
has its own). It is a page that scrolls: the status (all secure or what needs
you, who is home, the person's own lines such as a leave-by time), then what
fits where its person is. The board's window says which with a `phone` key:

- `"phone": {"context": "home"}` (the default): rooms with their lights and
  scenes, heating and cooling, the board's other tiles (timers, blinds,
  music), cameras, the car if the board has one.
- `"phone": {"context": "away"}`: the doors and the garage with their own
  buttons (Lock is one tap; Unlock and the garage still ask twice), cameras,
  heating, lights left on, the car.
- `"cameras": [...]` inside it orders the camera cards (the first is large);
  `"sections": [...]` reorders or trims the page; `"phone": false` keeps the
  wall face.

Whenever music plays, a bar at the foot of the page has the art, play/pause
and next; tapping it opens music mode (rooms and volumes, up next, search,
playlists). Everything else (calendar, weather, shopping, people) is under ⋮.

Keep any security controls on an away board read-only unless the product
already gates them (a lock still asks to confirm, a PIN where one is set): an
away board is the one most likely to be opened in a hurry, in a pocket, on
mobile data.
