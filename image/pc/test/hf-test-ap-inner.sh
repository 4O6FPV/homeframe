#!/bin/sh
# TEST ONLY: the second half of hf-test-ap.sh, inside /hf-test/root (full ip
# and iw, busybox). $1 = 1: no access point. The access point's network
# namespace is the one of a sleeping process (/run/ap.pid).
export PATH=/bin
busybox setsid busybox unshare -n busybox sh -c 'echo $$ > /run/ap.pid; exec busybox sleep 1000000' &
n=0; while [ ! -s /run/ap.pid ] && [ "$n" -lt 10 ]; do busybox sleep 1; n=$((n + 1)); done
pid=$(busybox cat /run/ap.pid)
iw phy phy0 set netns "$pid" || echo "the radio did not move"
eth=""
for d in /sys/class/net/*; do
  [ "$(busybox cat "$d/address" 2>/dev/null)" = 52:54:00:aa:bb:01 ] && eth=${d##*/}
done
[ -n "$eth" ] && { ip link set "$eth" netns "$pid" || echo "the uplink did not move"; }
[ "$1" = 1 ] && { echo "none (hf.test.noap)"; exit 0; }
busybox nsenter -t "$pid" -n busybox sh -c "
  ip link set lo up
  ip link add br0 type bridge
  [ -n '$eth' ] && ip link set '$eth' up && ip link set '$eth' master br0
  ip link set br0 up
  hostapd -B /etc/hostapd.conf"
busybox sleep 2
echo "up (uplink ${eth:-none}): $(busybox nsenter -t "$pid" -n ip -o link | busybox awk -F': ' '{printf "%s ", $2}')"
