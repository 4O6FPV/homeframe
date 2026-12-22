#!/usr/bin/env bash
#
# Homeframe agent installer — run on the Pi as root.
#
#   curl -fsSL <host>/agent/install.sh | sudo bash -s -- --panel kitchen --url https://homeframe.lan
#
# Deliberately idempotent: this gets re-run when a panel is reconfigured, and a
# second run must not duplicate a user, clobber a working config, or restart a
# panel that is fine.

set -euo pipefail

PREFIX=/opt/hadash-agent
CONFIG=/etc/hadash-agent.toml
KIOSK_ENV=/etc/hadash-kiosk.env
BACKUP_DIR=/var/backups/hadash

# Install one rendered unit or drop-in, showing and keeping whatever it
# replaces. The fleet's nightly reboot lived for a week as hand-edits on the
# Pis that a re-run of this script silently reverted; now a file that differs
# from the shipped copy is printed as a diff and copied to $BACKUP_DIR before
# it is overwritten, so a hand fix is never lost without a trace and the repo
# copy stays the canonical one.
render_unit() {
  local rendered="$1" target="$2"
  if [[ -f "$target" ]] && ! cmp -s "$rendered" "$target"; then
    echo "    $target differs from the shipped copy:"
    diff -u "$target" "$rendered" || true
    install -d -m 0750 "$BACKUP_DIR"
    local backup
    backup="$BACKUP_DIR/$(basename "$target").$(date +%Y%m%dT%H%M%S)"
    cp -p "$target" "$backup"
    echo "    previous copy kept at $backup"
  fi
  install -m 0644 "$rendered" "$target"
}

# Two topologies, and they need different systemd wiring.
#
#   own-kiosk  — we install cage and run the browser ourselves as a dedicated
#                system user. There is no login session and `graphical.target`
#                is never reached, so the agent belongs to multi-user.target.
#   desktop    — the Pi already runs a desktop and somebody's own kiosk. The
#                agent must run *as that user*, because DPMS needs their X
#                session, and must therefore start after graphical.target.
#
# Getting this wrong does not fail loudly. An agent ordered after
# graphical.target but wanted by multi-user.target is a dependency cycle, and
# systemd breaks a cycle by deleting a job — the unit ends up `enabled` and
# `inactive (dead)` with no journal entries at all, which is what the kitchen
# panel did for its first month.
AGENT_USER=hadash
KIOSK_MODE=own

PANEL_ID=""
SERVER_URL=""
PANEL_URL=""

usage() {
  cat <<'USAGE'
Usage: install.sh --panel <panel-id> [--url <homeframe-server-url>] [--kiosk-url <dashboard-url>]

  --panel       panel id, must match the id registered in the Homeframe admin
  --url         Homeframe server base URL (enables the FR-P-6 heartbeat)
  --kiosk-url   full dashboard URL including the panel token; if omitted the
                kiosk unit is installed but left disabled
  --desktop-user
                this Pi already runs a desktop and its own kiosk browser; run
                the agent as that user rather than installing cage. Required
                for DPMS, which needs the session's X server.
  --replace-desktop USER
                this Pi starts a desktop at boot (USER's) and should be a
                Homeframe screen only: the desktop is turned off at boot, kept,
                and Homeframe's own kiosk installed (lib/desktop.sh). Undo:
                --restore-desktop.
  --restore-desktop
                put back the desktop --replace-desktop turned off, and stop
                Homeframe's kiosk starting at boot.

  A Pi that starts the Raspberry Pi OS desktop at boot cannot also show
  Homeframe's own kiosk: the desktop owns the screen. With --pair the desktop
  is turned off at boot for you (as --replace-desktop, and undone the same
  way: sudo hadash-restore-desktop). Otherwise pick --replace-desktop or
  --desktop-user; the install stops and says so.
  --rotate      0, 90, 180 or 270: turn the picture (and touch) clockwise for a
                screen mounted on its side; flipped, flipped-90, flipped-180
                or flipped-270 mirror it left to right first. Omitted,
                whatever is set stays. Changed later from the admin (the
                screen's Rotation row), with no reinstall.
  --timezone    e.g. Europe/London: the clock the wall shows. Omitted, the
                Pi's own setting stays.
  --no-quiet-boot
                a Raspberry Pi running Homeframe's own kiosk starts with the
                Homeframe splash and no boot text (lib/quietboot.sh). This
                leaves the boot as it is, undoes it where an earlier install
                set it, and is remembered: later installs and updates keep to
                it until --quiet-boot. HADASH_QUIET_BOOT=0 says the same.
                On the Pi afterwards: sudo hadash-quiet-boot off (or on).
  --quiet-boot  the splash and the quiet boot after all.
  --pair        no panel yet: after installing, the screen shows a pairing
                code and waits under "Waiting to be set up" in the admin
                (the line the admin serves, /agent/install.sh, passes this).
                Without --url the screen looks for a Homeframe server on the
                network at its first start (the Homeframe images).
  --image       building an image (a chroot: pi-gen, or the PC installer's
                in-target): enable units, start nothing, wait for nothing.
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --panel) PANEL_ID="$2"; shift 2 ;;
    --url) SERVER_URL="$2"; shift 2 ;;
    --kiosk-url) PANEL_URL="$2"; shift 2 ;;
    --desktop-user) AGENT_USER="$2"; KIOSK_MODE=desktop; shift 2 ;;
    --replace-desktop) REPLACE_DESKTOP="$2"; shift 2 ;;
    --restore-desktop) RESTORE_DESKTOP=1; shift ;;
    # The tier's chromium flags, resolved by the server from one table
    # (models/tiers.py) so this script never carries its own copy to drift.
    --kiosk-flags) KIOSK_FLAGS="$2"; shift 2 ;;
    # What the probe measured, so a 1GB board gets zram without this script
    # re-deriving hardware facts the server already holds.
    --memory-mb) MEMORY_MB="$2"; shift 2 ;;
    # Asked by the admin's guide, because nothing on the Pi can know which
    # way up the screen was hung.
    --rotate) ROTATE="$2"; shift 2 ;;
    --timezone) TIMEZONE="$2"; shift 2 ;;
    --pair) PAIR=1; shift ;;
    --no-quiet-boot) QUIET_BOOT=off; shift ;;
    --quiet-boot) QUIET_BOOT=on; shift ;;
    --image) IMAGE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

PAIR="${PAIR:-0}"
IMAGE="${IMAGE:-0}"
# --pair without --url: the server is found on the network at first start
# (the agent browses _homeframe._tcp, or the screen asks). Its key is pinned
# when the screen is adopted, never carried in an image.
DISCOVER=0
if [[ "$PAIR" -eq 1 && -z "$SERVER_URL" ]]; then
  DISCOVER=1
fi
if [[ "$IMAGE" -eq 1 && "$PAIR" -ne 1 ]]; then
  echo "--image needs --pair (an image is adopted by its code)" >&2
  exit 2
fi
if [[ "$PAIR" -eq 1 && -z "$PANEL_URL" ]]; then
  # The browser starts on a dark page that says "Starting" (kiosk/starting.html,
  # installed below); the agent puts the pairing code on it, then the screen's
  # own page once it is adopted. It was about:blank: a white screen until the
  # agent got to it, at every boot (#252).
  PANEL_URL="file:///usr/lib/hadash-kiosk/starting.html"
fi
if [[ -z "$PANEL_ID" && "$PAIR" -ne 1 ]]; then
  echo "--panel is required (or --pair)" >&2
  usage
  exit 2
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "run as root" >&2
  exit 1
fi

SOURCE_DIR_EARLY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${RESTORE_DESKTOP:-0}" -eq 1 ]]; then
  # shellcheck source=lib/desktop.sh
  . "$SOURCE_DIR_EARLY/lib/desktop.sh"
  hadash_restore_desktop
  exit $?
fi
if [[ -n "${REPLACE_DESKTOP:-}" && "$KIOSK_MODE" == "desktop" ]]; then
  echo "--replace-desktop and --desktop-user are two different answers: pick one" >&2
  exit 2
fi
if [[ -n "${REPLACE_DESKTOP:-}" ]] && ! id -u "$REPLACE_DESKTOP" >/dev/null 2>&1; then
  echo "--replace-desktop $REPLACE_DESKTOP does not exist" >&2
  exit 2
fi

if [[ -n "${ROTATE:-}" && ! "$ROTATE" =~ ^(0|normal|90|180|270|flipped|flipped-90|flipped-180|flipped-270)$ ]]; then
  echo "--rotate takes 0, 90, 180 or 270, or flipped, flipped-90, flipped-180 or flipped-270" >&2
  exit 2
