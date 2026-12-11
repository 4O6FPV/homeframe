# pilab: the Pi kiosk, without a Pi

A lab for the problems a Raspberry Pi screen has before it shows a board:
the compositor dying, taps going nowhere, the installer on a Pi that already
boots into a desktop. It runs Raspberry Pi OS Trixie's own packages (arm64,
from `archive.raspberrypi.com` and Debian), emulated on any Linux box with
Docker; nobody's wall is needed to try a theory.

Built for [#189](https://github.com/homeframe/homeframe/issues/189).

## What you need

- Linux with Docker, and arm64 emulation for containers:
  `sudo apt install qemu-user-static binfmt-support`.
- For the VM: `qemu-system-x86` and `/dev/kvm` (or `qemu-system-arm` for the
  emulated arm64 guest), `e2fsprogs`, root for a loop mount, and about 2 GB of
  disk or tmpfs plus 1.5 GB of RAM.
- A browser for the host's own architecture in an image, for example
  `mcr.microsoft.com/playwright/python` (used for the tap check, and as the
  kiosk's browser when the Pi OS one is too slow under emulation).

## 1. The kiosk on Raspberry Pi OS's userland

```sh
docker build --platform linux/arm64 -f Dockerfile.pios -t pilab-pios:trixie .
# --build-arg WITH_CHROMIUM=0 leaves Raspberry Pi OS's Chromium out (0.5 GB less)

BROWSER_IMAGE=mcr.microsoft.com/playwright/python:v1.62.0-noble ./run-scenario.sh
BROWSER_IMAGE=... ./matrix.sh
```

The image holds what a Pi has: `labwc`, `cage`, `seatd`, `wlopm`, `wlr-randr`,
`wlrctl`, the debug symbols for labwc and wlroots, `gdb`. `kiosk-scenario.sh`
(inside the container) installs the repo's `rc.xml`, the blank cursor theme
and `hadash-browser` where `install.sh` puts them and starts the kiosk the way
the unit does, on wlroots' headless backend with an 800x480 output that has no
make or model (as a DSI panel reports). `run-scenario.sh` runs it from the
host, with the browser in the same container or, with `BROWSER_IMAGE`, a
native one that talks to the emulated compositor over the shared Wayland
socket (much faster, and the compositor cannot tell).

A scenario is set by environment variables (the head of `kiosk-scenario.sh`
lists them): compositor, which `rc.xml` (ours, the one v0.2.0 shipped in
`fixtures/`, or none), the browser flags (empty, or what the server sends a
paired screen), the cursor theme, how many outputs, and the commands the Pi
agent and the unit's drop-ins run against a live compositor (screen power,
parking the pointer, turning the output, an output going away).

`matrix.sh` runs every combination suspected in #189 and prints one `RESULT`
line each; a compositor killed by a signal prints its log and a backtrace
from its core file.

**What it cannot cover:** the DRM backend on the Pi's own display driver (a
DSI panel, its backlight controller on I2C), the Pi kernel, the GPU. A crash
that needs one of those does not happen here. `capture-labwc-crash.sh` is for
that case: run on the Pi, it starts labwc once by hand with its debug log on
and prints the versions, the outputs' state, labwc's last lines and a
backtrace, then starts the kiosk again.

## 2. Does a tap still reach the tile?

```sh
docker run -d -p 127.0.0.1:8080:8080 ghcr.io/homeframe/homeframe-demo      # or a build of this tree
docker run -d --network host --shm-size 512m --entrypoint <chromium> <browser image> \
  --no-sandbox --remote-debugging-port=9222 --user-data-dir=/tmp/ud about:blank
./taps.py --server http://127.0.0.1:8080 --cdp 127.0.0.1:9222 --screen living-room --token <token>
```

(The demo's screen tokens are in its data directory, `demo-screens.json`.)

`taps.py` loads a screen's page as a 5-inch touch panel would (800x480, touch
only) and runs one errand over and over with real touch events: tap the
lights tile, flip a switch in the sheet it opens, close the sheet. It does so
on the first load, after each theme is assigned (the page reloads), while the
page's reload limit refuses further reloads, and after the limit lifts. For
each tap it says where it landed, whether a listener stopped it before the
page's own handlers, and whether a service call left the page. `--sweep`
wears each theme in turn instead. `--skip-window` ages the reload log rather
than waiting ten minutes.

## 3. A new screen whose server does not answer

