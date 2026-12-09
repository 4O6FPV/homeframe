# Voice on Kid and Guest tablets

A tablet with the **Kid** or **Guest** profile keeps its wake word, but its voice
assistant only does what that profile allows: by default, lights in the room the
tablet is in, timers, the weather, the time, and adding a song to the queue; a
Kid tablet may also send the household a message ("tell Sam dinner's ready",
[messages by voice](../MESSAGES.md#by-voice)). It
never touches the locks, the alarm, the garage or the doors. Ask for something
else and it answers calmly, "That needs a grown-up" on a Kid tablet, "That's not
available on this screen" on a Guest one, and the refusal is listed under
**Permissions → Recently not allowed**.

## What you need

- The tablet set up as a voice satellite (the screen's console → **Voice
  satellite**) and added to Home Assistant's ESPHome integration.
- The [Homeframe integration](homeframe-integration.md) in Home Assistant,
  the version released with this Homeframe. It does the routing; nothing in Home Assistant needs
  editing by hand.
- A preferred Assist pipeline with speech-to-text and text-to-speech (Settings →
  Voice assistants). The scoped pipeline copies them.

## Choosing what they may ask

In Homeframe: **Rooms & people → Permissions → Profile options**. Kid and Guest
each have a **Voice** section: the voice assistant on or off, a checkbox per
category (lights, fans, blinds and heating in the room; timers; weather; the
time; adding songs; shopping lists and notes; messages to the household), and, for Kid, whether a
grown-up's voice gets full access. The scenes and scripts it may run are the
profile's **Approved scenes and scripts**, the same list its screens use;
Homeframe refuses any of them that touches a lock, the alarm, a garage door or a
door ([PERMISSIONS.md](../PERMISSIONS.md#approved-scenes-and-scripts)). Save, and
it applies to the next thing anyone says.

## How it gets there

When a tablet gets the Kid or Guest profile, the integration makes an Assist
pipeline called **Homeframe scoped voice** (a copy of your preferred one, with
the **Homeframe Scoped voice** agent) and sets the tablet's **Assistant** select
to it. Back to Adult, it sets the select back to what it was. Until the tablet is
routed, its voice is off, so it is never the house's full assistant on a Kid's
screen. **Permissions → Scoped voice** shows each tablet's state.

## A grown-up's voice

If your house has voice ID (a speech-to-text add-on that recognizes who is
speaking and writes it to an entity), set **The house's voice ID** under
**Permissions → Scoped voice**, and turn on **A grown-up's voice gets full
access** for Kid. A known adult speaking on a Kid tablet then gets the house's
own assistant for that request. Off by default.

## Common problems

- **The tablet's voice stays off, "until Home Assistant routes it"**: the
  integration is missing or older than this Homeframe, or Home Assistant doesn't know the
  tablet. Check that the tablet is in Settings → Devices & services → ESPHome
  under the name shown on its console (`homeframe-…`).
- **"The preferred Assist pipeline has no speech-to-text or text-to-speech"**:
  set both on your preferred pipeline in Home Assistant.
- **A sentence automation still works from a Kid tablet**: Home Assistant runs
  automations with a "Sentence" trigger before any assistant, on every pipeline,
  so Homeframe is never asked. While a tablet has the Kid or Guest profile,
  **Permissions → Scoped voice** lists the ones that reach a lock, the alarm, a
  garage door, a gate or a door (and the ones Homeframe could not read). To fix
  one, add a Template condition to it in Home Assistant so that only the
  grown-ups' voice devices run it, for example
  `{{ trigger.device_id in ['DEVICE_ID'] }}`. A device's ID is the last part
  of its page's address in Home Assistant (Settings → Devices & services →
  Devices). The list is read again when the automation is saved.
- **It doesn't understand something it should**: the scoped assistant uses Home
  Assistant's built-in sentences, not an AI agent you may use elsewhere.
