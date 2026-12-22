# Photos from Nextcloud

The pictures in a folder of your Nextcloud, on the screens' photo frame, the
resting screens and the TVs, like any other album.

## Do you need it?

Only if your family's photos are in Nextcloud. Photos in Immich work through
[Immich](immich.md); an iCloud shared album or pictures on the web work
without any account (Pictures → **An album from a link**).

## What you need

Your Nextcloud connected to Homeframe, the way it is for calendars: see
[Nextcloud](nextcloud.md), "What you need" and "In Homeframe". The same
address, user name and app password are used; nothing else to sign in to.

## In Homeframe

1. Design → **Pictures** → **An album from a link**.
2. In **From**, choose **Nextcloud folder**. (It is only offered once a
   Nextcloud account is connected.)
3. Name the album, and type the folder as it shows in Nextcloud Files, such as
   `Photos/Frame`. With more than one Nextcloud account, pick which one.
   To show the pictures in the folders inside it too, turn on **Include the
   folders inside it**.
4. Press **Add album**, then choose the album where the pictures should show:
   a screen's Frame, a screensaver, a board's background, a TV.

## What it shows

- JPEG, PNG, WebP and HEIC pictures in that folder, in name order, up to 500.
- Pictures in folders inside it are left out unless you turned on **Include
  the folders inside it**. Then folders up to 3 levels down are read too, 50
  folders at most, in order of their path (`2024/beach.jpg` before
  `top.jpg`). Folders whose name starts with a dot are skipped, and a folder
  that points to another server is never opened, so the app password only goes
  to your Nextcloud.
- Homeframe looks at the folder again every half hour. A new picture shows up
  then; a picture you edit in Nextcloud is fetched again.
- Each picture is downloaded once, made screen-sized and kept on your
  Homeframe server. If Nextcloud is down, the pictures already kept go on
  showing, and the album says why on the Pictures page and on Integrations.

## Privacy

Homeframe reads the folder and its pictures with the app password stored for
your Nextcloud account, encrypted, and sends it only to your Nextcloud.
Nothing in Nextcloud is changed. Disconnecting the account stops the album
from reading anything new.

## Common problems

- **"Nothing is at that address"**: the folder name does not match. Copy it from the address bar in Nextcloud Files (after `dir=`),
  without the first `/`.
- **The album is empty**: the pictures may be in a folder inside the one you
  named (add the album again with **Include the folders inside it** on), or
  of a type it does not show (a video, a RAW file).
- **"That Nextcloud account is not connected any more"**: connect it again
  under Calendars & weather, then add the album again.