```sh
docker run -d --network host --shm-size 512m --entrypoint <chromium> <browser image> \
  --no-sandbox --headless=new --remote-debugging-port=9222 --remote-allow-origins=http://127.0.0.1:9222 \
  --user-data-dir=/tmp/ud about:blank
./pair_offline.py --cdp 127.0.0.1:9222 --out /tmp/shots
```

`pair_offline.py` runs the agent's own adoption code from this tree against
that browser and a stand-in for the server's pairing API that it switches off
and on (#252: a new Pi on slow Wi-Fi showed a blank white page for four
minutes, with "code shown" in its journal). It checks, on the page itself:
with the server off the screen says "Can't reach Homeframe at ..." on a dark
page of the agent's own and claims no code; with it on, the code is drawn and
only then is the server told "shown"; with it off again the code stays, with a
line that says so; and neither the code nor a token is in what the agent
logged. It does not boot anything: the kiosk unit starting the browser on its
"Starting" page is the VM's part (below, with a server that answers).

## 3b. The agent sends the kiosk to a board on a slow link

```sh
COMPOSITOR=cage BROWSER_IMAGE=mcr.microsoft.com/playwright/python:v1.62.0-noble ./nav-check.sh
COMPOSITOR=labwc BROWSER_IMAGE=... ./nav-check.sh
```

`nav-check.sh` starts the kiosk of section 1 (the emulated compositor, a
native browser on its socket, on the "Starting" page) and runs the agent's
own code from this tree in the browser's container: `pair_offline.py`, then
`nav_check.py`, against a stand-in server that takes six seconds (#217: a
Pi 3 on slow Wi-Fi went from its dark Starting page to a light blank screen
and then to its board). All the while `glass_watch.py` takes the
compositor's output with `grim` and says for each stretch whether a white
page was on the glass. The pictures of each change and a line a picture are
left in `WORK/out/nav-<compositor>`.

Two things are held:

- **Which way the agent sends the page.** Within one server, in place: the
  old page stays up until the new one has drawn. From a file (the offline
  page, the Starting page) and for a hung or crashed page, a new tab. Also
  the code page's next code, a reload, the board after an adoption, and,
  after the browser is stopped and started, the boot page to the board.
- **What the board's shell paints before its style sheet has come**
  (`frontend/runtime/index.html`, served from this tree with a slow stand-in
  sheet). Sent in place from a file, by hand, Chromium keeps no old picture:
  the shell as it was (`color-scheme: light dark`) is white until the sheet
  comes, which is the control, and the shell as it is (`dark`) stays dark.
  With a light theme the loaded page is the same picture with either
  (`light-theme-shell-before.jpg` and `-now.jpg`, compared byte for byte).

One stretch is said and not judged: the shell as it was in a new tab is not
white here. This lab's browser draws in software, and a new tab that has
drawn nothing leaves the last picture on the output, where a Pi showed the
white page.

## 4. A whole Pi: boot, display, touch, backlight, pairing

```sh
vm/build-rootfs.sh /dev/shm/pilab            # the lab disk (amd64), about 10 minutes
vm/run-vm.sh /dev/shm/pilab &                # KVM; console in /dev/shm/pilab/console.log
vm/boot-check.sh /dev/shm/pilab http://10.0.2.2:8080     # the server on the host's 127.0.0.1:8080
vm/panel_check.py --work /dev/shm/pilab --server http://127.0.0.1:8080 --server-container <name>
```

The disk is the same Raspberry Pi OS userland made bootable on Debian's
kernel (a Pi's own kernel does not boot on QEMU's generic machines), with a
desktop that logs in by itself as a Pi's does: lightdm, autologin, a labwc
session. By default it is amd64 under KVM: Raspberry Pi's archive publishes
the same versions of labwc, wlroots, cage and lightdm for amd64, so the code
is the same and the guest runs at full speed. `arm64` as a second argument
builds and boots the Pi's own binaries under emulation (ten or more times
slower, one host core flat out per guest CPU).

The guest has systemd as PID 1, a getty on tty1, a seat from seatd, and a
real DRM/KMS output (virtio-gpu): one connector, 800x480, no EDID, so
`wlr-randr` prints no make or model, as it does for a DSI panel. The
connector is called `Virtual-1`; it cannot be named `DSI-1`.

