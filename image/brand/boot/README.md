# Boot branding

From power-on to the first setup screen a person should see three things and
no text: the start menu (GRUB), the Homeframe lockup with a thin line
(Plymouth), and the setup screens. All three sit on the same dark paper,
`#0b0e13`, so the changes between them are not flashes.

The setup stick (`image/pc/live`) uses all of it. It has been started in
virtual PCs (`image/pc/test-vm-live.sh`: UEFI, Secure Boot, legacy BIOS) and
on a first mini PC. One flaw is left: a frame or two of black between the
menu and the splash, when the graphics driver takes the screen over from the
firmware's picture before Plymouth has drawn. It differs by driver, so a
virtual PC cannot settle it.

## The start menu (GRUB)

`grub/build-theme.sh OUT_DIR [SCALE]` writes a complete theme: `theme.txt`,
the lockup, the nine pieces of the chosen-entry card, and two fonts.

    image/brand/boot/grub/build-theme.sh "$ISO/boot/grub/themes/homeframe"      # 800x480 to 1920x1080
    image/brand/boot/grub/build-theme.sh "$ISO/boot/grub/themes/homeframe" 2    # drawn at 3840x2160 itself

The fonts are not committed. The script makes them from the Plus Jakarta Sans
files the repository already ships (SIL OFL 1.1, `tv-app/app/src/main/res/font/`;
`licensing/inventory.toml`), with exactly:

    grub-mkfont -n "Homeframe Sans" -s 22 -o homeframe-22.pf2 tv-app/app/src/main/res/font/plus_jakarta_500.ttf
    grub-mkfont -n "Homeframe Sans" -s 14 -o homeframe-14.pf2 tv-app/app/src/main/res/font/plus_jakarta_500.ttf

(44 and 28 at scale 2.) `grub-mkfont` is in Debian's `grub-common`. The theme
asks for them by name: `Homeframe Sans Regular 22`.

`grub/grub.cfg.example` shows the lines the menu needs. The ones that matter:

- `set gfxmode=1920x1080,1280x800,1280x720,1024x768,800x480,auto` with
  `terminal_output gfxterm`. A 4K screen then draws the menu at 1920x1080,
  which is quick and the right size for the scale 1 theme. If a 4K computer
  only offers 3840x2160, the scale 1 menu is small but readable; build scale 2
  for an image meant for those.
- `set gfxpayload=keep`: Linux keeps GRUB's picture, so there is no mode change
  and no black flash before the splash.
- `loadfont` both fonts before `set theme=`.
- No `echo` in a menu entry. `grub-mkconfig` adds `echo 'Loading Linux ...'`
  lines on an installed system; they are the text that flashes. Write the
  installed system's `grub.cfg` by hand too, or strip them.
- Entry names in plain words: "Set up Homeframe", and a second one for a
  screen that stays dark.

The theme is laid out in percent with fixed-size pictures: lockup at 22% from
the top, the list from 46%, the countdown line at 92%. At 800x480 that is a
64px lockup and two 48px entries in a 640px list (wide enough for the longer
second name); both fit with room to spare.

On the installed system, show no menu at all: `GRUB_TIMEOUT=0`,
`GRUB_TIMEOUT_STYLE=hidden`, `GRUB_TERMINAL_OUTPUT=gfxterm`,
`GRUB_GFXPAYLOAD_LINUX=keep`, `GRUB_BACKGROUND=` empty, and the theme still set
so the one frame GRUB draws is dark paper, not a black text screen.

## The splash (Plymouth)

`plymouth/homeframe/` is a complete theme for Plymouth's `script` plugin
(Debian: `plymouth` and `plymouth-themes`). Install it as
`/usr/share/plymouth/themes/homeframe/`, then:

    plymouth-set-default-theme homeframe
    update-initramfs -u          # the theme must be inside the initramfs

It draws the lockup in the middle, as wide as the first setup screen draws it,
and a thin amber line that fills while the computer starts. It picks the
smallest of three lockup pictures that is big enough, so it only ever scales
down: sharp at 800x480 and at 4K. Messages, status lines and prompts are taken
and dropped: there is nothing to read. On shutdown and restart it shows the
lockup alone.

