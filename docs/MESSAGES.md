# Messages for people

Send a message to a **person** or a **room**, not to a device: "tell Sam the
package is here". Homeframe decides where it shows, holds it while there is
nowhere good to show it, and takes it off every screen once somebody has seen
it.

Send one from the admin (**Household → Send a message**), from Home Assistant
(the `homeframe.notify_person` action), or from anything that holds an
integration API token (`POST /api/integration/v1/notify_person`), or an API key,
its webhook or an AI assistant with the `screens` scope (the action
`notify_person`, [AUTOMATION-API.md](AUTOMATION-API.md)). The last
messages, and what became of each one, are under **Settings → Activity**.

## Where a message shows

A message to a **person** goes where its **Where** says (below). Where they
are, the default, is, in this order:

1. **The screens in the room they are in**, as **Where is everyone** places
   them (`sensor.homeframe_<person>_room`). Every wall and tablet there that
   has its page open shows it, and the TVs there show it as a chip.
2. **Their phone**, when no screen in that room can show it (they are out,
   their room has no screen, or Homeframe does not know their room) and they
   have a phone: the Homeframe app paired as theirs, Homeframe signed in on a
   phone (an account linked to them under **Rooms & people → Accounts**), or
   notifications to their phone (below).
3. **Every screen in the house, privately**, when they are home but Homeframe
   does not know their room and they have no phone signed in. Those screens
   say "Message for Sam" and show the words only when somebody taps **Show**.
4. Otherwise it **waits until they are home**, then goes to the first of the
   above that fits.

A message to a **room** shows on every screen in that room, walls, tablets and
TVs alike. A room with no screens is refused when the message is sent, so
nobody waits for a message that can never show.

### Where: their room, their phone, or both

Each message to a person can say where it goes (**Household → Send a message →
Where**, `deliver` in the API and the Home Assistant action). A message that
does not say follows the person's own default, under **People → the person →
Messages go to**.

| Where | `deliver` | Goes to |
| --- | --- | --- |
| **Where they are** (the default) | `auto` | The rule above: the screens in their room, else their phone, else every screen privately, else it waits. |
| **Their phone** | `phone` | Only their phones: the Homeframe app paired as theirs, Homeframe signed in on their phone, and their phone notifications. Never a room's screen. A Homeframe app that is closed shows it as a notification at its next check, or at once when opened; with phone notifications it arrives at once. |
| **Both** | `both` | The screens in the room they are in and their phone at once. Out, or their room asleep, it is their phone alone. With no phone it is the default rule. |

**Seen once, gone everywhere** still holds: Got it on the room's screen takes
it off their phone, and Got it on the phone takes it off the room's screens.

**Their phone** for somebody with no phone at all is refused when sent ("Sam
has no phone with Homeframe…"); the admin grays it out and says why. A person
whose own default is **Their phone** but who has no phone gets the default
rule instead, so a message never waits for a phone that does not exist.

The route is worked out again every few seconds, so a message follows its
person: Sam walks from the kitchen to the office and the message moves with
them, off the kitchen wall and onto the office tablet.

## Notifications on their phone

For a message that reaches their phone at once, open or not, set **People →
the person → Phone notifications** to one or both of:

| Service | What to set | What arrives |
| --- | --- | --- |
| **The Home Assistant app** | Its notify service, `notify.mobile_app_<phone>`. Homeframe suggests the one that matches their device tracker. Needs Homeframe connected to Home Assistant. | A notification with the words and a **Got it** button. |
| **ntfy** | The ntfy server (your own, or `https://ntfy.sh`), a topic, and an access token if the topic is protected. The token is kept encrypted on the server and never shown again. | A notification with the words and a **Got it** button. |

Both come through the phone's own notification service. Homeframe adds no
Firebase of its own.

- **Once.** Each message is sent once, when it first goes to their phone. A
  restart does not send it again.
- **Its words, always.** The phone is theirs; the privacy setting is for shared
  screens.
- **Urgent** is sent at high priority (time-sensitive on iPhone, priority 5 on
  ntfy). Quiet hours are the route's: a message the route keeps for morning is
  not sent at night.
- **Got it** on the notification marks it seen everywhere. A tap opens the
  Homeframe app when one is paired to them (and marks it seen), else the
  house's public address (the first domain name under **Settings → Network →
  Names this server answers to**), which marks it seen and opens their board.
  With no public address, the notification has no link.
- **Seen elsewhere**, the Home Assistant app's notification is taken off the
  phone.
- The Homeframe app's own check stays as the fallback, and it does not show a
  message a second time that the Home Assistant app or ntfy already showed.

The **Got it** links carry a key made for that one message, so ntfy's button
works from the phone without signing in. Behind a sign-in proxy (Authelia and
the like), let `^/api/messages/[a-f0-9]{12}/opened` through, as for the app's
own checks ([PROXY-SIGN-IN.md](PROXY-SIGN-IN.md)).

## Quiet hours

