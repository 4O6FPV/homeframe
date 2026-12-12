# How Homeframe is different

Homeframe is not a better dashboard, a better kiosk app or a better wall
calendar. It is the piece that joins them: one system that knows every screen
in the house, which room each is in, who lives there and where they are. Most
of what follows comes from that one fact.

This page says what you get, and where something else is the better choice.
The other products and projects here are good at what they do, and several of
them work together with Homeframe.

*What this page says about other products was checked against their own
documentation on December 12, 2026. Products change: follow the links for
today's facts, and [tell us](contributing.md) if something here is out of
date. There are no prices here on purpose.*

## What you get

**1. Things that happen across screens, with nothing to write.**
The doorbell brings the door's camera to every screen that is awake, to the
TVs as picture-in-picture, and to the phones of whoever is out, and leaves a
sleeping room alone. "Dinner's ready" reaches each person at home where they
are and clears everywhere once seen. You can build this in Home Assistant with
automations, and many people have; here it is on from the start
([What Homeframe does on its own](MOMENTS.md)).

**2. One place to set up and look after every kind of screen.**
A Raspberry Pi wall screen, an Android tablet, a phone, an Android TV and an
e-ink panel share the same rooms, people, themes and permissions, and show up
on one health page. The server installs and updates its own tablet and TV
apps: updates are signed, go to one screen first, and go back by themselves if
one goes wrong ([Screen updates](help/screen-updates.md)).

**3. The family's week and the smart home on the same screen.**
Calendar, chores and rewards, lists, notes, photos and a morning brief sit
next to the room's lights and cameras, on hardware you own, with no
subscription and no account.

**4. The TV as a screen of the house.**
On Android TV and Google TV, Homeframe is the home screen: the day, who is
home, the room's lights, music, what is new to watch, and the camera when
someone is at the door ([Add a TV](ADD-A-TV.md)).

**5. Screens that behave like appliances.**
Really dark at night, awake when you walk up, and they keep the time and ring
their alarms when the server or the Wi-Fi is away
([What keeps working offline](OFFLINE.md)).

## Find yourself here

### "I have Home Assistant dashboards on a wall tablet with a kiosk app"

*What you have is good, and you can keep it.*

| Today | With Homeframe |
| --- | --- |
| A dashboard you build or adjust for each room | Each room's board is made from its Home Assistant area; you pick a template and arrange the tiles |
| Each tablet set up in its own app's settings | The tablet shows a code, you type it in the admin; settings are per room or per screen, in one place |
| Another tool for the Pi, the TV and e-ink | The same system for all of them |
| Popups for the doorbell and alerts, built by you | On from the start, in the rooms that are awake |
| A look at each tablet when something seems off | One health page; screens reconnect and update themselves |

