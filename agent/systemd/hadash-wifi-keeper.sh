#!/bin/sh
# Keeps a wall on its Wi-Fi. Run every minute by hadash-wifi-keeper.timer, as root.
#
# 2026-10-29 04:37, the desk: the access point dropped it, the next 4-way
# handshake failed once ("pre-shared key may be incorrect" — it was not), and
# NetworkManager asked for a new key. A kiosk has no one to type one, so NM
# marked the profile failed ("no-secrets") and never tried it again: the desk
# sat offline until a hand reboot at 07:20. NM has no setting that retries a
# no-secrets failure, so this does: a Wi-Fi device left "disconnected" is asked
# to connect again. If that keeps failing for 5 minutes the radio itself is
# reset (the desk's earlier 4-24 h outages were a Pi 3 Wi-Fi driver wedge).
command -v nmcli >/dev/null 2>&1 || exit 0
# A wired wall needs none of this.
nmcli -t -f TYPE,STATE device | grep -q '^ethernet:connected' && exit 0
STATE=/run/hadash-wifi-keeper
# One connected Wi-Fi radio is enough. 2026-12-11, the desk again: a USB
# adapter carried the link and the onboard radio sat idle on purpose, so every
# five minutes this reset *every* radio ("nmcli radio wifi" is all of them) and
# dropped the working one. A second radio is only asked about when none is up.
if nmcli -t -f TYPE,STATE device | grep -q '^wifi:connected'; then
  rm -f "$STATE".* 2>/dev/null
  exit 0
fi
# Every radio reset, as a running total since install, for the screen's
# health in the admin (#134): the agent reads this file (agent restarts.py)
# and reports it. Root's own directory (the unit's StateDirectory, 0755), so
# root never writes into a directory somebody else could plant a link in.
RESETS_DIR=/var/lib/hadash-wifi
count_reset() {
  mkdir -p "$RESETS_DIR" || return 0
  n=$(cat "$RESETS_DIR/resets" 2>/dev/null || echo 0)
  case "$n" in ''|*[!0-9]*) n=0 ;; esac
  echo $(( n + 1 )) > "$RESETS_DIR/resets.tmp" && mv -f "$RESETS_DIR/resets.tmp" "$RESETS_DIR/resets"
  chmod 0644 "$RESETS_DIR/resets" 2>/dev/null || true
}
nmcli -t -f DEVICE,TYPE,STATE device | while IFS=: read -r dev type state; do
  [ "$type" = wifi ] || continue
  case "$state" in
    connected) rm -f "$STATE.$dev"; continue ;;
    connecting*) continue ;;   # NM is working on it
  esac
  misses=$(( $(cat "$STATE.$dev" 2>/dev/null || echo 0) + 1 ))
  echo "$misses" > "$STATE.$dev"
  if [ "$misses" -ge 5 ] && [ $(( misses % 5 )) -eq 0 ]; then
    logger -t hadash-wifi "$dev $state for $misses min: resetting the radio"
    nmcli radio wifi off; sleep 3; nmcli radio wifi on; sleep 5
    count_reset
  fi
  logger -t hadash-wifi "$dev $state: asking NetworkManager to connect"
  nmcli device connect "$dev" >/dev/null 2>&1 || true
done
