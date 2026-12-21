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
| [Morning](#morning) | Waking and the kitchen's briefs; the lights on the way (and back off) are opt-in | Ready |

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
- **Quick replies**, when there is a speaker at the door: set **Speaker at
  the door** for the doorbell (Settings, *What Homeframe does on its own*) to a
  media player or voice satellite out there, and the card gets a row of
  replies: "Be right there", "Leave it at the door", "No thanks". One tap says
  it at the door; the ring goes on, so you can still take it or dismiss it,
  and the screen that took the door keeps the replies while its camera is up.
  **Try the speaker** beside it says one short test line out there, with the
  speaker and voice chosen in the form, saved or not: no ring, no card.
  Change, reorder, add or remove the replies in the same place (up to 6). With
  no speaker set there are no replies, and the ring is as it always was. See
  [INTERCOM.md](INTERCOM.md#quick-replies-at-the-door).
- **The TVs in rooms that are awake** show it too. Over a film or a show
  playing in another app, the camera opens picture-in-picture in a corner,
  with its sound; on the TV's home screen it is the alert chip with the
  camera's picture, and **Watch live** opens it. With a speaker at the door,
  the quick replies are on the chip and along the bottom of the
  picture-in-picture camera (Down from the picture reaches them). The chip's
  words are in the TV's language. The door is named as the household named
  the doorbell when that name is in the TV's language (an Arabic house's
  "الباب الأمامي" on an Arabic TV); otherwise it is the English "the front
  door", kept in its own order inside a right-to-left line. When somebody
  takes the door, the TVs' chips and replies go.
- **Talk**, for a door camera that takes sound: on a screen or a phone, the
  card's camera has a **Talk** button that speaks through the camera's own
  speaker ([INTERCOM.md](INTERCOM.md#the-doorbell)). Not on a TV.
- **Your phone gets it if you're out** and Homeframe is not open on it:
  everybody whose `person.*` says they are away and who has a phone with
  Homeframe (the Homeframe app paired as theirs, or [phone
  notifications](MESSAGES.md#notifications-on-their-phone)) gets "Someone is
  at the front door." as a message to their phone. **Got it** clears it, and
  it goes by itself after 15 minutes, or when somebody takes the door.
- **Try it**: Settings, *What Homeframe does on its own*, has a **Try it**
  button for the doorbell. It rings as a real press would (same quiet hours
  and profiles), marked "Test ring", and never counts as a missed call. Ring
  one screen instead of all, or **Silent** for the card without the chime;
  the TVs stay out of it unless ticked. It needs no doorbell in Home Assistant:
  the card then has the words alone.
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
house raises its own doorbell alert or shows a camera while Homeframe's ring
is still up (two minutes from the press), Homeframe takes its own ring back
(it is nobody's missed call). It remembers, and from then on leaves the
doorbell to the house: one card per press, never two. An automation that
takes its time (a snapshot, an AI description first) is found the same way,
that first time a little later.

In the first 20 seconds, any doorbell alert, door alert with a camera or
camera shown counts as the house's doorbell. After that only a doorbell alert
(its key says `doorbell`, or its kind is `doorbell` with a camera) or this
doorbell's own camera does: a driveway camera shown as the visitor walks away
does not hand the doorbell over. A doorbell with no camera has no camera of
its own to go by: for it, a camera shown that is in the doorbell's area, or
one shown with words that say a doorbell ("Someone is at the front door",
"Doorbell", "Visitor"), is the house's doorbell, however late.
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
  the room is still asleep. First motion is motion that starts: a presence
  sensor that has seen the sleeper all night is nobody getting up. A room's
  sensors are the motion, occupancy and presence sensors in its Home
  Assistant area, and the ones you gave the room under **Rooms & people → Rooms**. A bedroom
  with no screen counts too: its time is learned, and the day wakes on the
  next screen (below). The usual time is learned: the middle of the last
  two weeks' getting-up times there, once there are three.
  An early trip is not the day: when the room's sleep guess goes back to
  asleep or in bed within the hour after it woke the room (up at 5 for the
  bathroom, back to bed), that wake is taken back. The screen goes back to sleep by itself, the
  time is not learned, and the room wakes again when somebody gets up for
  good. A bedroom told only by motion has no sleep guess to go back to, so
  there a short absence is the trip: its motion goes quiet, motion starts in
  another room, and the bedroom's motion is back within 15 minutes (the
  **Minutes out of the bedroom** setting), before the room's usual waking
  time. Out longer, back after the usual time, or no motion anywhere else
  (somebody lying still) is the day. Awake, the screen
  shows the morning brief of whoever is there, as every screen does in the
  morning. A bedroom is a room with sleep settings, or a room named for one.
- **Or the next screen you pass.** When you get up and your bedroom's screen
  stays dark, because somebody else is still asleep there or because the room
  has no screen, the first room with a screen you walk into wakes instead
  (the bathroom, the hallway, the kitchen), with your brief on it. Who walked
  out is **Where is everyone**'s answer. In a bedroom with no screen whose
  people it does not follow, getting up there (its sleep guess, or its first
  motion) wakes the next room with a screen whose motion starts in the ten
  minutes after. A bedroom's screen is never woken this way, and a bedroom
  that tells who is asleep only by motion cannot keep dark for one sleeper:
  that takes sleep settings. Where is everyone only guessing you are in the
  bedroom (no sensor there tells it is you) still says which bedroom you got
  up from; a guess never wakes a screen, the first room it is sure of does.
  Back to bed after an early trip (Where is everyone has you in the bedroom
  again, and it is asleep or in bed again, or has no sleep settings), your
  next way out wakes the next screen again.
- **The kitchen shows everyone's.** In the morning the kitchen's screens show
  the brief of everyone at home, whichever room they are in. The kitchen is
  the room called Kitchen unless you choose another.
- **The lights follow you to the kitchen** (off until you turn it on). While
  it is dark out, each room **Where is everyone** puts you in on your way, the
  kitchen included, gets its lights on when they are all off. Never a
  bedroom, never a room asleep, and nothing after you reach the kitchen.
- **And they go back off.** A room Homeframe lit is put out when the morning
  is over (10:30 AM), once it has been empty for ten minutes; or, if you
  choose, as soon as it has been left that long. See [below](#when-the-morning-lights-go-back-off).

### When the morning lights go back off

Homeframe only ever turns off what it turned on, and only what nobody has
touched since:

- **Only its own lights.** It lights a room only when every light there is
  off, so off is how it found them. A light somebody else turned on is not
  its to turn off.
- **Only untouched ones.** A few seconds after turning a light on, Homeframe
  notes how Home Assistant has it. If a person changes it after that, it is
  yours from then on and stays as you left it. A person is a change made
  under a Home Assistant user: the app, the dashboard, a voice assistant, a
  script you run. Turning the light off and on again counts too, however it
  was done. What does not count is an automation or integration adjusting a
  light that stays on, such as adaptive lighting changing its brightness or
  color temperature: those lights still go out. A wall dimmer or remote
  reports no user either; it is told apart by what it does: the brightness
  alone moves, by a fifth or more at once, with no automation behind it (an
  automation's change names what triggered it). That is a person, and the
  light stays on. A dimmer that reports its turn in many small steps (each
  within two seconds of the last) counts as one turn: the steps add up, and a
  fifth or more in all is a person too. Adaptive lighting's small steps come
  minutes apart and never add up. A wall switch that cuts the power
  is an off and on, and counts. When Home Assistant does not say who made a
  change, any change at all counts, so the light stays on.
- **Only an empty room.** Nobody **Where is everyone** has in the room, and
  the room's motion, occupancy and presence sensors all quiet, for the
  minutes you set (ten). A room with no such sensor is left lit, unless you
  tick **Also in rooms with no motion sensor**: Homeframe then goes by Where
  is everyone alone, which cannot see a guest.
- **When.** At the morning's end, by default: the lights you walked past stay
  on while the house gets up. **As soon as the room has been left** puts each
  room out behind you instead. **Never** leaves them all on.
- **Not forever.** A room that is still not empty two hours after the morning
  (12:30 PM) is let go of: its lights stay on. Lights that were lit before a
  restart are still put out after it; lights from another day are not.

**Settings → On its own** lists the rooms Homeframe lit and is still tending,
and when each goes out, or why it stays on: somebody is there, somebody
changed its lights, it has no motion sensor, or the setting is Never.

### When your own automations already light the way

Homeframe never fights an automation of yours. When a room's lights changed
just before Homeframe would turn them on (a motion automation got there
first), or go back off in the three minutes after Homeframe turned them on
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
| `doorbell_speakers` | empty | The speaker at a doorbell's door, by the doorbell's entity id (`{"event.front_door_doorbell": "media_player.porch"}`): a `media_player` or an `assist_satellite`. None for a doorbell: no quick replies on its ring. |
| `doorbell_tts` | empty | Which text-to-speech entity speaks to a media player at a doorbell's door, by the doorbell's entity id (`{"event.front_door_doorbell": "tts.piper"}`). None for a doorbell: the first one Home Assistant has, by entity id. A voice satellite speaks with its own. |
| `doorbell_replies` | "Be right there", "Leave it at the door", "No thanks" | The quick replies, in the card's order: up to 6, 80 characters each. Shown only for a doorbell with a speaker. |
| `doorbell_phones` | on | The phones of whoever is out get it. |
| `doorbell_warm` | on | When it rings, the server holds the door camera's stream open for about twelve seconds, so the picture on the card starts at once. Costs a few seconds of LAN traffic per ring, no decode. |
| `dinner` | on | **Dinner's ready** in the screens' menus. |
| `dinner_text` | "Dinner's ready." | What it says. |
| `guest_lights` | off | The guest room's lights come on in the evening when a stay starts or the guest comes in. |
| `guest_wifi` | on | The Wi-Fi card on Guest screens, once the Wi-Fi is set (`PUT /api/moments/wifi`). |
| `morning_wake` | on | A bedroom's screens wake when somebody gets up, or at the usual time. |
| `morning_wake_next` | on | When the bedroom's own screen stays dark, the first screen you pass wakes instead. Needs `morning_wake`. |
| `morning_trip_minutes` | 15 | In a bedroom with only a motion sensor: back in it this many minutes after leaving (1 to 60), before its usual waking time, was a trip (the bathroom), not getting up. |
| `morning_kitchen` | on | The kitchen's screens show everyone's morning brief. |
| `kitchen_room` | empty | The kitchen, by room id. Empty: the room called Kitchen. |
| `morning_lights` | off | The lights of each room on your way to the kitchen, while it is dark. |
| `morning_lights_off` | `end` | When those lights go back off, in a room that is empty: `end` when the morning is over, `left` as soon as the room is left, `never`. |
| `morning_lights_off_minutes` | 10 | How long the room has to have been empty first (1 to 120). |
| `morning_lights_off_no_sensor` | off | Also in a room with no motion, occupancy or presence sensor, going by Where is everyone alone. |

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
