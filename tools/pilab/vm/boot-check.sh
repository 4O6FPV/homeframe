#!/bin/bash
# The installer on a Pi that boots into a desktop, end to end (#189):
#
#   1. boot the lab disk: the display manager logs the desktop user in;
#   2. run the admin's one line (--pair) against the lab server;
#   3. restart once;
#   4. assert: the display manager is off, seatd is running, the kiosk unit is
#      active and was never restarted, and the pairing code page is on the
#      browser (read over its debugging port).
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
grep -E '^==> |desktop|restart|reboot' "$WORK/install.log" | head -40 | sed 's/^/      /'
asked=$(grep -ciE 'restart|reboot' "$WORK/install.log")
check "the installer says a restart is needed" test "$asked" -gt 0

echo "== restart (the one the installer asks for)"
G 'systemctl reboot' 2>/dev/null; sleep 30
wait_ssh 900 || { echo "FAIL  the guest never came back"; exit 1; }
G 'for i in $(seq 90); do curl -fs -m 3 http://127.0.0.1:9222/json/version >/dev/null 2>&1 && break; sleep 5; done; sleep 20'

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
echo "-- kiosk journal (errors)"; G 'journalctl -b -u hadash-kiosk -p warning --no-pager | tail -n 8' | sed 's/^/      /'
echo "-- doctor"; G 'command -v hadash-doctor >/dev/null && hadash-doctor 2>&1 | tail -n 25' | sed 's/^/      /'
echo "== $([ "$fails" -eq 0 ] && echo PASS || echo "FAIL ($fails)")"
exit "$fails"
