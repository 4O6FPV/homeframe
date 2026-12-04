# Homeframe roadmap

## The position

**The integration point for every screen in the house.**

Homeframe knows who is in which room, which screen they are near, what they
may do, and what every device is doing. With that, it makes Home Assistant,
Music Assistant, Immich, Plex and your calendars work as one household system,
on walls, tablets, phones, TVs and e-ink displays, set up and repaired from one
place.

We win on the combination, not the feature count. Home Assistant stays in
charge of the house; Homeframe shows it, lets the whole family use it, and
looks after the screens.

## Signature moments

The things only an integrated system does. Each one should just happen, with
no automations to write.

- **The doorbell rings.** The TV shows the camera, the kitchen chimes, your
  phone gets it if you're away, and the kids' room stays quiet at bedtime.
  *Today:* camera popups reach the occupied rooms and the TVs, stay quiet at
  night, and reach phones through the Home Assistant app. *Next:* answer from
  any screen, with two-way talk ([#135](https://github.com/homeframe/homeframe/issues/135)).
- **"Dinner's ready."** It reaches each person in the room they're in, or their
  phone, and clears everywhere once seen. *Today:* this works, from the admin,
  by voice or from Home Assistant ([Messages](MESSAGES.md)).
- **Morning.** Your bedroom screen wakes with your day, the kitchen shows
  everyone's, and the lights follow you downstairs. *Today:* the morning brief
  shows in the room each person is in. *Next:* lights and music that follow
  you from room to room.
- **A guest arrives.** The guest room's lights and the Wi-Fi card are ready,
  and they expire on their own. *Today:* a guest board without an account.
  *Next:* temporary grants that end by themselves ([#126](https://github.com/homeframe/homeframe/issues/126)) and a Wi-Fi card.

## Principles

### Product

- **The family-facing surfaces are at least as good as the single-purpose
  products.** The calendar, the phone and the first board a family sees have
  to stand next to the apps people pay for.
- **Reliability is the integration promise.** A system that ties everything
  together must not be the thing that breaks: screens recover on their own,
  keep working offline, show the health of every integration, and are checked
  against new Home Assistant releases before they ship.

### Meaningful parity

Parity means the things a family or a Home Assistant user would notice missing
in the first week: the calendar views they expect, chores and rewards, meals
to groceries, photo-frame basics, the tablet as a speaker, push to phones, and
changing a board's layout easily. We match those. Nothing beyond that until
the signature moments are polished. Where the community's asks stand, one by
one, is in [the parity checklist](ROADMAP-PARITY.md).

### Open source, local-first

Homeframe is, and will stay, free to self-host and fully open source
(Apache-2.0). It runs in your home, never depends on a Homeframe cloud account,
sends no telemetry, and talks only to the services you add. It is extensible
without a subscription, and works with commercial services (Google or
Microsoft calendars, Plex, a commercial camera through Home Assistant) without
lock-in: your whole setup is in a backup file. If we ever offer optional paid
services, such as support or hosted management, they will never gate the core
household experience.

### How we build

- **Nothing about a particular home is in the code.** Names, rooms, entities,
  calendars and photos are settings.
- **No YAML, no SSH, no app store.** Every device is added from the admin with
  a guide that checks each step; the server installs and updates its own apps.
- **Every feature is optional and says what it needs.** One screen and (for
  the full product) Home Assistant are the only requirements.

## Two markets, one intersection

Homeframe sits where two kinds of product are starting to meet:

- **Smart-home display infrastructure:** a home's controls on its screens.
  Home Assistant's own dashboards, Kiosk Satellite, Fully Kiosk, Magic Frame,
  Home Screens and WallMode are examples.
- **Family operating systems:** a family's week on a shared screen. Skylight,
  Hearth, Beacon, FamilyOS, OpenSkyLight, Prism and Familienhub are examples.

Each of these does its part well. Our aim is to own the intersection, where
the combination is worth more than either half. The risk we watch for is being
a decent family dashboard and a decent smart-home dashboard, but the best at
neither. How we compare, kept up to date:
[a living comparison](https://github.com/homeframe/homeframe/blob/main/docs/COMPETITORS.md).

## The five pillars

**1. Whole-home screen management.** *Today:* pairing by a code, discovery on
the network, Raspberry Pi wall screens, Homeframe's own tablet and TV apps
installed by the server, any browser as a screen, e-ink and photo-only Frames
(beta), and adoption of screens already running other kiosk apps. Updates are
signed, go to one screen first, and roll back by themselves. *Next:* one
health page per screen ([#123](https://github.com/homeframe/homeframe/issues/123)), proven recovery from server and network drops
([#134](https://github.com/homeframe/homeframe/issues/134)), support levels per device ([#124](https://github.com/homeframe/homeframe/issues/124)).

**2. The Home Assistant experience.** *Today:* rooms and boards made from Home
Assistant's areas, with templates, a tile picker, preview, publish and history;
screens drawn by Homeframe, so a frontend update cannot break them; the
Homeframe integration for automations, with every screen as a device; Kid,
Guest and Simple profiles enforced on the server; a nightly run against Home
Assistant's beta and dev builds. *Next:* arranging boards yourself ([#121](https://github.com/homeframe/homeframe/issues/121)),
rooms per person and temporary grants ([#126](https://github.com/homeframe/homeframe/issues/126)), integrations health ([#132](https://github.com/homeframe/homeframe/issues/132)). The
latest Home Assistant beta currently fails our tests ([#120](https://github.com/homeframe/homeframe/issues/120)).

**3. Family organization.** *Today:* a shared calendar with agenda, day, week
and month views, people side by side and editing on the wall; chores, routines
and rewards with kids' profiles; meal plan and recipes (Mealie); lists, notes,
messages and a morning brief per person; photos from Immich, shared iCloud
albums or uploads; an Android phone app with your day, chores, messages and a
widget. It also runs without Home Assistant. *Next:* recurring events, feeds
and caregivers ([#129](https://github.com/homeframe/homeframe/issues/129)), the phone app's quick add and share ([#127](https://github.com/homeframe/homeframe/issues/127)), photo rules
([#122](https://github.com/homeframe/homeframe/issues/122)), meals to groceries and routines ([#136](https://github.com/homeframe/homeframe/issues/136)).

**4. Native device capabilities.** *Today:* real screen-off on Pi screens and
tablets, wake on touch or on a face (beta), tablet battery care, the tablet as
a Frigate camera and as a voice speaker, camera popups, intercom, whole-home
music, and a full TV home screen. *Next:* Now Playing on every screen ([#128](https://github.com/homeframe/homeframe/issues/128)),
faster cameras and a doorbell you answer anywhere ([#135](https://github.com/homeframe/homeframe/issues/135)), voice actions as
standard intents ([#131](https://github.com/homeframe/homeframe/issues/131)).

**5. Ecosystem.** *Today:* Home Assistant, Music Assistant, Immich, Plex,
Frigate, Seerr, Mealie, and Google, Microsoft 365, CalDAV or ICS calendars,
each optional; a Home Assistant add-on and Docker images; a community gallery
of boards and themes; an automation API and an MCP connector for AI assistants
(beta). *Next:* bring your own services ([#138](https://github.com/homeframe/homeframe/issues/138)), sign-in with your own identity
provider ([#140](https://github.com/homeframe/homeframe/issues/140)), store listings ([#32](https://github.com/homeframe/homeframe/issues/32), [#33](https://github.com/homeframe/homeframe/issues/33), [#16](https://github.com/homeframe/homeframe/issues/16)), translations ([#25](https://github.com/homeframe/homeframe/issues/25)) and guides
([#139](https://github.com/homeframe/homeframe/issues/139)).

## The four phases

A framework, not a waterfall: each phase says what matters most first, work
from a later phase can land early, and an issue can move as we learn. The
**priority** items (P0 on GitHub) come first in each phase.

### Phase 1 · Foundation

Make Homeframe trustworthy: no permission bypasses, screens that recover on
their own, easy pairing, device health and updates in one place, Home Assistant
compatibility.

- **Priority:** [#126](https://github.com/homeframe/homeframe/issues/126) rooms per person, temporary grants, unknown voices · [#113](https://github.com/homeframe/homeframe/issues/113)
  TV "direct" mode respects the server's profile check
- Reliability and health: [#134](https://github.com/homeframe/homeframe/issues/134) recovery when the server or network drops ·
  [#123](https://github.com/homeframe/homeframe/issues/123) device health · [#132](https://github.com/homeframe/homeframe/issues/132) integrations health · [#124](https://github.com/homeframe/homeframe/issues/124) hardware levels
- Permissions and sign-in: [#109](https://github.com/homeframe/homeframe/issues/109) scoped voice on the tablet · [#140](https://github.com/homeframe/homeframe/issues/140) your own
  identity provider (OIDC)
- Pairing and devices: [#110](https://github.com/homeframe/homeframe/issues/110) pairing follow-ups · [#99](https://github.com/homeframe/homeframe/issues/99) Kiosk Satellite adoption
  · [#82](https://github.com/homeframe/homeframe/issues/82) the TV's "someone is watching" hold · [#28](https://github.com/homeframe/homeframe/issues/28) face wake and [#29](https://github.com/homeframe/homeframe/issues/29)
  auto-brightness and burn-in shift on real tablets
- Compatibility and quality: [#120](https://github.com/homeframe/homeframe/issues/120) the next Home Assistant release · [#115](https://github.com/homeframe/homeframe/issues/115)
  Immich's newer search filter · [#116](https://github.com/homeframe/homeframe/issues/116) standalone boards with edge data · [#118](https://github.com/homeframe/homeframe/issues/118)
  and [#119](https://github.com/homeframe/homeframe/issues/119) flaky tests
- Testers: [#22](https://github.com/homeframe/homeframe/issues/22) the Raspberry Pi image · [#23](https://github.com/homeframe/homeframe/issues/23) the mini PC installer · [#24](https://github.com/homeframe/homeframe/issues/24) e-ink
  and TRMNL
- This roadmap: [#137](https://github.com/homeframe/homeframe/issues/137)

**Done means:** a new household pairs its screens without help, no path gets
around a permission, every screen recovers from a drop by itself, one page
says what is wrong with any screen or service, and the next Home Assistant
release passes before it ships.

### Phase 2 · Product experience

Easier and more enjoyable than the alternatives: arrange your own boards, an
exceptional family calendar, a real phone companion, photo-frame parity.

- **Priority:** [#121](https://github.com/homeframe/homeframe/issues/121) arrange mode · [#127](https://github.com/homeframe/homeframe/issues/127) the phone app: quick add, share to
  Homeframe, choose screens, widgets
- Family calendar: [#129](https://github.com/homeframe/homeframe/issues/129) recurring events, school feeds, caregivers · [#73](https://github.com/homeframe/homeframe/issues/73)
  Google and Microsoft 365 sign-in testers · [#62](https://github.com/homeframe/homeframe/issues/62) National Weather Service
  alerts
- Bring your own services: [#138](https://github.com/homeframe/homeframe/issues/138) Apple and CalDAV calendars, task managers,
  documents
- Photos and speed: [#122](https://github.com/homeframe/homeframe/issues/122) photo rules per room · [#117](https://github.com/homeframe/homeframe/issues/117) faster first paint
- Languages, access and help: [#133](https://github.com/homeframe/homeframe/issues/133) a language and accessibility program · [#74](https://github.com/homeframe/homeframe/issues/74)
  right-to-left follow-ups · [#25](https://github.com/homeframe/homeframe/issues/25) translations · [#139](https://github.com/homeframe/homeframe/issues/139) guides for the questions
  people actually ask
- Reach: [#16](https://github.com/homeframe/homeframe/issues/16) the Play Store

**Done means:** someone who has never built a Home Assistant dashboard makes a
board they like in minutes, a family runs its week from the calendar without
another app, and the phone is the quickest way to add anything.

### Phase 3 · Device platform

Every screen a capable household device: audio, voice, hardware integrations,
cameras and intercom.

- Audio: [#128](https://github.com/homeframe/homeframe/issues/128) Now Playing everywhere, rooms and groups · [#112](https://github.com/homeframe/homeframe/issues/112) tablet speaker
  follow-ups
- Voice: [#131](https://github.com/homeframe/homeframe/issues/131) household voice actions as standard Home Assistant intents · [#85](https://github.com/homeframe/homeframe/issues/85)
  Kiosk Satellite parity: the tablet as a speaker, voice match, Echo Show and
  Fire devices
- Cameras and intercom: [#135](https://github.com/homeframe/homeframe/issues/135) faster, clearer, room to room
- Hardware: [#59](https://github.com/homeframe/homeframe/issues/59) brightness for Pi screens · [#21](https://github.com/homeframe/homeframe/issues/21) a Home Assistant "screen"
  device type and Matter · [#72](https://github.com/homeframe/homeframe/issues/72) FreeKiosk's REST API
- New platforms: [#92](https://github.com/homeframe/homeframe/issues/92) iPhone and iPad · [#91](https://github.com/homeframe/homeframe/issues/91) Fire TV and Fire tablets

**Done means:** a tablet or wall screen can replace a smart display in its
room: it plays and shows music, answers voice requests, rings for the doorbell
and calls other rooms, with the same permissions as a tap.

### Phase 4 · Differentiation

Uniquely useful: the household inbox, AI-assisted boards, advanced family
workflows.

- Family: [#52](https://github.com/homeframe/homeframe/issues/52) the household inbox · [#136](https://github.com/homeframe/homeframe/issues/136) meal planning to groceries, rewards,
  routines
- AI: [#71](https://github.com/homeframe/homeframe/issues/71) AI assistants edit boards as a draft a person publishes
- Listings: [#32](https://github.com/homeframe/homeframe/issues/32) the Home Assistant Marketplace · [#33](https://github.com/homeframe/homeframe/issues/33) Raspberry Pi Imager

**Done means:** Homeframe does things no single-purpose product can, because it
knows the whole house.

### Later

Parked, not dropped. We come back to these once the signature moments are
polished:

- [#130](https://github.com/homeframe/homeframe/issues/130) share boards and themes, then [#42](https://github.com/homeframe/homeframe/issues/42) custom tiles
- [#141](https://github.com/homeframe/homeframe/issues/141) household records: warranties, manuals and important contacts
- [#125](https://github.com/homeframe/homeframe/issues/125) a household report, kept in the house
- [#93](https://github.com/homeframe/homeframe/issues/93) an Apple TV app · [#58](https://github.com/homeframe/homeframe/issues/58) small ESP32 touchscreens · [#77](https://github.com/homeframe/homeframe/issues/77) a basic face for
  very old iPads

## What we won't build

- **A Home Assistant dashboard engine.** Lovelace remains the place for
  dashboards of every entity; Homeframe draws room boards for screens.
- **A smart-home hub.** Devices are reached through Home Assistant; Homeframe
  adds no device integrations beyond the screens it runs.
- **Support for every obscure device.** We support device types well and say
  which are tested.
- **A streaming service**, or **replacements for Plex, Immich, Music Assistant
  or Home Assistant.**
- **A cloud account system.**
- **A widget marketplace before the editor and API are stable.** Arrange mode
  ([#121](https://github.com/homeframe/homeframe/issues/121)) and the export format ([#130](https://github.com/homeframe/homeframe/issues/130)) come before custom tiles ([#42](https://github.com/homeframe/homeframe/issues/42)).
- **AI that's only impressive in a demo.** AI runs on your own model, is off by
  default, and proposes; a person confirms.

## Three questions for every feature

1. **Is it needed for parity?** Would a family or a Home Assistant user notice
   it missing in the first week?
2. **Does it make Homeframe uniquely better?** Is it something only a system
   that knows every screen, room and person can do?
3. **Does it strengthen the one-system experience?** Does it work across screen
   types, with the same rooms, people and permissions, from the same admin?

A feature should answer yes to at least one. If it answers no to all three, it
probably belongs in another project, or in Home Assistant itself. The
[feature request form](https://github.com/homeframe/homeframe/issues/new?template=feature.yml)
asks the same questions.

## How we'll know it's working

- **Time to the first working screen**, and **time to a useful board**, one
  the family actually uses.
- **Screens per household**: Homeframe pays off with more than one.
- **Active screens after 30 days**: still on the wall, still used.
- **Uptime and recovery**: how often screens go offline, and how often they
  come back without anyone touching them.
- **Update success**: updates that stick, and how many roll back.

All of this is measured locally. The household report ([#125](https://github.com/homeframe/homeframe/issues/125)) is opt-in and
stays in the house; nothing is sent anywhere. Across households, we rely on
people choosing to share their numbers in issues, device reports and
discussions.
