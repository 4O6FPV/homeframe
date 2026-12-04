# What Homeframe does on its own

Homeframe knows every screen in the house, which room each one is in, who
lives there and where they are. A few things only a system like that can do,
and Homeframe does them **with no automation to write**: they are on from the
start, they find what they need in Home Assistant by themselves, and a few
settings shape them (below). Each respects quiet hours and each screen's
profile: a room that is asleep stays quiet, and a Guest screen never shows a
camera.

| Moment | Works out of the box | Status |
| --- | --- | --- |
| [The doorbell rings](#the-doorbell-rings) | Yes, with a doorbell in Home Assistant | Ready |
| [Dinner's ready](#dinners-ready) | Yes: one tap in any screen's menu | Ready |
| [A guest arrives](#a-guest-arrives) | In part: Guest profiles that end on their own | Coming |
| [Morning](#morning) | In part: the morning brief and wake | Coming |

## The doorbell rings

Somebody presses the doorbell, and:

- **The screens in every room someone is awake in** show who is at the door:
  the door's camera on the screen's card ("Someone is at the front door"),
  with a soft ding-dong where the screen can play sound (a Raspberry Pi, the
  Homeframe tablet app). A resting screen wakes for it. **Dismiss** on any
  screen takes it off every screen and TV.
- **The TVs in those rooms** show it too. Over a film or a show playing in
  another app, the camera opens picture-in-picture in a corner, with its
  sound; on the TV's home screen it is the alert chip with the camera's
  picture, and **Watch live** opens it.
- **Your phone gets it if you're out**: everybody whose `person.*` says they
  are away and who has a phone with Homeframe (the Homeframe app paired as
  theirs, Homeframe signed in on their phone, or [phone
  notifications](MESSAGES.md#notifications-on-their-phone)) gets "Someone is
  at the front door." as a message to their phone. **Got it** clears it, and
  it goes by itself after 15 minutes.
- **A room that is asleep stays quiet.** A room whose sleep sensors say it is
  asleep (Sleep and occupancy), or whose screens are all in their night, gets
  nothing, and nor do its TVs: the kids' room at 8 pm does not ding.
- **A Guest screen** (and a Guest TV) gets the words without the camera.

### What it finds by itself

- **The doorbell**: any Home Assistant `event` entity of the doorbell device
  class (what UniFi Protect, Reolink, Ring and most doorbell integrations
  make), or a `binary_sensor` named for one ("doorbell", "ding", "visitor")
  that is not its motion, battery or connection. One per device.
- **Its camera**: the camera on the doorbell's own device, else the camera in
  the same area, else the camera named like it (`event.front_door_doorbell`
  goes with `camera.front_door`). With Frigate, Frigate's own name for that
  camera, so the screens and TVs play Frigate's stream. With no camera found,
  the screens get the words alone.

`GET /api/moments` (admin) lists the doorbells found, the camera each one
shows and what the card will say.

### When your own automation already does it

A house that already puts its doorbell on the screens (an automation calling
`homeframe.alert` with a doorbell, or `homeframe.show_camera`) keeps it. When
the house raises its own doorbell alert or shows a camera within a moment of
the press, Homeframe leaves that press to it; when the house's automation is
slower (a snapshot or an AI check first) and rings within 20 seconds,
Homeframe takes its own card down. Either way it remembers, and from then on
leaves the doorbell to the house: one card per press, never two.
`GET /api/moments` says so (`doorbell_left_to_house`). To hand the doorbell
back to Homeframe, remove the automation and save the settings with
`doorbell` on.

## Dinner's ready

**Dinner's ready** in the menu of any screen (the **⋮** button) is one tap.
Everyone at home hears it where they are: a [message](MESSAGES.md) to each of
them, so it shows on the screens of the room they are in with its chime, or
on their phone when they are in a room with no screen. People already in the
room it was tapped in are not told, and nor is anybody out.

- **Seen once, gone everywhere**: **Got it** on any screen or phone clears it
  for that person, everywhere.
- **It does not wait for breakfast**: unseen, it goes by itself after an hour.
- **Quiet hours** are the messages' own: a room asleep is not told.
- **A Kid screen** may call the family (as it may by voice); a **Guest** screen
  may not, unless its profile's **Messages to the household** is ticked
  ([PERMISSIONS.md](PERMISSIONS.md#voice)).
- **By voice**, "tell everyone dinner's ready" does the same
  ([MESSAGES.md](MESSAGES.md#by-voice)).

The screen says who heard ("Told Sam and Jamie.").

## A guest arrives

Today: a **Guest** profile for the guest room's screen and TV, with a last
day, after which it can do nothing until you change it
([PERMISSIONS.md](PERMISSIONS.md)). Still to come, with no automation: the
guest room's lights on when the guest profile starts, and the Wi-Fi card on
the guest screen.

## Morning

Today: alarms that wake the bedside screen and the lights, and the morning
brief (still checked beside Home Assistant's own, in shadow mode). Still to
come, with no automation: your bedroom screen waking with your day, the
kitchen showing everyone's, and the lights following you downstairs while it
is dark out.

## The settings that shape them

`GET /api/moments` reads them and `PUT /api/moments/settings` changes them
(admin), all at once:

| Setting | Default | What it does |
| --- | --- | --- |
| `doorbell` | on | The doorbell rings on the screens, the TVs and the phones of whoever is out. |
| `doorbell_entities` | empty | The doorbells to listen to. Empty: every doorbell Home Assistant has. |
| `doorbell_cameras` | empty | A doorbell's camera, by its entity id (`{"event.front_door_doorbell": "porch"}`), when the one found is not it. Empty camera: the words alone. |
| `doorbell_phones` | on | The phones of whoever is out get it. |
| `dinner` | on | **Dinner's ready** in the screens' menus. |
| `dinner_text` | "Dinner's ready." | What it says. |

Settings elsewhere that shape them too:

- **Sleep and occupancy** (a room asleep) and each screen's **night** keep
  rooms quiet.
- **Where is everyone** decides which room a person is in.
- **People → the person**: their phone and phone notifications.
- **Rooms & people → Permissions**: a Guest screen sees no camera; who may
  send **Dinner's ready**.
- A board's `menu_hide: ["dinner"]` leaves **Dinner's ready** out of that
  board's menu; a TV's **Camera alerts** (picture-in-picture or pause) decides
  how it opens the doorbell's camera over a film.

## In the demo

The demo house ([DEMO.md](DEMO.md)) has a doorbell at its front door and a
camera beside it, and no automation at all: **Make something happen →
Doorbell** presses it, and what the kitchen's screen shows is what the real
server sent when the demo was captured.
