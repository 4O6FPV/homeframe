# Setting up a Raspberry Pi wall screen

There are two ways to do it. Use the guide unless you have a reason not to.

## The guided way (recommended)

In the admin, open **Screens → Add a screen → Add a wall screen (Raspberry Pi)**.
The first-run guide's "First screen" step links straight to it. It takes about
twenty minutes, most of it waiting, and you never need a keyboard on the Pi.

What you do by hand is only what nothing else can:

1. **Get the parts.** A Pi 4 or 5 (a Pi 3 works, with lighter visuals), a
   screen (HDMI or a touchscreen), the Pi's own power supply (5V 3A USB-C for a
   Pi 4, 5V 5A for a Pi 5, 5V 2.5A micro-USB for a Pi 3) and a 16 GB or larger
   microSD card from a known brand.
2. **Flash the card** with Raspberry Pi Imager: *Raspberry Pi OS Lite (64-bit)*,
   and in *Edit settings*: the hostname the guide suggests from the room (for
   example `kitchen-screen`), a username and password, your Wi-Fi, your time
   zone, and *Services → Enable SSH* with password authentication.
3. **Plug it in.** The guide looks for `<hostname>.local` on the network (or an
   IP address you type) and says which of the usual mistakes it is if it cannot
   find it — no power, wrong Wi-Fi details, or SSH left unticked.
4. **Sign in once** with the username and password from Imager (or paste a
   private key). The server puts **its own SSH key** on the Pi and proves it
   works; from then on every check, install and re-install uses that key. The
   password is used for that one request and is not stored or logged anywhere.

Everything after that is automatic, with each step ticked off as the Pi
reports it:

- **Check the Pi** (changes nothing): model, memory, screen, touchscreen, the
  graphics driver, and whether it already runs a Homeframe screen — in plain
  words, with anything that would stop the install said up front. Two
  questions only a person can answer: which way up the screen hangs (0, 90,
  180 or 270 degrees), and whether the Pi's clock should follow your browser's
  time zone when they differ.
- **Room and board.** The screen shows its room's board unless you pick one.
- **Install**: packages, the recovery watchdog, Wi-Fi kept awake, the screen
  agent connected to this server, the kiosk started at boot, no mouse pointer,
  the display (rotation). A new Pi is restarted once at the end to prove it
  comes up by itself; a Pi already on a wall is never restarted unless you
  tick the box (its screen only blanks for a few seconds).
- **Check the screen**: the guide waits for the agent's first check-in and the
  page's first report, then shows a picture of what the screen shows — "Is
  this what's on the screen?"

Leaving the page mid-way is fine: the guide resumes where it was (answers are
kept in your browser — never the password), and an install the server is still
running is picked back up. *Start over* is always offered. Re-running the guide
against a Pi that is already set up is safe: the installer is idempotent.

The same guide is behind a screen's **Install agent / Reinstall agent** action
under Screens, starting from "Plug it in".

### If something goes wrong

| What the guide says | What to do |
| --- | --- |
| Still no sign of the Pi | Power light on? Wi-Fi name and password exact in Imager? Same network as this computer? Some networks do not pass `.local` names on: type the Pi's IP address from your router's device list. |
| Found, but not taking sign-ins | SSH was not enabled. Flash the card again with *Services → Enable SSH* ticked. |
| Did not accept that username and password | Use exactly the ones typed in Imager (capitals count). |
| Not the Pi this server remembers | Expected after re-flashing a card: choose *Trust the new key*. Otherwise something else is answering at that address. |
| The install stopped at a step | *Try again* — it carries on safely. The details under the error are what a helper needs. |
| Sideways or upside-down picture | Back to *Check the Pi*, pick another turn, install again. |

## What the installer now does that used to be manual

`agent/install.sh` (run by the guide, or by hand below) is idempotent and keeps
a diff and a backup of any file it replaces (`/var/backups/hadash`).

