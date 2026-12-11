# A screen's sound in other rooms

You are watching something on the kitchen's wall screen and want to hear it
in the living room too. **Play this sound in rooms** sends whatever the screen
is playing out loud to the speakers of the rooms you pick. The picture stays
on the screen.

It works with anything the screen plays: a film, a video, a live show, a
sleep sound. Homeframe takes the screen's sound as it leaves the screen, the
way a cable from its headphone socket would. It does not know or care what is
making the sound, and it does not change what is on the screen.

It is in beta, and it is off twice over until you ask for it:

1. **For the house.** In the admin, open **Features** and turn on **A
   screen's sound in other rooms**. An upgrade never turns it on.
2. **Each time.** Somebody starts it from the screen, and it ends when they
   stop it or music mode ends.

## What you need

- A **wall screen run by the Homeframe agent** (a Raspberry Pi or a mini PC)
  with [sound set up](wall-screen-sound.md). In the admin, open **Screens**,
  the screen, and press **Set up sound on this screen** once more after
  updating: that installs the part that shares the sound. A tablet cannot do
  this.
- **Music Assistant**, with a speaker set for each room under **Household →
  Music**, as for [music mode](music-assistant.md).
- The speakers and the screen on the **same home network**. The speakers
  fetch the sound from the screen directly.

A screen that cannot share its sound is not offered.

## Starting and stopping

- **From the player.** While something plays on the screen's
  [Watch page](watch-on-a-wall-screen.md), tap **Play this sound in rooms**,
  pick the rooms, and tap **Play in these rooms**.
- **From music mode, with nothing playing yet.** Open music mode, pick the
  rooms, and tap **Play Kitchen screen's sound** (with your screen's name)
  under them. The screen does not have to be playing anything: the rooms
  then play whatever it plays next.
- **From music mode, while it is on.** The same button plays the screen's
  sound in the rooms music mode is already using. It replaces the music
  that was playing.
- **To stop,** tap **Stop playing in rooms** in the player or in music mode,
  or end music mode. The rooms go back to how they were, as they do when
  music mode ends.

Playing other music in music mode also stops the screen's sound in the
rooms. Closing the video does not: the rooms keep playing whatever the
screen plays next, which may be nothing, until you stop it.

## What to expect

- **The rooms are in step with each other.** The sound is sent once, to one
  speaker, and the other rooms join that speaker's group, the same way music
  mode groups them.
- **The rooms run a second or two behind the picture.** Speakers collect a
  little sound before they play it. In another room you will not notice. In
  the screen's own room you would, which is what the next section is for.
- **Volume** in each room is music mode's: use its sliders, or the room's
  own controls.

## The screen's own room

When the screen's room has a speaker and you pick that room, Homeframe
**mutes the screen's own speakers** and lets the room's speaker play, so
every room matches. The picture will be a second or two ahead of the sound
in that room too.

If you would rather keep the screen's own speakers, turn on **Keep this
screen's own speakers** under **Screens → the screen → Sound in other
rooms**. The screen's speakers then stay with the picture and run ahead of
the other rooms, and the room's speaker stays out so you do not hear the
sound twice.

When the screen's room is not one of the rooms you picked, or has no
speaker, the screen keeps its own sound.

## Rooms it stays out of

The picker shows these rooms and says why they cannot be picked. Started
from music mode, a room like this is left out and the screen says which:

- a room where the sound comes from the **TV**: a TV cannot join the
  speakers' group, so it could not play in step with them;
- a room with somebody **in bed or asleep** (needs
  [sleep sensors](sleep-sensors.md));
- a room whose speaker is **playing something else**;
- a room whose speaker is **not available**.

A room on music mode's **never follow** list can be picked. That list keeps
music from moving into a room by itself; here you chose the room.

Turning the feature off under **Features** stops a screen's sound in the
rooms at once.

Who may start it follows the same rules as the rest of the music: a Kid
screen outside its music hours, or a Guest screen that may only add to the
queue, cannot.

Speakers of different makes that cannot be grouped with each other cannot
play in step. Music mode joins what it can and says which room is not in the
group.

## Privacy

The sound never leaves your home network. The screen serves it only while
somebody has started this, only to devices on the home network, and only to
one that knows a password made for that one session. Nothing is recorded.

## If something is wrong

- **The entry is not there.** The feature is off, the screen's sound is not
  set up, or the screen's software is too old. Press **Set up sound on this
  screen** again.
- **"The screen did not start sharing its sound."** The screen did not
  answer in time. Check that it is on and connected, and try again.
- **Silence in the rooms.** The screen is playing nothing, or the speakers
  cannot reach the screen on the network.
- **The screen stays silent after stopping.** Restart the screen from its
  page in the admin and tell us on GitHub: this should never happen.