**Keep your kiosk app if you like it.** Homeframe adopts screens that already
run [Fully Kiosk Browser](https://www.fully-kiosk.com/),
[WallPanel](https://github.com/TheTimeWalker/wallpanel-android),
[TouchKio](https://github.com/leukipp/touchkio),
[FreeKiosk](https://github.com/RushB-fr/freekiosk),
[Kiosk Satellite](https://github.com/jxlarrea/kiosk-satellite) or
[Panel Assistant](https://github.com/panel-assistant/android), and drives them
through each app's own interface. What Homeframe can do through each differs,
and [Adopting screens](ADOPT-KIOSKS.md) says so app by app.

**Where Home Assistant's dashboards and a kiosk app are the better choice:**

- **You want to design the page.** Home Assistant's
  [sections view](https://www.home-assistant.io/dashboards/sections/) lets you
  place any card for any entity on a grid, and Home Assistant takes custom
  cards from its community. Homeframe arranges a room's tiles in rows (you can reorder,
  size, pin and hide them); it is not a dashboard builder and has no custom
  tiles yet.
- **You have one tablet and a dashboard you are happy with.** Homeframe pays
  off with the second screen.
- **You want nothing extra to run.** Home Assistant makes its default
  dashboard by itself, and its Companion app has a
  [kiosk mode on iPhone and iPad](https://companion.home-assistant.io/docs/integrations/ios-kiosk-mode)
  and can be the
  [home screen of an Android device](https://companion.home-assistant.io/docs/integrations/android-home-app-launcher).
- **The tablet is mainly a dashboard and a voice satellite.** Kiosk Satellite
  and Panel Assistant show your Home Assistant dashboards and can act as an
  Assist voice satellite. Homeframe can make a tablet a voice assistant too,
  as one opt-in feature among many, but it shows its own boards, not your
  dashboards.
- **You manage many identical tablets for work.** Fully Kiosk Browser has its
  own cloud for organizing and configuring devices from anywhere. Homeframe
  is made for one home.

### "We're thinking about a family calendar for the kitchen wall"

*Skylight and Hearth make finished family calendar displays: a screen, a
phone app and a company behind them. They do that job well.*

**What Homeframe gives you:** the family calendar with a color per person
(Google, Microsoft 365, iCloud and other CalDAV calendars), chores, routines
and rewards with kids' profiles, lists, notes, countdowns, photos when nobody
is using the screen, a morning brief, and flyers or emails turned into
proposed events that a person approves. It runs on screens you already own
and a server in your home, with no membership and no account. If you also run
Home Assistant, the same screen controls the house.

**Where a finished calendar display is the better choice:**

- **You want it working the day it arrives.** You buy the display, plug it in
  and sign in. Homeframe is installed and set up by you.
- **You want a company to ask for help.** Homeframe is open source and
  supported by its community.
- **Someone needs an iPhone app.** Both have apps for iPhone and Android.
  Homeframe has an Android app; on an iPhone it runs in the browser.
- **You have no always-on computer at home.** Homeframe needs one: a
  Raspberry Pi, a mini PC, a NAS or the machine that runs Home Assistant.
- **You want meal planning built in.** Both offer it. Homeframe's meal plan
  and recipes need [Mealie](https://mealie.io/), a separate self-hosted app.
- **You want flyers read with no setup.** Homeframe's inbox needs an AI
  service you provide.

Both are sold as a display, with a paid plan or membership for some of their
features; their help centers say which
([Skylight](https://skylight.zendesk.com/hc/en-us/articles/57326775089691-Calendar-Plus),
[Hearth](https://hearth.zendesk.com/hc/en-us/articles/34947668035859)).
More on this choice:
[A self-hosted alternative to Skylight or Hearth](guides/skylight-hearth-alternative.md).

### "I want my TV to show the door camera"

A notification overlay puts a message, and with some apps a camera snapshot,
over what you are watching. Home Assistant's own
[Notifications for Android TV](https://www.home-assistant.io/integrations/nfandroidtv/)
integration is one, and for many homes that is enough. Homeframe goes
further and becomes the TV's home screen: the house's controls, the camera
arriving by itself, music for the whole home on the remote, and rows of what
is new to watch. Your usual Google TV home stays installed, and **Restore
Google home** brings it back.

**Where something else is the better choice:**

- **You only want a notification now and then.** An overlay is less to
  install, and it leaves your TV's home screen as it is.
- **Your TV box is an Apple TV, or a Fire TV that is older or runs Vega
  OS.** Homeframe's TV app needs Android TV or Google TV. A Fire TV on Fire
  OS 8 or later runs it too, installed by hand and not yet tested by us on
  real Fire hardware, as an app you open: it cannot be the Fire TV's home
  screen ([Fire TV](ADD-A-TV.md#fire-tv)).

### "We have a smart display in the kitchen"

A smart display such as an Echo Show or a Nest Hub is a finished product:
nothing to build and nothing to host. Homeframe is for when you want the
screen to be yours: it runs in your home, shows no ads, uses your own photos
and cameras, shares its rooms and people with every other screen, and takes
its voice from Home Assistant if you want voice at all. If the smart display
does what you need, there is no reason to replace it.

### "I don't have Home Assistant"

Homeframe runs without it, as a self-hosted family calendar, weather and photo
display ([Without Home Assistant](STANDALONE.md)). It is a smaller product
that way: no lights, locks, sensors, alerts or presence. Other open-source
family boards are built for exactly this case and may be simpler to run;
[Competitors](COMPETITORS.md) lists them with their licenses.

### "I want a Raspberry Pi screen I can build on"

[MagicMirror²](https://github.com/MagicMirrorOrg/MagicMirror) describes itself
as an open source modular smart mirror platform, and it is a good choice if
writing or collecting modules is the fun part. Homeframe is the opposite
trade: no modules to write, a fixed set of tiles, and the screen looked after
for you. For an e-ink panel, [TRMNL](https://docs.trmnl.com/go/diy/byos) runs
on its own service or on a server of yours; Homeframe can be that server
([E-ink](E-INK.md)).

## Where Homeframe is behind

- **Young.** Version 0.x, one main developer, run daily in one household.
  Features marked beta have not yet run for weeks on real devices.
- **No free-form layout.** Tiles sit in rows, not anywhere on the page.
- **No plugin system or custom tiles yet.**
- **No iPhone or iPad app yet;** it is in development, and the browser works.
- **English only** (US and British), plus Arabic on the screens. Other
  languages need translators ([Translating](TRANSLATING.md)).
- **Apple TV** is not supported yet. **Amazon Fire TV and Fire tablets** on
  Fire OS 8 or later run the Android apps, installed by hand for now and not
  yet tested by us on real Fire hardware; Fire OS 7 and older and Vega OS
  sticks are not supported ([Fire TV](ADD-A-TV.md#fire-tv)).
- **You run a server.**

## What we won't claim

Homeframe does not replace Home Assistant, its dashboards, Plex, Immich,
Music Assistant or Frigate: it puts them on your screens. It is not the
deepest tool for any single job on this page. It is the one that does them
together.

The long version, project by project with licenses, activity and a feature
matrix, is the dated reference page [Competitors](COMPETITORS.md). If you
maintain one of the projects named here and something is wrong, please
[open an issue](contributing.md): we will fix it.