| Was manual | Now |
| --- | --- |
| Pasting an SSH key into `authorized_keys` | The guide's sign-in puts the server's key there (`provision/serverkey.py`), stored encrypted in the secret store. |
| `NOPASSWD` sudo for the user | Raspberry Pi OS already grants it to the Imager user; where it does not, sign-in arranges it with the password (over stdin, checked by `visudo`). |
| Copying the device token and discovery secret into the config | Written by the installer from the environment (never a command-line argument). |
| Starting the agent, and rebooting once to check it starts at boot | The guide starts it, checks `is-active`, and restarts a new Pi once. |
| apt failing on a first boot with no network time yet | `==> clock` waits (up to 90 s) for time sync, and sets `--timezone` when asked. |
| Wi-Fi power saving | Off: `/etc/NetworkManager/conf.d/90-hadash-wifi-powersave.conf`, and `iw … power_save off` now without dropping the link. |
| Screen rotation | `--rotate` (0, 90, 180 or 270): kanshi turns every output and keeps it turned after a monitor power-cycle (`32-rotate-screen.conf`). Absent, whatever is set stays; `0` removes it. |
| A compositor that can really switch the screen off | A **new** Pi gets labwc installed (cage cannot power an HDMI output down). A Pi already on a wall keeps the compositor it was proven on. |
| Mouse pointer, boot-time kiosk, recovery watchdog, Wi-Fi keeper, journal limits | Already automated; unchanged. |

Still deliberately not touched: `/boot/firmware/config.txt` (an edit over SSH
risks the next boot). The check reports a missing graphics driver instead, and
the fix is re-flashing with Raspberry Pi OS Lite.

## The manual way (fallback)

For a Pi you would rather set up from a terminal, or a machine the guide
cannot reach.

1. Flash Raspberry Pi OS Lite (64-bit) as above, with SSH enabled.
2. Register the screen under **Screens → Add a screen → Add a browser screen**,
   or let the guide do just the install: in the guide's sign-in step, choose
   *This server's key is already on it* after adding the key yourself —
   its public half is at `GET /api/provision/server-key` (admin only):

   ```bash
   mkdir -p ~/.ssh && chmod 700 ~/.ssh
   echo '<the public key>' >> ~/.ssh/authorized_keys
   chmod 600 ~/.ssh/authorized_keys
   ```

3. Or run the installer yourself on the Pi, from a copy of `agent/`:

   ```bash
   sudo HADASH_DEVICE_TOKEN='<token>' HADASH_DISCOVERY_SECRET='<secret>' \
     bash agent/install.sh --panel kitchen-screen --url http://homeframe.local:8080 \
       --kiosk-url 'http://homeframe.local:8080/panel?token=<token>' \
       [--rotate 90] [--timezone Europe/London]
   sudo systemctl start hadash-agent
   sudo reboot   # then check: systemctl is-active hadash-agent
   ```

   The token is the one shown once when the screen is registered (or issued
   again with *New token*). Pass it in the environment, not as an argument:
   `/proc/<pid>/cmdline` is readable by every user on the Pi. Use a hostname in
   `--url`, not an IP address — a server whose address changes leaves a panel
   quietly offline.

A Pi that already runs a desktop and its own kiosk browser is supported: the
check sees the session and installs the agent beside it (`--desktop-user`)
instead of its own kiosk. Rotation is then the desktop's own setting.

A desktop started by `startx` from the console's autologin (common in kiosk
and photo frame projects) counts as one too: the check names the user who owns
the running X server.

If that Pi is only a screen (an old kiosk or photo frame project), choose
**Make it a Homeframe screen only** in the guide's check step instead
(`install.sh --replace-desktop <user>`): the desktop's start at boot is turned
off (the display manager, the console autologin, `startx` in the user's login
script, and the graphical boot target), every file changed is copied to
`/var/backups/hadash-desktop/` first, and Homeframe's own kiosk is installed as
on a new Pi. `sudo hadash-restore-desktop` on the Pi (or `install.sh --restore-desktop`)
puts the desktop back and stops Homeframe's kiosk starting at boot.

## Measurements that still need a person

- **Screen off means dark, not black pixels.** On HDMI, whether the monitor's
  backlight follows the signal is the monitor's decision. A power-monitoring
  smart plug on the screen settles it; otherwise, look in a dark room.
- **Tap-to-wake under 500 ms** needs a real finger on the glass.
- **Power-loss recovery**: cut the power, restore it, and the guide's own
  check-in view (or the Screens list) shows it come back.