`boot-check.sh` does what a person does: runs the admin's one line (`--pair`)
against the lab server, restarts once, and asserts that the display manager
is off, seatd is running, the kiosk unit is active and never restarted, and
the pairing code page is on the browser. It also checks the installer's quiet
boot (#249) on stand-in `cmdline.txt` and `config.txt` files: one kernel line
with each word once, the first copies kept, the splash theme set, the kiosk
ordered after the splash and still up after a real restart, no getty on the
screen's own console after that restart while another console still takes one
(#255), and `hadash-quiet-boot off` putting the line, the prompt and the units'
order back. The lab boots Debian's kernel, which reads neither file, so it
cannot say what a Pi's firmware and kernel put on the screen.

What it can show is the splash handed to the kiosk (#217). `run-vm.sh` puts
`splash` on the lab's own kernel line, so once the installer has put Plymouth
and the theme in, the restart draws the wordmark on the guest's display and
the kiosk's compositor takes the display from Plymouth, over DRM/KMS as on a
Pi. `splash_watch.py` watches from outside, through QEMU's own picture of the
screen four times a second, for the whole restart: the wordmark was shown, it
was still up when the compositor started, no text came between it and the
first page. Under labwc the kiosk paints its own ground before the browser has
drawn (swaybg, started by `hadash-browser`): the lab checks that it is
installed and running, and prints how long the screen was black (the
compositor is up; nothing has drawn in it yet) and how long it showed the
ground. Two things learned here: this guest's compositor shows a client's only
frame at the next change of the screen, not at once, so a ground painted once
stayed black until the browser drew (which is why the launcher paints it
twice); and asking QEMU for the picture ten times a second holds the guest's
display up enough that the splash is never drawn at its start. The splash, the ground and the
starting page are one color, so the pictures are told apart by what is on
them (the head of `splash_watch.py`). The first picture of every change is
kept in `<work-dir>/splash` (the nightly copies them to its logs). The display
driver is virtio-gpu, not a Pi's vc4, and the guest is far faster than a Pi:
the order is proven here, the seconds are not a Pi's.

`panel_check.py` then uses the machine as a wall panel, a stage at a time:

| Stage | What it does | What it proves | What it does not |
|---|---|---|---|
| `devices` | `guest/setup-devices.sh`: a uinput multitouch screen (`touchscreen.py`), and a FUSE directory shown to the agent in place of `/sys/class/backlight` (`fake-backlight.py`) | libinput, the compositor and the agent's touch watcher see a touchscreen; the agent finds a backlight | nothing about a real panel's controller or its driver |
| `pair` | reads the code off the screen, adopts it through the server's API, times the board's arrival | the whole pairing path, that the board follows adoption at once, and that no reboot is left owed for the ten-minute mark | the setup key typed by a person; the ten-minute mark itself: the stage checks a minute after pairing that the agent holds no reboot and no waiting restart (#248) and does not wait the ten minutes out |
| `themes` | five themes in a row | each is worn by the page, the reload limit notwithstanding | how a theme looks |
| `touch` | a finger on the virtual touchscreen: tile, switch in the sheet, close | a tap travels evdev, libinput, cage or labwc, Chromium, the page, and the agent's watcher sees the same finger | a real panel's calibration, rotation or a dead digitizer |
| `rest` | switches the screen off from the server (the fake backlight goes off), then one finger on the lights tile; then gives the screen a screensaver that starts after a minute, lets it rest (its ambient face, the backlight lit) and does the same | the agent's touch watcher lights the backlight on the first touch (timed from the finger to the agent's wake); that touch presses nothing (no sheet, no service call); the next tap does the errand | how fast a real panel's backlight comes up; a panel whose touch chip is asleep with the backlight |
| `backlight` | sets the fake to `hang` (a write blocks 40 s, then ETIMEDOUT) and switches the screen off and on | the agent keeps reporting while writes hang, and the server is told `backlight-write-failed` | why a real controller stops answering |
| `fallback` | swaps labwc for a program that dies of SIGSEGV at every start | the agent leaves its fallback file and the kiosk comes up under cage, with systemd doing the restarts | why labwc died on the reporter's Pi |
| `relisten` | under labwc and then under cage: a new touchscreen that streams for its first 9 s (`/etc/pilab-touch-storm`), the kiosk started 3 s in; then one that never stops. Uses this tree's `hadash-helper` | the kiosk guard keeps the streaming touchscreen from the kiosk at its start, its own timer gives it back once quiet (about 10 s on) with the compositor and browser still running, the compositor opens the device, and a finger reaches the tile; an endless storm stays kept away and the kiosk stays up, never restarted | a real panel's storm or its driver; the installed agent is the lab server's, so its report of the notice is whatever that version does |

One more stage is not in the default list, because it restarts the guest:

| Stage | What it does | What it proves | What it does not |
|---|---|---|---|
| `offline` | gives the screen a night that dims to 12% and ends in a few minutes and a day brightness of 60%, waits for the agent to save them, freezes the lab server (`docker pause`; needs `--server-container`), restarts the guest | with no server after a restart the agent starts from the policy on its disk, dims the (fake) backlight inside the night, and puts the day's 60% (not full) back at the night's end, the server still frozen (#217) | a real backlight; a Pi with no clock battery and no network at all, whose clock is wrong until it finds a time server |

`PILAB_VM_STAGES="devices pair offline" ./nightly.sh vm` runs it.

Run nothing here beside a CI run or anything else that is timed: `run-vm.sh`
and `run-scenario.sh` keep to two cores at the lowest priority
(`PILAB_CORES`), but an emulated guest still takes those two whole. On the CI
runner, `scripts/pilab-nightly.sh --stages "..."` takes the runner from CI for
the length of the run ("Every night", below).

## 5. Can a screen's browser sound be captured and served as a stream?

```sh
OUT=/tmp/audio-lab ./audio-capture/run.sh        # LAB_SECONDS=40 CPUS=2
```

For "the video stays on the wall, its sound plays in the rooms" (#265, phase
B). `audio-capture/` is a Debian 13 container with the sound packages the
Homeframe PC image ships (`image/pc/live/packages.txt`: PipeWire with its
PulseAudio server, WirePlumber, `pulseaudio-utils`, `ffmpeg`) and Debian's
Chromium. It has no sound card and makes no sound: a null sink stands in for
the screen's speaker. `lab.py` starts Chromium as the kiosk does (sound
without a gesture) on a page that beeps every 2 seconds, captures the sink's
monitor with `ffmpeg -f pulse`, serves it over HTTP on the loopback behind a
token and only while a listener is connected, fetches it as a speaker would,
and prints one `RESULT` line per codec: beeps heard, the delay from a beep
sounding in the page to arriving at the listener, and the capture's CPU.

What it said (x86-64, 2 CPUs of a busy host, 30 s per codec):

| codec | delay, page to listener | capture CPU (one core) |
|-------|-------------------------|------------------------|
| MP3 192k | 0.16 s (0.13 to 0.20) | 4.5% |
| FLAC | 0.52 s | 3.5% |
| WAV | 0.09 s (0.06 to 0.14) | 3.6% |

Every beep arrived, a wrong token got 403, and the capture ended when its
listener left. Nothing new is needed on the image.

**What it cannot cover:** a real speaker's own buffer (Music Assistant and
the speakers behind it hold seconds of a radio-style stream before playing
it, so the rooms would be seconds behind the picture, not the 0.2 s measured
here), the stream crossing the house's network, and muting the screen's own
speaker while the monitor still carries the sound (here a muted sink, or one
at volume 0, had a silent monitor too: the screen's speaker has to be
silenced another way, such as playing the browser into a null sink that only
the capture reads).

## What only the hardware can say

- labwc on the Pi's own display driver (vc4, a DSI panel that is powered
  down or not answering): `capture-labwc-crash.sh` on the Pi.
- The panel's backlight controller on I2C: why its writes time out.
- Where a finger lands on the real digitizer (calibration, rotation).
- The GPU: video decode, the compositor's GL renderer.

## Every night

`scripts/pilab-nightly.sh` (on the machine `scripts/ci.sh` runs on) takes the
whole CI runner, runs `nightly.sh` there and writes a small record: docs/CI.md,
"Pi lab, nightly" has the slot, the record, and the timer to install
(`systemd/`). On the runner, or any box with Docker and KVM, the same stages by
hand:

```sh
./nightly.sh                  # matrix, taps, adopt, vm; each prints ::pilab-stage:: <name> <ok|fail|skipped> <seconds> <detail>
./nightly.sh taps             # one of them
PILAB_KEEP=1 ./nightly.sh vm  # leave the VM and the lab server up afterwards, for a look
./nightly.sh --cleanup        # stop what a run left
```

It builds what is missing (the Pi OS image, the lab disk, this tree's demo
server), keeps the disk and the logs under `~/pilab/nightly` (`PILAB_HOME`),
and starts every VM from a fresh copy of the disk. `matrix` fails on a
`RESULT` line that is not `alive`, `taps` on an errand that is not `ok`, each
VM stage on a `FAIL` line. By hand it takes no lock: run it only while no CI
run is on the machine.
