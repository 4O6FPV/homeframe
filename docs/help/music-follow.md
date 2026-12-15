# Music that follows you

Start music in the kitchen, walk to the living room, and the music comes
along: the living room's speaker joins, and a few seconds later the kitchen's
fades out. This is **Follow me**, an extra for [music mode](music-assistant.md).

It is in beta, and it is off twice over until you ask for it:

1. **For the house.** In the admin, open **Features** and turn on **Music that
   follows you**. Nothing follows anyone until you do, and an upgrade never
   turns it on.
2. **For each session.** While music mode is playing, tap **Follow** and the
   person's name on a wall screen, tablet or phone. It lasts until that
   session ends or somebody taps **Stop following**. The next session starts
   with it off again.

## What you need

- **Music Assistant**, with a speaker set for each room under **Household →
  Music**.
- **A room signal for the person.** Homeframe has to know which room they are
  in. That comes from [Where is everyone](room-presence.md): a watch or phone
  tracked by room, for example with [Bermuda](bermuda.md) and
  [Bluetooth proxies](bluetooth-proxies.md). Home or away alone is not enough.

A person without a room signal is not offered. If nobody has one, music mode
says so: "Nobody can be followed yet."

## What it does

- **It waits until it is sure.** The person has to be in the new room for
  about 10 seconds, on a reading Homeframe trusts, before anything moves.
  Where is everyone has its own wait before it places someone, and that wait
  counts: the music moves the moment Where is everyone is sure, not 10
  seconds after. Expect it about half a minute after you walk in, not the
  instant you do.
- **Faster in a room with a presence sensor.** When the new room has an
  mmWave radar (or a camera's person occupancy sensor) and it sees you walk
  in, the music follows in about 8 seconds instead of half a minute. A plain
  motion sensor does not count. Where is everyone's timings (Set up →
  Timings) have the number.
- **It does not bounce.** Going straight back to the room you just left takes
  longer (30 seconds), even with a presence sensor, so two rooms next to each
  other do not trade the music while a Bluetooth reading flips between them.
- **The music never stops in between.** The new room joins first. Both rooms
  play for about 4 seconds, then the old one fades out.
- **It joins quietly.** A room starts low and fades up to the volume it last
  played music at, and never above its cap (the room's normal volume, or the
  cap you set for following).
- **Rooms chosen by hand stay.** A room anybody added to the session by hand
  is never dropped by following. Only rooms the music followed into (and the
  room it started from) are left behind.
- **No TVs.** Following never turns a TV on. A TV that is already on in the
  room the music followed into says so with a short music note ("Music
  followed Sam here" and the song), the way a wall screen's music bar appears
  when its room starts playing. Nothing pops up over a film playing on it.

Music mode shows **Following** and the name, and Now Playing shows it on the
music mode chip. On a TV, music mode's bottom row has a **Follow** button: it
opens a panel with the same choices (follow a person, stop following,
resume) and says where the music plays and why it stayed, in the TV's
language. It is not on a guest's TV. The TV's home screen music mode chip and music card say
**following** and the name too. A short list under it says where the music went, for this
session only. Nothing about where anyone walked is kept afterwards. The only
thing remembered is each room's last music volume.

## Where it never goes

The music stays in the last room, and the screen says why, when the new room:

- has **no speaker**, or its speaker is not available;
- is on the **never follow** list;
- has somebody **in bed or asleep** (needs [sleep sensors](sleep-sensors.md));
- has a speaker that is **playing something else**: following never takes a
  speaker over;
- is a room the person's **profile** may not use, or it is outside the hours
  their profile may play music (kids and guests);
- is a **bedroom at night**, unless you allowed that bedroom.

## If the server restarts

A Homeframe update or restart in the middle of a session does not end the
following. When the server is back it goes on following the same person, with
the same rooms, as long as the music is still playing and the server was gone
for less than 10 minutes. Otherwise following is simply off, and you can tap
**Follow** again. A restart never starts or resumes music by itself.

For this, Homeframe keeps who is being followed and which rooms are theirs
while following is on. It is removed when following or the session ends.

## Leaving home

When the person leaves home, or Homeframe loses track of them, the last room
keeps playing for 2 minutes. Then the music is **paused**, not stopped, and
the screens say so. When they come back, the screens offer **Resume**. It
never resumes by itself.

If other rooms were added by hand, other people are listening: the music is
not paused. Only the room that was following the person is let go.

## Settings

**Household → Music → Follow me**, saved with the rest of music mode.

| Setting | What it does |
| --- | --- |
| **Never follow into this room** | The music never follows into it. It can still be added by hand. |
| **A bedroom the music may follow into at night** | Lets the music into this bedroom during the night hours. |
| **Loudest while followed** | This room's cap while followed. Empty: the room's normal volume. |
| **Night from / Night until** | The night hours for bedrooms. 21:00 to 07:00 to start with. |
| **Fine tuning** | The waits: in the new room (10 s), back to the room just left (30 s), both rooms playing (4 s), away before it pauses (120 s), the fade (2 s). |

A bedroom here is a room set as somebody's bedroom under People, or a room
with sleep settings.

## If it does not follow

- **The person is not offered.** They have no room signal. Give them a watch
  or phone room sensor under People.
- **It is slow.** The wait is on purpose. If Where is everyone itself is slow
  to move them, a presence sensor in each room helps it be sure sooner.
- **It stayed behind.** The line under **Following** says why.
- **It followed somewhere it should not.** Add the room to the never follow
  list, and tell us on GitHub what happened.
