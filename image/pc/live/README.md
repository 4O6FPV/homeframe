# The mini PC setup stick

`image/pc/build-live.sh` builds `homeframe-pc-amd64.iso`, the mini PC image of
every release: a USB stick that starts a PC straight into Homeframe's own
setup screens and installs from itself, with no network. The
Debian-installer image (`image/pc/build.sh`, `homeframe-pc-amd64-text.iso`)
is published beside it as the fallback for a PC this one cannot start.

## How it is put together

One system, used twice.

1. **The system** is a Debian 13 root file system made with `mmdebstrap`
   (Debian's base plus `packages.txt`), then set up exactly as the
   Debian-installer path leaves a PC: no root password, a locked `homeframe`
   user, NetworkManager for every interface, `agent/install.sh --image
   --pair`, the same apt sources. It is packed as `live/filesystem.squashfs`.
2. **The stick runs that system** (`boot=live`, Debian's live-boot in the
   stick's own initrd). With `homeframe.setup` on the kernel command line a
   systemd generator (`files/homeframe-setup-generator`) keeps the installed
   screen's units off (agent, kiosk, updates, rename) and starts the setup
   program (`setup/hf_setup.py`, root, 127.0.0.1) and its screen: the same
   kiosk stack, labwc and Chromium as the `hadash` user.
3. **The setup copies that system to the disk** (`setup/hf-install.sh`): GPT
   with a BIOS boot partition, an EFI system partition and an ext4 root; the
   files, with a percentage measured in bytes written; fstab by UUID; a new
   machine-id (and SSH host keys where an SSH server is installed); GRUB for
   UEFI through Debian's signed shim, with the removable path, and for legacy
   BIOS, with no menu shown. The setup program, its units and the generator are deleted from the
   disk, and live-boot was never in the system (only in the stick's initrd),
   so what starts from the disk is the installed screen and nothing else.
   Its first start shows "Set up this screen": the pairing code and setup key,
   unchanged.

Nothing is downloaded, so the network step can be skipped. Security updates
come from Debian's archive later, as before.

## Wi-Fi

The setup joins Wi-Fi with NetworkManager. The passphrase goes from the
request into one root-only keyfile, `homeframe-wifi.nmconnection`: the file
and format the screen's own Wi-Fi setup uses (`hadash-helper wifi`; a test
keeps the two the same). The stick's `/etc` is in memory. A connection that
did not come up is deleted at once; one that did is copied to the disk as
that one file, mode 0600, root's. An install that fails overwrites that file
before it lets go of the disk, and the next try discards the whole disk
where the disk can (TRIM) before formatting it. The passphrase is never on a command line
and never in a log.

A network that accepts only WPA3 is joined too: NetworkManager offers WPA3
(SAE) with the same `key-mgmt=wpa-psk` keyfile (tried in the VM against a
WPA3-only access point with protected management frames required:
NetworkManager 1.52.1, wpa_supplicant 2.10). The text installer cannot: its
wpa_supplicant (Debian's installer build) has no WPA3, so it lists such a
network as "WPA3 only" and says to use a cable (`files/hf-net.sh`).

## Language and keyboard

The first screen offers the screens' language and the layout of a keyboard
plugged into the PC (`setup/hf_locale.py`; `POST /api/locale`). The languages
are the catalogs the screens carry (`image/brand/setup-ui/strings.<tag>.json`:
English and Arabic); the layouts are a short list, each with its XKB name. A
language brings its usual layout until the person picks one.

- **On the stick** the layout is labwc's: `XKB_DEFAULT_LAYOUT` and
  `XKB_DEFAULT_VARIANT` in `/usr/lib/homeframe-setup/labwc/environment`, then
  SIGHUP (what `labwc --reconfigure` sends), which reads that file again and
  gives every keyboard the new layout. The keyboard on the screen does not
  change: a Wi-Fi password is printable ASCII in every layout.
- **On the installed screen** (`setup/hf-install.sh`) the kiosk gets a
  drop-in, `hadash-kiosk.service.d/30-homeframe-setup.conf`, with the same two
  variables (labwc and cage both read them) and `LANGUAGE` for the browser.
  The console gets `/etc/default/keyboard` and a keymap made with `setupcon
  --save-only`; `keyboard-setup.service` (which only loads that keymap) is
  switched back on, `console-setup.service` (the font) stays off. US English
  with a US keyboard writes none of this: the image as it is.

What the installed screen says is the house's language, chosen in Homeframe
(docs/TRANSLATING.md). `LANGUAGE` only matters for a house set to "each
device's own", and only where the browser carries that language: Debian's
Chromium has English alone unless `chromium-l10n` is installed, which the
image does not carry.

## The disk

`setup/hf_disks.py` is `files/hf-disk.sh`'s rules, never weaker: internal,
at least 8 GB, not USB, not removable, not the stick, not a RAID or LVM
member (the disk or any partition of it), nothing on it mounted. The erase
is asked for by name three times: the screen's confirmation, the API
(`"erase": true` with a disk the rules allow at that moment), and
the script (`hf_disks.py check`) before it wipes anything.

When no disk passes, the "No disk to install on" screen lists every disk the
computer does show with the rule that keeps it out (`hf_disks.survey`, the
one place the rules are asked; the state's `disks_seen`). With nothing to
list, it says the computer shows no disk at all and points at the storage
mode in the PC's own settings.

## The screens and the boot look

The setup screens are `image/brand/setup-ui` (copied to
`/usr/lib/homeframe-setup/ui` without its mock), and the start menu and the
splash are `image/brand/boot`. `setup/hf_setup.py` serves the screens and
answers their interface, `image/brand/setup-ui/API.md`, exactly: one `GET
/api/state` and seven `POST`s under `http://127.0.0.1:8765/`. Every `/api`
request needs the header `X-Setup-Token` (the page's URL fragment) and a
loopback `Host`. `GET /api/log` (the whole install log, text) is the one
addition; the screens do not use it.

How the install script's steps are shown: `check`, `partition` and `format`
are `erase`; `copy` is `copy`; `configure` and `bootloader` are `settings`;
`finish` is `finish`. `failure.disk_changed` is `false` only when it stopped
at `check`, before anything was wiped. `done.restart_in` is always `null`:
the person takes the stick out, then presses the button. `disks[].holds`
comes from `lsblk` (file systems and partition types); anything it cannot
name is `unknown`, never `empty`. WPA-Enterprise networks are left out of the
list: they cannot be joined with a password alone.

The boot follows `image/brand/boot/README.md`, with these differences:
graphics drivers are not forced into `/etc/initramfs-tools/modules` (the
initrd has them and udev loads the one that matches); `plymouth-quit.service`
is ordered after the kiosk rather than masked, so a boot without a kiosk
still ends the splash; and the
installed system's GRUB keeps a hidden one-second window (Esc opens the menu)
rather than none.

## The same packages every time

A build takes every package from one day of Debian's archive:
snapshot.debian.org at the time in `snapshot` (this folder), which also says
how to move it. The release workflow builds with that day, and so does a
build by hand, so the ISO tried in the VM and the one published carry the
same system. While the agent's installer runs inside the new system, apt sees
only that day; the system that ships has Debian's ordinary archive in its
`sources.list` and takes security updates from there. `HF_SNAPSHOT=<time>`
builds from another day, and `HF_SNAPSHOT=none` from today's archive.

What is not pinned: the `debian:trixie` container the build runs in and the
tools it installs there (mmdebstrap, squashfs-tools, xorriso). Two builds of
one commit hold the same files but are not the same bytes.

A build needs Docker, about 8 GB of disk at its fullest (the base archive in
the `homeframe-live-cache` volume, the system unpacked, its squashfs and the
ISO) and, on three cores, about 12 minutes the first time: five for the
packages from the snapshot service, the rest mostly the squashfs compression.
With the base cached it is about 7 minutes.

## Test builds and the VM

`HF_TEST=1 NAME=homeframe-pc-amd64-TEST.iso image/pc/build-live.sh`
adds a root shell on the serial port, hostapd and `test-wifi.sh` (two
simulated radios, `mac80211_hwsim`: an access point and the PC's "Wi-Fi
card"). `image/pc/test-vm-live.sh` starts the stick in QEMU with no network,
takes screenshots, clicks and types; it drives a release build too (all but
`sh`), which is how the ISO of a release is tried before it is tagged
(docs/RELEASING.md). A TEST build must never be published; the build refuses
a TEST build without TEST in its name, and the release workflow refuses an
image with a TEST build's packages.
