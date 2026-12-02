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

A message to a **person** goes, in this order, to:

1. **The screens in the room they are in**, as **Where is everyone** places
   them (`sensor.homeframe_<person>_room`). Every wall and tablet there that
   has its page open shows it, and the TVs there show it as a chip.
2. **Their phone**, when no screen in that room can show it (they are out,
   their room has no screen, or Homeframe does not know their room) and they
   have signed in to Homeframe on a phone (an account linked to them under
   **Rooms & people → Accounts**). Homeframe sends no push notification: the
   phone shows the message the next time Homeframe is open on it.
3. **Every screen in the house, privately**, when they are home but Homeframe
   does not know their room and they have no phone signed in. Those screens
   say "Message for Sam" and show the words only when somebody taps **Show**.
4. Otherwise it **waits until they are home**, then goes to the first of the
   above that fits.

A message to a **room** shows on every screen in that room, walls, tablets and
TVs alike. A room with no screens is refused when the message is sent, so
nobody waits for a message that can never show.

The route is worked out again every few seconds, so a message follows its
person: Sam walks from the kitchen to the office and the message moves with
them, off the kitchen wall and onto the office tablet.

## Quiet hours

A screen in its night (Design → its night settings) or a room that is asleep
(Sleep and occupancy) does not get a message unless it is **urgent**. If the
only screens it could show on are quiet, the message waits until morning and
the history says so. An urgent message shows at once, even at night, as an
urgent alert does.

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
| The person is placed in a room but sleeping, the message is not urgent | It waits for morning; it does not go to their phone instead. |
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
```

It answers with the message's `id` and where it went (`status`: `showing` or
`waiting`, and `reason`) when called with `response_variable`.

## What this is not

- **Not a phone notification.** Phones get alerts through the Home Assistant
  app (`homeframe.alert` with `notify`); this is for the screens around the
  house, and the Homeframe page on a phone.
- **Not spoken.** No sound plays, not even a chime: a message waits politely on
  the glass. Use `homeframe.announce` for a chime.
