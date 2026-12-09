#!/usr/bin/env bash
# A whole Wi-Fi-only install in the VM, by itself, then a look at the disk it
# made. Needs an ISO with the pretend access point (never a release):
#
#   HF_TEST_WIFI=1 HF_EXTRA="homeframe/erase=true" NAME=homeframe-pc-amd64-text-TEST-wifi.iso image/pc/build.sh
#   image/pc/test-wifi.sh [out/homeframe-pc-amd64-text-TEST-wifi.iso]      # the whole install
#   image/pc/test-wifi.sh check                                       # only look at out/vm/disk.qcow2
#
# The installer has two network cards with no cable and a Wi-Fi card
# (test-vm.sh, HF_VM_NET=wifi; test/hf-test-ap.sh). HF_WIFI_CASE is the road:
#   listed  (default) picks "Test Net, 5G" from the list, types a wrong
#           password, is told so, types the right one
#   open    picks "Test Open": no password is asked
#   hidden  chooses "Type the name of a hidden network", types "Test Hidden"
#           and its password
#   hidden3 the same with "Test Hidden 3", which takes WPA3 only: the keyfile
#           must say so (key-mgmt=sae)
# and lets the install finish over Wi-Fi. Then, on the installed disk:
# NetworkManager's keyfile is root's alone and names that network and its
# password, and the password is nowhere else on the whole disk.
# Screenshots of each step: out/vm/wifi-CASE-*.png. About 10 minutes.
# Niced, CI_CPUS cores (test-vm.sh); not for the CI runner.
set -euo pipefail
cd "$(dirname "$0")"
VM="$PWD/out/vm"
CASE="${HF_WIFI_CASE:-listed}"
WRONG='wrong pass 999'
case "$CASE" in
  listed) SSID='Test Net, 5G'; PASS='test pass 12345' ;;
  open) SSID='Test Open'; PASS='' ;;
  hidden) SSID='Test Hidden'; PASS='hidden pass 123' ;;
  hidden3) SSID='Test Hidden 3'; PASS='hidden three 123' ;;
  *) echo "HF_WIFI_CASE: listed, open, hidden or hidden3" >&2; exit 2 ;;
esac
# What NetworkManager's keyfile must call the network's security.
KEYMGMT=wpa-psk; [[ "$CASE" == hidden3 ]] && KEYMGMT=sae
log="$VM/serial-install.log"
shot() { ./test-vm.sh shot "wifi-$CASE-$1" >/dev/null; }
# asked QUESTION N: wait until the installer has asked it N times.
asked() {
  for _ in $(seq 1 150); do
    [[ "$(grep -c -E "homeframe-net: asking $1"$'\r?$' "$log" 2>/dev/null)" -ge "$2" ]] && { sleep 3; return 0; }
    sleep 2
  done
  echo "FAIL: the installer never asked $1 (time $2)" >&2; shot fail; exit 1
}

if [[ "${1:-}" != check ]]; then
  HF_VM_NET=wifi ./test-vm.sh install "${1:-out/homeframe-pc-amd64-text-TEST-wifi.iso}"
  asked homeframe/wifi_pick 1; shot 1-list
  case "$CASE" in
    listed)
      ./test-vm.sh key ret                       # the first on the list
      asked homeframe/wifi_pass 1; shot 2-password
      ./test-vm.sh type "$WRONG"; ./test-vm.sh key ret
      asked homeframe/wifi_wrongpass 1; shot 3-wrong-password
      ./test-vm.sh key ret                       # "Type the password again"
      asked homeframe/wifi_pass 2
      ./test-vm.sh type "$PASS"; ./test-vm.sh key ret ;;
    open)
      ./test-vm.sh key down ret ;;               # the second: "Test Open (no password)"
    hidden | hidden3)
      ./test-vm.sh key end up ret                # "Type the name of a hidden network"
      asked homeframe/wifi_name 1; shot 2-name
      ./test-vm.sh type "$SSID"; ./test-vm.sh key ret
      asked homeframe/wifi_pass_hidden 1; shot 3-password
      ./test-vm.sh type "$PASS"; ./test-vm.sh key ret ;;
  esac
  ./test-vm.sh wait 'homeframe-net: Wi-Fi is up on wlan1' 120
  grep -q 'udhcpc: Got IP' "$log" || { echo "FAIL: no address over Wi-Fi" >&2; exit 1; }
  if grep -q 'homeframe-net: link on' "$log"; then echo "FAIL: the installer saw a wired link" >&2; exit 1; fi
  if [[ "$CASE" == open ]] && grep -q 'asking homeframe/wifi_pass' "$log"; then
    echo "FAIL: a password was asked for an open network" >&2; exit 1
  fi
  echo "joined \"$SSID\" over Wi-Fi; installing (the VM stops when the installer restarts)"
  for _ in $(seq 1 240); do
    [[ "$(docker inspect -f '{{.State.Running}}' homeframe-test-vm 2>/dev/null)" == true ]] || break
    sleep 10
  done
  if [[ "$(docker inspect -f '{{.State.Running}}' homeframe-test-vm 2>/dev/null)" == true ]]; then
    echo "FAIL: the install did not finish in 40 minutes" >&2; shot fail; exit 1
  fi
  if [[ "$CASE" == hidden* ]] && ! grep -q "homeframe-net: the hidden network is kept as ${KEYMGMT#wpa-}" "$log"; then
    echo "FAIL: the hidden network was not kept as ${KEYMGMT#wpa-}" >&2; exit 1
  fi
  grep -q "homeframe: Wi-Fi kept for NetworkManager" "$log" || { echo "FAIL: the finish step did not keep the Wi-Fi" >&2; exit 1; }