fi
# kanshi's and wlr-randr's name for no turn.
[[ "${ROTATE:-}" == "0" ]] && ROTATE=normal
if [[ -n "${TIMEZONE:-}" && ! -f "/usr/share/zoneinfo/$TIMEZONE" ]]; then
  echo "--timezone $TIMEZONE is not a time zone this Pi knows" >&2
  exit 2
fi

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# apt over IPv4, every call: apt hung on IPv6 to archive.raspberrypi.com on a
# wall (2026-11-29), and a mini PC's router can have the same broken IPv6.
APT=(apt-get -o Acquire::ForceIPv4=true)
export DEBIAN_FRONTEND=noninteractive

# Building an image: systemd is not running (a chroot), so units are enabled
# and nothing is started, reloaded or waited for. `live` runs a command only
# on a running machine.
live() {
  if [[ "$IMAGE" -eq 1 ]]; then return 0; fi
  "$@"
}
enable_now() {
  if [[ "$IMAGE" -eq 1 ]]; then systemctl enable "$@"; else systemctl enable --now "$@"; fi
}

# A machine this script has never set up. Read before anything is written,
# because the few things that differ for a new Pi (the compositor) must never
# reach back and change a panel that is already on a wall.
FRESH=0
[[ -f /etc/systemd/system/hadash-kiosk.service ]] || FRESH=1

# A desktop that starts at boot, read before anything is changed (#189,
# lib/desktop.sh says what is looked at). Homeframe's own kiosk beside a
# running desktop is "installed fine, the screen shows a text cursor": the
# desktop's session owns the display and the touch input. So, never that:
#
#   - the pairing line on the stock desktop takes the reversible
#     --replace-desktop route for the desktop's user, and says so;
#   - anywhere that is not plainly right (somebody's own kiosk in that
#     desktop, no telling whose desktop it is, not pairing), it stops here,
#     before anything changed, and names the two flags.
#
# A Pi with no desktop at boot, one given a flag, and one whose kiosk is not
# being turned on by this run are not touched by any of it.
# shellcheck source=lib/desktop.sh
. "$SOURCE_DIR/lib/desktop.sh"
DESKTOP_TAKEN=0
if [[ "$IMAGE" -eq 0 ]]; then
  KIOSK_WAS_ENABLED=0
  if systemctl is-enabled hadash-kiosk.service >/dev/null 2>&1; then KIOSK_WAS_ENABLED=1; fi
  KIOSK_ENABLING=0
  if [[ -n "$PANEL_URL" ]]; then KIOSK_ENABLING=1; fi
  DESKTOP_DECISION="$(hadash_desktop_decide "$PAIR" "$KIOSK_MODE" "${REPLACE_DESKTOP:-}" \
    "$KIOSK_ENABLING" "$KIOSK_WAS_ENABLED")"
  case "$DESKTOP_DECISION" in
    proceed) ;;
    "replace "*)
      REPLACE_DESKTOP="${DESKTOP_DECISION#replace }"
      DESKTOP_TAKEN=1
      echo "This Pi starts a desktop at boot (${REPLACE_DESKTOP}'s). A desktop and a Homeframe screen"
      echo "cannot share one display, so the desktop is turned off at boot. Nothing is"
      echo "removed, and this puts it back:  sudo hadash-restore-desktop"
      ;;
    warn)
      echo "WARNING: this Pi starts a desktop at boot, and Homeframe's own kiosk as well." >&2
      echo "         Only one of them can have the screen. If it shows a text cursor or the" >&2
      echo "         desktop, run this again with --replace-desktop <user>." >&2
      ;;
    *)
      {
        echo "This Pi starts a desktop at boot, and a desktop and Homeframe's own kiosk"
        echo "cannot share one display. Nothing was changed."
        case "$DESKTOP_DECISION" in
          "stop-beside "*)
            echo "It is set up to run Homeframe beside its desktop (as ${DESKTOP_DECISION#stop-beside })."
            ;;
          stop-kiosk)
            echo "The desktop starts a browser of its own, which may be somebody's working kiosk:"
            hadash_kiosk_signs "" || true
            ;;
          stop-user)
            echo "More than one person has an account here, so it is not clear whose desktop it is."
            ;;
        esac
        echo "Run it again with one of:"
        echo "  --replace-desktop <user>   make this Pi a Homeframe screen only. The desktop is"
        echo "                             turned off at boot and kept; sudo hadash-restore-desktop"
        echo "                             puts it back."
        echo "  --desktop-user <user>      keep the desktop and its own browser; Homeframe's agent"
        echo "                             runs beside them."
        if [[ "$PAIR" -eq 1 ]]; then
          echo "With the one line from the admin, add the flag at its end, before the semicolon:"
          echo "  ... --pair --replace-desktop <user>; rm -f \"\$f\""
        fi
      } >&2
      exit 4
      ;;
  esac
fi

