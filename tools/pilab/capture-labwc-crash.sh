#!/bin/bash
# Run ON A PI whose kiosk dies under labwc (#189), as root. Changes nothing
# that outlasts it: the kiosk unit is stopped, labwc is started once by hand
# the way the unit starts it, with its debug log on and a core file allowed,
# and the kiosk unit is started again. Prints what a maintainer needs:
# versions, the output's state, the last lines labwc logged, and a backtrace.
#
#   sudo bash capture-labwc-crash.sh > labwc-crash.txt 2>&1
#
# The backtrace needs gdb and the two debug-symbol packages; they are named
# when missing, never installed for you.
set -u
[ "$(id -u)" -eq 0 ] || { echo "run as root"; exit 1; }
uid=$(id -u hadash) || exit 1
work=$(mktemp -d /var/tmp/labwc-crash.XXXXXX); chown hadash: "$work"
conf=/var/lib/hadash-agent/display/labwc; [ -s "$conf/rc.xml" ] || conf=/etc/hadash-kiosk/labwc

echo "== versions"
dpkg-query -W labwc libwlroots-0.20 cage seatd chromium xwayland raspberrypi-kernel linux-image-rpi-v8 2>/dev/null
uname -r; tr -d '\0' < /proc/device-tree/model 2>/dev/null; echo
echo "== kiosk environment"
sed -E 's/(token=)[^ "&]*/\1.../' /etc/hadash-kiosk.env
systemctl show hadash-kiosk -p Environment --value | tr ' ' '\n' | grep -E '^(XCURSOR|WLR|XDG)'
ls /var/lib/hadash-agent/display/ 2>/dev/null
echo "== outputs and backlight (before)"
for c in /sys/class/drm/card*-*; do echo "$c: $(cat "$c/status" 2>/dev/null) enabled=$(cat "$c/enabled" 2>/dev/null) dpms=$(cat "$c/dpms" 2>/dev/null)"; done
for b in /sys/class/backlight/*; do echo "$b: brightness=$(timeout 3 cat "$b/brightness" 2>&1) bl_power=$(timeout 3 cat "$b/bl_power" 2>&1) actual=$(timeout 3 cat "$b/actual_brightness" 2>&1)"; done
dmesg | grep -iE 'dsi|panel|i2c|vc4|drm' | tail -n 25

echo "== one labwc start, by hand (kiosk unit stopped)"
systemctl stop hadash-kiosk
systemctl is-active seatd
install -d -m 0700 -o hadash -g hadash "/run/user/$uid"
(
  cd "$work" || exit 1
  set -a; . /etc/hadash-kiosk.env; set +a
  XDG_RUNTIME_DIR=/run/user/$uid
  unit_env=$(systemctl show hadash-kiosk -p Environment --value | tr ' ' '\n')
  XCURSOR_THEME=$(echo "$unit_env" | sed -n 's/^XCURSOR_THEME=//p')
  XCURSOR_SIZE=$(echo "$unit_env" | sed -n 's/^XCURSOR_SIZE=//p')
  ulimit -c unlimited
  timeout -s TERM 40 setpriv --reuid hadash --regid hadash --init-groups --reset-env \
    env "XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR" WLR_LIBINPUT_NO_DEVICES=1 \
        "XCURSOR_THEME=${XCURSOR_THEME:-}" "XCURSOR_SIZE=${XCURSOR_SIZE:-24}" \
        "HADASH_KIOSK_FLAGS=${HADASH_KIOSK_FLAGS:-}" "HADASH_PANEL_URL=${HADASH_PANEL_URL:-about:blank}" \
        HOME="$(getent passwd hadash | cut -d: -f6)" PATH=/usr/bin:/bin \
    sh -c 'ulimit -c unlimited; exec labwc -d -C "$0" -S /usr/lib/hadash-kiosk/hadash-browser' "$conf" > labwc.log 2>&1
  echo "labwc exit status: $? (139 = SIGSEGV, 124 = still running after 40 s: no crash this time)"
)
echo "== last lines labwc logged"
grep -v 'config/tablet.c' "$work/labwc.log" | sed -E 's/(token=)[^ "&]*/\1.../' | tail -n 60
echo "== backtrace"
core=$(ls -t "$work"/core* /var/lib/systemd/coredump/core.labwc.* 2>/dev/null | head -n 1)
if command -v coredumpctl >/dev/null && coredumpctl --no-pager info labwc 2>/dev/null | tail -n 40; then :
elif [ -n "$core" ] && command -v gdb >/dev/null; then
  case "$core" in *.zst) zstd -dqf "$core" -o "$work/core"; core=$work/core ;; esac
  gdb -q -batch -ex 'bt full' -ex 'info sharedlibrary' /usr/bin/labwc "$core" 2>&1 | head -n 120
else
  echo "no backtrace: install gdb labwc-dbgsym libwlroots-0.20-dbgsym (and systemd-coredump), then run this again"
  echo "core pattern: $(cat /proc/sys/kernel/core_pattern)"; ls -la "$work"
fi
echo "== outputs and backlight (after)"
for c in /sys/class/drm/card*-*; do echo "$c: $(cat "$c/status" 2>/dev/null) enabled=$(cat "$c/enabled" 2>/dev/null) dpms=$(cat "$c/dpms" 2>/dev/null)"; done
systemctl start hadash-kiosk
echo "== done (kiosk unit started again; files in $work)"
