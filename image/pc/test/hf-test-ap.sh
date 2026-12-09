#!/bin/sh
# TEST ONLY: the installer menu step "homeframe-test-ap" of a HF_TEST_WIFI
# build (build-wifi.sh), just before homeframe-net. In the installer:
#
# - two pretend radios (mac80211_hwsim): one stays as the PC's "Wi-Fi card"
#   (wlan1), the other becomes an access point (hostapd, hostapd.conf);
# - the access point and the VM's connected network card (the one with the
#   MAC 52:54:00:aa:bb:01) move to a network namespace of their own and are
#   bridged there, so the installer itself is left with no wired link and
#   the Wi-Fi leads to the internet (QEMU's user network, its DHCP).
#
# On the kernel command line (HF_EXTRA):
#   hf.test.mlo=1     the radios are Wi-Fi 7 (MLO) ones: the kernel's old
#                     wireless extensions do not answer for them (issue 226)
#   hf.test.netcfg=1  skip Homeframe's network step: Debian's netcfg alone,
#                     to see what it does with such a card
#   hf.test.noap=1    radios but no access point (nothing to find)
# The installer's log also goes to the serial port (test-vm.sh keeps it).
M=/hf-test/modules
R=/hf-test/root
log() { logger -t homeframe-test "$*"; }
(tail -f /var/log/syslog > /dev/ttyS0 2>/dev/null </dev/null 3>&- 4>&- 5>&- 6>&- &)

[ "$(uname -r)" = "$(cat $M/kernel)" ] || log "kernel $(uname -r) is not the modules' $(cat $M/kernel)"
opts="radios=2"
grep -q 'hf\.test\.mlo=1' /proc/cmdline && opts="$opts mlo=1"
while read -r m; do
  case "$m" in
    mac80211_hwsim.ko) insmod "$M/$m" $opts 2>>/tmp/hf-test.log ;;
    *) insmod "$M/$m" 2>>/tmp/hf-test.log ;;
  esac
done < $M/order
n=0; while [ ! -d /sys/class/net/wlan1 ] && [ "$n" -lt 10 ]; do sleep 1; n=$((n + 1)); done
[ -d /sys/class/net/wlan1 ] || log "no pretend radios: $(tail -3 /tmp/hf-test.log)"

if grep -q 'hf\.test\.netcfg=1' /proc/cmdline; then
  printf '#!/bin/sh\nexit 0\n' > /var/lib/dpkg/info/homeframe-net.postinst
  log "homeframe-net skipped: netcfg alone"
fi

for d in proc sys dev run tmp; do mkdir -p "$R/$d"; done
mount -t proc proc "$R/proc"
mount -t sysfs sys "$R/sys"
mount -o bind /dev "$R/dev"
mount -t tmpfs tmpfs "$R/run"
noap=0; grep -q 'hf\.test\.noap=1' /proc/cmdline && noap=1
chroot "$R" /bin/sh /bin/ap-inner.sh "$noap" >>/tmp/hf-test.log 2>&1 </dev/null 3>&- 4>&- 5>&- 6>&-
while read -r line; do log "$line"; done < /tmp/hf-test.log
exit 0
