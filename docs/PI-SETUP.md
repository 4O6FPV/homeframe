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
  180 or 270 degrees, and Flip to mirror it), and whether the Pi's clock should follow your browser's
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
| Sideways or upside-down picture | The screen's **Rotation** row in the admin (below). No reinstall. |

## Turning the screen later: Rotation

Which way up a screen is can change at any time from the admin, with no SSH
and no reinstall: **Screens**, the screen, **Overview**, **Rotation**: 0°, 90°,
180° or 270° clockwise, and **Flip** (mirror left to right first). These are
wlroots' eight output transforms, by the names kanshi and wlr-randr use
(`normal`, `90`, `180`, `270`, `flipped`, `flipped-90`, `flipped-180`,
`flipped-270`). The guide's answer is saved as the same setting. Not set (a
screen installed before, or with no answer) means the screen keeps the turn
it has; the row shows the turn the agent reads back.

On a Pi the agent does it (`agent/hadash_agent/display.py`):

- **Now:** `wlr-randr --output <each> --transform <t>` as the kiosk's user.
- **Every kiosk start, and when an output comes back** (a monitor
  power-cycled by *Restart screen*): kanshi, from the agent's own copy of its
  config, `/var/lib/hadash-agent/display/kanshi`, read by the kiosk unit's
  `32-rotate-screen.conf`. The agent tells kanshi to read it again (SIGHUP)
  when the setting changes.
- **Touch:** labwc reads the agent's copy of its config,
  `/var/lib/hadash-agent/display/labwc/rc.xml` (the shipped one plus a libinput
  `calibrationMatrix` for the turn), and is told to read it again. Under cage
  touch is not turned (cage has no such setting).
- **Kept:** the agent reads the transform back every 30 seconds and at once
  after the screen wakes from off, and turns any output that is not as asked.
  Sleep (wlopm) does not change the transform, and the setting is cached on the
  Pi (`display/rotation.json`), so it holds with the server down.

A Pi installed before 0.5.0 of the agent kept kanshi's config in
`/etc/hadash-kiosk/kanshi/config`, which the sandboxed agent cannot write, and
labwc's in `/etc/hadash-kiosk/labwc`. The agent turns it anyway (and turns it
back within 30 seconds when that old kanshi applies the install-time turn to a
returning output); reinstalling the agent moves the turn into the agent's copy
and makes touch follow.

Not turned by the agent: a Pi that runs its own desktop (`--desktop-user`)
keeps its desktop's setting, and says so in the row. The Homeframe tablet app
holds Android's orientation (no mirror); a plain browser screen, Fully Kiosk or
another kiosk app turns its page in CSS (`runtime/rotation.js`), a fallback
whose limits the row states: only the page turns, not the browser's own bars or
the system keyboard, and viewport-sized CSS still measures the unturned screen.

