# Where is everyone

Which room each person in the house is in, decided by Homeframe and
published to Home Assistant as `sensor.homeframe_<person>_room`. It is built
to be **stable**: a person sitting on the sofa stays on the sofa, even while
their watch's Bluetooth flips between the lounge and the bedroom above it
every few seconds.

The admin page is **Rooms & people → Where is everyone**: each person's room,
how sure it is, the reason in words, and the last day of every source on one
time axis, so "why does it think I am upstairs?" has an answer.

## Why another "which room" sensor

The usual Home Assistant template picks whichever source spoke last: a face
on a camera, else the watch's Bluetooth area, else a phone. The sources take
turns, and the answer bounces with them. Replayed over three and a half days
of one real house (two people, three floors), such a template changed room
about 1,500 times per person, nearly all of them bounces (A → B → A in under
three minutes) — far worse than even the raw watch area.

Homeframe gives each source one job instead:

| Source | Knows | Job |
| --- | --- | --- |
| Home/away (a person entity, or any on/off presence entity) | whether they are here | Away settles it |
| Sleep (a sleep or bed sensor) | they are in bed | their bedroom settles it |
| A face Frigate recognizes on a camera in a room | who *and* where | that room, for two minutes |
| Watch's Bluetooth area (Bermuda), else the phone's | who, roughly where | **proposes** a room |
| A room's occupancy sensors (mmWave, a camera's person occupancy) | someone is there | **confirms** the proposal |
| Stairs (transition) sensors | someone changed floors | lets a move to another floor through |

## How it decides

For each person, on every change and every 10 seconds:

1. Not home: **Away**.
2. Asleep or in bed: **their bedroom**.
3. A face recognized in the last 2 minutes on a camera in room R: **R**.
4. Otherwise the watch's room is the candidate (the phone's while the watch
   has no reading).
5. They move to the candidate once it has held for **30 s** and the room's
   occupancy sensors see someone (**2 min** for a room without sensors). A
   room whose sensors see nobody is not moved to — that is what stops the
   bouncing. After **10 min**, the watch wins anyway if the room they were in
   is empty (somebody sitting still where the radar cannot see them).
   After a face or bedtime lets go, the watch's dwell starts again: a watch
   that disagreed all through a face sighting has not "held".
   **A room with a presence sensor** (an mmWave radar, a camera's person
   occupancy: a sensor whose Home Assistant device class is `occupancy` or
   `presence`; plain `motion` is not one) waits only **8 s** when that sensor
   saw somebody *arrive* (on after a minute of quiet) within a minute of
   when the watch moved there, or any time since: the radar says somebody
   walked in, the watch says who. Going back to the room just left is never
   an arrival (its sensor was not quiet), so two neighboring radar rooms
   cannot trade a person: that way back waits the full 30 s.
6. To another floor, it also wants evidence that somebody changed floors
   around when the watch moved: the stairs sensor, the new room coming to life
   (a sensor that was quiet for a minute seeing someone), or the old room
   empty for a minute. Without any of them, **5 min**.

The answer comes with a confidence (high: a face, bed, or the watch and the
room's sensors agreeing; medium: a room without sensors, or its sensors quiet;
low: holding on against a disagreeing watch) and a reason ("Watch says
Kitchen, someone is there, someone on the stairs").

All the numbers are under **Set up → Timings**; the defaults come from the
replay below.

## Setting it up

1. **Rooms** (Rooms & people → Rooms; rooms are Home Assistant's areas). For
   each room: its occupancy sensors, its **floor** (any label — `1`, `2`,
   `upstairs`; rooms that share one share a floor), and the Frigate
   **cameras** that look into it (a face they recognize places that person
   there). A camera can belong to a room with no sensors, such as "Outside".
2. **People** (Rooms & people → Where is everyone → Set up). For each person:
   - the watch's Bluetooth area sensor and, optionally, the phone's
     (Bermuda's `sensor.<device>_area`; its state is an area, matched to the
     room with that id or name — an area that is no room shows on the
     timeline as "… (no room here)");
   - home or away (empty: the `person.*` entity itself);
   - a sleep entity, the states that mean asleep (`in_bed, asleep` by
     default) and their bedroom.
   Their face name in Frigate is the one on the People tab (who's looking).
   A person with no watch, phone or sleep entity is not placed.
3. **The house** (same page): the stairs (transition) sensors — anything whose
   "on" means somebody is between floors, such as a stairs camera zone's
   person occupancy — whether to publish to Home Assistant, and the timings.

Faces need Frigate's MQTT messages: set the broker under Settings → Connections
(the same connection who's-looking uses).

## In Home Assistant

Each placed person is `sensor.homeframe_<person>_room` on a device called
Homeframe (`<person>` is the `person.*` entity's name: `person.alex` →
`sensor.homeframe_alex_room`). Its state is the room's name, `Away`, or
`Unknown`; its attributes are `room_id`, `confidence`, `reason`, `since`,
`candidate` (what the watch proposes) and `person`.

The `homeframe_` prefix is deliberate: many houses already have a
`sensor.<person>_room` template, and the new sensor must not collide with it.

**Swapping automations over.** Watch both side by side for a day first (the
admin's timeline shows the decided room against every source). Then either:

- change the automations and dashboards that read `sensor.alex_room` to read
  `sensor.homeframe_alex_room` (the states are the same room names); or
- keep the old entity id and make the template a pass-through:
  `{{ states('sensor.homeframe_alex_room') }}`, so nothing else changes.

## In rules

A rule condition `person_in_room` (`entity_id`: the `person.*`, `room_id`: a
room id or `away`) asks the same answer, without Home Assistant in between.
`GET /api/where/people` gives it to anything signed in.

## Tuning: the replay

`scripts/where-replay.py` reads a house's recorded history from Home
Assistant (one `/api/history/period` request, read-only), plays it through
the same decision the server runs, and reports per person the room changes,
the bounces, and how long after the watch a real move registered (a real move:
the watch going to a room and staying five minutes while that room's sensors
saw someone). It takes an entity map (kept out of any repository — it names a
real house; the format is in the script's help), a token file and a time
range, and `--set name=seconds` tries a different number:

    scripts/where-replay.py --url http://homeassistant.local:8123 \
        --token-file ~/.config/ha-token --map where-map.json \
        --start 2026-01-01T07:00Z --end 2026-01-04T19:00Z --set floor_dwell_seconds=180

The defaults come from one such replay: two people, three floors, three and
a half days, a watch and Bermuda in each room, radar in four rooms, a camera
on the stairs.

| Per person | Old template | Raw watch area | Homeframe |
| --- | --- | --- | --- |
| Room changes | ~1,500–1,700 | ~230–520 | 73–89 |
| Bounces (A → B → A in < 3 min) | ~1,300 | 80–219 | 3–4 |
| Real moves missed (not reached in 15 min) | 2–3 | — | 0–1 |
| Median lag of real moves it had to make | 16–120 s | 0 | 38–45 s |

Most of what the watch "moved" to and Homeframe did not was the watch being
wrong: a watch in the bedroom for five minutes while the bedroom radar saw
nobody and the living room's did.
