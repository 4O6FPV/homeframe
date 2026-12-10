# The setup and boot branding kit

What a person sees between switching a mini PC on with the Homeframe USB stick
in it and the pairing code: a start menu, a splash, and the setup screens.
This folder is the look and the words. It installs nothing and touches no
disk: the live image (`image/pc/`) does the work and reports it through a
small interface.

| Path | What it is |
| --- | --- |
| `setup-ui/` | The setup screens: a static page, no build step, nothing fetched from outside its folder. Welcome, network, disk, the erase confirmation, installing, done, failed. |
| `setup-ui/API.md` | The interface between the screens and the computer, and the list of mock states. |
| `setup-ui/strings.en.json` | Every word on the screens. Another language is another file (`strings.ar.json`: Arabic, written by the project and waiting for a native speaker's review). |
| `setup-ui/mock.js` | A stand-in computer, so each screen opens in a browser (`?mock=<state>`). Not needed in the image. |
| `boot/grub/` | The start menu's theme, built by `build-theme.sh` (it makes the fonts). |
| `boot/plymouth/homeframe/` | The splash: the lockup and a thin line, no words. |
| `boot/README.md` | The kernel line, what to switch off so no text shows, and the handoff to the kiosk. |
| `tools/shoot.sh` | Pictures of every screen at 800x480, 1280x800 and 1920x1080 (and tall, 4K, right-to-left and long-word ones) into `out/`, with checks for anything off the glass or too small to touch. |

## Wiring it into the live image

1. Copy `setup-ui/` (without `mock.js`, or with it for a demo build) into the
   image and serve it on localhost from the same small server that answers
   `/api` (`setup-ui/API.md`: one `GET`, seven `POST`). Or inject
   `window.hfSetup` and serve only the files.
2. Start the kiosk browser on `http://127.0.0.1:<port>/index.html`, full
   screen, with a dark default background. The page sizes itself to the glass
   (the type grows with the shorter side) and brings its own keyboard, so do
   not start a system on-screen keyboard and do not set a zoom factor.
3. Build the GRUB theme into the ISO and install the Plymouth theme and the
   quiet-boot settings (`boot/README.md`).
4. Carry the Wi-Fi the person joined into the installed system, so the
   pairing screen comes up connected.

The first setup screen and the splash draw the same lockup on the same paper;
the pairing page after the restart (`agent/hadash_agent/setup.html`) is dark
as well.

## What the kit decides, so the image does not have to

- The words, in US English, with no jargon. A test holds the catalog to that.
- The language and the layout of a plugged-in keyboard are chosen on the
  first screen, each from a list (a tap, or the arrow keys and Enter). The
  lists come from the computer (`locale` in the state).
- Touch first: nothing under 48px, a keyboard on the screen for the two text
  fields (every printable ASCII character, since a Wi-Fi password may hold
  any), a physical keyboard works too (Tab, Enter, a visible focus ring once a
  key is pressed).
- Erasing needs a disk chosen and a box ticked on a screen that names the
  disk and what is on it. `POST /api/install` carries `erase: true`; refuse it
  without.
- The palette and type of `DESIGN-LANGUAGE.md` and the server's own pages
  (`backend/homeframe/pages/auth.css`): dark paper, flat cards, no drop
  shadows, amber for the one thing to do next, red only for erasing and
  failure.
- `prefers-reduced-motion` stops the spinner and the progress easing.

## Left to the image

- The `/api` server: Wi-Fi scan and join, the disk list (leaving out the stick
  it started from, saying what each disk holds), the install with a measured
  percent and named steps, restart and switch off.
- A failure log in plain lines (`failure.log`), and `disk_changed: false` only
  when that is certain.
- The kiosk unit, the splash handoff, and trying all of it on real hardware
  and a real touch panel: nothing in this folder has been run outside a
  headless browser.
- The pairing page after the restart is the agent's own and is not restyled
  here.

## Checks

`frontend/tools/brand-setup-ui.test.js` (vitest) covers the keyboard, the
screen logic, `t()` and the mock. `image/tests/test_brand_files.py` covers the
files: self-contained, no words outside the catalog, the palette, the boot
themes. `tools/shoot.sh` is the visual pass and is run by hand.
