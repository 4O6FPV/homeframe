# Kids' drawings among the photos

A child's drawings can come up among the family photos on the wall screens,
tablets, Frames and TVs: each one shown whole, with whose it is and when
("Mia · March 2024"). It is off until you say an album holds drawings; until
then every album is an album of photos and nothing changes.

This is new (beta): it is covered by tests, and has not yet been lived with on
real screens for weeks. If something looks wrong, tell us on the project's
GitHub page, with which screen it was.

## Set it up

1. Photograph or scan the drawings. A phone photo taken straight on, in
   daylight, is enough.
2. Put them in an album of their own, one album for each child:
   - **Uploads**: in the admin, **Design → Pictures**, make an album and drop
     the pictures on it.
   - **Immich**: make an album in Immich and link it under **Pictures**. A
     drawing added to it in Immich later is on the screens at their next look.
3. On that album in **Pictures**, type the child's name under **Drawings by**
   and press **Save name**.
4. Check the album wherever photos are chosen, beside the photo albums: a
   screensaver (**Design → Screensavers**), a Frame's page, or a room's photos
   (**Setup → Rooms**). Only the screens that show the album show the drawings.

To make it an album of photos again, clear the name and save.

The demo house has one: Jamie's drawings, among the landscapes its screens
rest on ([DEMO.md](../DEMO.md)).

## What the screens do with a drawing

- **Its line.** The child's name and the month, small, where a caption goes:
  under the clock of a resting wall or tablet, in a Frame's corner, opposite
  the clock on a TV. It shows whether or not captions are on. The month is
  when Immich says the picture was taken; for an upload it is when you added
  it. A drawing never says where it was photographed. A TV writes the line
  in its own language (the TV's **Language on this screen**, else the
  house's), the month's name included.
- **Shown whole.** A drawing is never cropped to fill the glass: its edge is
  part of it. A Frame and a resting wall or tablet put it over a soft,
  blurred copy of itself, so the glass around it is its own colors, never
  bars; a TV shows it on a dark ground.
- **Spread among the photos.** In a shuffled rotation a drawing comes after the
  first two photos and then after every four, so twenty drawings are not lost
  among five thousand photos, and do not all come at once. With **Newest
  first** or **Oldest first**, each stands where its date puts it.
- **Left alone by the rules.** Favorites only, the rating, archived photos and
  **Fit to this screen** judge photos. A drawing in an album you checked
  always shows. People you leave out stay left out.
- **No repeats.** With that rule on, the drawings have a round of their own:
  once each has been shown, they start again among the photos still waiting,
  and do not stay away until the last photo has had its turn.

A screen changes from a photo to a drawing and back with the same fade as
between two photos.

## TVs

A TV shows the drawings of its screensaver's albums, or its room's, the same
way. TV app 0.16.5 or later shows them whole; an older app shows the line and
crops the drawing to the screen like a photo.

The same update lets a TV follow the rest of the [photo rules](frames.md#photo-rules):
**Favor recent photos**, **On this day** and **Birthdays** from its own
collection, and **No repeats** (TV app 0.16.5 or later; the TV remembers what
it showed, so it holds across a restart).

## If something is wrong

- **No line under a drawing**: check the album has a name under **Drawings
  by**, and that the screen shows that album. A wall looks at its albums every
  fifteen minutes.
- **A drawing is cropped on a TV**: update the TV app to 0.16.5 or later.
- **Drawings come too seldom**: with few drawings and **No repeats** off, a
  screen that rests often starts from the day's first photos each time. Turn
  on **No repeats**, or give a Frame an album of drawings alone.
- **The month is wrong**: an upload says when it was added. Keep the drawings
  in Immich and set the date there to say when it was drawn.
