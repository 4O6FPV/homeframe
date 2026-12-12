---
hide:
  - navigation
---

# Homeframe

**The family's screens for your home: wall panels, tablets, TVs, phones and
e-ink, run from Home Assistant or on their own. Self-hosted, free and open
source.**

Homeframe turns Raspberry Pi touchscreens, old tablets, phones, Android TVs
and e-ink displays into calm screens for your house. Each one shows the room
it is in (lights, blinds, music, cameras), the family's day (calendar, chores,
meals), photos when nobody is using it, and a really dark screen at night. One
small server drives them all, and you set everything up from a web page. No
subscription, no account, no YAML.

![Five screens of one made-up house: the living room TV in music mode, the kitchen wall with the morning's weather and calendar, the bedside clock, a phone, and the hall's e-ink board](media/hero.png)

<p class="hf-demo-cta">
  <a class="md-button md-button--primary hf-demo-button" href="demo/">Try the live demo</a>
</p>

[Get started](help/getting-started.md){ .md-button }
[Run the demo yourself](DEMO.md){ .md-button }
[Install the server](INSTALL.md){ .md-button }

The live demo runs in your browser: the real wall, tablet, phone and TV
screens and the admin, on a made-up family's house. Nothing to install, and
nothing you do leaves your browser. Or go straight to a moment:
<a href="demo/?device=wall&amp;room=kitchen&amp;time=day&amp;event=doorbell">ring the doorbell</a> ·
<a href="demo/?device=tablet&amp;room=kitchen&amp;time=day&amp;event=music">music in every room</a> ·
<a href="demo/?device=bedside&amp;room=bedroom&amp;time=night">the bedside at night</a> ·
<a href="demo/?device=tv&amp;time=evening">the TV</a> ·
<a href="demo/?device=setup&amp;setup=pair">add a screen</a>

## If you run Home Assistant

Home Assistant stays in charge of your house. Homeframe shows it, lets the
family use it, and looks after the screens; it never needs anything written in
Home Assistant's YAML.

A dashboard is a page. Homeframe knows every screen, which room it is in, who
lives in the house and where they are. So some things happen with **no
automation to write**:

| | |
| --- | --- |
| ![The doorbell rings: the front door's camera on the kitchen's screen](media/moment-doorbell.webp) | **The doorbell rings.** The door's camera comes up on every screen that is awake, picture-in-picture on the TVs, and on the phones of whoever is out. A sleeping room stays quiet. |
| ![Dinner's ready: one tap, and the screen says who heard](media/moment-dinner.webp) | **Dinner's ready.** One tap on any screen reaches each person at home where they are, and clears everywhere once they have seen it. |
| ![Day, evening and night on a wall screen](media/day-night.webp) | **Night.** Each screen follows the sun, its room and its own night: calm by day, really dark at night, awake when you walk up. |

More of these: [What Homeframe does on its own](MOMENTS.md).

## No Home Assistant? A family calendar screen you host

Homeframe runs without Home Assistant, as a free, self-hosted family calendar
and photo display: your calendars with a color per person, the weather,
photos, lists, chores, notes, countdowns and a morning brief, on a tablet, TV
or screen you already own. No subscription and no account.
<a href="demo/?device=wall&amp;time=day&amp;ha=0">See that board in the live demo</a>, then read
[A self-hosted alternative to Skylight or Hearth](guides/skylight-hearth-alternative.md)
and [Without Home Assistant](STANDALONE.md).

## Why Homeframe

- **One system for every screen.** Walls, tablets, phones, TVs and e-ink share
  the same rooms, people, themes and alerts, set up from one admin page.
- **Your TV joins the house.** A TV home screen with your lights, cameras that
  pop up when someone is at the door, and whole-home music on the remote.
- **A family hub with no subscription.** Calendar, chores and rewards, meals,
  photos and a morning brief, on hardware you own, beside your smart home.
- **It knows who is where.** Cameras, alerts, the morning brief and music reach
  the room people are in, and stay quiet at night.
- **Screens that behave like appliances.** Dark at night, awake when you come
  close, updated when nobody is looking, and still keeping the time when the
  server is away ([What keeps working offline](OFFLINE.md)).
- **Start with what you have.** A tablet already running a kiosk app is
  adopted as it is ([Adopting screens](ADOPT-KIOSKS.md)).

Not sure it is for you? [How Homeframe is different](COMPARE.md) says what
you get, and when a dashboard in a kiosk browser, a finished family calendar
display or a smart display is the better choice.

## See it

| | |
| --- | --- |
| ![Jamie's chores checked off on the kitchen wall: the points and the goal count up](media/chores.webp) | ![The family calendar on the kitchen wall: the coming days as a list, then the month](media/calendar.webp) |
| **Chores**: checked off on the wall, with points toward a goal | **The family calendar**: your own calendars, with dinner and trash day |
| ![The TV app: music mode, the weather and the playlists](media/tv.webp) | ![Every screen in the house, and how each is doing](images/device-health.png) |
| **On the TV**: music mode, the weather and the playlists | **Every screen's health on one page** |
| ![Music mode on a kitchen tablet](media/music.webp) | ![Beside the bed: a deep red clock that stays dark](media/bedside.webp) |
| **Music mode**: one queue in any set of rooms | **Beside the bed**: the next alarm, the lights, and deep red at night |
| ![Closing the blinds from a phone](media/phone.webp) | ![The hall's board on an e-ink panel](media/eink.webp) |
| **On a phone**: the same house in your pocket | **E-ink**: the day at a glance, drawn by the server |
| ![The same wall in five of the eleven themes](media/themes.webp) | ![Adding a screen: it shows a code, you type it in the admin](media/setup.webp) |
| **Eleven themes**, for the house, a room or one screen | **Adding a screen is a code**: the screen shows it, you type it |

<video controls playsinline preload="metadata" poster="media/homeframe-promo.png" width="100%">
  <source src="media/homeframe-promo.mp4" type="video/mp4">
  <a href="media/homeframe-promo.mp4">A day in the house (MP4, 70 seconds, with narration)</a>
</video>

Everything here shows the demo house. The loops are filmed by a script, never
by hand (`tools/media/record.py`); the TV pictures are the TV app's store
screenshots.

## Where to go next

| I want to… | Read |
| --- | --- |
| Install Homeframe and add my first screen | [Getting started](help/getting-started.md) |
| See how it differs from a dashboard, a kiosk app or a family calendar display | [How Homeframe is different](COMPARE.md) |
| Find answers to common questions: Skylight alternatives, old tablets, managing wall panels | [Guides](guides/index.md) |
| See what I need for the features I want | [Install paths](INSTALL-PATHS.md) · [Choosing your features](help/choosing-your-features.md) |
| Run it as a Home Assistant add-on, or use the integration (HACS) | [Home Assistant and Homeframe](HOME-ASSISTANT.md) |
| Pick hardware | [Hardware guide](help/hardware-guide.md) · [Tested hardware](HARDWARE.md) |
| Fix something | [Troubleshooting](troubleshooting.md) |
| Report a security problem | [Security](security.md) |
| Help build it | [Contributing](contributing.md) · [Architecture](ARCHITECTURE.md) |

Homeframe is open source: see the [license](../LICENSE).
