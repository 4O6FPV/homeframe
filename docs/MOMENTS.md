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
| [A guest arrives](#a-guest-arrives) | The Wi-Fi card, with the Wi-Fi set; the evening lights are opt-in | Ready |
| [Morning](#morning) | Waking and the kitchen's briefs; the lights on the way are opt-in | Ready |

All of it is under **Settings → On its own** in the admin.

## The doorbell rings

![The doorbell rings: the front door's camera on the kitchen's screen](media/moment-doorbell.webp)

Somebody presses the doorbell, and:

- **Every screen that is awake, and every phone with Homeframe open, rings**
  with the door's camera, live: "Someone is at the front door", with a soft
  ding-dong where the screen can play sound. It is a call from the door
  ([INTERCOM.md](INTERCOM.md#the-doorbell)): **I'll get it** on any screen or
  phone takes it, the camera stays there, and every other screen stops ringing
  and says who has the door. **Dismiss** stops it in that room. A ring nobody
  took in a minute is kept with the screen's missed calls.
- **Who is there**: with [Frigate](INTEGRATIONS.md), the card names the faces
  Frigate knows ("Sam is at the front door") and says when it sees a package.
  Without Frigate, without face recognition, or before Frigate is sure, it
  says "Someone": nothing needs setting up.
- **The TVs in rooms that are awake** show it too. Over a film or a show
  playing in another app, the camera opens picture-in-picture in a corner,
  with its sound; on the TV's home screen it is the alert chip with the
  camera's picture, and **Watch live** opens it. When somebody takes the door,
  the TVs' chips go.
- **Your phone gets it if you're out** and Homeframe is not open on it:
  everybody whose `person.*` says they are away and who has a phone with
  Homeframe (the Homeframe app paired as theirs, or [phone
  notifications](MESSAGES.md#notifications-on-their-phone)) gets "Someone is
  at the front door." as a message to their phone. **Got it** clears it, and
  it goes by itself after 15 minutes.
- **A room that is asleep stays quiet.** A room whose sleep sensors say it is
  asleep (Sleep and occupancy), or a screen in its night, is not rung or lit,
  and nor are its TVs: the kids' room at 8 pm does not ding. The screen keeps
  the missed ring for the morning.
- **A Guest screen** (and a Guest TV) gets the words without the camera or
  the names, and may still take it.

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
`homeframe.alert` with a doorbell, or `homeframe.show_camera`) keeps it.
Homeframe rings at once, so the first time it does not know yet: when the
house raises its own doorbell alert or shows a camera within 20 seconds of the
press, Homeframe takes its own ring back (it is nobody's missed call). It
remembers, and from then on leaves the doorbell to the house: one card per
press, never two.
**Settings → On its own** says so, and why. To hand the doorbell back to
Homeframe, remove the automation, then press **Take it back** there.

## Dinner's ready

![Dinner's ready: one tap in the menu, and the screen says who heard](media/moment-dinner.webp)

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

A guest's stay is a **Guest** profile on the guest room's screen or TV
(**Rooms & people → Permissions**), with its last day: when the day is over,
the profile ends on its own and the screen can do nothing until you change it
([PERMISSIONS.md](PERMISSIONS.md)). Around it:

- **The Wi-Fi card.** Set the guests' Wi-Fi once under **Settings → On its
  own → The guests' Wi-Fi** (its name, its security and its password). A
  Guest screen's menu then starts with **Wi-Fi**: the network's name and
  password in words, and a code a phone's camera joins with. The name and
  password are kept in Homeframe's encrypted secret store; the admin never
  shows the password again, and only Guest screens are sent it.
- **The lights, in the evening** (off until you turn it on). When a Guest
  profile starts, or when somebody comes into the guest room (its motion,
  occupancy or presence sensors), its lights come on, once an evening, if it
  is dark out (Home Assistant's sun) and before 11 PM, and only if they are
  all off.

## Morning

- **Your bedroom's screen wakes with your day**, alarm or not. In the morning
  (5 to 10:30 AM), a bedroom's screens wake when somebody there gets up (the
  room's sleep guess, **Sleep and occupancy**, leaves asleep or in bed; in a
  room without one, its first motion), and at the room's usual time unless
  the room is still asleep. The usual time is learned: the middle of the last
  two weeks' getting-up times there, once there are three. Awake, the screen
  shows the morning brief of whoever is there, as every screen does in the
  morning. A bedroom is a room with sleep settings, or a room named for one.
- **The kitchen shows everyone's.** In the morning the kitchen's screens show
  the brief of everyone at home, whichever room they are in. The kitchen is
  the room called Kitchen unless you choose another.
- **The lights follow you to the kitchen** (off until you turn it on). While
  it is dark out, each room **Where is everyone** puts you in on your way, the
  kitchen included, gets its lights on when they are all off. Never a
  bedroom, never a room asleep, and nothing after you reach the kitchen.

### When your own automations already light the way

Homeframe never fights an automation of yours. When a room's lights changed
just before Homeframe would turn them on (a motion automation got there
first), or change in the three minutes after Homeframe turned them on
(something, or somebody, disagreed), that room is left to the house from then
on. **Settings → On its own** lists each room left to your automations, says
why, and offers **Take it back**.

## The settings that shape them

**Settings → On its own** in the admin; for a script, `GET /api/moments` reads
them and `PUT /api/moments/settings` changes them, all at once:

| Setting | Default | What it does |
| --- | --- | --- |
| `doorbell` | on | The doorbell rings on the screens, the TVs and the phones of whoever is out. |
| `doorbell_entities` | empty | The doorbells to listen to. Empty: every doorbell Home Assistant has. |
| `doorbell_cameras` | empty | A doorbell's camera, by its entity id (`{"event.front_door_doorbell": "porch"}`), when the one found is not it. Empty camera: the words alone. |
| `doorbell_phones` | on | The phones of whoever is out get it. |
| `dinner` | on | **Dinner's ready** in the screens' menus. |
| `dinner_text` | "Dinner's ready." | What it says. |
| `guest_lights` | off | The guest room's lights come on in the evening when a stay starts or the guest comes in. |
| `guest_wifi` | on | The Wi-Fi card on Guest screens, once the Wi-Fi is set (`PUT /api/moments/wifi`). |
| `morning_wake` | on | A bedroom's screens wake when somebody gets up, or at the usual time. |
| `morning_kitchen` | on | The kitchen's screens show everyone's morning brief. |
| `kitchen_room` | empty | The kitchen, by room id. Empty: the room called Kitchen. |
| `morning_lights` | off | The lights of each room on your way to the kitchen, while it is dark. |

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
