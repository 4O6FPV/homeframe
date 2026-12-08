#!/bin/sh
# TEST builds only (image/pc/test-vm-live.sh wifi): two simulated Wi-Fi
# radios (mac80211_hwsim) in the stick's system. wlan1 becomes an access
# point with WPA2 and a DHCP server; wlan0 is the PC's "Wi-Fi card", which
# the setup screens then see, join and get an address on, with no real radio
# and no real network. The name and passphrase are made up for the test.
set -eu
SSID="${1:-Homeframe Test Net}"
PSK="${2:-correct-horse-42}"
modprobe mac80211_hwsim radios=2
sleep 2
nmcli device set wlan1 managed no
sleep 2
# Down first: hostapd brings it up itself as an access point.
ip link set wlan1 down
mkdir -p /run/hf-test
cat > /run/hf-test/hostapd.conf <<CONF
interface=wlan1
driver=nl80211
ssid=$SSID
hw_mode=g
channel=6
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=$PSK
CONF
hostapd -B /run/hf-test/hostapd.conf >/run/hf-test/hostapd.log 2>&1
ip addr add 10.99.0.1/24 dev wlan1
dnsmasq --interface=wlan1 --bind-interfaces --dhcp-range=10.99.0.10,10.99.0.50,1h \
  --dhcp-option=3,10.99.0.1 --pid-file=/run/hf-test/dnsmasq.pid --log-facility=/run/hf-test/dnsmasq.log
echo "test Wi-Fi up: $SSID"
