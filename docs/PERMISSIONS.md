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

The one exception is deliberate, narrow and temporary: an admin can give a
**Guest** (or Simple) person or wall screen one named lock, garage door or alarm
until a time (the sitter and the front door), after an explicit confirmation
([Temporary access](#temporary-access)). Never a Kid, never a TV or the visitors
on the Wi-Fi, never by voice, never "all the locks", for at most 7 days.

A thing counts as a lock, alarm, garage or door when it is:

- a `lock.*` or `alarm_control_panel.*` entity;
- a cover whose device class is `garage`, `gate` or `door` (a cover Homeframe
  knows nothing about counts too, so an unknown cover is refused, not allowed);
- a switch, button, input boolean, valve, siren or cover whose id or name says
  garage, gate, lock, unlock, alarm or door (`switch.garage_opener`,
  `button.front_gate`), because openers are often relays;
- anything whose id says garage.

Scripts, scenes and automations are not offered to Kid and Guest as a kind:
"Movie night" could unlock a door. Only the ones an admin approves by name can
run, and Homeframe reads each of those in Home Assistant and refuses it while it
touches any of the above ([Approved scenes and scripts](#approved-scenes-and-scripts)).
Calls aimed at an area, a device, a label or `all` rather than at named things
are refused too, because Homeframe cannot check what such a call would reach.

The same test guards what **finishing chores** can switch
([Chores the house knows about](help/chores.md)). A child ticking their last
chore makes Homeframe turn something on, so an unlock can only name a switch or
a helper that is none of the above. The admin's form does not offer the others,
the server refuses one that is typed in, and it checks again each time before
it switches, in case the switch was renamed "Garage door" since. The call goes
through the same service-call funnel as a tap, as the server's own action
(`chores:<unlock>`), and is written to Activity.

## Approved scenes and scripts

A Kid or Guest profile can be given particular scenes and scripts, under
**Rooms & people → Permissions → Profile options → Approved scenes and
scripts** (entity ids, `scene.movie_night, script.bedtime_story`). It is one
list per profile: the profile's screens may tap them, and its scoped voice may
run them ([Voice](#voice)). No other scene or script runs for that profile.

The hard rule still holds. Homeframe reads what each approved one does in Home
Assistant, the same way its script and scene editors do, and refuses it while
anything it would do touches a lock, the alarm, a garage door, a gate or a
door, by the same test the taps get ([The hard rule](#the-hard-rule)):

- **a script:** every step of its sequence, through `choose`, `if`, `repeat`,
  `parallel` and `sequence`; each service call's targets, where an area, a
  device or a floor stands for every entity of that kind in it; device actions
  (a lock's "unlock"); a call that names nothing, by its name
  (`rest_command.open_garage`); and the scripts, scenes and automations it runs
  or triggers in turn, to any depth;
- **a scene:** every entity it sets;
- **an automation** a script triggers or turns on: its actions, the same way.

What Homeframe can't read is refused, not guessed: a target or a service worked
out by a template, a label as a target, a blueprint script, a scene whose
entities Home Assistant doesn't list (some integrations' scenes), or a step of
a kind it doesn't know. Firing an event is not followed: an automation that
listens for it is its own configuration, as a sentence trigger is for the voice.

**When it checks:**

- when you save the list: approving one that touches a lock is refused, and the
  page says what it reaches and through which scripts;
- whenever Home Assistant reloads its scripts, scenes or automations (saving
  one in its editor does), its registries change (a cover's device class, a
  rename), it reconnects, and every half hour.

Until a check has said yes (Homeframe just started, Home Assistant away), the
scene or script does not run. One that a later check refuses stops running at
once, is drawn off the profile's boards, and the refusal is written to the
audit trail. Under each approved one the Permissions page says **Allowed**, or
why not.

## Screens and people together

A wall screen in the kitchen is shared: nobody signs in to it, so the **screen's
profile** is what counts. A phone is personal: a person signs in to Homeframe on
it, and their **person's profile** is what counts. When both apply, Homeframe
uses both, and refuses what either refuses (the *intersection*): a Kid person on
an Adult screen is a kid, and an Adult person on a Guest screen is a guest.

A tap is either a screen's (its sign-in key) or a person's (their session),
never both at once, so on a wall it is the screen's profile and on a phone the
person's. A person's own app on their phone (paired as theirs) is theirs: their
profile applies, and the phone's own profile too if an admin gave it one. The
check takes a list of profiles and refuses what any of them refuses, so a
screen that also knows who is standing at it only ever narrows what is allowed.
Today the one place a shared screen knows who it is, is their voice
([Unknown voices](#unknown-voices-on-an-adult-tablet)).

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

## A person's own rooms

A person's profile can name **their own rooms**: "Mia: her bedroom". Set them
on the [Who can do what](#who-can-do-what) page: choose the person, then tick
their rooms. Precisely:

- **What they add:** rooms, for the room-scoped things the person's profile may
  switch (lights, fans, blinds, heating and cooling, and so on), in addition to
  the rooms the profile already allows. They never add a kind of thing: a Kid
  whose profile has no heating gets no thermostat in her bedroom. A profile
  that already allows every room (Kid and Simple as they come) is unchanged.
  Locks, the alarm and the garage are not rooms: the hard rule holds.
- **On their own phone** (signed in, or their personal app): the person's
  policy, which is their profile's rooms plus their own rooms. A phone is in
  no room, so a Guest person on their phone has their own rooms and nothing
  else.
- **At a shared screen that knows it is them** (their voice, below): their
  profile, in the screen's room plus their own rooms. If the screen has a
  restricted profile of its own (Kid, Guest, Simple, or less of the music),
  that applies too and **the stricter rule wins**: Mia's bedroom is not
  switched from the playroom's Kid tablet, whose voice is the playroom's. On
  an Adult screen there is nothing stricter, so Mia's own policy is what
  holds.
- **Taps on a shared screen** are the screen's: a wall does not know who
  tapped it, so a person's rooms (and their limits) are not used there.

Only people have rooms of their own; a screen's room is where it is, and a
record that gives a screen rooms is refused.

## One person's overrides

A profile is shared: changing what Kid may do changes it for every Kid. An
**override** changes one kind of thing for **one person**, over their profile.
On [Who can do what](#who-can-do-what), choose the person, then under
**Overrides for** them pick what and **Always allowed** or **Never allowed**,
press **Add override**, and save the page. Each override is listed there with
**Clear**; a cell an override decides says **Override: allowed** or
**Override: not allowed**; clearing it puts the person back on their profile.

What an override can be: a kind of thing (lights, switches, fans, blinds,
heating and cooling, TV and music, lists, calendars, vacuums), the cameras, or
the music. That is the whole list. It is **never** a lock, the alarm, a garage
door, a gate or a door, never a scene or a script, never one thing by name and
never the admin pages: a record that asks for one of those is refused when it
is saved (422), and the check would not read it if it were stored by hand.

The order, and **deny wins**:

1. The person's profile (and their [own rooms](#a-persons-own-rooms)).
2. **Always allowed** adds the kind in the rooms the profile already has (the
   cameras; the music in full). It adds nothing an admin could not give as a
   [temporary grant](#temporary-access) without a confirmation, it keeps a
   Kid's TV and music hours, and it does nothing for an Adult or an Admin, who
   already have all of it.
3. Live temporary grants.
4. **Never allowed** takes the kind away, last, so it wins over the profile,
   over **Always allowed** and over a temporary grant, including one that
   names the very thing. Denying **TV and music** takes the music with it.

Where it holds:

- **On the person's own phone and sign-in**, like their own rooms and grants.
  An Adult or Admin who is denied something gets a policy that restricts that
  alone; everything else, the front door included, is as before. A call aimed
  at a room or a device instead of named things could reach what was denied,
  so it is refused for that person too.
- **By voice, where the house's voice ID knows a Kid or Guest person:** what
  they are denied leaves their voice too. An allow adds nothing by voice, as a
  grant adds nothing. An Adult's voice is Home Assistant's own assistant and
  is not held by a deny.
- **Not at a shared screen:** a wall's taps are the wall's. An allow never
  loosens a Kid or Guest screen the person stands at, and a deny does not
  follow them to an Adult wall. A guest past their last day gets nothing.
- **Inside a scene, a script or an automation too:** what the person runs is
  followed through Home Assistant's definitions, the same walk an
  [approved scene](#approved-scenes-and-scripts) gets, to everything it would
  act on. One that reaches what they may never use is refused for them, and
  says which thing: "Movie Night uses Living Room TV, which you may never use"
  (Activity: "Sam (Adult) was not allowed to use “Movie Night”: it uses
  “Living Room TV”, which they may never use."). **Never allowed** the cameras
  reaches a camera inside, and the music the speakers inside. One Homeframe
  can't read (a template, a label as a target, a blueprint, one not read yet)
  is refused for that person too, never guessed. It holds on their phone, in
  the service funnel, and in a Kid's or Guest's [approved list](#approved-scenes-and-scripts)
  by voice. Nobody else is affected: while nobody has a **Never allowed**,
  nothing is read. What each one does is read again when an override is
  saved, when Home Assistant reloads its scripts, scenes or automations,
  when it reconnects, and every half hour (at most 600 of them; past that,
  the rest are not read, so refused for that person).

Only an admin sets or clears one, and each change is a line in **Settings →
Activity** ("Alex set an override: Sam may never see the cameras."). Stored in
the `permissions` record as `overrides` (person, then capability, then `allow`
or `deny`); a house with none stores nothing and behaves as before. If the
record is ever unreadable, every **Never allowed** that still reads is kept
and every **Always allowed** is dropped.

## Temporary access

An admin can give a **person or a screen** one more thing **until a time**:
"the sitter can use the front door until 9:00 PM", "the guest room can change
the heating in the hallway this weekend". Under **Rooms & people →
Permissions → Temporary access** (or **Give for a while** on a row of
[Who can do what](#who-can-do-what)) choose who, what and until when.

What can be given:

- a kind of thing (lights, switches, fans, blinds, heating and cooling, TV and
  music, lists, calendars, vacuums), in the rooms the profile already has or in
  the rooms you tick;
- the cameras, or full control of the music;
- particular things by name (`light.porch`), including a lock, a garage door
  or the alarm (below). Scenes, scripts and automations cannot be given: a
  script can do anything, and [Approved scenes and scripts](#approved-scenes-and-scripts)
  is their road.

How it holds:

- **Added, never more:** a grant adds what it names to the profile of the one
  it is given to, and nothing else. A person's grant is the person's (their
  phone, their voice); a screen's is that screen's. When a screen and a person
  both apply, each keeps its own grants and the stricter still wins.
- **Expires by itself:** the check reads only the grants that are live at the
  moment of each call, so from its time on it allows nothing, on every road
  (taps, phones, TVs, the service funnel, the API). It is kept in the admin,
  marked as ended, and its expiry is written to Activity.
- **Revocable:** **End now** ends it at once.
- **Audited:** each grant, each early end and each expiry is a line in
  **Settings → Activity** ("Alex let Sam use Front Door Lock until Dec 4, 9:00 PM").
- **Bounded:** at most 31 days ahead; a lock, the alarm or a garage door at most
  7 days. A time that has passed, or a person or screen the house does not
  have, is refused. A guest past their last day gets nothing from a grant.
- **Never a delete, never a target Homeframe can't see** (an area, a device, a
  label), never through another domain's service (a script aimed at a lock).

### Locks, the alarm and the garage

A grant that names a lock, an alarm panel, a garage door, a gate or a door (by
the same test as [the hard rule](#the-hard-rule)) is **sensitive**:

- **Never the default:** nothing is ticked for you; each one is chosen by name.
  There is no "all the locks".
- **Confirmed:** the first request is refused (428) with a token for exactly
  that grant (who, what, until when); the page shows what it would reach and
  gives it only when you press **Yes, give this access**, which sends the token
  back. A token does not confirm any other grant.
- **Never to a Kid** (person or screen), **never to a TV or the visitors on the
  Wi-Fi.** A grant stored for a Guest who later became a Kid opens nothing.
- **Never by voice:** one is never [given by voice](#grants-by-voice), the
  scoped voice ignores grants, and a lock by voice is
  refused as always.
- **Asked again at the check:** a grant stored for a TV or the visitors that
  names a lock is not read, whatever the record says.
- The board shows the Doors sheet's controls while such a grant lasts; the
  server still refuses every door it does not name.

Stored as its own record, `permission_grants`, beside `permissions` (in
backups): the live grants and the last 50 that ended.

### Grants by voice

A grown-up can give a kid or a guest something for a while by voice: "let Sam
use the TV for an hour", "let Mia use the lights for 30 minutes", "let Sam watch
TV for half an hour", "give Sam the TV for an hour", "give the lights to Mia for
30 minutes". It is a temporary grant like any other: listed under
**Temporary access** with **End now**, in Activity ("Alex let Sam use the TV
and music until 7:45 PM."), and it ends by itself. It needs the Homeframe
integration's `HomeframeGrantAccess` intent ([household actions](HOME-ASSISTANT.md#household-actions-by-voice)).

Who may give it, checked first and failing closed:

- **A grown-up Homeframe recognizes**, by the rules a
  [grown-up's voice on a Kid tablet](#a-grown-ups-voice-on-a-kid-tablet) goes
  by: the house's voice ID heard them in the last 45 seconds, or Home
  Assistant knows the user of the conversation (a typed Assist), and that is
  a household person who is not a kid, with the Adult or Admin profile. When
  either one names a kid, a Kid or a Guest, nobody is. With no voice ID set up,
  a wake word on a satellite is nobody: "Only a grown-up I recognize can give
  access by voice."
- **Never through a Kid or Guest screen's voice** (the scoped assistant
  refuses it, written down like any refusal), nor from an unknown voice on an
  Adult tablet that holds those to a cautious profile. A grown-up on a Kid
  tablet whose profile gives a grown-up's voice full access is the house's
  own assistant for that request, so it works there.

What may be given:

- **Only something non-sensitive:** the lights, switches, fans, blinds,
  heating and cooling, the TV and music, the music, the lists, the calendars
  or the vacuums, in the rooms the person's profile already has. **Never by
  voice:** a lock, the alarm, the garage, a gate, a door, the cameras or the
  admin pages ("I can't give the locks by voice. An admin can give that in
  Homeframe's Permissions, with a confirmation."), and never a scene, a
  script or one thing by name. A door word anywhere in what was said ("the
  front door light") is a door.
- **Only to a kid or a guest** (a household person with the Kid or Guest
  profile), never to the speaker, never to a guest past their last day, and
  never past an admin's **Never allowed** for that person ("An admin set
  that Mia may never have that").
- **For a length that was said:** at least a minute and at most a day ("for a
  while" is asked about: "For how long?"). Longer is the admin's page.

Where it goes: a person's grant is theirs (their phone and their voice). A TV
doesn't know who is watching, so "use the TV" said in a room with a Kid or
Guest TV, or "use the playroom TV" from anywhere, gives **that TV** the TV and
music, and the TV shows how long is left. A TV that is asked for but not
found ("Which TV?", "There's no TV in the kitchen") is asked about, never
given to someone else instead.

### On a TV

A grant to a TV is drawn as well as enforced. While it lasts, the things it
names join the TV's **quick controls** (after its own), so a lamp the TV's
setup never listed has a control to press, and a control its profile hid comes
back. The TV's config says what was given and until when (`access.granted`).
When the grant is given, ended early or runs out, the server sends the TV its
config again within seconds, and the control leaves the screen; whatever a TV
still draws, the server refuses the press from the grant's time on. A grant of
a kind of thing (the lights in a room) has no one control to add: the TV's own
buttons for that kind work while it lasts. A TV is never given a lock.

While a grant lasts, the TV's home screen says what was given and how long is
left, under its quick actions ("TV and music · 42 min left"; "Reading lamp ·
until 9:00 PM" past two hours, in the TV's own 12- or 24-hour clock), and a
quick control a grant added says its time left under its state. It counts
down on the TV's own clock and goes when the grant ends, without waiting for
the server.

## Who tapped a shared screen

A wall does not know who is standing at it, and Homeframe does not guess. What
it can say, it writes down. Whenever a **guarded control** runs from a screen
(a lock, the alarm, a garage door, a gate or a door, or anything a board asks
a PIN for), **Settings → Activity** gets a line that says who, as far as that
is known:

| What happened | What Activity says |
| --- | --- |
| A PIN was typed and was right | "Someone at the screen “Kitchen” opened “Front Door Lock” with Alex's PIN." The name is the account the PIN belongs to. |
| No PIN was asked for | "Someone at the screen “Kitchen” locked “Front Door Lock”. No PIN was asked for, so there is no name." |
| The screen is a person's own app | "Sam locked “Front Door Lock” from their own app, “Sam's phone”." |
| A wrong PIN was typed | "Someone at the screen “Kitchen” typed a wrong PIN for “Front Door Lock”." |

Precisely:

- **Never from presence.** Who is home, who is in the room, whose phone is
  nearby and who is signed in elsewhere are not used. A name comes only from a
  PIN that was typed or from the sign-in of a personal app.
- **A PIN names its account, not a face.** Anyone who knows Alex's PIN is
  written down as Alex's PIN. Each adult sets their own PIN (**Your account →
  PIN for sensitive actions**), and a wall's PIN pad accepts any adult's: the
  one typed is whose it was. An adult is an admin account, or an account
  linked to a person who is not marked as a kid (the same test as approving
  chores and the household inbox). A child's PIN, or one on an account linked
  to nobody, opens nothing at a wall.
- **A house from before keeps its wall PIN.** Until this, a wall took one
  PIN: the first account's that set one. While no adult has a PIN of their
  own, that PIN still works at the walls as **the household PIN**, and
  Activity says "with the household PIN", never the account it is on. Your
  account's PIN section asks each adult to set their own; the household PIN
  stops opening anything at a wall the moment the first adult does.
- **One PIN, one person.** A PIN somebody else in the house already has is
  refused when it is set ("Someone in the house already uses that PIN"),
  without saying whose; the refusal is written to the audit trail
  (`pin.taken`). Since each refusal still says that *some* account has that
  PIN, an account gets five of them a day, then setting a PIN waits until
  tomorrow: a child's phone cannot walk the four-digit PINs to find a
  grown-up's.
- **The same limits as before.** Wrong PINs at a wall count as they did: the
  per-screen ceiling on calls for the board, and on the basic page five wrong
  PINs in ten minutes (or twenty in a day) lock that screen's pad for every
  adult's PIN at once.
- **The PIN is never written:** not in the audit trail, not in the logs.
- **No check changed.** The PIN is asked for and verified exactly as before,
  the profile is still asked first, and a refused tap is a refusal
  ([Refusals are written down](#refusals-are-written-down)), not one of these.

The audit action is `control.guarded`; its detail carries `by` (`pin`,
`account` or `nobody`), `account`, `screen` and `what`.

## Unknown voices on an Adult tablet

With the house's **voice ID** set (Scoped voice → **The house's voice ID**), an
Adult tablet can hold a voice it does not recognize to a **cautious profile**
(Kid or Guest) instead of the screen's own Adult. Choose it per tablet under
**Screens**: **Unknown voices: as Kid** or **as Guest**. Off unless chosen; with
no voice ID it changes nothing.

When it is on, the tablet's voice goes through the [scoped assistant](#voice),
exactly like a Kid or Guest tablet's, and for each request:

| Who the voice ID says spoke | Held to |
| --- | --- |
| A household Adult or Admin | the house's own assistant (as before) |
| A Simple person | the house's own assistant, as on a Simple screen |
| A Kid or Guest person | **their** profile's voice, in this room and [their own rooms](#a-persons-own-rooms) |
| Nobody it knows, a word older than 45 seconds, or a household kid with no profile of their own | the cautious profile, in this room |

Fail closed, as before: the tablet's voice is off (`held_why: routing`) until
the Homeframe integration reports that its satellite runs through the scoped
pipeline, and when Homeframe can't be reached nothing runs. The hard rule holds
whoever speaks: a lock is refused unless the voice is a known grown-up's.

## Who can do what

**Rooms & people → Permissions → Who can do what** is one table: every person
and every screen against **rooms and lights, heating and cooling, cameras,
locks and the garage, the alarm, music, the calendar and admin**. Each cell is
the server's own answer, read off the same policy the check uses (with each
person's own rooms and the live grants in it), so the page cannot say
something the server would not do. Choose a name to read each cell as a
sentence ("Mia can turn lights on and off in Bedroom.", "The screen can use
Front Door Lock. Given until 9:00 PM.") and where it applies.

It edits what decides it: the row's profile, a person's own rooms, a person's
[overrides](#one-persons-overrides), and **Give for a while** per cell (a
temporary grant). A change not yet saved is shown as
it would be: the server works the table out for the unsaved copy without
saving anything (`POST /api/permissions/matrix`).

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
  (`/api/media/request`), deleting things, screen settings and cameras
  (the cameras' stream socket, `/api/frigate/mse`, included);
- music mode's routes on the TVs' own listener, by the TV's device token, and
  each music route's own check of what a "queue only" caller adds
  (`backend/homeframe/api/music_mode.py`, `api/music.py`, `music/guest.py`).

A refused action never reaches Home Assistant.

## Custom tiles

A custom tile ([CUSTOM-TILES.md](CUSTOM-TILES.md), off until switched on) is code that did not come with Homeframe, so it gets less than any profile, never more:

- It reads only the entities an admin bound to it on that board, and calls only the actions an admin ticked there. The server checks every call against that (`tiles/grants.py`) before anything else.
- A call that passes then goes through everything on this page like any press on that screen: the board's scope, the screen's or person's profile, the hours, the hard rule. A custom tile on a Kid screen can do no more than the Kid.
- Locks, the alarm, garage doors, gates and doors are **never** switchable by a custom tile, and neither are scripts, scenes or automations. A temporary grant to a person does not extend to a tile, and a tile can never supply a PIN.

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

**Homeframe for TV** is checked the same way on the server, and a Kid or Guest
TV is served what it may use the way a wall is served its board (#66):

- its config comes without the quick controls and one-press buttons its profile
  could never use (no **Lock up** or **Close the garage**, no Goodnight countdown
  a Kid's kinds don't cover, no button for a scene nobody approved);
- its alert chips come without the buttons it may not press: it is told the
  front door is unlocked, without **Lock it**;
- its config's `access` says the rest (`profile`, `doors: "status"`, `blocked`,
  `ask`, `ended`), and the app draws locks, the alarm and the garage as status
  only, and the lights, the heating and the quick controls it may never switch
  without their controls.

Saving a TV's profile sends it its config at once. Hours are left out, as on the
walls: outside TV time a control says so when pressed. A refusal from a
one-press button, a chip or any other control still shows its words on the
screen (**Ask an adult**, **Not available on this screen**).

**A restricted TV always goes through the server** (#113). A TV can reach Home
Assistant two ways: through this server, or "direct" with a Home Assistant
token of its own. A direct call never passes the server's check, so a TV whose
profile restricts anything (Kid, Guest, Simple, or an Adult TV given less of the
music) is never allowed it:

- its config is sent with `ha_transport: "proxy"` whatever its **Home Assistant
  connection** setting says, and `ha_direct: false`; the setting itself is kept,
  and applies again when the TV is Adult again;
- with `ha_direct: false` the app erases any Home Assistant token it holds, and
  does not fall back to direct when the server is away (it has no Home Assistant
  until the server is back, rather than an unchecked one);
- pairing it again or installing the app over ADB hands it no Home Assistant
  token;
- a change of profile sends it its config at once, so switching a TV to Kid
  takes its direct path away straight away.

The TVs share one Home Assistant token (**Settings → Network & sign-in → TVs**).
The app erasing its copy is the revocation; if you think a restricted TV's token
was copied off the box, make a new token in Home Assistant, delete the old one
and save the new one there.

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

**On a wall or a tablet** (#128): the Now Playing card follows the same
level (hello's `access.music`). Full control draws previous, play/pause, next
and the room's volume; queue only and no music show the track and what is up
next, and nothing to press.

**Guest added** badges: with `guest_badges` on, music mode's queue says which
songs guests added and who (the screen's or person's name) for screens with
full control. Off unless you turn it on.

What the screen shows: a queue-only screen draws what is playing, the queue to
read and a search to add songs, with "Guest · you can add songs"; transport,
seek, volume, rooms, the queue's own controls, End and the playlists are not
drawn. Homeframe for TV is checked on the server the same way.

## Intercom

Who may place and answer an [intercom](INTERCOM.md#who-may-call-and-answer)
call follows the profile of the screen, or of the person on their phone:

Whom a profile may call is a setting of each Kid, Guest and Simple profile
(Admin → Permissions → the profile → **Intercom**): "Rooms, people and
everyone at once", "Rooms and people", or "Nobody: answers only". As they come:

- **Kid**: calls rooms and people, not everyone at once.
- **Guest**: answers a call that rings on its screen, and places none; the
  screen has no Intercom entry.
- **Simple**: calls rooms, people and everyone, as an Adult does.
- **Access that has ended**: the screen is not rung at all.

Answering is not part of the setting: a screen always answers a call that
rings on it, until its access has ended.

The server refuses the rest (`403`, `not_permitted`), by voice as well.

## Voice

A tablet's wake word talks to Home Assistant's Assist, and Assist acts as Home
Assistant's own user, past every check Homeframe makes: "unlock the front door"
would work on any screen. So a **Kid or Guest** tablet keeps its wake word, but
its voice goes through the **scoped assistant** of the Homeframe integration
for Home Assistant, which does only what that profile allows.

### What they may ask

| | Kid | Guest |
| --- | --- | --- |
| Lights in the tablet's own room | yes | yes |
| Timers | yes | yes |
| Weather | yes | yes |
| The time and date | yes | yes |
| Add a song to the queue ("add Yellow Submarine to the queue") | yes, if its [music](#guest-music-queue-only) allows | yes (queue only) |
| Fans, blinds and shades, heating and cooling in the room | no (you can allow it) | no (you can allow it) |
| Shopping lists and notes | no (you can allow it) | no (you can allow it) |
| Messages to the household ("tell Sam dinner's ready", [MESSAGES.md](MESSAGES.md#by-voice)) | yes | no (you can allow it) |
| A camera on the screens of the tablet's own room ("show the front door camera", [household actions](HOME-ASSISTANT.md#household-actions-by-voice)) | yes | no |
| The calendar, the weather, the photos or the morning brief on the room's own screens, and taking it off them; "what's on today?" for the room | yes | yes |
| Add to a Homeframe list ("add milk to the shopping list") | with Shopping lists and notes | with Shopping lists and notes |
| Scenes and scripts | only [approved ones](#approved-scenes-and-scripts) | only approved ones |
| **Never**: locks, the alarm, garage doors, gates and doors; anything outside the room; announcements to other rooms; a message to a room; [requesting movies and shows](#requests-movies-and-shows); [giving somebody access](#grants-by-voice); scripts and scenes you did not list; anything else | | |

A refused request gets a calm spoken answer: **"That needs a grown-up."** on a
Kid tablet, **"That's not available on this screen."** on a Guest one. Nothing
runs, and the refusal is written down like any other (below), with the words
that were said. Something the assistant didn't understand runs nothing either.

The hard rule holds here as everywhere: a lock, the alarm, a garage door, a gate
or a door is refused whatever is ticked, by the same test the taps get. "Turn
on the lights" with no room means the tablet's room; "turn off all the lights"
reaches other rooms, so it is refused.

The same holds for what goes on screens: a Kid or Guest voice puts the
calendar, the photos or the brief on its own room's screens and no others
("show the calendar on the kitchen screen" from the playroom is refused, as is
"on every screen"), and hears today's calendar for its own room only. A camera
is stricter: a Kid or Guest voice puts no camera on any screen, its own room's
included, until an admin ticks **Show a camera on the room's screens** for the
profile's voice. Ticked, it reaches its own room's screens only, and only where
the profile may see the cameras at all (a Guest may not). Homeframe checks this when the action runs, whether it was heard by the
scoped assistant, by a satellite in a room with a Kid or Guest screen, or by an
AI agent's tool call. For a Kid or Guest tablet to understand these sentences,
copy the integration's `homeframe_actions.yaml`
([household actions](HOME-ASSISTANT.md#household-actions-by-voice)).

### Setting it

Under **Rooms & people → Permissions → Profile options**, Kid and Guest each
have a **Voice** section:

- **Voice assistant on**: off, that profile's tablets have no voice assistant
  at all (and it can't be turned on at the tablet).
- A checkbox per category, ticked as in the table above until you change them.
- Scenes and scripts: the profile's [approved list](#approved-scenes-and-scripts),
  the same one its screens use (a list saved here before moves there).
- **A grown-up's voice gets full access** (Kid only, off unless you turn it
  on; see below).

**Permissions → Scoped voice** lists each Kid and Guest tablet and whether its
voice is on, and why not when it isn't.

### How it works, and why this way

The tablet is an ESPHome voice satellite in Home Assistant, and Home Assistant
runs whichever Assist pipeline the satellite's **Assistant** select names. The
Homeframe integration (the version released with this Homeframe, [help](help/homeframe-integration.md))
adds a conversation agent, **Homeframe Scoped voice**, and keeps an Assist
pipeline that uses it, **Homeframe scoped voice**: a copy of your preferred
pipeline's speech-to-text, text-to-speech and language, with that agent and
"prefer handling commands locally" off. Every 30 seconds, and at once when
someone changes one by hand, it points each Kid or Guest tablet's Assistant
select at that pipeline, and puts back what was chosen before when the tablet
is Adult again.

For each request the scoped agent:

1. recognizes the words with Home Assistant's own sentence matcher, without
   acting on them, and works out which entities the intent would act on, the
   way Home Assistant's intent handlers do (only entities exposed to Assist);
2. asks Homeframe (`POST /api/integration/v1/voice/check`), which holds the
   profiles, the allow-lists and the hard rule, and writes down a refusal;
3. if allowed, hands the words to Home Assistant's built-in agent, which
   recognizes them the same way and acts. If not, it speaks the refusal.

Fail closed: Homeframe serves a Kid or Guest tablet `voice.enabled: false`
(with `held_by` and `held_why: routing`) until the integration reports that the
tablet's satellite runs through the scoped pipeline; a pipeline or select
changed in Home Assistant turns it off again until the integration puts it
back. When Homeframe can't be reached, the agent runs nothing ("I can't check
that right now"). A satellite that is not a Homeframe tablet but was pointed at
the scoped pipeline is held to the strictest screen in its room, or to the
Guest defaults.

The choices we did not make:

- **A filtered set of exposed entities for a dedicated pipeline.** Home
  Assistant exposes entities per assistant ("Assist", Alexa, Google), not per
  pipeline or satellite: what a Kid tablet could reach would be what every
  satellite in the house could reach.
- **Blocking on the Home Assistant side** (wrapping intent handlers,
  automations that undo things, hand-edited permissions). It needs changes to
  each house's configuration, can't tell a Kid tablet from a kitchen speaker,
  and would act after the fact.
- **The scoped agent**, chosen, runs before anything happens, works with any
  Home Assistant that has the integration, without hand-editing its
  configuration, keeps the decision and the audit trail in Homeframe next to
  the rest of the profiles, and is visible in Home Assistant (Settings → Voice
  assistants) and in Homeframe's admin.

What it costs:

- A Kid or Guest tablet's voice is Home Assistant's built-in assistant, not the
  house's preferred agent: an LLM agent's free-form answers are not available
  there, because Homeframe can only check requests it can see the targets of.
- Home Assistant runs **sentence-trigger automations** (an automation with a
  "Sentence" trigger) before any agent, on every pipeline. One that unlocks a
  door would also work from a Kid tablet. Homeframe cannot stop that, so it
  looks for them (permissions/sentences.py): while a tablet's voice is scoped,
  **Permissions → Scoped voice** lists every automation with a sentence trigger
  whose actions reach a lock, the alarm, a garage door, a gate or a door (by
  the walk the approved scenes get), or cannot be read, unless one of its
  conditions asks which device heard it (`trigger.device_id`). The fix is that
  condition, naming the grown-ups' devices. Read again when Home Assistant's
  automations are reloaded and every half hour. Blueprint automations are not
  read.

### A grown-up's voice on a Kid tablet

If the house has voice ID, a known adult speaking on a Kid tablet can get the
house's full assistant for that request. Off by default; to use it:

1. Under **Permissions → Scoped voice**, set **The house's voice ID** to the
   entity whose state names who spoke last: a `person.*`, a person's name, or
   `name@<unix time>` (the form some voice-ID speech-to-text add-ons write to an
   `input_text`). The word counts for 45 seconds. A helper may add the match
   score and the room it heard the voice in, `name@<unix time>@<score>@<area>`:
   a voice heard in another room than the one asking then counts as nobody.
2. Under the Kid profile's Voice section, turn on **A grown-up's voice gets full
   access**.

The speaker must be one of the household's people, not a kid, with the Adult or
Admin profile. A Home Assistant user known to the conversation (a typed Assist
in the companion app) counts the same way.

### Voice off, and voice search

The tablet's own switch (the screen's console → **Voice satellite**) still
turns its voice off. A Kid or Guest profile with **Voice assistant on**
unticked, and a guest whose last day has passed, keep it off whatever that
switch says (`held_why: profile_off` or `ended`); the setting you chose is kept
and comes back when the profile changes.

On the tablet, a scoped voice shows as a small **Voice: kid-safe** or **Voice:
guest** tag on the voice pill while it listens and answers, and at the top of
the app's PIN menu. A voice held off says why in the PIN menu only (**Voice is
off until it's set up** while the routing above is not in place); the room's
screen never shows a banner about it.

Voice **search** (the microphone button for music on walls, tablets and TVs)
stays: it runs Home Assistant's speech-to-text only (`assist_satellite.ask_question`
with no answers), so no intent runs and nothing in the house is controlled by it.
Homeframe for TV has no voice assistant of its own.

### Requests: movies and shows

**Requesting a movie or show by voice** (`homeframe.request_media`,
[help/overseerr.md](help/overseerr.md)) is never allowed through the scoped
assistant. Elsewhere it is checked by who is speaking when Home Assistant knows
(a Kid or Guest person is refused), and otherwise by where. A satellite doesn't
say who is speaking, so a request from an unknown voice is an adult's, as
before, unless the call names the satellite that heard it (the voice intent
does this itself): when any screen in that satellite's room (its Home Assistant
area) is a Kid or Guest screen, nothing is requested and the answer is
"Requests need an adult". This is deliberately simple: it goes by the room, not
the voice, so an adult asking in the playroom is refused too.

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
- **Approved scenes and scripts** (Kid and Guest): the ones it may run, from
  its screens and by voice ([Approved scenes and scripts](#approved-scenes-and-scripts)).
- **Voice** (Kid and Guest): on or off, what the scoped assistant may do by
  category, and (Kid) a grown-up's voice ([Voice](#voice)).

Admin and Adult have no options: they are what Homeframe always did.

## Stored where

One record, `permissions`, in the configuration store (and in backups):

```json
{
  "screens": {"panel:playroom": {"profile": "kid"},
              "tv:guest_room": {"profile": "guest", "expires": "2026-12-27"},
              "panel:living": {"profile": "adult", "music": "queue", "play_next": true}},
  "people":  {"person_sam": {"profile": "kid"}},
  "options": {"kid": {"kinds": ["lights", "media", "lists"], "media_hours": [{"start": "16:00", "end": "19:30"}],
                       "scenes": ["scene.bedtime", "script.movie_night"],
                       "voice": {"allow": ["lights", "timers", "weather", "time"], "adult_voice": true}},
              "guest": {"voice": {"enabled": false}}},
  "guest_queue_limit": 3,
  "guest_badges": false,
  "voice_speaker_entity": "input_text.voice_last_speaker"
}
```

With #126 an assignment can also carry a person's own `rooms`
(`"person_mia": {"profile": "kid", "rooms": ["mia_bedroom"]}`) and an Adult
tablet's `unknown_voice` (`"panel:kitchen": {"profile": "adult", "unknown_voice": "guest"}`).
Temporary grants are their own record, `permission_grants`:

```json
{
  "grants": [{"id": "3f9a1c2b7d10", "to": "person:person_sitter", "capability": "things",
              "entities": ["lock.front_door"], "until": "2026-12-04T21:00:00-08:00",
              "sensitive": true, "note": "Sitter", "created_by": "alex",
              "revoked_at": null}]
}
```

An install with no record is every screen and person Adult.

## Defaults chosen for now

These are the defaults for now; the owner may revisit them.

| Question | For now |
| --- | --- |
| Visitors on your Wi-Fi (the guest board, not signed in) | **Adult**, as before, until you give them a profile |
| A Guest past its last day | Can do **nothing** until an admin changes its profile; it does not become Adult |
| Scripts and scenes on Kid and Guest | Only the ones an admin approved, and only while each one's check against Home Assistant says it touches no lock, alarm, garage door or door |
| Kid and Guest tablets' voice | **Scoped**: lights in the room, timers, weather, the time, adding songs; a grown-up's voice off |
| Homeframe for TV | Enforced on the server, and served only what it may use (#66); a restricted TV always goes through the server, with no Home Assistant token (#113) |
| What a profile can see | Unchanged beyond Guest's cameras |
| "Screen settings" | The tablet's volume levels only |
| Admin and Adult on a screen | The same |
| A person's own rooms on a shared screen | Only when the screen knows it is them (their voice); a restricted screen's own rule still wins |
| Temporary grants | Up to 31 days; locks, the alarm and the garage up to 7 days, never to a Kid, a TV or the visitors, confirmed, never by voice |
| Unknown voices on an Adult tablet | Off until chosen per tablet; needs the house's voice ID |

## Not covered (yet)

- **Who is tapping a shared screen.** A wall does not know who tapped it, so a
  person's rooms, limits, overrides and grants apply on their phone and by
  voice, not to taps on a shared screen (the screen's profile holds there).
  A guarded control used from a wall is [written down](#who-tapped-a-shared-screen)
  with the account whose PIN was typed (each adult has their own); a PIN
  says whose it is, not who is standing there.
- **A Kid's or Guest's own grants by their voice.** The scoped voice does not
  use temporary grants or allow overrides at all, so neither opens anything
  by a kid's or a guest's voice (a grown-up can [give one by voice](#grants-by-voice)).

- **Home Assistant's own app and dashboards.** This is Homeframe's screens only.
- **What a screen can see.** Profiles decide what may be *done*; a Guest screen
  also hides cameras, but it still shows the board's other states (who is home,
  for example). Put a guest screen on a guest board for that.