# Progress markers. Every `==> word` line is read by the admin's install
# guide (provision/stages.py) and shown as a step ticked off, so the first
# word of each is a contract: rename one there too, and never print a
# credential on one — they are logged.
echo "==> clock"
# A Pi has no clock battery. On its first boot apt can run before the network
# time has arrived, and then refuses the archive as "not valid yet" — the
# install fails on a fresh card for a reason nobody standing there could guess.
# Up to a minute and a half for the time, then on regardless: a Pi that never
# syncs is better served by the apt error than by waiting forever.
if [[ "$IMAGE" -eq 0 ]] && command -v timedatectl >/dev/null 2>&1; then
  if [[ -n "${TIMEZONE:-}" ]]; then
    timedatectl set-timezone "$TIMEZONE" && echo "    time zone: $TIMEZONE"
  fi
  for _ in $(seq 1 45); do
    [[ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" == yes ]] && break
    sleep 2
  done
fi

echo "==> packages"
# IPv4: apt hung on IPv6 to archive.raspberrypi.com on a wall (2026-11-29).
"${APT[@]}" update -qq
# Only what this topology actually needs, and only what is missing:
# `--no-upgrade` never moves a package this Pi already has. A re-run on a wall
# must not upgrade its browser as a side effect, and cannot when the owner has
# held one: the desk Pi 3B holds Chromium 151, and `install chromium` asked apt
# to upgrade it, which failed the reinstall at this step (2026-11-30).
#
# `cage` is the single-application Wayland compositor and `seatd` gives it a
# seat without a login session — both of which exist to run a browser we own.
# A machine in desktop mode already has a session and a browser, so installing
# them there costs disk and apt time and leaves `seatd` running for nothing.
# Noticed on a 7-inch desk Pi 3 with 856MB, where the difference is not
# academic.
if [[ "$KIOSK_MODE" == "desktop" ]]; then
  "${APT[@]}" install -y --no-upgrade --no-install-recommends python3 python3-venv python3-pip
else
  # Our own kiosk needs Debian's (or Pi OS's) chromium package. Ubuntu ships
  # Chromium only as a snap, which cannot run as this system user's kiosk:
  # stop here with something a person can act on, before anything changes.
  # Captured, not piped into grep -q: under pipefail an early grep exit is
  # apt-cache's SIGPIPE, and the check would fail on a system that has it.
  CHROMIUM_POLICY="$(apt-cache policy chromium 2>/dev/null || true)"
  if [[ "$CHROMIUM_POLICY" != *"Candidate: "[0-9]* ]]; then
    echo "This system has no chromium package (Ubuntu ships Chromium only as a snap)." >&2
    echo "Use the Homeframe image, or Debian 13, for a screen running Homeframe's own kiosk." >&2
    exit 3
  fi
  # chromium on Pi OS is the VA-API build. fonts-droid-fallback (about 4 MB) is
  # the kiosk's Chinese and Japanese glyphs: a Lite image has none, and the
  # screens would draw boxes in those languages.
  "${APT[@]}" install -y --no-upgrade --no-install-recommends \
    python3 python3-venv python3-pip chromium cage seatd fonts-droid-fallback
  # seatd, at boot and now. Unmasked first: a masked unit enables without a
  # word and never starts. Checked again once the units are in (seatd_check).
  systemctl unmask seatd.service >/dev/null 2>&1 || true
  enable_now seatd
  # A new Pi gets labwc as well, so its screen can really switch off (cage
  # cannot; see the units step) and be turned for a sideways mount. Only a
  # new one: a panel already on a wall keeps the compositor it was proven on.
  if [[ "$FRESH" -eq 1 && "${HADASH_COMPOSITOR:-auto}" != "cage" ]] && ! command -v labwc >/dev/null 2>&1; then
    # wlopm powers the output down under labwc (the agent's DPMS rung).
    "${APT[@]}" install -y --no-install-recommends labwc wlopm \
      || echo "    labwc not available here: the kiosk runs under cage"
  fi
  # Under labwc the kiosk paints the starting page's ground before the browser
  # has drawn (kiosk/hadash-browser, #217): swaybg does it. On any screen that
  # runs labwc or is about to; without it the screen is black for those
  # seconds, as it was, and nothing else changes.
  if [[ "${HADASH_COMPOSITOR:-auto}" != "cage" ]] && command -v labwc >/dev/null 2>&1 \
     && ! command -v swaybg >/dev/null 2>&1 \
     && [[ "$FRESH" -eq 1 || -f /etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf \
           || "${HADASH_COMPOSITOR:-auto}" == "labwc" ]]; then
    "${APT[@]}" install -y -qq --no-install-recommends swaybg >/dev/null 2>&1 \
      || echo "    swaybg not available here: the screen is black between the splash and the first page"
  fi
fi

# Mesa on a Pi 5: 24.2 or newer, Mesa packages only (lib/mesa.sh, shared
# with the OS updates). The frontend's tail of frames (core/glass.js) stays for
# any Pi still on an older Mesa.
# shellcheck source=lib/mesa.sh
. "$SOURCE_DIR/lib/mesa.sh"
if [[ "$KIOSK_MODE" != "desktop" ]]; then
  hadash_ensure_mesa
fi
# A mini PC: its GPU's firmware and video decoding (lib/pc.sh). Nothing on a Pi.
# shellcheck source=lib/pc.sh
. "$SOURCE_DIR/lib/pc.sh"
if [[ "$KIOSK_MODE" != "desktop" ]]; then
  hadash_ensure_pc_graphics
fi
# A screen waiting to be adopted says so over mDNS (_homeframe-screen._tcp),
# and one with no server yet finds it the same way (avahi-browse).
if [[ "$PAIR" -eq 1 ]] && ! command -v avahi-publish-service >/dev/null 2>&1; then
  "${APT[@]}" install -y --no-install-recommends avahi-daemon avahi-utils \
    || echo "    avahi-utils not available: the screen still shows its code"
fi

# The screen's own Wi-Fi setup sets the Wi-Fi country from what the networks
# announce, with iw (hadash-helper `wifi`). Raspberry Pi OS has it already.
if [[ "$PAIR" -eq 1 ]] && ! command -v iw >/dev/null 2>&1; then
  "${APT[@]}" install -y --no-install-recommends iw >/dev/null 2>&1 \
    || echo "    iw not available: the Wi-Fi country stays as it is"
fi

echo "==> user"
if [[ "$KIOSK_MODE" == "desktop" ]]; then
  if ! id -u "$AGENT_USER" >/dev/null 2>&1; then
    echo "--desktop-user $AGENT_USER does not exist" >&2
    exit 2
  fi
elif ! id -u "$AGENT_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir /var/lib/hadash-kiosk \
    --shell /usr/sbin/nologin "$AGENT_USER"
fi
# video: /sys/class/backlight. input: /dev/input. render: GPU. seat: the display.
for group in video input render seat; do
  getent group "$group" >/dev/null && usermod -aG "$group" "$AGENT_USER"
done
install -d -o "$AGENT_USER" -g "$AGENT_USER" -m 0755 /var/lib/hadash-kiosk

# A monitor on HDMI or DisplayPort has no backlight device, and most take
# their brightness over the cable (DDC/CI, #59): ddcutil asks, on the
# display's I2C bus, which wants i2c-dev loaded and the agent in the i2c group
# (i2c-tools makes the group and its udev rule where the OS has neither).
# Not on a display with a backlight of its own. A screen where any of this
# fails works as before: the agent says the monitor cannot be asked. Screens
# updated over the air get the same from the helper (`_add_missing_ddc`).
if ! compgen -G "/sys/class/backlight/*" >/dev/null; then
  command -v ddcutil >/dev/null \
    || "${APT[@]}" install -y -q --no-install-recommends ddcutil i2c-tools >/dev/null 2>&1 \
    || echo "    ddcutil not installed: a monitor's brightness will not be set over its cable"
  echo i2c-dev > /etc/modules-load.d/hadash-i2c.conf
  live modprobe i2c-dev 2>/dev/null || true
  if getent group i2c >/dev/null; then usermod -aG i2c "$AGENT_USER"; fi
fi

echo "==> recovery ladder (request-file watcher + hw watchdog)"
# The agent asks for recovery by touching /run/hadash/kiosk-restart — it
# cannot act itself: it runs with NoNewPrivileges=true, under which sudo is
# structurally impossible (setuid refused at exec; measured: the same command
# succeeded by hand and failed from the agent). Root's path unit acts on the
# request, and what it does is a full reboot: the first 04:30 kiosk *restart*
# walked these GPUs into the documented EGL crash-loop, so the fleet was
# hand-edited to reboot instead — and this script then reverted that on every
# re-run. The hand-edited units are now the canonical ones, timer included.
render_unit "$SOURCE_DIR/systemd/hadash-kiosk-restart.path" /etc/systemd/system/hadash-kiosk-restart.path
render_unit "$SOURCE_DIR/systemd/hadash-kiosk-restart.service" /etc/systemd/system/hadash-kiosk-restart.service
systemctl enable hadash-kiosk-restart.path
# The nightly 04:30 reboot is RETIRED (2026-10-27). Measured on the fleet: in
# the logged history no Pi 5 ever needed a watchdog recovery, the bedroom's
# only kiosk restarts and every one of its mid-boot hard resets came within
# minutes of the scheduled reboot, and the desk's 4-24 h outages were a Wi-Fi
# driver wedge the reboot hid until morning. Recovery is on evidence now (the
# agent's paint/presentation probe through this path unit), not on a clock.
# Removed from machines that still carry it, so a re-run cannot bring it back.
systemctl disable --now hadash-kiosk-restart.timer 2>/dev/null || true
rm -f /etc/systemd/system/hadash-kiosk-restart.timer
# Retire the sudoers grant earlier installs wrote; it never worked from the
# sandboxed agent and a dead privilege grant is worse than none.
rm -f /etc/sudoers.d/hadash-agent

# "Restart screen" from the admin: the agent names the screen's USB port in
# /run/hadash/screen-cycle and root cycles it with uhubctl (the script checks
# the port again and allows one cycle a minute). For monitors powered from
# the Pi's USB whose controller can hang lit but blank.
if ! command -v uhubctl >/dev/null; then
  "${APT[@]}" install -y -q uhubctl >/dev/null 2>&1 || echo "    uhubctl not installed: Restart screen will not work here"
fi
install -m 0755 "$SOURCE_DIR/systemd/hadash-screen-cycle.sh" /usr/local/sbin/hadash-screen-cycle
render_unit "$SOURCE_DIR/systemd/hadash-screen-cycle.path" /etc/systemd/system/hadash-screen-cycle.path
render_unit "$SOURCE_DIR/systemd/hadash-screen-cycle.service" /etc/systemd/system/hadash-screen-cycle.service
live systemctl daemon-reload
enable_now hadash-screen-cycle.path

# The runtime hardware watchdog, so a hung kernel or a wedged PID 1 reboots
# in seconds instead of waiting days for a power cut (the kitchen's Aug 12
# shutdown hang). The drop-in explains its own 90- prefix; daemon-reexec is
# required because daemon-reload does not reapply [Manager] settings.
install -d -m 0755 /etc/systemd/system.conf.d
render_unit "$SOURCE_DIR/systemd/90-hadash-watchdog.conf" /etc/systemd/system.conf.d/90-hadash-watchdog.conf
live systemctl daemon-reexec

# And a bound on the shutdown transaction as a whole: neither watchdog covers
# a shutdown hung on a stop job, and stock reboot.target waits thirty minutes
# before forcing it. The same drop-in on both targets — a `poweroff` from a
# hand at the panel deserves the same bound as the nightly reboot.
install -d -m 0755 /etc/systemd/system/reboot.target.d /etc/systemd/system/poweroff.target.d
render_unit "$SOURCE_DIR/systemd/hadash-reboot-timeout.conf" /etc/systemd/system/reboot.target.d/hadash.conf
render_unit "$SOURCE_DIR/systemd/hadash-reboot-timeout.conf" /etc/systemd/system/poweroff.target.d/hadash.conf

echo "==> wifi"
# Wi-Fi that NetworkManager gave up on is asked again every minute (the
# script says why: one failed handshake left the desk offline for hours).
install -m 0755 "$SOURCE_DIR/systemd/hadash-wifi-keeper.sh" /usr/local/sbin/hadash-wifi-keeper
render_unit "$SOURCE_DIR/systemd/hadash-wifi-keeper.service" /etc/systemd/system/hadash-wifi-keeper.service
render_unit "$SOURCE_DIR/systemd/hadash-wifi-keeper.timer" /etc/systemd/system/hadash-wifi-keeper.timer
live systemctl daemon-reload
enable_now hadash-wifi-keeper.timer

# And no Wi-Fi power saving. The Pi's radio dozes between packets by default,
# which on a wall that mostly listens is most of the time: the page's socket
# misses beats and a tap waits on the radio waking. NetworkManager applies the
# file on the next connection; `iw` turns it off now without dropping the link
# this install is running over.
if [[ -d /etc/NetworkManager/conf.d ]]; then
  render_unit "$SOURCE_DIR/systemd/90-hadash-wifi-powersave.conf" \
    /etc/NetworkManager/conf.d/90-hadash-wifi-powersave.conf
fi
if [[ "$IMAGE" -eq 0 ]] && command -v iw >/dev/null 2>&1; then
  for dev in /sys/class/net/*/wireless; do
    [[ -e "$dev" ]] || continue
    iw dev "$(basename "$(dirname "$dev")")" set power_save off 2>/dev/null || true
  done
fi

echo "==> journal (persistent, capped, rate-limited)"
# Storage=persistent does nothing without the directory; the mode and group
# are what journald itself would create (systemd-tmpfiles' journal rules).
install -d -m 2755 -g systemd-journal /var/log/journal
install -d -m 0755 /etc/systemd/journald.conf.d
render_unit "$SOURCE_DIR/systemd/90-hadash-journald.conf" /etc/systemd/journald.conf.d/90-hadash-journald.conf
# journald keeps its stream connections across a restart on this systemd;
# the `|| true` is for a container or a chroot where there is no journald.
live systemctl restart systemd-journald || true
# The voice satellite's retry storm (the kitchen: ~6,000 lines/hour against a
# mic that had left the USB bus) gets a per-unit rate limit — only where the
# unit exists, because a drop-in must never conjure a service.
if systemctl cat wyoming-satellite.service >/dev/null 2>&1; then
  install -d -m 0755 /etc/systemd/system/wyoming-satellite.service.d
  render_unit "$SOURCE_DIR/systemd/hadash-wyoming-ratelimit.conf" \
    /etc/systemd/system/wyoming-satellite.service.d/hadash-ratelimit.conf
fi

# The env file must own a flags line for the agent to keep true; an install
# that predates the flag work has only the URL.
if [[ -f "$KIOSK_ENV" ]] && ! grep -q '^HADASH_KIOSK_FLAGS=' "$KIOSK_ENV"; then
  echo 'HADASH_KIOSK_FLAGS=' >> "$KIOSK_ENV"
fi
# The agent rewrites this file at runtime, so the agent's user owns it.
[[ -f "$KIOSK_ENV" ]] && chown "$AGENT_USER:$AGENT_USER" "$KIOSK_ENV"

echo "==> agent"
install -d -m 0755 "$PREFIX"
python3 -m venv "$PREFIX/venv"
if [[ "$IMAGE" -eq 1 ]]; then
  # The image build installs nothing from PyPI: the agent has no runtime
  # dependencies (pyproject.toml), its wheel is built by Debian's pip and
  # setuptools from this source, offline, and the venv's pip stays the one
  # Debian shipped.
  "${APT[@]}" install -y --no-install-recommends python3-setuptools
  AGENT_WHEELS="$(mktemp -d)"
  python3 -m pip wheel --quiet --no-index --no-build-isolation --no-deps \
    -w "$AGENT_WHEELS" "$SOURCE_DIR"
  "$PREFIX/venv/bin/pip" install --quiet --no-index --no-deps "$AGENT_WHEELS"/hadash_agent-*.whl
  rm -rf "$AGENT_WHEELS"
else
  "$PREFIX/venv/bin/pip" install --quiet --upgrade pip
  "$PREFIX/venv/bin/pip" install --quiet "$SOURCE_DIR"
fi
# One command for "the screen shows nothing": what a bug report needs, with
# tokens, addresses and names left out (hadash_agent/doctor.py). Read-only.
install -m 0755 "$SOURCE_DIR/kiosk/hadash-doctor" /usr/local/sbin/hadash-doctor
# The version the admin's Updates table and hadash-update compare against.
sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SOURCE_DIR/hadash_agent/__init__.py" > "$PREFIX/venv/VERSION"

# Over-the-air updates (signed, A/B, health-checked) and OS updates on the
# admin's schedule: one root helper the unprivileged agent nudges through
# /run/hadash, and the trust it checks bundles against (lib/updates.sh).
echo "==> updates"
# shellcheck source=lib/updates.sh
. "$SOURCE_DIR/lib/updates.sh"
hadash_install_updates "$SOURCE_DIR" "$SERVER_URL"
# A screen with no server yet (the images) may have its server's key pinned
# once, when it is adopted (hadash-helper pin); root's marker says so. Any
# install that names its server takes that away.
# A screen from an image (--image): an appliance, so system updates are on for
# it until the admin chooses (software.py reports it, backend api/agent.py).
if [[ "$IMAGE" -eq 1 ]]; then
  install -m 0644 -o root -g root /dev/null /etc/hadash-agent/image
fi
if [[ "$DISCOVER" -eq 1 && ! -f /etc/hadash-agent/update-key.pem ]]; then
  install -m 0644 -o root -g root /dev/null /etc/hadash-agent/discover
  echo "    the server's update key is pinned when this screen is adopted"
else
  rm -f /etc/hadash-agent/discover
fi
for unit in hadash-update.path hadash-update.service hadash-update-recover.service \
            hadash-os-update.timer hadash-os-update.service hadash-pin.path hadash-pin.service \
            hadash-wifi.path hadash-wifi.service hadash-locate.path hadash-locate.service \
            hadash-timezone.path hadash-timezone.service \
            hadash-sound.path hadash-sound.service \
            hadash-support-logs.path hadash-support-logs.service \
            hadash-ssh.path hadash-ssh.service hadash-ssh-expire.timer hadash-ssh-expire.service \
            hadash-audio-quirks.path hadash-audio-quirks.service; do
  render_unit "$SOURCE_DIR/systemd/$unit" "/etc/systemd/system/$unit"
done
live systemctl daemon-reload
# hadash-wifi: a screen with no network joins the Wi-Fi picked on its screen
# (setup.py asks, hadash-helper wifi checks and writes the keyfile as root).
# hadash-locate: the agent says where it reaches its server; root follows the
# server to a new address only when it proves the pinned update key.
# hadash-sound: the admin asks for sound on a screen that has none set up, or
# turns its voice satellite on; root installs it (hadash-helper sound).
# hadash-timezone: the server says which time zone the house is in; root sets
# it (a screen from an image starts in UTC).
# hadash-support-logs, hadash-ssh: the admin's "Look inside a screen" (#235):
# the device report's system messages, and remote access (SSH) for a while.
# SSH is turned on only by a grant the server signed (hadash-helper ssh); its
# deadline timer (hadash-ssh-expire) is switched on with it, never here.
# hadash-audio-quirks: a USB sound device with a known fault (a microphone
# that is listed and sends no sound after a start) is checked at every start,
# before the sound server, and when the agent asks (hadash-helper audio-quirks).
enable_now hadash-update.path hadash-os-update.timer hadash-pin.path hadash-wifi.path hadash-locate.path \
           hadash-timezone.path hadash-sound.path hadash-support-logs.path hadash-ssh.path \
           hadash-audio-quirks.path
# At boot only: finishes an update a power cut stopped (nothing to do otherwise).
systemctl enable hadash-update-recover.service
# At boot (and when the path above asks): ends at once where no such device is.
systemctl enable hadash-audio-quirks.service

# Sound (#232): a microphone, a speaker and the voice satellite share one sound
# server (lib/sound.sh). A new screen gets it; one already on a wall keeps the
# sound path it was proven on until the admin asks ("Set up sound" on its
# Device page), the same rule as the compositor. A Homeframe image also carries
# the voice satellite, so turning it on later needs no download.
# shellcheck source=lib/sound.sh
. "$SOURCE_DIR/lib/sound.sh"
if [[ "$FRESH" -eq 1 || -f /etc/hadash-agent/sound ]]; then
  echo "==> sound"
  SOUND_OWN=1; [[ "$KIOSK_MODE" == "desktop" ]] && SOUND_OWN=0
  SOUND_LIVE=1; [[ "$IMAGE" -eq 1 ]] && SOUND_LIVE=0
  # The house camera's unit runs the agent's own Python (written further down).
  HADASH_AGENT_PYTHON="$PREFIX/venv/bin/python" \
  hadash_ensure_sound /usr/lib/hadash-agent "$AGENT_USER" "$SOUND_OWN" "$SOUND_LIVE" \
    || echo "    sound was not set up: the screen works without it (Set up sound on its Device page)"
  if [[ "$IMAGE" -eq 1 || -d /opt/hadash-voice/venv ]]; then
    hadash_ensure_voice /usr/lib/hadash-agent "$AGENT_USER" "$SOUND_LIVE" \
      || echo "    the voice satellite was not installed: it is fetched when it is turned on"
  fi
fi

echo "==> config"
if [[ -f "$CONFIG" ]]; then
  # Never overwrite: this file holds the device token, and a re-run that
  # wipes it turns a working panel into a dead one.
  echo "    $CONFIG exists, leaving it alone"
  # ...with one exception. A cache_dir anywhere but the unit's own
  # StateDirectory is unwritable through the sandbox (ProtectSystem=strict,
  # and the kitchen's pointed under another user's home), so the offline
  # policy cache silently never worked. The agent now falls back on its own;
  # this removes the line so the toml stops saying something false.
  if grep -qE '^cache_dir\s*=' "$CONFIG" \
     && ! grep -qE '^cache_dir\s*=\s*"?/var/lib/hadash-agent' "$CONFIG"; then
    sed -i -E '/^cache_dir\s*=/d' "$CONFIG"
    echo "    removed cache_dir from $CONFIG — the unit can only write /var/lib/hadash-agent"
  fi
else
  # Root's, and the agent's to read only: it holds the device token, and the
  # agent never writes it.
  install -m 0640 -o root -g "$AGENT_USER" \
    "$SOURCE_DIR/hadash-agent.example.toml" "$CONFIG"
  if [[ -n "$SERVER_URL" ]]; then
    # A bare IP here is a time bomb. The kitchen panel silently stopped
    # reporting for hours because the server's DHCP lease moved and this file
    # still named the old address — the agent fell back to its cached policy
    # and kept working, so nothing looked wrong until somebody needed a
    # directive to reach it. A name survives the lease; an address does not.
    if [[ "$SERVER_URL" =~ ^https?://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+(:[0-9]+)?/?$ ]]; then
      echo "WARNING: --url names an IP address ($SERVER_URL)." >&2
      echo "         If that address ever changes, this panel goes quiet without" >&2
      echo "         appearing to fail. Prefer a hostname (e.g. homeframe.local)." >&2
      echo "         The same applies to KIOSK_URL in /etc/kiosk.conf, if this" >&2
      echo "         Pi runs its own kiosk: the browser and the agent each hold" >&2
      echo "         the address separately and both must be right." >&2
    fi
    sed -i "s|^url = .*|url = \"$SERVER_URL\"|" "$CONFIG"
  elif [[ "$DISCOVER" -eq 1 ]]; then
    # No server yet: found on the network at the first start.
    sed -i 's|^url = .*|url = ""|' "$CONFIG"
  fi
  echo "    wrote $CONFIG"
fi

# A screen to be adopted by its code: no token in the file; the agent keeps
# the one it is handed in its state directory (adopt.py).
if [[ "$PAIR" -eq 1 ]] && ! grep -qE '^pair\s*=' "$CONFIG"; then
  sed -i -E 's|^(url\s*=.*)$|\1\npair = true|' "$CONFIG"
  echo "    pairing by code"
fi

# The token, written on every run including re-runs.
#
# It arrives in the environment rather than as an argument: /proc/<pid>/cmdline
# is world-readable on Linux, so a token on the command line is one any local
# user can read for as long as the install takes. A process environment is not.
#
# Written even when the config already exists, which is the one thing that must
# reach through the "never overwrite" rule above. The server issues a fresh
# token on every install and the old one stops working the moment it does, so a
# re-run that kept the previous value would leave the panel holding a
# credential that had just been revoked.
#
# The discovery secret rides the same channel for the same reason: it is what
# lets the agent tell this server from a rogue answering mDNS during an
# outage, and an agent whose toml lacks it never adopts anything. Replaced if
# the line exists, inserted under device_token if not.
#
# Rewritten with python rather than sed because a token is base64url and can
# contain characters sed would read as syntax.
if [[ -n "${HADASH_DEVICE_TOKEN:-}" || -n "${HADASH_DISCOVERY_SECRET:-}" ]]; then
  python3 -c '
import os, re, sys
path = sys.argv[1]
text = open(path).read()
token = os.environ.get("HADASH_DEVICE_TOKEN")
if token:
    text = re.sub(r"^device_token\s*=.*$", lambda m: "device_token = \"" + token + "\"", text, flags=re.M)
secret = os.environ.get("HADASH_DISCOVERY_SECRET")
if secret:
    line = "discovery_secret = \"" + secret + "\""
    if re.search(r"^discovery_secret\s*=", text, flags=re.M):
        text = re.sub(r"^discovery_secret\s*=.*$", lambda m: line, text, flags=re.M)
    else:
        text = re.sub(r"^(device_token\s*=.*)$", lambda m: m.group(1) + "\n" + line, text, count=1, flags=re.M)
open(path, "w").write(text)
' "$CONFIG"
  chmod 0640 "$CONFIG"
  chown "root:$AGENT_USER" "$CONFIG"
  if [[ -n "${HADASH_DEVICE_TOKEN:-}" ]]; then
    echo "    device token written"
  fi
  if [[ -n "${HADASH_DISCOVERY_SECRET:-}" ]]; then
    echo "    discovery secret written"
  fi
else
  echo "    no token given — set server.device_token in $CONFIG before starting"
fi

# An install from before 0.4 left the config the agent's own; it is root's now.
chown "root:$AGENT_USER" "$CONFIG"
chmod 0640 "$CONFIG"

# The kiosk browser may use the microphone and camera on the server's own
# address without asking (intercom, camera Talk), and on no other: root's
# policy file, written only where sound is set up (hadash-helper media-policy).
/usr/lib/hadash-agent/hadash-helper media-policy || true

# The tier's flags, applied where the unit reads them. `$HADASH_KIOSK_FLAGS`
# is expanded *unquoted* in the unit's ExecStart on purpose: in systemd,
# `$VAR` splits on whitespace into separate arguments and `${VAR}` passes one
# word — a dozen flags as one argument is a chromium that silently ignores
# all of them, which is this feature not existing while looking installed.
# shellcheck source=lib/kioskenv.sh
. "$SOURCE_DIR/lib/kioskenv.sh"
install -d -m 0755 /usr/lib/hadash-kiosk
install -m 0644 "$SOURCE_DIR/kiosk/starting.html" /usr/lib/hadash-kiosk/starting.html
if [[ -n "$PANEL_URL" ]]; then
  hadash_write_kiosk_env "$KIOSK_ENV" "$AGENT_USER" "$AGENT_USER" "$PANEL_URL" "${KIOSK_FLAGS:-}"
elif [[ ! -f "$KIOSK_ENV" ]]; then
  # The agent's offline page (agent offline.py) rather than about:blank: the
  # agent writes it at its first start and keeps it, so from the next boot a
  # screen whose server is down shows the time, its next alarm and
  # "Reconnecting" — and rings that alarm — instead of a blank page or
  # Chromium's error page. Until the file exists Chromium shows its own
  # not-found page for a moment, which the agent treats like about:blank.
  hadash_write_kiosk_env "$KIOSK_ENV" "$AGENT_USER" "$AGENT_USER" \
    "file:///var/lib/hadash-agent/offline/index.html" "${KIOSK_FLAGS:-}"
else
  # Kept as it is, but for a browser that starts on about:blank (a screen
  # set up before 0.7.18): the dark starting page instead (#254).
  hadash_dark_start "$KIOSK_ENV"
fi

# A Pi that starts a desktop at boot, made a screen only (lib/desktop.sh):
# turned off at boot before our own kiosk is set to start, copies kept.
if [[ -n "${REPLACE_DESKTOP:-}" && "$IMAGE" -eq 0 ]]; then
  # --replace-desktop given by hand is the same takeover as the one the
  # pairing line decides on, and needs the same restart: the desktop that is
  # running now (or one an earlier run turned off at boot and left running)
  # holds the display until then. Without it the kiosk was restarted beside
  # the live desktop, and the two took the screen from each other in turns
  # until somebody restarted the Pi a second time (#189).
  if hadash_desktop_at_boot || hadash_desktop_running; then
    DESKTOP_TAKEN=1
  fi
  echo "    turning off ${REPLACE_DESKTOP}'s desktop at boot"
  hadash_replace_desktop "$REPLACE_DESKTOP"
  # The way back stays on the Pi, whatever happens to this copy of the source.
  install -d -m 0755 /usr/lib/hadash-agent
  install -m 0644 "$SOURCE_DIR/lib/desktop.sh" /usr/lib/hadash-agent/desktop.sh
  printf '#!/bin/bash\n# Installed by hadash: put back the desktop install.sh --replace-desktop turned off.\n. /usr/lib/hadash-agent/desktop.sh && hadash_restore_desktop\n' \
    > /usr/local/sbin/hadash-restore-desktop
  chmod 0755 /usr/local/sbin/hadash-restore-desktop
  echo "    to put the desktop back: sudo hadash-restore-desktop"
  if [[ "$DESKTOP_TAKEN" -eq 1 && "$PAIR" -ne 1 ]]; then
    echo "    the desktop keeps the screen until this Pi restarts: sudo reboot"
  fi
fi

echo "==> units"
AGENT_UID="$(id -u "$AGENT_USER")"
AGENT_HOME="$(getent passwd "$AGENT_USER" | cut -d: -f6)"
if [[ "$KIOSK_MODE" == "desktop" ]]; then
  WANTED_BY=graphical.target
  ORDER_AFTER=graphical.target

  # Stop X managing the display, because the agent already does.
  #
  # Our own kiosk runs under cage — a Wayland compositor with no DPMS and no
  # screensaver — so this only arises on a Pi that already had a desktop. There,
  # X's DPMS defaults to blanking after ten minutes, and the screen scheduler
  # goes to ambient after ten minutes. On a real kitchen panel they fired
  # together: the output was genuinely powered down while the agent believed it
  # was showing the ambient screen, and a tap did not bring it back, because X's
  # idle timer is not reliably reset by every touchscreen.
  #
  # A panel recoverable only by pulling its power is the one failure this
  # product cannot have. The agent asserts this on every wake as well; this is
  # the boot-time half, so the window before the first wake is covered too.
  install -d -m 0755 /etc/X11/xorg.conf.d
  cat > /etc/X11/xorg.conf.d/10-hadash-no-blanking.conf <<'XORG'
# Installed by hadash. The agent decides when this panel sleeps; X must not.
Section "ServerFlags"
    Option "BlankTime"   "0"
    Option "StandbyTime" "0"
    Option "SuspendTime" "0"
    Option "OffTime"     "0"
EndSection
XORG
else
  # No session, no graphical.target — ordering after our own kiosk instead, so
  # the display exists before the agent tries to talk to it.
  WANTED_BY=multi-user.target
  ORDER_AFTER=hadash-kiosk.service
fi

# Rendered to a scratch file and installed through render_unit, so a unit the
# fleet has hand-edited is diffed and kept rather than silently replaced.
RENDERED="$(mktemp)"
sed -e "s|__AGENT_USER__|$AGENT_USER|g" \
    -e "s|__AGENT_UID__|$AGENT_UID|g" \
    -e "s|__AGENT_VENV__|$PREFIX/venv|g" \
    -e "s|__AGENT_HOME__|${AGENT_HOME:-$PREFIX}|g" \
    -e "s|__WANTED_BY__|$WANTED_BY|g" \
    -e "s|__ORDER_AFTER__|$ORDER_AFTER|g" \
    "$SOURCE_DIR/systemd/hadash-agent.service" > "$RENDERED"
render_unit "$RENDERED" /etc/systemd/system/hadash-agent.service
# The kiosk unit is rendered, not copied: its runtime dir carries the kiosk
# user's uid, and installing it verbatim shipped the uid of whichever machine
# it was written on (the kitchen's cage crash-looped on /run/user/1001 while
# its own hadash user was 999).
KIOSK_UID="$(id -u hadash 2>/dev/null || echo 0)"
sed "s|__KIOSK_UID__|$KIOSK_UID|g" \
  "$SOURCE_DIR/systemd/hadash-kiosk.service" > "$RENDERED"
render_unit "$RENDERED" /etc/systemd/system/hadash-kiosk.service

# The compositor. cage cannot switch the screen off (no
# wlr-output-power-management) and on a Pi 5 nothing else can either, so a
# panel's "off" was black pixels under a lit backlight. labwc speaks the
# protocol; where it is installed (Pi OS bookworm ships it) the kiosk runs
# under it via a drop-in, and the base unit stays cage for a clean rollback.
# HADASH_COMPOSITOR=cage keeps cage regardless.
#
# A panel already on a wall keeps the compositor it runs: a re-run that found
# labwc merely installed switched the desk's Pi 3 off cage on its next kiosk
# restart (2026-10-30, caught before it restarted), and labwc is proven on the
# Pi 5s only. New Pis get labwc where it is available; a configured panel
# changes compositor only when HADASH_COMPOSITOR=labwc says so.
if [[ "$KIOSK_MODE" != "desktop" ]]; then
  KIOSK_DROPIN=/etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf
  WANT_LABWC=0
  if [[ "${HADASH_COMPOSITOR:-auto}" == "labwc" ]]; then
    WANT_LABWC=1
  elif [[ "${HADASH_COMPOSITOR:-auto}" == "auto" ]]; then
    if [[ "$FRESH" -eq 1 || -f "$KIOSK_DROPIN" ]]; then WANT_LABWC=1; fi
  fi
  if [[ "$WANT_LABWC" -eq 1 ]] && command -v labwc >/dev/null 2>&1; then
    install -d -m 0755 /usr/lib/hadash-kiosk /etc/hadash-kiosk/labwc /etc/systemd/system/hadash-kiosk.service.d
    install -m 0755 "$SOURCE_DIR/kiosk/hadash-browser" /usr/lib/hadash-kiosk/hadash-browser
    install -m 0644 "$SOURCE_DIR/kiosk/labwc/rc.xml" /etc/hadash-kiosk/labwc/rc.xml
    install -m 0644 "$SOURCE_DIR/systemd/20-hadash-kiosk-labwc.conf" "$KIOSK_DROPIN"
    echo "kiosk compositor: labwc"
  else
    rm -f "$KIOSK_DROPIN"
    echo "kiosk compositor: cage"
  fi
fi
# The kiosk's guard (hadash-helper kiosk-guard, #189): before every start of
# the kiosk, under cage or labwc, a touchscreen that sends touches nobody made
# is kept from the window system, and all touch when the kiosk keeps dying or
# the screen is set to "Ignore touch". A screen installed before this gets the
# same file over the air (the helper's own list).
if [[ "$KIOSK_MODE" != "desktop" ]]; then
  install -d -m 0755 /etc/systemd/system/hadash-kiosk.service.d
  install -m 0644 "$SOURCE_DIR/systemd/25-hadash-kiosk-guard.conf" /etc/systemd/system/hadash-kiosk.service.d/
fi
install -m 0644 "$SOURCE_DIR/systemd/99-hadash-backlight.rules" /etc/udev/rules.d/

echo "==> cursor"
# No pointer: an invisible cursor theme for whichever compositor runs the kiosk.
# Every name the standard theme has points at the one transparent cursor, so no
# hover or busy state falls back to a visible arrow.
if [[ "$KIOSK_MODE" != "desktop" ]]; then
  CURSORS=/usr/share/icons/hadash-none/cursors
  install -d -m 0755 "$CURSORS" /etc/systemd/system/hadash-kiosk.service.d
  install -m 0644 "$SOURCE_DIR/kiosk/cursor/blank.xcur" "$CURSORS/default"
  for name in /usr/share/icons/Adwaita/cursors/*; do
    [[ -e "$name" ]] || continue
    base=$(basename "$name")
    [[ "$base" == default ]] || ln -sf default "$CURSORS/$base"
  done
  printf '[Icon Theme]\nName=hadash-none\n' > /usr/share/icons/hadash-none/index.theme
  install -m 0644 "$SOURCE_DIR/systemd/30-hide-cursor.conf" /etc/systemd/system/hadash-kiosk.service.d/
  # cage ignores XCURSOR_THEME: its cursor library loads the "default" theme, which
  # Debian points at Adwaita, so the desk showed an arrow (2026-10-28). The kiosk
  # user's own "default" theme inherits the blank one (nothing system-wide changes).
  # ...and cage draws its built-in arrow regardless: park it off-screen at each start.
  # On every Pi, labwc installed or not: the drop-in acts only when cage is what
  # runs, and a Pi with labwc can end up under cage (#189: labwc crashing at
  # every start, the agent's fallback) with the arrow in the middle of the screen.
  command -v wlrctl >/dev/null || "${APT[@]}" install -y -qq wlrctl >/dev/null \
    || echo "    wlrctl not available here: under cage the pointer's arrow may show"
  install -m 0644 "$SOURCE_DIR/systemd/31-park-cursor.conf" /etc/systemd/system/hadash-kiosk.service.d/
  KIOSK_HOME=$(getent passwd "$AGENT_USER" | cut -d: -f6)
  if [[ -n "$KIOSK_HOME" ]]; then
    # Written as the kiosk user, never as root: its home is its own (and the
    # browser's), so anything there may be a symlink, and root writing or
    # chowning through one would hand that user the file it points at.
    runuser -u "$AGENT_USER" -- sh -c \
      'mkdir -p "$1/.icons/default" && printf "[Icon Theme]\nName=default\nInherits=hadash-none\n" > "$1/.icons/default/index.theme"' \
      sh "$KIOSK_HOME"
  fi
fi

# The agent's two drop-ins, which until now existed only as hand-work on the
# fleet: the flags path must be writable through the sandbox for #109, and the
# restart-request directory must exist and survive agent restarts.
install -d -m 0755 /etc/systemd/system/hadash-agent.service.d
printf '[Service]\nReadWritePaths=%s\n' "$KIOSK_ENV" > "$RENDERED"
render_unit "$RENDERED" /etc/systemd/system/hadash-agent.service.d/flags.conf
printf '[Service]\nRuntimeDirectory=hadash\nRuntimeDirectoryPreserve=yes\n' > "$RENDERED"
render_unit "$RENDERED" /etc/systemd/system/hadash-agent.service.d/runtime.conf
rm -f "$RENDERED"

# The kernel resets backlight permissions on every boot, so the rule has to be
# applied now *and* left in place for next time.
live udevadm control --reload-rules
live udevadm trigger --subsystem-match=backlight

# A 1GB board needs somewhere to breathe before chromium does. zram costs a few
# percent of CPU to roughly double effective memory, which on the desk's class of
# hardware is the difference between the OOM killer choosing a victim and a slow
# afternoon. Deliberately *not* touched: gpu_mem in the boot config — under the
# KMS driver it is legacy, editing /boot/firmware/config.txt over SSH risks the
# next boot, and the low tier already runs --disable-gpu.
if [[ -n "${MEMORY_MB:-}" ]] && [[ "${MEMORY_MB}" -gt 0 ]] && [[ "${MEMORY_MB}" -lt 1500 ]]; then
  if ! systemctl is-enabled --quiet zramswap 2>/dev/null; then
    "${APT[@]}" install -y zram-tools >/dev/null 2>&1 || true
    if [[ -f /etc/default/zramswap ]]; then
      sed -i 's/^#\?ALGO=.*/ALGO=zstd/; s/^#\?PERCENT=.*/PERCENT=60/' /etc/default/zramswap
      enable_now zramswap 2>/dev/null || true
      echo "zram enabled (${MEMORY_MB}MB board)"
    fi
  fi
fi

live systemctl daemon-reload
systemctl enable hadash-agent.service
# A re-run on a Pi whose agent is running replaced the code under it (pip into
# the same venv) and possibly its unit. Restart it, so what runs is what was
# installed: the one line on an already-installed Pi used to leave the old
# agent running until something else restarted it (2026-11-29). Not started
# here when it is stopped: a manual install still needs its token first.
if [[ "$IMAGE" -eq 0 ]] && systemctl is-active --quiet hadash-agent.service; then
  systemctl restart hadash-agent.service
  echo "    hadash-agent restarted on the version just installed"
fi

# The cycle this guards against is only computed for the *boot* transaction, so
# neither `systemd-analyze verify` nor starting the unit by hand will show it —
# both succeed on a unit that will never start at boot. Printing the two facts
# that do determine it is the most an installer can honestly do.
echo "    ordering: After=$ORDER_AFTER, WantedBy=$WANTED_BY (mode: $KIOSK_MODE)"

# Everything on this machine that might also be launching a browser at boot.
#
# Display managers are the obvious candidates, but on a board that has been a
# kiosk before, the thing that actually competes is never one of those. It is a
# *user* unit under ~/.config/systemd/user, an XDG autostart entry, or a `startx`
# in ~/.bash_profile whose ~/.xinitrc execs a browser directly — none of which
# `systemctl is-enabled` can see, because none of them are system units.
#
# A desk panel here ended up with three of these layered on top of each other.
# The oldest one crash-looped against a display that had been dead for hours,
# with Restart=always faithfully restarting it every three seconds, while the
# install reported success and the screen sat on a text console. Nothing ever
# went looking, so nothing ever said so.
#
# This only reports. Disabling someone's working panel because they ran an
# installer is not a reasonable thing to do to them; telling them exactly which
# files to turn off is. Returns 0 when it found something.
report_competing_kiosks() {
  local found=0 unit

  for unit in lightdm.service greetd.service gdm.service gdm3.service sddm.service; do
    if systemctl is-enabled "$unit" >/dev/null 2>&1; then
      echo "    competing: $unit — display manager, enabled"
      found=1
    fi
  done

  # getty@tty1 is enabled on essentially every Debian system, so it is only
  # worth mentioning when it has been wired to log someone in automatically —
  # that is the arrangement that ends in startx.
  if compgen -G "/etc/systemd/system/getty@tty1.service.d/*.conf" >/dev/null &&
     grep -rqi autologin /etc/systemd/system/getty@tty1.service.d/ 2>/dev/null; then
    echo "    competing: getty@tty1.service — autologin drop-in present"
    found=1
  fi

  # People's homes and the kiosk user's own (lib/desktop.sh).
  if hadash_kiosk_signs "$AGENT_HOME"; then found=1; fi

  [[ "$found" -eq 1 ]]
}

echo "==> display"
# Which way up. Nothing on the Pi can know how the screen was hung, so the
# guide asks and passes --rotate (and sets the same on the server). After
# that it is the screen's Rotation row in the admin: the agent writes it
# where the kiosk reads it, turns the picture at once with wlr-randr, and
# keeps it turned (agent/hadash_agent/display.py). Its files live in the
# agent's own state directory, the one place its sandbox can write:
#
#   display/kanshi        kanshi's config: every output turned, at each kiosk
#                         start and when an output comes back (a monitor
#                         power-cycled by "Restart screen" is a new output)
#   display/labwc/rc.xml  labwc's config: the shipped one plus the touch
#                         calibration, so a tap lands where the finger is
#
# Without --rotate whatever is set stays. A Pi installed before kept kanshi's
# config in /etc, where the agent cannot write: its turn moves across once.
DISPLAY_DIR=/var/lib/hadash-agent/display
LEGACY_KANSHI=/etc/hadash-kiosk/kanshi/config
ROTATE_DROPIN=/etc/systemd/system/hadash-kiosk.service.d/32-rotate-screen.conf
if [[ "$KIOSK_MODE" == "desktop" ]]; then
  [[ -n "${ROTATE:-}" ]] && echo "    rotation is the desktop's own setting on this Pi: left alone"
else
  for tool in kanshi wlr-randr; do
    command -v "$tool" >/dev/null 2>&1 \
      || "${APT[@]}" install -y -qq --no-install-recommends "$tool" >/dev/null \
      || echo "    $tool not available here: the screen cannot be turned from the admin"
  done
  # Owned by the kiosk's user (the agent's): written as that user, never as
  # root, so a symlink planted there cannot point a root write elsewhere.
  install -d -o "$AGENT_USER" -g "$AGENT_USER" -m 0700 /var/lib/hadash-agent
  runuser -u "$AGENT_USER" -- mkdir -p "$DISPLAY_DIR/labwc"
  if [[ -z "${ROTATE:-}" && -f "$LEGACY_KANSHI" && ! -s "$DISPLAY_DIR/kanshi" ]]; then
    ROTATE="$(sed -n 's/.*transform[[:space:]]\{1,\}\([a-z0-9-]\{1,\}\).*/\1/p' "$LEGACY_KANSHI" | head -n 1)"
    [[ "$ROTATE" =~ ^(normal|90|180|270|flipped|flipped-90|flipped-180|flipped-270)$ ]] || ROTATE=""
    [[ -n "$ROTATE" ]] && echo "    moved the installed turn ($ROTATE) to the agent's own config"
  fi
  if [[ -n "${ROTATE:-}" ]]; then
    printf '# Written by install.sh (--rotate %s); the admin'"'"'s Rotation row changes it.\nprofile {\n  output * transform %s\n}\n' \
      "$ROTATE" "$ROTATE" | runuser -u "$AGENT_USER" -- sh -c 'cat > "$1.tmp" && mv -f "$1.tmp" "$1"' sh "$DISPLAY_DIR/kanshi"
  fi
  rm -f "$LEGACY_KANSHI"
  rmdir /etc/hadash-kiosk/kanshi 2>/dev/null || true
  # labwc's copy starts as the shipped one; the agent adds touch calibration.
  if [[ -f /etc/hadash-kiosk/labwc/rc.xml ]]; then
    runuser -u "$AGENT_USER" -- sh -c 'cat > "$1.tmp" && mv -f "$1.tmp" "$1"' sh "$DISPLAY_DIR/labwc/rc.xml" \
      < /etc/hadash-kiosk/labwc/rc.xml
  fi
  install -d -m 0755 /etc/systemd/system/hadash-kiosk.service.d
  render_unit "$SOURCE_DIR/systemd/32-rotate-screen.conf" "$ROTATE_DROPIN"
  live systemctl daemon-reload
  if [[ -n "${ROTATE:-}" ]]; then
    echo "    screen turned: ${ROTATE} (from the next kiosk start, or at once by the agent)"
  fi
fi

# seatd must be enabled and running before the kiosk is relied on (#189): a
# Pi was found with the kiosk up and seatd inactive, so the compositor had no
# display and no touch. Started here if it is not, and said loudly if it will
# not start: "installed fine" over a kiosk that cannot draw is the failure.
seatd_check() {
  if ! systemctl is-enabled --quiet seatd.service 2>/dev/null; then
    systemctl enable seatd.service >/dev/null 2>&1 || true
  fi
  if ! systemctl is-active --quiet seatd.service; then
    systemctl start seatd.service >/dev/null 2>&1 || true
  fi
  if systemctl is-enabled --quiet seatd.service 2>/dev/null \
     && systemctl is-active --quiet seatd.service; then
    echo "    seatd: enabled and running"
    return 0
  fi
  echo "WARNING: seatd is not running, so the kiosk cannot take the display." >&2
  echo "         Try: sudo systemctl enable --now seatd   then: sudo hadash-doctor" >&2
  systemctl status seatd.service --no-pager -n 5 >&2 2>/dev/null || true
  return 0
}
if [[ "$KIOSK_MODE" != "desktop" && "$IMAGE" -eq 0 ]]; then
  seatd_check
fi

# An existing kiosk setup is left running unless we are explicitly given a URL
# to take over with. Disabling someone's working panel because they ran an
# installer is not a reasonable thing to do to them.
if [[ -n "$PANEL_URL" ]]; then
  if report_competing_kiosks; then
    echo "    ^ each of these can start a browser at boot. Two browsers on one"
    echo "      display is the failure that looks like a frozen panel, so turn"
    echo "      them off before relying on hadash-kiosk."
  fi
  systemctl enable hadash-kiosk.service
  # Not the URL: it carries the panel's token, and these lines are logged.
  echo "==> kiosk enabled"
elif systemctl is-enabled hadash-kiosk.service >/dev/null 2>&1; then
  echo "==> kiosk enabled (unchanged)"
else
  echo "==> kiosk unit installed but NOT enabled — your existing kiosk keeps running."
  echo "    Re-run with --kiosk-url to switch over."
fi

# A quiet boot (#249): a Raspberry Pi that is Homeframe's own kiosk starts with
# the Homeframe splash and no boot text, as a screen from the Homeframe image
# does, from the same pieces (lib/quietboot.sh, splash/). Not for a Pi that
# keeps its desktop (--desktop-user), nor one whose kiosk is not turned on: its
# boot is its owner's. Not in an image build: the Pi image's own stage calls the
# same pieces, and a mini PC's image has its own boot (image/pc). A machine
# without a Raspberry Pi's boot files (a mini PC installed by hand) is left
# alone without a word. --no-quiet-boot or HADASH_QUIET_BOOT=0 says no, and is remembered
# (/etc/hadash-agent/quiet-boot); updates over the air never look at any of it.
# shellcheck source=lib/quietboot.sh
. "$SOURCE_DIR/lib/quietboot.sh"
QUIET_BOOT_SAYS=""
if [[ "$IMAGE" -eq 0 && "$KIOSK_MODE" != "desktop" ]] \
   && systemctl is-enabled hadash-kiosk.service >/dev/null 2>&1; then
  # The way back stays on the Pi, whatever happens to this copy of the source:
  # the pieces, and one command (sudo hadash-quiet-boot on|off|status).
  install -d -m 0755 /usr/lib/hadash-agent/splash
  install -m 0644 "$SOURCE_DIR/lib/quietboot.sh" /usr/lib/hadash-agent/quietboot.sh
  for piece in homeframe.plymouth homeframe.script render-wordmark.py 05-homeframe-splash.conf \
               10-homeframe-after-kiosk.conf; do
    install -m 0644 "$SOURCE_DIR/splash/$piece" /usr/lib/hadash-agent/splash/
  done
  printf '#!/bin/bash\n# Installed by hadash: the Homeframe boot splash and quiet boot, on or off.\n. /usr/lib/hadash-agent/quietboot.sh && hadash_quietboot_command /usr/lib/hadash-agent "$@"\n' \
    > /usr/local/sbin/hadash-quiet-boot
  chmod 0755 /usr/local/sbin/hadash-quiet-boot
  # hadash-restore-desktop puts the boot text back too: a copy of desktop.sh
  # from before it knew how is replaced.
  if [[ -f /usr/lib/hadash-agent/desktop.sh ]]; then
    install -m 0644 "$SOURCE_DIR/lib/desktop.sh" /usr/lib/hadash-agent/desktop.sh
  fi
  hadash_quietboot_setup "$SOURCE_DIR" "$(hadash_quietboot_choice "${QUIET_BOOT:-}")" || true
  case "$HADASH_QUIETBOOT_RESULT" in
    applied) QUIET_BOOT_SAYS="From the next restart this Pi starts with the Homeframe splash and no boot text. To undo: sudo hadash-quiet-boot off" ;;
    off) QUIET_BOOT_SAYS="The boot was left as it is, with its text. For the Homeframe splash: sudo hadash-quiet-boot on" ;;
    skipped) QUIET_BOOT_SAYS="The Homeframe boot splash was not set up (see \"boot:\" above); boot text stays. To try again: sudo hadash-quiet-boot on" ;;
  esac
