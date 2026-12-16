# Who can do what, one person at a time

**Rooms & people → Permissions → Who can do what** shows every person and every
screen against what they can do, as the server decides it right now. Profiles
(Adult, Kid, Guest, Simple) do most of the work. This page is for the cases a
profile does not cover: one person who needs a little more or a little less.
The full rules are in [Kid, guest and simple screens](../PERMISSIONS.md).

## Override one thing for one person

1. Choose the person's name in the table.
2. Under **Overrides for** that person, pick what (lights, switches, fans,
   blinds, heating and cooling, TV and music, lists, calendars, vacuums, the
   cameras or the music) and a rule: **Always allowed** or **Never allowed**.
3. Press **Add override**, then **Save**.

The table then marks the cell **Override: allowed** or **Override: not
allowed**, and the person's row says **Has overrides**. To undo one, press
**Clear** next to it and save: the person goes back to their profile.

### When rules meet, Never allowed wins

- **Never allowed** beats the person's profile, beats **Always allowed**, and
  beats anything given for a while under Temporary access. If Sam is never
  allowed the lights, a grant of the lights tonight does not switch them.
- **Always allowed** adds one kind of thing to what the profile already has. It
  cannot go further than an admin could give without a confirmation: it is
  never a lock, the alarm, a garage door, a gate, a door, a scene or a script.
  The page does not offer those, and the server refuses them.
- An Adult or an Admin already has everything **Always allowed** can add, so
  for them only **Never allowed** changes anything.

### Where an override applies

On the person's own phone and wherever they sign in. For a Kid or Guest the
house knows by voice, what they are never allowed also leaves their voice. It
does not apply to taps on a shared wall screen, which belong to the screen:
set the screen's own profile for that.

Each override you add, change or clear is listed under **Settings → Activity**.

## See who used a lock from a wall screen

A wall screen is shared, so Homeframe does not know who is standing at it, and
it does not guess from who is home. When someone uses a lock, the alarm, a
garage door or any control a board asks a PIN for, **Settings → Activity**
says what it does know:

- **A PIN was typed:** the line names the account the PIN belongs to, such as
  "Someone at the screen “Kitchen” opened “Front Door Lock” with Alex's PIN."
- **No PIN was asked for:** "Someone at the screen “Kitchen” locked “Front
  Door Lock”. No PIN was asked for, so there is no name."
- **A person's own phone:** the line names that person.
- **A wrong PIN:** that is listed too.

The name is the PIN's account: anyone who knows that PIN is listed under it.
Each adult sets their own PIN under **Your account**, and a wall accepts any
adult's, so the line says which adult's it was. Two people can't choose the
same PIN: the second is asked to pick another. A child's PIN opens nothing at
a wall.
The PIN is never stored in Activity or the logs.

## Give a TV a control for a while

Under **Temporary access**, give a TV a particular thing (a lamp, a fan) until
a time. While the grant lasts, the TV shows it among its quick controls, and
it can be pressed there. When the time comes, or you press **End now**, it
leaves the TV within seconds and the server refuses it from that moment. A TV
is never given a lock, the alarm or a garage door.
