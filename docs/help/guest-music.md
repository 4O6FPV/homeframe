# Guest music: let guests add songs, nothing else

At a party you want guests to pick songs without anyone skipping your track,
turning it up, or moving the music to another room. **Queue only** music does
that: guests can see what is playing and what is up next, and add songs to the
queue. That is all they can do.

## What guests can and can't do

| Guests can | Guests can't |
| --- | --- |
| See what is playing, how far in it is, and the queue | Skip, go back, seek, pause or play |
| Search the music library for a song | Change the volume or mute |
| **Add to queue** (to the end) | Choose which speakers or rooms play |
| **Play next**, only if you allow it on that screen | Remove, reorder or clear songs in the queue |
| | Start or end music mode, play something right away, or edit playlists |

Controls guests can't use are not shown on their screen. Homeframe's server
also refuses those commands, so a changed page or a hand-written request
doesn't get through either.

Guests add songs one at a time, not whole albums or playlists. After adding,
the screen says where the song landed, for example **Added · 3rd in line**.

## Who gets it

- The **Guest** profile has queue-only music by default.
- You can set music for any screen or person: **Full control**, **Queue only**
  or **No music**. Use this to make an Adult screen queue-only for a party
  (the living room tablet everyone walks past), or to give a Guest full control.
- When a screen and a person both apply, the stricter one wins.

Set it under **Rooms & people → Permissions**, in the **Music** column for
each screen and person, or for a whole profile under **Profile options**.

## Play next

By default guests can only add to the end of the queue, so nobody jumps ahead.
To let guests on one screen put a song next, tick **May play next** beside that
screen. This is set per screen and is off by default.

## A limit per room

So one guest can't fill the night, each room's queue holds at most **3** songs
from guests at once. When the limit is reached, guests see a friendly message
asking them to add another once one has played. A song stops counting once it
plays, or when you remove it. Change the number under **Permissions → Guest
music**.

## See who added what

Turn on **Show who added each guest song in the queue** under **Permissions →
Guest music**. Your own screens (the ones with full control) then show
**Guest added · Kitchen** (the screen's or person's name) on songs guests
added. Guests don't see these labels.

## Where it works

Music mode and the music sheet on wall screens and tablets, phones with a Guest
person signed in, and Homeframe for TV. The music must already be playing: if
nothing is playing, guests see **Music is not playing right now. Your host can
start it.**

A queue-only screen also can't use the speakers' own controls through Home
Assistant (volume, skip, grouping). See [PERMISSIONS.md](../PERMISSIONS.md)
for everything profiles do.