fi

# Paired by code: start now; a new Pi restarts once so its kiosk comes up,
# and then shows the code.
# --- image screens: their own hostname (homeframe-<4 hex of the MAC>) --------
# Images only: a screen installed by hand already has the name its owner gave
# it. Root's oneshot at the first start, while the name is still the image's
# "homeframe" (systemd/hadash-hostname.sh).
if [[ "$IMAGE" -eq 1 ]]; then
  install -d -m 0755 /usr/lib/hadash-agent
  install -m 0755 -o root -g root "$SOURCE_DIR/systemd/hadash-hostname.sh" /usr/lib/hadash-agent/hadash-hostname
  render_unit "$SOURCE_DIR/systemd/hadash-hostname.service" /etc/systemd/system/hadash-hostname.service
  systemctl enable hadash-hostname.service
fi
# --- end image hostname -------------------------------------------------------

if [[ "$PAIR" -eq 1 && "$IMAGE" -eq 1 ]]; then
  systemctl enable hadash-agent.service
  echo "    image ready: at its first start the screen finds Homeframe and shows a code"
  exit 0
fi
if [[ "$PAIR" -eq 1 ]]; then
  systemctl daemon-reload
  systemctl enable --now hadash-agent.service
  # ...and so does a Pi whose desktop was just turned off at boot: it is still
  # running, and holds the screen until the restart.
  if [[ "$FRESH" -eq 1 || "$DESKTOP_TAKEN" -eq 1 ]]; then
    if [[ "$DESKTOP_TAKEN" -eq 1 ]]; then
      echo "The desktop was turned off at boot. To put it back: sudo hadash-restore-desktop"
    fi
    [[ -z "$QUIET_BOOT_SAYS" ]] || echo "$QUIET_BOOT_SAYS"
    echo "Restarting in 10 seconds; then the screen shows a pairing code."
    systemd-run --on-active=10 --unit=hadash-first-restart systemctl reboot >/dev/null
  else
    systemctl restart hadash-kiosk.service 2>/dev/null || true
    [[ -z "$QUIET_BOOT_SAYS" ]] || echo "$QUIET_BOOT_SAYS"
    echo "The screen shows a pairing code."
  fi
  echo "In Homeframe: Screens, Add a screen, Waiting to be set up. Adopt it with the code on the screen."
  exit 0
