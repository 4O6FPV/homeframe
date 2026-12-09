#!/usr/bin/env bash
# TEST ONLY (build.sh runs it for HF_TEST_WIFI=1, inside its build container):
# adds a pretend Wi-Fi card and access point to the installer's initrd, so a
# Wi-Fi-only install can be tried in a VM (test-vm.sh). Never in a release.
#
#   /hf-test/modules   mac80211_hwsim (pretend radios) and bridge, from the
#                      ISO's own kernel package (the installer's kernel)
#   /hf-test/root      hostapd, iw, ip and a shell, with their libraries
#   /hf-test/ap.sh     the menu step that starts it all (hf-test-ap.sh)
set -euo pipefail
: "${iso:?}" "${work:?}"
t="$work/initrd/hf-test"
mkdir -p "$t/modules" "$t/root/bin" "$t/root/etc"
DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends \
  hostapd iw iproute2 busybox-static kmod xz-utils >/dev/null

# The kernel modules, in load order, uncompressed.
k=$(xorriso -indev "/cache/$iso" -find /pool -type f -name "linux-image-[0-9]*_amd64.deb" 2>/dev/null | head -1 | tr -d "\047")
[ -n "$k" ] || { echo "no kernel package on the ISO"; exit 1; }
xorriso -osirrox on -indev "/cache/$iso" -extract "$k" "$work/kernel.deb" >/dev/null 2>&1
mkdir "$work/kernel"
dpkg-deb -x "$work/kernel.deb" "$work/kernel"
ver=$(basename "$work"/kernel/usr/lib/modules/*)
depmod -b "$work/kernel/usr" "$ver"
: > "$t/modules/order"
for m in ccm cmac gcm mac80211_hwsim bridge; do
  modprobe -d "$work/kernel/usr" -S "$ver" --show-depends "$m" 2>/dev/null | awk '$1 == "insmod" {print $2}'
done | awk '!seen[$0]++' | while read -r f; do
  b=$(basename "$f" .xz)
  xz -dc "$f" > "$t/modules/$b"
  echo "$b" >> "$t/modules/order"
done
grep -q mac80211_hwsim "$t/modules/order" && grep -q bridge "$t/modules/order"
echo "$ver" > "$t/modules/kernel"

# hostapd, iw, ip: each with the libraries it needs; busybox as the shell.
for b in hostapd iw ip; do
  p=$(command -v "$b")
  cp "$p" "$t/root/bin/$b"
  ldd "$p" | awk '$2 == "=>" {print $3} $1 ~ /^\// {print $1}' | while read -r l; do
    mkdir -p "$t/root$(dirname "$l")"
    cp -L "$l" "$t/root$l"
  done
done
cp /usr/bin/busybox "$t/root/bin/busybox"
ln -s busybox "$t/root/bin/sh"
cp /src/test/hostapd.conf "$t/root/etc/hostapd.conf"
install -m 0755 /src/test/hf-test-ap-inner.sh "$t/root/bin/ap-inner.sh"
install -m 0755 /src/test/hf-test-ap.sh "$t/ap.sh"

# The menu step, before homeframe-net (1750).
cat > "$work/initrd/hf/status.d/homeframe-test-ap" <<'STATUS'
Package: homeframe-test-ap
Status: install ok unpacked
Version: 1
Installer-Menu-Item: 1740
Description: TEST: a pretend Wi-Fi card and access point
STATUS
printf '#!/bin/sh\nexec sh /hf-test/ap.sh\n' > "$work/initrd/var/lib/dpkg/info/homeframe-test-ap.postinst"
chmod 0755 "$work/initrd/var/lib/dpkg/info/homeframe-test-ap.postinst"
cat >> "$work/initrd/hf/hf.templates" <<'TEMPLATE'

Template: debian-installer/homeframe-test-ap/title
Type: text
Description: TEST: pretend Wi-Fi
TEMPLATE
echo "TEST Wi-Fi parts added (kernel $ver)"
