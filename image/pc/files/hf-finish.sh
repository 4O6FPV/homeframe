#!/bin/sh
# finish-install.d/94zz-homeframe (build.sh puts it there): runs after
# netcfg has copied its network setup (55netcfg-copy-config) and the
# installer has copied its logs (94save-logs), before /target is unmounted.
#
# 1. The network is NetworkManager's, for every interface, as on Raspberry Pi
#    OS: the installer's Wi-Fi (if it used one) becomes one root-only keyfile,
#    /etc/network/interfaces keeps only loopback. Wired: NetworkManager's
#    default (DHCP).
# 2. The Wi-Fi passphrase leaves no other copy on the disk: it is emptied in
#    the copied debconf database and redacted from every copied log.
# The passphrase is never printed, and travels only in HF_SECRET.
. /usr/share/debconf/confmodule
. /hf/hf-lib.sh
export LC_ALL=C
T=/target
[ -d "$T/etc" ] || exit 0

db_get netcfg/wireless_essid; essid=$RET
db_get netcfg/wireless_wpa; HF_SECRET=$RET; export HF_SECRET

nm=$T/etc/NetworkManager/system-connections
if [ -x "$T/usr/sbin/NetworkManager" ]; then
  mkdir -p "$nm"; chmod 700 "$nm"
  # netcfg's own Wi-Fi keyfile, if it wrote one: ours replaces it.
  for f in "$nm"/*; do
    [ -f "$f" ] || continue
    grep -q '^type=wifi' "$f" 2>/dev/null && rm -f "$f"
  done
  if [ -n "$essid" ]; then
    hf_nm_wifi "$nm/homeframe-wifi.nmconnection" "$essid"
    logger -t homeframe "Wi-Fi kept for NetworkManager (homeframe-wifi)"
  fi
  hf_loopback_only "$T/etc/network/interfaces"
else
  logger -t homeframe "NetworkManager is not installed; /etc/network/interfaces left as it is"
fi

if [ -n "$HF_SECRET" ]; then
  hf_blank_question "$T/var/log/installer/cdebconf/questions.dat" netcfg/wireless_wpa
  find "$T/var/log/installer" "$T/var/log/homeframe-install.log" "$T/var/cache/debconf" -type f 2>/dev/null |
    while read -r f; do hf_redact "$f"; done
  logger -t homeframe "Wi-Fi passphrase removed from the installer's logs"
fi
unset HF_SECRET
exit 0
