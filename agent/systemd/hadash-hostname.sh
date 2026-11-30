#!/bin/sh
# hadash-hostname: an image screen's own name, once, at its first start.
#
# The images are built with the hostname "homeframe" (pi-gen, the PC
# installer). Several screens on one network would all be homeframe.local,
# so the first start renames it homeframe-<last 4 hex of its MAC>, e.g.
# homeframe-3f2a. Only while the name is still exactly "homeframe": a name
# chosen in Raspberry Pi Imager (cloud-init user-data) or by hand stays.
# Whatever happens, the marker means this never runs again.
#
# HADASH_ROOT: a test's fake /sys, /etc and /boot (agent/tests); empty here.
set -eu
R="${HADASH_ROOT:-}"
DEFAULT=homeframe
MARKER="$R/etc/hadash-agent/hostname-set"

# The MAC a name comes from: a real (permanent, globally administered) one.
# Wired before wireless, then by interface name: the same answer every boot.
# USB adapters and virtual interfaces (no device, a bridge, docker) do not count.
mac_suffix() {
  best=""
  for kind in wired wireless; do
    for dev in "$R"/sys/class/net/*; do
      [ -e "$dev/device" ] || continue
      case "$(readlink -f "$dev/device")" in */usb[0-9]*) continue ;; esac
      if [ -e "$dev/wireless" ] || [ -e "$dev/phy80211" ]; then is=wireless; else is=wired; fi
      [ "$is" = "$kind" ] || continue
      t=$(cat "$dev/addr_assign_type" 2>/dev/null || echo 0)
      [ "$t" = 0 ] || continue
      mac=$(tr 'A-F' 'a-f' < "$dev/address" 2>/dev/null || true)
      case "$mac" in
        [0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;;
        *) continue ;;
      esac
      [ "$mac" = 00:00:00:00:00:00 ] && continue
      # Locally administered (randomised, set by software) or multicast: no.
      first=$((0x${mac%%:*}))
      [ $((first & 3)) -eq 0 ] || continue
      best=$(echo "$mac" | tr -d ':' | cut -c9-12)
      break 2
    done
  done
  if [ -z "$best" ]; then
    # No real MAC: the machine id (made at the first start, unique per install).
    best=$(tr -dc '0-9a-f' < "$R/etc/machine-id" 2>/dev/null | cut -c1-4 || true)
  fi
  [ -n "$best" ] || return 1
  echo "$best"
}

# A hostname given to Raspberry Pi Imager arrives in cloud-init's user-data
# (or meta-data) on the boot partition; cloud-init applies it on this boot.
imager_named() {
  for f in "$R"/boot/firmware/user-data "$R"/boot/firmware/meta-data "$R"/boot/user-data "$R"/boot/meta-data; do
    [ -f "$f" ] || continue
    h=$(sed -n 's/^\(hostname\|fqdn\|local-hostname\):[[:space:]]*["'\'']\{0,1\}\([^"'\'' #]*\).*/\2/p' "$f" | head -1)
    if [ -n "$h" ] && [ "${h%%.*}" != "$DEFAULT" ]; then return 0; fi
  done
  return 1
}

main() {
  current=$(tr -d '[:space:]' < "$R/etc/hostname" 2>/dev/null || true)
  mkdir -p "$(dirname "$MARKER")"
  if [ "$current" != "$DEFAULT" ] || imager_named; then
    : > "$MARKER"
    echo "hadash-hostname: keeping ${current:-the hostname} (not the image default)"
    return 0
  fi
  suffix=$(mac_suffix) || { echo "hadash-hostname: no MAC or machine id; keeping $DEFAULT" >&2; return 0; }
  new="$DEFAULT-$suffix"
  echo "$new" > "$R/etc/hostname"
  if grep -q '^127\.0\.1\.1[[:space:]]' "$R/etc/hosts" 2>/dev/null; then
    sed -i "s/^127\.0\.1\.1[[:space:]].*/127.0.1.1\t$new/" "$R/etc/hosts"
  else
    printf '127.0.1.1\t%s\n' "$new" >> "$R/etc/hosts"
  fi
  # The running system too (avahi and DHCP start after this unit).
  if [ -z "$R" ]; then
    hostname "$new" 2>/dev/null || true
  fi
  : > "$MARKER"
  echo "hadash-hostname: this screen is now $new"
}

[ "${HADASH_HOSTNAME_LIB:-0}" = 1 ] || main
