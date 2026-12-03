# Who may do what: kid, guest and simple screens

A **profile** says what a screen, or a person, may do: which things they may
switch, in which rooms, at what times, and what is never theirs. Give the
playroom tablet the **Kid** profile, the guest room's tablet **Guest** until
Sunday, and Grandma's phone **Simple**, and each of them gets the board it
always had, with only what that profile allows.

Set it up under **Rooms & people → Permissions**. Until you change something,
every screen and every person is **Adult**, which is exactly how Homeframe
behaved before profiles existed.

## The profiles

| | Admin | Adult | Kid | Guest | Simple |
| --- | --- | --- | --- | --- | --- |
| **What they may switch** | everything | everything | lights, switches, fans, blinds, TV and music, lists | lights, heating and cooling, fans | everything except locks, alarm, garage and doors |
| **Locks, alarm, garage, doors** | yes | yes | **never** | **never** | no, unless you allow it |
| **Rooms** | all | all | all (you can narrow it) | only the room the screen is in (you can add rooms) | all (you can narrow it) |
| **TV and music** | any time | any time | any time, or only in the hours you set | no (you can allow it) | any time |
| **Request movies and shows** (Seerr, from a TV, the media tile or by voice) | yes | yes | no: "Ask an adult" | no | yes |
| **Music** ([Guest music](#guest-music-queue-only)) | full control | full control | full control | **queue only**: see the queue and add songs | full control |
| **Delete things** (calendar events, a meal plan, playlist tracks, alarms) | yes | yes | no | no | no |
| **Screen settings** (the tablet's volume levels) | yes | yes | no | no | no |
| **Cameras** | yes | yes | yes | no | yes |
| **Ends** | | | | on the date you choose | |
| **Looks** | | | | | the Clear theme (high contrast) and the largest text |

**Admin** and **Adult** are the same on a screen. Admin is there so a person who
runs the house reads as such; the admin pages still need an admin account.

### The hard rule

Locks, the alarm, garage doors, gates and doors can **never** be controlled from
a Kid or Guest screen, or by a Kid or Guest person. No setting loosens this: the
profile options for Kid and Guest do not offer it, a saved file that asks for it
is refused, and the check on the server does not read any option for it.

A thing counts as a lock, alarm, garage or door when it is:

- a `lock.*` or `alarm_control_panel.*` entity;
- a cover whose device class is `garage`, `gate` or `door` (a cover Homeframe
  knows nothing about counts too, so an unknown cover is refused, not allowed);
- a switch, button, input boolean, valve, siren or cover whose id or name says
  garage, gate, lock, unlock, alarm or door (`switch.garage_opener`,
  `button.front_gate`), because openers are often relays;
- anything whose id says garage.

Scripts, scenes and automations are not offered to Kid and Guest at all:
Homeframe cannot see what a script does, and "Movie night" could unlock a door.
Neither are calls aimed at an area, a device, a label or `all` rather than at
named things, because Homeframe cannot check what such a call would reach.

## Screens and people together

A wall screen in the kitchen is shared: nobody signs in to it, so the **screen's
profile** is what counts. A phone is personal: a person signs in to Homeframe on
it, and their **person's profile** is what counts. When both apply, Homeframe
uses both, and refuses what either refuses (the *intersection*): a Kid person on
an Adult screen is a kid, and an Adult person on a Guest screen is a guest.

Today a request is either a screen's (its sign-in key) or a person's (their
session), never both at once, so on a wall it is the screen's profile and on a
phone the person's. The check takes a list of profiles and refuses what any of
them refuses, so a screen that one day also knows who is standing at it (Who's
looking, for example) only ever narrows what is allowed.

| Who is asking | Profiles that apply |
| --- | --- |
| A wall, tablet or e-ink screen (its own sign-in key) | the screen's |
| A TV (Homeframe for TV) | the TV's |
| A person signed in on a phone or a browser | the person's (an account linked to nobody: Admin for an admin account, Adult otherwise) |
| Visitors on your Wi-Fi seeing the guest board without signing in | the profile you give **Visitors on your Wi-Fi** (Adult until you choose) |
| Home Assistant, rules, the automation API | none: they are the house's own configuration and keep their own scopes ([AUTOMATION-API.md](AUTOMATION-API.md)) |

A **Guest** profile can end. Pick its last day when you assign it; once that
day is over the screen (or person) can do nothing at all and says "Guest access has
ended" until you give it a profile again. It does not quietly become Adult.

## Enforced on the server

Every switch, slider and button a screen offers goes through Homeframe's server,
and the check is there, not in the page. A doctored page, a copied screen key or
a hand-written request is refused the same way a tap is. The checks sit at:

- the service-call funnel every control uses (`ServiceCaller` in
  `backend/homeframe/ha/service.py`), so a refusal does not depend on which
  screen, sheet or route asked; and its calendar commands;
- the TV's own Home Assistant proxy, including the calls that wait for an answer;
- the screens' other HTTP routes: TV and music (music mode, Play on the TV, the
  TV's remote), asking Seerr for a title from the media tile
  (`/api/media/request`), deleting things, screen settings and cameras;
- music mode's routes on the TVs' own listener, by the TV's device token, and
  each music route's own check of what a "queue only" caller adds
  (`backend/homeframe/api/music_mode.py`, `api/music.py`, `music/guest.py`).

A refused action never reaches Home Assistant.

## What the screen shows

The screen hides what is not allowed where it can and explains when asked:

- **Doors and locks** are shown as status only ("Locked", "Closed"), with no
  buttons, on a Kid or Guest screen, and a tile for a single thing the profile
  cannot switch is left off the board.
- Anything else the profile does not allow answers a tap with a calm line rather
  than an error: **Ask an adult** on a Kid screen, **Not available on this
  screen** elsewhere, **Not TV time right now** outside the hours you set, and
  **Guest access has ended**.
- A Simple screen wears the Clear theme with the largest text.

**Preview as** (on the Permissions page) opens a screen's board as a kid or a
guest would see it, with your session, and refuses what they would be refused,
so you can try it before you hand it over. It checks the board's own controls;
the music, TV and camera routes are checked on the real screen.

**Homeframe for TV** is checked the same way on the server; the TV app does not
hide anything yet, and shows the refusal's words when a control is refused.

## Guest music (queue only)

How much of the music a screen or a person may use is its **music** level
(#67), one of:

| Level | What it allows |
| --- | --- |
| **Full control** | Everything: play, pause, skip, seek, volume, rooms, the queue, playlists |
| **Queue only** | See what is playing and the queue; search the library and add a song to the end of the queue (or next, where allowed). Nothing else |
| **No music** | Nothing |

- **Guest** is queue only by default (unless you give it TV and music, which
  is full control). Kid and Simple are full control when they have TV and
  music, and no music when they do not. Admin and Adult are full control.
- A profile's level can be changed under **Profile options**, and any screen
  or person can have its own, whatever its profile: an Adult screen can be
  queue only for a party. When a screen and a person both apply, the stricter
  level holds.
- **Play next** is a per-screen (and per-person) choice for queue only, off by
  default: without it, guests add to the end only.

Refused on the server for a queue-only caller (a 403 with
`reason: "guest_music"`, written to the audit trail): skip, previous, seek,
play, pause, shuffle and repeat, volume and mute, adding or dropping rooms,
starting or ending music mode, removing, moving, clearing or playing from the
queue, playing something now or replacing the queue, and the playlists. A
queue-only screen also has no speaker controls through Home Assistant
(`media_player` and `music_assistant` calls), so the board's speaker tiles
cannot do what music mode refuses.

Allowed, with checks: adding **one song** (a track, not an album or a
playlist) to the end of the queue, or next where the screen allows it, in
music mode's session or, from the music sheet, on one speaker that is already
playing. Each room's queue holds at most **`guest_queue_limit`** songs from
guests at once (3 unless you change it); one more is refused with a friendly
message (429, `code: "guest_limit"`). A song stops counting once it has
played or a host removed it. The reply says where it landed (`added.position`,
"3rd in line").

**On a TV** (#106): the TV's config carries its level as `access`
(`{"music": "queue", "play_next": false}`), as a wall's hello does, and the
TV is sent its config again when a profile change alters it. A queue-only TV
shows what is playing, the queue and **Add songs** (songs only); it draws no
transport, shuffle, repeat, volume, rooms, speakers or End, and its remote's
media and volume keys stay the TV's own. A TV with no music shows what is
playing and the queue.

**Guest added** badges: with `guest_badges` on, music mode's queue says which
songs guests added and who (the screen's or person's name) for screens with
full control. Off unless you turn it on.

What the screen shows: a queue-only screen draws what is playing, the queue to
read and a search to add songs, with "Guest · you can add songs"; transport,
seek, volume, rooms, the queue's own controls, End and the playlists are not
drawn. Homeframe for TV is checked on the server the same way.

## Voice

A tablet's wake word talks to Home Assistant's Assist, which acts as Home
Assistant's own user, not through Homeframe: on a Kid or Guest tablet, "unlock
the front door" would work. So on a screen whose profile is **Kid or Guest**
(an ended Guest included) the tablet's **voice assistant is off**, whatever its
own setting says:

- the tablet is told so in its config (`voice.enabled: false`, `held_by`), and
  is asked to read it again the moment the profile changes;
- it cannot be turned on while the profile holds: the admin's switch is off and
  grayed out with a note saying why, and the server refuses a request to turn
  it on;
- the setting you chose is kept, and comes back when the screen's profile is
  Adult, Admin or Simple again.

Voice **search** (the microphone button for music on walls, tablets and TVs)
stays: it runs Home Assistant's speech-to-text only (`assist_satellite.ask_question`
with no answers), so no intent runs and nothing in the house is controlled by it.
Homeframe for TV has no voice assistant of its own.

**Requesting a movie or show by voice** (`homeframe.request_media`,
[help/overseerr.md](help/overseerr.md)) is checked by who is speaking when Home
Assistant knows (a Kid or Guest person is refused), and otherwise by where. A
satellite doesn't say who is speaking, so a request from an unknown voice is an
adult's, as before, unless the call names the satellite that heard it (the
voice intent does this itself): when any screen in that satellite's room (its
Home Assistant area) is a Kid or Guest screen, nothing is requested and the
answer is "Requests need an adult". This is deliberately simple: it goes by the
room, not the voice, so an adult asking in the playroom is refused too.

## Refusals are written down

Each refusal goes to the audit trail (**Settings → Activity**) with the screen
or person, the profile and what was refused. The Permissions page lists the last
ones. A child pressing the same locked button twenty times is one line, not
twenty: repeats within 30 seconds are counted, not repeated.

## Options per profile

For **Kid**, **Guest** and **Simple** you can change:

- **What they may switch**, by kind: lights, switches, fans, blinds and shades,
  heating and cooling, TV and music, lists, calendars, vacuums; and, for Simple
  only, scenes and scripts, and locks and alarm.
- **Rooms**: every room, or the ones you tick, plus (on a screen) the room the
  screen is in.
- **TV and music hours** (Kid): one or more windows, such as 7:00–8:00 and
  16:00–19:30 on school days. None set means any time.

Admin and Adult have no options: they are what Homeframe always did.

## Stored where

One record, `permissions`, in the configuration store (and in backups):

```json
{
  "screens": {"panel:playroom": {"profile": "kid"},
              "tv:guest_room": {"profile": "guest", "expires": "2026-12-27"},
              "panel:living": {"profile": "adult", "music": "queue", "play_next": true}},
  "people":  {"person_sam": {"profile": "kid"}},
  "tweaks":  {"kid": {"kinds": ["lights", "media", "lists"], "media_hours": [{"start": "16:00", "end": "19:30"}]}},
  "guest_queue_limit": 3,
  "guest_badges": false
}
```

An install with no record is every screen and person Adult.

## Defaults chosen for now

These are the defaults for now; the owner may revisit them.

| Question | For now |
| --- | --- |
| Visitors on your Wi-Fi (the guest board, not signed in) | **Adult**, as before, until you give them a profile |
| A Guest past its last day | Can do **nothing** until an admin changes its profile; it does not become Adult |
| Scripts and scenes on Kid and Guest | **Blocked**. A list of scripts an admin vouches for is a follow-up |
| Homeframe for TV | Enforced on the server; hiding the TV's controls is a follow-up |
| What a profile can see | Unchanged beyond Guest's cameras |
| "Screen settings" | The tablet's volume levels only |
| Admin and Adult on a screen | The same |

## Not covered (yet)

- **Home Assistant's own app and dashboards.** This is Homeframe's screens only.
- **What a screen can see.** Profiles decide what may be *done*; a Guest screen
  also hides cameras, but it still shows the board's other states (who is home,
  for example). Put a guest screen on a guest board for that.