A screen in its night (Design → its night settings) or a room that is asleep
(Sleep and occupancy) does not get a message unless it is **urgent**. If the
only screens it could show on are quiet, the message waits until morning and
the history says so. An urgent message shows at once, even at night, as an
urgent alert does.

## A chime

A message that arrives on a room's screen plays **one soft chime** there, so
somebody looks up. Where the sound comes from depends on the screen:

| Screen | The chime |
| --- | --- |
| A Raspberry Pi, or the Homeframe app on a wall tablet | The screen plays it, quietly (a bedside tablet's volume is often all the way up). |
| A TV with the Homeframe app | The TV plays its own soft chime beside the message chip, at the TV's volume. |
| Any other screen (Fully Kiosk, another kiosk app, a browser) | The room's voice speaker (a Home Assistant `assist_satellite` in that area) plays a short chime as an announcement, so music dips under it instead of stopping. |

- **Once.** Each screen chimes for a message the first time it shows there.
  A screen that reconnects or reloads does not chime again; a message that
  follows its person into another room chimes there once.
- **Urgent repeats once.** An urgent message nobody has seen 30 seconds
  after its chime chimes once more.
- **Quiet hours.** A screen in its night or a room asleep does not get a
  message unless it is urgent, so it does not chime either; an urgent one
  chimes even at night. A room's speaker is never chimed while the room is
  asleep, unless the message is urgent.
- **Private messages** shown on every screen as "Message for Sam" do not chime
  (unless urgent), so the whole house does not ding for one person.
- **Phones** do not chime here: a phone notification makes its own sound.
- **A tablet used as a speaker** ([A tablet as a speaker](help/tablet-speaker.md))
  dips its music for three seconds while its screen chimes.
- **Turning it off:** a message sent with **Silent** (the admin's checkbox, or
  `silent: true` from Home Assistant and the API) never chimes. **Household →
  Send a message → Chime on screens** turns it off for the house, and a
  screen's console (**Message chime**) for that one screen.

## Seen once, gone everywhere

**Got it** on any screen (or Back or OK on a TV's chip) marks the message seen:
it leaves every screen, TV and phone at once, and the history says where it was
seen and when. Home Assistant hears `homeframe_message_seen` (`id`, `to`,
`screen`), so an automation can follow up.

A message that nobody sees **expires** (24 hours unless it says otherwise, at
most 7 days) and leaves the screens the same way.

## Privacy

A message to Sam on a screen in a room Sam is not in (case 3 above) never
shows its words until it is tapped: the screen shows "Message for Sam" and a
**Show** button. The words are not sent to that screen at all until then, so a
shared screen cannot leak them, even to somebody reading its page's code.
Once shown, **Got it** clears it as usual.

**Household → Send a message → Private messages** changes when this applies:

| Setting | A message to a person, on a screen... |
| --- | --- |
| **When they are not in the room** (the default) | in their room shows its words; anywhere else shows "Message for Sam" until tapped |
| **Always** | always shows "Message for Sam" until tapped, even in their room |
| **Never** | always shows its words |

Their phone always shows the words: it is theirs.

## Edge cases

| Case | What happens |
| --- | --- |
| The person is not known (no `person.*` with that id or name) | Refused when sent, with what to fix: "There is nobody called Sam here." The HA action fails with that message. |
| The room is not known, or has no screens | Refused when sent. |
| No screen anywhere has its page open | The message waits (shown in the history as waiting), and shows when one opens, if it has not expired. |
| Several people in one room | A message to Sam shows its words on the screens in Sam's room, even with others there (the default setting). Choose **Always** to hide the words until tapped. A message to the room is for everyone in it. |
| Two messages for the same person | Both show, newest first, on one card; each has its own **Got it**. |
| The person is placed in a room but sleeping, the message is not urgent | It waits for morning; it does not go to their phone instead. With **Their phone** or **Both** it goes to their phone. |
| **Their phone**, and their Homeframe app is closed | It is theirs at once; the app shows it at its next check (soon after it was last used, else every 15 minutes or so) or when opened. Phone notifications arrive at once. |
| Where is everyone is not set up for the person | Their phone, else every screen privately while their `person.*` says home, else it waits. |
| Homeframe restarts | Waiting and showing messages are kept and routed again. |

## From Home Assistant

```yaml
action: homeframe.notify_person
data:
  person: person.sam        # or a room: room: kitchen (an area)
  message: The package is here
  urgent: false             # optional; true ignores quiet hours
  hours: 24                 # optional; expires after this long
  deliver: phone            # optional; auto, phone or both (else their default)
  silent: false             # optional; true plays no chime on the screens
```

It answers with the message's `id` and where it went (`status`: `showing` or
`waiting`, and `reason`) when called with `response_variable`.

## What this is not

- **Not an alert.** House alerts (`homeframe.alert` with `notify`) have their
  own phone notifications; a message is for one person, on the screens around
  them or on their phone.
- **Not spoken.** Only a soft chime plays (see "A chime"); the words are
  never read aloud. Use `homeframe.announce` to speak.
