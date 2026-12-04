# Frames: photo-only screens

A **Frame** is a screen with nothing to touch: an old monitor, a TV in art mode,
a lobby or office display, a Raspberry Pi behind a picture mount. It shows your
photos full screen, one after another, with a few quiet extras in a corner if
you want them, and it goes dark at night like every other screen.

## Make a screen a Frame

A Frame is added like any other screen; there is nothing to type on it.

- **Any browser**: open `http://<your-server>:8080/pair` on the display. In the
  admin, **Screens → Add a screen → Enter the code on the screen**, type the
  code, and under **What it shows** choose **A Frame**.
- **A Raspberry Pi**: flash the Homeframe image with Raspberry Pi Imager (it
  shows a code at its first start), or use **Add a wall screen (Raspberry Pi)**
  for a Pi that already runs Raspberry Pi OS. Then make it a Frame on its page.
  A Pi that already starts a desktop at boot (an old kiosk or photo frame
  project) can be made **a Homeframe screen only**: its desktop is turned off at
  boot, kept, and can be turned back on.
- **A screen you already have**: on its page, **Frame → Make this screen a
  Frame**. **Stop being a Frame** puts it back on its board.

## Photos

A Frame shows the same photos as the rest of Homeframe, from **Pictures**: your
uploads, a shared iCloud album, picture links, and from Immich an album, your
**favorites**, or every photo of **one person** (Pictures → *Or follow Immich
favorites*, *Or follow a person*). Nothing is copied: a photo added to the album
in Immich is on the Frame at its next look (every fifteen minutes).

With no album checked, a Frame shows its screensaver's photos (**Design →
Screensavers**), the same ones the walls rest on.

### Video clips

**Include videos** (off by default) adds the short video clips from the same
Immich albums, favorites or person: up to 30 seconds each (longer clips are
left out). A clip plays muted, once, over its first frame, and the Frame moves
on when it ends rather than at the photo pace. Homeframe plays Immich's own
playback copy of each clip (the one Immich transcodes for its web app), never
the original file, and keeps it so the next time round is quick. A screen too
slow for video (a Raspberry Pi 3 or older, a screen that stepped down to its
simplest look, a browser asked to save data or to reduce motion) shows only
the photos.

### Leaving people out

**Leave these people out** lists the people you have named in Immich. Photos
and clips Immich has tagged with anyone you pick never show on this Frame,
whatever album they are in. Homeframe asks Immich for each person's photos
(its person search) and checks again every ten minutes, so a photo tagged
later drops out soon after. If Immich cannot say whose photos are whose (it is
down, or refuses the search), the Frame shows none of its Immich photos rather
than show them unchecked; your uploads and other pictures stay. A Frame
showing its screensaver's photos also leaves out the screensaver's people.

## Photos that fit the screen

A landscape photo on a portrait Frame (or a portrait one on a landscape wall)
can only be shown whole as a thin band over a blurred copy of itself. Homeframe
knows each photo's shape: from Immich (its width and height, turned upright
when the camera was held sideways), and from the file for your uploads and
other pictures. **Fit to this screen** on the Frame's page chooses what to do
with it:

- **Show every photo**: every photo in the albums, whatever its shape.
- **Prefer photos that fit** (the default for a new Frame): only the photos
  that fit this screen, and every photo again if none of them does.
- **Only photos that fit**: only those, even if that leaves few.

A photo *fits* when its shape is close to the screen's, as the screen is
mounted (a portrait Frame wants portrait photos), close enough that it fills
the glass with a little cropped and no blurred fill; and when it is sharp
enough, with at least about 70% of the screen's pixels. On a landscape screen
with **Two portraits side by side** on, portrait photos fit too, two at a
time. The screen's size is the one it reports; until it has, a landscape
1080p screen is assumed.

A screensaver has the same choice (**Design → Screensavers → Fit to each
screen**), judged for each wall resting on it. It also has **Order** (shuffled,
newest first or oldest first), **Include videos** for the walls and tablets
(TVs show its photos only) and **Leave these people out**, which TVs resting
on it follow too.

### Best for this screen

Under the setting, the Frame's page shows the photos that fit this screen
best: the closest shape first, then the sharpest, then your Immich favorites,
then the newest. Above them, a count such as "312 of 1,840 photos fit this
screen". Check **Look in the whole Immich library** to see photos from all of
Immich that the Frame does not show yet. Choose an album under **Add photos
to** and press **Add to the album** under a photo: an Immich album gets it
in Immich (nothing else there is changed), and a Homeframe album keeps a copy.

## How it looks

- **Change the photo every**: from ten seconds to an hour, or the screensaver's
  pace.
- **Transition**: a fade (the default), a fade with a slow pan and zoom (Ken
  Burns), a slide, a dissolve through a blur, a stack (the next photo laid on
  the last), or shuffle. With reduced motion (the device's own setting, or a
  slower screen) every one is a plain fade.
- **Order**: shuffled (the default: a new order every time round the album,
  so a long album never comes back in the same sequence), the album's own
  order, **newest first** or **oldest first**. By date uses when each photo
  was taken in Immich, and the day an upload was added; pictures with no date
  (the built-in scenes, pictures from a link) come last.
- **Two portraits side by side** (on by default): on a landscape screen, two
  portrait photos share the glass, each filling its half, rather than one
  portrait over a blurred fill. The screen knows each photo's shape from the
  server, so it does not have to load a photo to find out.
- **Shape**: a photo that does not fit the screen is never shown with black
  bars. *Auto* crops it around what matters when little would be lost, and
  otherwise shows the whole photo over a soft, blurred copy of itself (a
  portrait photo on a landscape screen). Or always one, or always the other.
- **Corner extras**, each off or on: the time, the date, the weather, the next
  event from the calendars you pick, and a caption with when the photo was
  taken (Immich photos). The place it was taken is shown only if you also turn
  on **Include the place**: worth leaving off for a Frame in an office or lobby.
  The words change color with each photo (dark over a light sky, light over a
  dark one), on a soft shade of the photo's own color.

## When it is lit

- **Night**: off (the display powers down where the device can), dim, or on all
  night. By default a Frame follows the house's own night (the sleep entity
  under **Design → Look**) as well as its night window.
- **Dim**: a dimmer stretch of the day, the evening for example, at a level
  you choose.
- **When the room is empty**: off after a few minutes with nobody in the room,
  back the moment somebody walks in. It uses the room's presence sensors
  (**Rooms & people → Rooms**).
- **Brightness**: a Raspberry Pi with a backlight Homeframe can set dims the
  backlight itself. An HDMI monitor can only be powered on and off, so there the
  Frame draws the dim over the photos; the Frame's page says which.

## From Home Assistant

With the Homeframe integration, each Frame is a device with **Next photo** and
**Previous photo** buttons, a **Paused** switch and an **Album** select, for
automations and dashboards ([Home Assistant](homeframe-integration.md)). The
admin has the same controls on the Frame's page.

## If something is wrong

- **"No photos yet"**: the Frame's albums are empty, or Immich is not answering
  (Settings → Connections says so). Check the albums on the Frame's page.
- **Black at the wrong time**: check its night window, the house's night, and
  whether **When the room is empty** is on with a presence sensor that reads
  "clear" while somebody is there.
- **A caption is missing**: captions come from Immich; uploaded photos have
  their dates and places removed when they are saved.