For the splash to come up early and stay up:

- `/etc/initramfs-tools/conf.d/splash`: `FRAMEBUFFER=y`.
- Graphics drivers in the initramfs, so the splash does not wait for the real
  root: add `i915`, `amdgpu`, `radeon`, `nouveau` and `simpledrm` to
  `/etc/initramfs-tools/modules` (a mini PC is nearly always Intel or AMD).
- `/etc/plymouth/plymouthd.conf`: `[Daemon]`, `Theme=homeframe`,
  `ShowDelay=0`, `DeviceTimeout=8`.

## A quiet kernel line

    quiet splash loglevel=3 rd.udev.log_level=3 udev.log_level=3 systemd.show_status=false rd.systemd.show_status=false vt.global_cursor_default=0 plymouth.ignore-serial-consoles

| Part | Why |
| --- | --- |
| `quiet` | The kernel prints only errors. |
| `splash` | Plymouth shows its theme rather than text. |
| `loglevel=3` | Errors and worse only, even where `quiet` is not honored. |
| `rd.udev.log_level=3 udev.log_level=3` | udev says nothing in the initramfs or after. |
| `systemd.show_status=false rd.systemd.show_status=false` | No `[ OK ]` lines, including when a unit is slow. |
| `vt.global_cursor_default=0` | No blinking text cursor in a corner. |
| `plymouth.ignore-serial-consoles` | A serial console in the kernel line does not turn the splash into text. |

Leave out `console=tty1` and `console=ttyS0`. Do not add `fbcon=nodefer`: the
Debian kernel waits to take over the picture until something prints, and with
the line above nothing does.

## What to switch off so no text shows

Between GRUB and the kiosk, text can come from five places. Close each.

| What | How |
| --- | --- |
| The login prompt on the first console | `systemctl mask getty@tty1.service`. The kiosk owns tty1. Keep `getty@tty2.service` for someone with a keyboard. |
| Console font and keyboard setup (they repaint the console) | `systemctl mask console-setup.service keyboard-setup.service systemd-vconsole-setup.service` |
| Late kernel messages | `/etc/sysctl.d/20-quiet-printk.conf`: `kernel.printk = 3 3 3 3` |
| The journal copying to the console | `/etc/systemd/journald.conf.d/quiet.conf`: `[Journal]`, `ForwardToConsole=no` |
| The splash quitting before the kiosk draws (a black gap) | `systemctl mask plymouth-quit.service plymouth-quit-wait.service`, and let the kiosk end the splash itself (below) |

Also: no `/etc/issue` banner work is needed once the getty is masked, and
`live-config` should be told not to log in on a console
(`live-config.noautologin` or the image's own choice of components).

## The handoff to the kiosk

The kiosk unit should take the screen from the splash without letting go of
the picture:

    [Unit]
    After=plymouth-start.service systemd-user-sessions.service
    Conflicts=getty@tty1.service

    [Service]
    ExecStartPre=-/usr/bin/plymouth deactivate
    ExecStartPost=-/bin/sh -c 'sleep 2; /usr/bin/plymouth quit --retain-splash'

`plymouth deactivate` frees the display but leaves the last frame on it;
`quit --retain-splash` ends Plymouth, still without clearing. The compositor
then paints over the lockup rather than over black. Give the compositor the
same background (`#0b0e13`) and start the browser with a dark default
background (`--default-background-color=0b0e13ff` in Chromium) so the page's
first paint is not white. The setup page's first screen is the same lockup on
the same paper.

The same applies at the end: on restart and switch off Plymouth shows the
lockup again, so "Restart now" goes setup screen, lockup, firmware, lockup,
pairing code.

## Remaking the pictures

`render.html` draws every PNG here from `../setup-ui/img/lockup-dark.svg` and
the palette. `image/brand/tools/shoot.sh --boot` saves them (a headless
Chromium, the way the screen crawl runs one). Run it after changing the mark.