fi

# Installed from the admin, nothing is left for a person: the server wrote the
# token, starts the agent and watches it come up (and the guide restarts a new
# Pi once, which is the check the manual steps below ask for).
if [[ -n "${HADASH_DEVICE_TOKEN:-}" ]]; then
  [[ -z "$QUIET_BOOT_SAYS" ]] || echo "$QUIET_BOOT_SAYS"
  echo "Installed. The admin starts the agent and checks it from here."
  exit 0
fi

[[ -z "$QUIET_BOOT_SAYS" ]] || { echo; echo "$QUIET_BOOT_SAYS"; }
cat <<NEXT

Installed. Before starting:

  1. edit $CONFIG — server.device_token and server.discovery_secret
     (a provisioned install has already written both)
  2. systemctl start hadash-agent
  3. journalctl -u hadash-agent -f     # confirm 'backlight_mechanism'

Then reboot once and check it came back:

  4. systemctl is-active hadash-agent  # after a reboot, not just after step 2

Step 4 is not paranoia. A unit can start perfectly on demand and still never
start at boot — systemd resolves an ordering cycle by deleting the job, leaving
the unit "enabled" and "inactive" with an empty journal. Only a reboot shows it.

If the log says mechanism='none', this panel has no /sys/class/backlight entry
(usually HDMI). Set screen.dpms_command in the config, e.g.

  dpms_command = ["wlopm", "--{state}", "HDMI-A-1"]

NEXT
