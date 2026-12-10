#!/bin/bash
# The installer on a Pi that boots into a desktop, end to end (#189):
#
#   1. boot the lab disk: the display manager logs the desktop user in;
#   2. run the admin's one line (--pair) against the lab server;
#   3. restart once;
#   4. assert: the display manager is off, seatd is running, the kiosk unit is
#      active and was never restarted, and the pairing code page is on the
#      browser (read over its debugging port); and the quiet boot (#249):
#      the kernel line is still one line with each word once, config.txt has
#      its line once, the first copies are kept, the splash theme is set, the
#      console's login prompt is masked (#255) while another console still
#      takes one, and `hadash-quiet-boot off` puts the line, the prompt and
#      the units' order back. The lab boots Debian's kernel, which reads no
#      cmdline.txt: the two files are stand-ins written before the install,
#      so that part checks the installer's work;
#   5. the splash handed to the kiosk (#217), which the lab can show: its own
#      kernel line has `splash` (run-vm.sh), so this restart draws the
#      wordmark on the guest's display (virtio-gpu, DRM/KMS) and the kiosk's
#      compositor takes the display from Plymouth. The screen is watched from
#      outside all through the restart (splash_watch.py, QEMU's own picture
#      of it): the wordmark was shown, it was still up when the compositor
#      started, no text came between it and the first page, and the splash
#      was ended afterwards by the kiosk, with the kiosk never restarted.
#      Not a Pi's display driver (vc4) or its firmware: see the README.
#
#   boot-check.sh <work-dir> <server-url-as-the-guest-reaches-it>
#
# The guest reaches the host's 127.0.0.1 as 10.0.2.2, so a server published on
# 127.0.0.1:8080 is http://10.0.2.2:8080. Run run-vm.sh <work-dir> first (in the
# background); this script drives it over SSH and restarts it through systemd.
# ONLY=boot2 skips to the assertions after the restart (a run that was cut off).
set -uo pipefail
WORK=${1:?work dir}
SERVER=${2:?server url}
SSH_PORT=${SSH_PORT:-12222}
HERE=$(cd "$(dirname "$0")" && pwd)
EXTRA=${INSTALL_ARGS:-}
G() { ssh -q -i "$WORK/id" -p "$SSH_PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        -o ConnectTimeout=20 -o ServerAliveInterval=15 -o ServerAliveCountMax=60 root@127.0.0.1 "$@"; }
wait_ssh() { # seconds
  local end=$(( $(date +%s) + $1 ))
  until G true 2>/dev/null; do [ "$(date +%s)" -lt "$end" ] || return 1; sleep 10; done
}
fails=0
check() { # name, command...
  local name=$1; shift
  if out=$("$@" 2>&1); then echo "ok    $name${out:+: $out}"; else echo "FAIL  $name: $out"; fails=$((fails + 1)); fi
}
is() { [ "$(G "$1")" = "$2" ] && echo "$2" || { G "$1"; return 1; }; }

if [ "${ONLY:-}" != boot2 ]; then
echo "== boot 1: the desktop"
wait_ssh 900 || { echo "FAIL  the guest never answered on SSH"; exit 1; }
G 'for i in $(seq 60); do pgrep -x labwc >/dev/null && break; sleep 5; done'
check "display manager running" is 'systemctl is-active lightdm' active
check "boot target is the desktop's" is 'systemctl get-default' graphical.target
check "desktop session's compositor (labwc) runs as the desktop user" G 'ps -o user= -C labwc | sort -u | tr "\n" " "'
G 'dpkg-query -W labwc libwlroots-0.20 cage chromium seatd 2>/dev/null | tr "\n" ";"'; echo

# A Pi's boot files, as Raspberry Pi OS with the desktop has them (stand-ins:
# nothing in this guest reads them).
G 'mkdir -p /boot/firmware; f=/boot/firmware/cmdline.txt; [ -e $f ] || printf "%s" "console=serial0,115200 console=tty1 root=PARTUUID=00000000-02 rootfstype=ext4 fsck.repair=yes rootwait quiet splash plymouth.ignore-serial-consoles" > $f; f=/boot/firmware/config.txt; [ -e $f ] || printf "dtoverlay=vc4-kms-v3d\n\n[all]\n" > $f'

echo "== install: the admin's one line (--pair)"
# The line the admin shows: fetch to a file, run it as root, remove it.
# Run detached and polled: an SSH session that drops (a paused guest) must not
# take the installer with it.
G "rm -f /root/install.rc; f=\$(mktemp) && curl -fsSL '$SERVER/agent/install.sh' -o \"\$f\" && (nohup sh -c \"bash \$f --pair --url '$SERVER' $EXTRA; echo \\\$? > /root/install.rc; rm -f \$f\" > /root/install.log 2>&1 &)"
until G 'test -s /root/install.rc' 2>/dev/null; do sleep 10; done
rc=$(G 'cat /root/install.rc')
# (Read again when it comes back empty: the session can drop just as the
# installer ends, and an empty log read as "no restart asked for".)
for _ in 1 2 3 4 5; do
  G 'cat /root/install.log' > "$WORK/install.log" 2>&1
  [ -s "$WORK/install.log" ] && break
  sleep 5
done
check "installer exit status" test "$rc" -eq 0
grep -E '^==> |desktop|restart|reboot|boot:|splash' "$WORK/install.log" | head -40 | sed 's/^/      /'
asked=$(grep -ciE 'restart|reboot' "$WORK/install.log")
check "the installer says a restart is needed" test "$asked" -gt 0

echo "== restart (the one the installer asks for)"
# The screen, watched from outside for the whole restart (#217).
rm -rf "$WORK/splash"; mkdir -p "$WORK/splash"
python3 "$HERE/splash_watch.py" record --monitor "$WORK/monitor.sock" --out "$WORK/splash" --seconds 900 \
  > "$WORK/splash/record.log" 2>&1 &
WATCH=$!
G 'systemctl reboot' 2>/dev/null; sleep 30
wait_ssh 900 || { echo "FAIL  the guest never came back"; exit 1; }
G 'for i in $(seq 90); do curl -fs -m 3 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 5; done; sleep 20'
touch "$WORK/splash/stop"; wait "$WATCH" 2>/dev/null

fi
wait_ssh 600 || { echo "FAIL  the guest does not answer"; exit 1; }

echo "== boot 2: a Homeframe screen"
check "display manager off" is 'systemctl is-active lightdm' inactive
check "display manager not enabled" is 'systemctl is-enabled lightdm 2>/dev/null || true' disabled
check "boot target" is 'systemctl get-default' multi-user.target
check "seatd running" is 'systemctl is-active seatd' active
check "kiosk unit active" is 'systemctl is-active hadash-kiosk' active
check "kiosk never restarted" is 'systemctl show -p NRestarts --value hadash-kiosk' 0
check "agent active" is 'systemctl is-active hadash-agent' active
check "compositor" G 'ps -o comm=,user= -C labwc,cage | tr "\n" ";"'
check "browser answers on its debugging port" G 'curl -fs -m 5 http://127.0.0.1:9222/json/version | grep -o "\"Browser\": \"[^\"]*\""'
check "the pairing code page is on screen" G 'curl -fs -m 5 http://127.0.0.1:9222/json | grep -E "\"(url|title)\"" | head -4 | tr -s " " | tr "\n" " "; curl -fs -m 5 http://127.0.0.1:9222/json | grep -qE "setup|pair|127.0.0.1:[0-9]+/"'
check "no desktop session left" G '! pgrep -u "$(id -u pi 2>/dev/null || echo 65534)" -x labwc >/dev/null && echo none'
# The quiet boot (#249), on the stand-in boot files.
check "quiet boot: cmdline.txt is one line, each word once" G 'f=/boot/firmware/cmdline.txt; [ "$(wc -l < $f)" -eq 1 ] || { echo "not one line"; exit 1; }; for w in quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0; do [ "$(tr " " "\n" < $f | grep -cx -- "$w")" -eq 1 ] || { echo "$w"; exit 1; }; done'
check "quiet boot: config.txt has its line once" is 'grep -c "^disable_splash=1\$" /boot/firmware/config.txt' 1
check "quiet boot: first copies kept" G 'test -s /var/backups/hadash-boot/cmdline.txt && test -s /var/backups/hadash-boot/config.txt'
check "quiet boot: splash theme set, wordmark drawn" G 'grep -qx "Theme=homeframe" /etc/plymouth/plymouthd.conf && test -s /usr/share/plymouth/themes/homeframe/wordmark.png'
# The splash handed to the kiosk (#217): the units' order, then what this
# restart did, then what the screen showed.
check "splash: its end waits for the kiosk, and the kiosk does not wait for its end" G 'systemctl show -p After --value plymouth-quit.service | tr " " "\n" | grep -qx hadash-kiosk.service && ! systemctl show -p After --value hadash-kiosk.service | tr " " "\n" | grep -x "plymouth-quit.*"'
check "splash: no two units waiting for each other at this start" G '! journalctl -b --no-pager | grep -iE "ordering cycle|job .* deleted to break"'
check "splash: Plymouth showed it at this start" G 'systemctl show -p ActiveState,Result --value plymouth-start.service | tr "\n" " "; systemctl is-active --quiet plymouth-start.service || [ "$(systemctl show -p Result --value plymouth-start.service)" = success ]'
check "splash: the kiosk's two steps ran clean (let go of the display; ended afterwards)" G 'n=$(systemctl show -p ExecStartPre,ExecStartPost hadash-kiosk.service | grep -c "plymouth.*code=exited ; status=0"); echo "$n of 2"; [ "$n" -eq 2 ]'
check "splash: ended (nothing answers)" G '! plymouth --ping && echo "not running"'
check "splash: its own unit ran after the kiosk had started" G 'k=$(systemctl show -p ExecMainStartTimestampMonotonic --value hadash-kiosk.service); q=$(systemctl show -p ExecMainStartTimestampMonotonic --value plymouth-quit.service); echo "kiosk $k, end of splash $q (microseconds)"; [ "$q" -gt "$k" ]'
# The kiosk's ground before the browser's first page (agent/kiosk/hadash-browser):
# the installer brought swaybg, and under labwc it is running beside the browser.
# How long the ground showed is printed by the report below, not judged: this
# guest's browser can draw as soon as the ground does.
if G 'pgrep -x labwc >/dev/null'; then
  check "ground: the installer brought swaybg" G 'command -v swaybg'
  check "ground: painted by the kiosk under labwc (swaybg runs as the kiosk's user, in its unit)" G 'ps -o user=,cgroup= -C swaybg | grep -m1 hadash-kiosk.service'
else
  check "ground: under cage there is none (swaybg left at once), and the kiosk is up without it" G '! pgrep -x swaybg >/dev/null && systemctl is-active hadash-kiosk'
fi
if [ -s "$WORK/splash/frames.tsv" ]; then
  # The guest's own times, to the microsecond: systemd's stamps count from
  # the same clock as Python's time.monotonic(). "at": the kiosk's compositor
  # was started; "end": the splash's own unit started, which is when the
  # kiosk's last step (the splash ended) had finished.
  stamps=$(G 'python3 -c "
import subprocess, time
base = time.time() - time.monotonic()
def at(unit):
    out = subprocess.run([\"systemctl\", \"show\", \"-p\", \"ExecMainStartTimestampMonotonic\", \"--value\", unit], capture_output=True, text=True).stdout.strip()
    return base + int(out or 0) / 1e6
print(\"%.3f %.3f %.3f\" % (at(\"hadash-kiosk.service\"), at(\"plymouth-quit.service\"), time.time()))"')
  read -r at end guest_now <<<"$stamps"
  off=$(python3 -c "import sys, time; print('%.3f' % (float(sys.argv[1]) - time.time()))" "${guest_now:-0}")
  if python3 "$HERE/splash_watch.py" report --out "$WORK/splash" --compositor-at "${at:-0}" --splash-ended-at "${end:-0}" --clock-offset "$off"; then :; else fails=$((fails + $?)); fi
  echo "-- kiosk journal (this start, first lines)"; G 'journalctl -b -u hadash-kiosk --no-pager -o short-monotonic | head -n 14 | cut -c1-200' | sed 's/^/      /'
  find "$WORK/splash" -name 'change-*' -printf '      %f\n' | sort | head -20
else
  echo "      (the screen was not watched in this run: ONLY=boot2, or no monitor socket)"
fi
# No login prompt between the splash and the kiosk (#255): after this real
# restart the console's getty is masked and not running, the kiosk is up all
# the same (checked above), and another console still takes a getty.
check "quiet boot: no getty on the screen's own console" G 'g=/etc/systemd/system/getty@tty1.service; [ "$(readlink $g)" = /dev/null ] && ! systemctl is-active --quiet getty@tty1.service'
check "quiet boot: another console still gets a login prompt" G 'systemctl start getty@tty2.service && sleep 2 && systemctl is-active --quiet getty@tty2.service; rc=$?; systemctl stop getty@tty2.service; exit $rc'
check "quiet boot: off puts the kernel line, the login prompt and the units' order back, on sets them again" G 'f=/boot/firmware/cmdline.txt; g=/etc/systemd/system/getty@tty1.service; q=/etc/systemd/system/plymouth-quit.service.d/10-homeframe-after-kiosk.conf; k=/etc/systemd/system/hadash-kiosk.service.d/05-homeframe-splash.conf; /usr/local/sbin/hadash-quiet-boot off >/dev/null && [ "$(cat $f)" = "$(cat /var/backups/hadash-boot/cmdline.txt)" ] && ! grep -q disable_splash /boot/firmware/config.txt && [ ! -L $g ] && [ ! -e $q ] && [ ! -e $k ] && ! systemctl show -p After --value plymouth-quit.service | grep -q hadash-kiosk && /usr/local/sbin/hadash-quiet-boot on >/dev/null && grep -qw logo.nologo $f && [ "$(readlink $g)" = /dev/null ] && [ -s $q ] && [ -s $k ] && /usr/local/sbin/hadash-quiet-boot status | grep "splash:"'
echo "-- kiosk journal (errors)"; G 'journalctl -b -u hadash-kiosk -p warning --no-pager | tail -n 8' | sed 's/^/      /'
echo "-- doctor"; G 'command -v hadash-doctor >/dev/null && hadash-doctor 2>&1 | tail -n 25' | sed 's/^/      /'
echo "== $([ "$fails" -eq 0 ] && echo PASS || echo "FAIL ($fails)")"
exit "$fails"