To check one by hand (as the kiosk user; the uid is the `hadash` user's):

```bash
sudo -u hadash XDG_RUNTIME_DIR=/run/user/$(id -u hadash) wlr-randr | grep -E '^[^ ]|Transform'
sudo cat /var/lib/hadash-agent/display/kanshi
```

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
| Screen rotation | `--rotate` (0, 90, 180 or 270, or `flipped`, `flipped-90`, `flipped-180`, `flipped-270`) seeds the first boot; after that it is the admin's Rotation row (above). Absent, whatever is set stays. |
| A compositor that can really switch the screen off | A **new** Pi gets labwc installed (cage cannot power an HDMI output down). A Pi already on a wall keeps the compositor it was proven on. |
| Boot text and the Raspberry Pi OS splash on every start | A Pi running Homeframe's own kiosk gets the image's quiet boot and Homeframe splash (below). `--no-quiet-boot` says no. |
| Mouse pointer, boot-time kiosk, recovery watchdog, Wi-Fi keeper, journal limits | Already automated; unchanged. |

Still deliberately not touched: the graphics settings in
`/boot/firmware/config.txt` (an edit over SSH risks the next boot). The check
reports a missing graphics driver instead, and the fix is re-flashing with
Raspberry Pi OS Lite.

### Quiet boot and the splash

The Pi image's splash stage and `install.sh` share one copy of the pieces:
`agent/lib/quietboot.sh` (the kernel-line words, the `config.txt` line, the
steps and their undo) and `agent/splash/` (the Plymouth theme, the script that
draws the wordmark, and the two drop-ins that hand the display from the splash
to the kiosk). `install.sh` runs it on a Raspberry Pi whose kiosk is Homeframe's own
and starts at boot; not with `--desktop-user`, not in an image build
(`--image`), and not on a machine without a `cmdline.txt` (a mini PC).

| What | Where |
| --- | --- |
| `quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0`, each added only if missing | `/boot/firmware/cmdline.txt` (`/boot/cmdline.txt` on older layouts), only when it is one kernel line; it stays one line |
| `disable_splash=1` under `[all]`, once | `config.txt` beside it |
| The `homeframe` Plymouth theme, set as the default | `/usr/share/plymouth/themes/homeframe`; the wordmark is drawn on the Pi (Pillow and DejaVu Sans, installed for the drawing and removed again if they were not there) |
| `05-homeframe-splash.conf`: as the kiosk starts, the splash lets go of the display with the wordmark left up (`plymouth deactivate`), and is ended once the kiosk's compositor has it (`plymouth quit --retain-splash`) | `/etc/systemd/system/hadash-kiosk.service.d/` |
| `10-homeframe-after-kiosk.conf`: the splash's own end waits for the kiosk to have started (or failed to), so the screen is not black between the two | `/etc/systemd/system/plymouth-quit.service.d/` |
| No login prompt on the screen's own console: `getty@tty1.service` masked (a link to `/dev/null`), only when nothing is at that name already | `/etc/systemd/system/getty@tty1.service` |
| First copies of both boot files, and a note of what was added | `/var/backups/hadash-boot/` |
| The choice (`on` or `off`) | `/etc/hadash-agent/quiet-boot` |

Without Plymouth or the wordmark (no network, no package) nothing on the boot
partition is touched and the installer says the splash was not set up. Running
it again adds nothing twice. To say no: `--no-quiet-boot`, or
`HADASH_QUIET_BOOT=0` in the installer's environment; `--quiet-boot` takes the
no back. The choice is kept across reinstalls, and updates over the air never
look at the boot files. On the Pi, `sudo hadash-quiet-boot off` (or `on`,
`status`) does the same without a reinstall, and takes away only what the
installer added, so a line changed by hand since is kept.
`sudo hadash-restore-desktop` undoes it too. Each takes effect at the next
restart.

The mask is there because the console shows for a moment between the splash
and the kiosk, and with a getty on it that moment was a login prompt (#255).
Now it is black. The other consoles are not touched: Ctrl+Alt+F2 on a
keyboard gives a login prompt, with the kiosk running or not, and SSH is as it
was. A kiosk that cannot start therefore shows a black screen, not a prompt.
Screens that already start with the splash get the mask with screen software
0.7.21, over the air (`hadash-helper`, `_quiet_console`).

The two drop-ins keep the wordmark on the screen until the kiosk has the
display (#217). Before 0.7.24 the kiosk started only after the splash had
ended, and the screen was black from one to the other. Now the kiosk tells the
splash to let go of the display with its picture left up, starts its
compositor, and ends the splash two seconds later; the splash's own unit waits
for the kiosk, so it cannot end the splash sooner. Neither line can stop the
kiosk from starting, a kiosk that fails still lets the splash end, and where
no splash is running (a later restart of the kiosk) nothing waits. Screens that already start with
the splash get the pair with screen software 0.7.24, over the air
(`_splash_held`): only where the kiosk's drop-in is still the one an earlier
version wrote, the kiosk's file first and the other after it, so the two units
never wait for each other. 
Between the compositor taking the display and the browser's first page the
compositor has nothing to draw, and the screen was black for that long
(seconds on a Pi 3, less on a Pi 5). From screen software 0.7.25 a kiosk under
labwc paints its ground first (#217): its launcher (`hadash-browser`) starts
`swaybg` with one color beside the browser, and the browser's window opens
over it. That color, the splash's ground and the starting page are the same
dark paper (`#0b0e13`, as on a mini PC), so the wordmark gives way to the
plain ground and then to "Starting", with no black and no change of shade
(the screen is still black for the moment the compositor itself takes to
start: about half a second in the lab). It cannot
hold the kiosk up: it is never waited for, and without `swaybg` the screen is
black for those seconds as before. Under cage there is no place for a
background, so a screen that runs cage (a Pi set up before labwc was the
default, or one whose labwc kept crashing) still goes black between the two;
there the matching colors are the whole of the change. `sudo hadash-quiet-boot
off` turns the ground off with the splash.

Screens already set up get these over the air: the launcher with the update,
`swaybg` from the next look for system updates on a screen whose kiosk runs
under labwc (`_add_missing_ground`; tried once a day), and the splash's new
ground where the theme's script is still the one an earlier version installed
(`_splash_paper`). From screen software 0.7.26 the same step brings the copy
of that script that `sudo hadash-quiet-boot on` installs from
(`/usr/lib/hadash-agent/splash`) up to date by the same rule: before, turning
quiet boot off and on again put the older ground back until the next look.
The mask, the pair of drop-ins and that script (in the theme, and that copy)
are the only parts of the quiet boot an update touches; the boot files are
never looked at.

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
instead of its own kiosk. Rotation is then the desktop's own setting (the
admin's Rotation row says so).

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
puts the desktop back, stops Homeframe's kiosk starting at boot, and puts the
boot text back (above).

## Measurements that still need a person

- **Screen off means dark, not black pixels.** On HDMI, whether the monitor's
  backlight follows the signal is the monitor's decision. A power-monitoring
  smart plug on the screen settles it; otherwise, look in a dark room.
- **Tap-to-wake under 500 ms** needs a real finger on the glass.
- **A turned touchscreen's taps land under the finger**: tap each corner once
  after changing Rotation (the calibration is computed, not measured).
- **Power-loss recovery**: cut the power, restore it, and the guide's own
  check-in view (or the Screens list) shows it come back.
