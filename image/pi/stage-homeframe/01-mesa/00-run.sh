#!/bin/bash -e
# Mesa 24.2 or newer, from the Raspberry Pi repository, on every Pi.
#
# On a running Pi 5, install.sh's lib/mesa.sh does this (23.2.1, bookworm's
# first Pi 5 Mesa, left the last frames of every change off the glass). It
# keys on /proc/device-tree/model, and a chroot has no device tree, so the
# image takes the repository's Mesa here instead when it is new enough: it is
# fine on every Pi. Mesa packages only. IPv4: apt hung on IPv6 to
# archive.raspberrypi.com on a wall.

on_chroot <<'CHROOT'
set -e
min=24.2
apt4="apt-get -o Acquire::ForceIPv4=true -o Acquire::Retries=3"
$apt4 update -qq
cand="$(apt-cache policy libgl1-mesa-dri | awk '/Candidate:/ {print $2}')"
if [ -z "$cand" ] || [ "$cand" = "(none)" ] || dpkg --compare-versions "${cand#*:}" lt "$min"; then
	echo "01-mesa: the repository offers Mesa ${cand:-none}, older than $min" >&2
	exit 1
fi
base="libgl1-mesa-dri libegl-mesa0 libgbm1 libglx-mesa0"
apt-cache show mesa-libgallium >/dev/null 2>&1 && base="$base mesa-libgallium"
$apt4 install -y --no-install-recommends $base
# The rest of Mesa only where it is already installed.
extra=""
for p in libglapi-mesa mesa-vulkan-drivers mesa-vdpau-drivers mesa-va-drivers; do
	dpkg-query -W -f='${db:Status-Abbrev}' "$p" 2>/dev/null | grep -q '^ii' && extra="$extra $p"
done
[ -z "$extra" ] || $apt4 install -y --no-install-recommends --only-upgrade $extra
have="$(dpkg-query -W -f='${Version}' libgl1-mesa-dri)"
dpkg --compare-versions "${have#*:}" ge "$min"
echo "01-mesa: Mesa $have"
CHROOT