fi

# The installed disk, read without starting it.
docker run --rm --cpus="${CI_CPUS:-3}" --cpu-shares=512 -e SSID="$SSID" -e PASS="$PASS" -e WRONG="$WRONG" -e KEYMGMT="$KEYMGMT" \
  -v "$VM:/vm" debian:trixie bash -euo pipefail -c '
    apt-get -o Acquire::ForceIPv4=true update -qq
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends qemu-utils e2fsprogs fdisk >/dev/null 2>&1
    trap "rm -f /tmp/disk.raw" EXIT
    nice -n 10 qemu-img convert -O raw /vm/disk.qcow2 /tmp/disk.raw
    start=$(sfdisk -l -o Start,Type /tmp/disk.raw | awk "/Linux filesystem/ {print \$1; exit}")
    fs="/tmp/disk.raw?offset=$((start * 512))"
    f=/etc/NetworkManager/system-connections/homeframe-wifi.nmconnection
    key=$(debugfs -R "cat $f" "$fs" 2>/dev/null)
    st=$(debugfs -R "stat $f" "$fs" 2>/dev/null)
    mode="$(echo "$st" | sed -n "s/.*Mode: *\([0-9]*\).*/\1/p" | head -1) $(echo "$st" | sed -n "s/^User: *\([0-9]*\) *Group: *\([0-9]*\).*/\1 \2/p" | head -1)"
    want=$(printf "%s" "$SSID" | od -An -tu1 | tr -s " \n" ";" | sed "s/^;//")
    esc=$(printf "%s" "$PASS" | sed "s/ /\\\\s/g")
    fail=0
    say() { echo "$1: $2"; [ "$1" = ok ] || fail=1; }
    [ "$mode" = "0600 0 0" ] && say ok "the keyfile is root-only (0600 root:root)" || say FAIL "the keyfile mode and owner: $mode"
    echo "$key" | grep -qxF "ssid=$want" && say ok "the keyfile names \"$SSID\"" || say FAIL "the keyfile ssid"
    if [ -z "$PASS" ]; then
      echo "$key" | grep -q "wifi-security\|psk" && say FAIL "an open network with a security section" || say ok "the keyfile has no password (an open network)"
    else
      echo "$key" | grep -qxF "psk=$esc" && echo "$key" | grep -qx "key-mgmt=$KEYMGMT" && say ok "the keyfile has its password ($KEYMGMT)" || say FAIL "the keyfile password"
    fi
    others=$(ls_out=$(debugfs -R "ls -l /etc/NetworkManager/system-connections" "$fs" 2>/dev/null); echo "$ls_out" | grep -c "nmconnection")
    [ "$others" = 1 ] && say ok "one connection file" || say FAIL "$others connection files"
    debugfs -R "cat /etc/network/interfaces" "$fs" 2>/dev/null | grep -v "^#" | grep -q "wlan\|wpa" && say FAIL "/etc/network/interfaces has Wi-Fi" || say ok "/etc/network/interfaces has no Wi-Fi"
    # The whole disk, free blocks and swap too: the password as typed, as the keyfile writes it, and the wrong one.
    if [ -n "$PASS" ]; then
      n_plain=$(grep -a -o -F -e "$PASS" /tmp/disk.raw | wc -l || true)
      n_esc=$(grep -a -o -F -e "$esc" /tmp/disk.raw | wc -l || true)
      [ "$n_plain" = 0 ] && say ok "the password as typed: nowhere on the disk" || say FAIL "the password as typed: $n_plain place(s) on the disk"
      [ "$n_esc" = 1 ] && say ok "the password as the keyfile writes it: once on the disk" || say FAIL "the keyfile form of the password: $n_esc place(s)"
    fi
    n_wrong=$(grep -a -o -F -e "$WRONG" /tmp/disk.raw | wc -l || true)
    [ "$n_wrong" = 0 ] && say ok "the wrong password: nowhere on the disk" || say FAIL "the wrong password: $n_wrong place(s)"
    [ "$fail" = 0 ] && echo "WIFI-INSTALL-OK" || { echo "WIFI-INSTALL-FAILED"; exit 1; }
  '
