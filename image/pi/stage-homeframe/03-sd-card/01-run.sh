#!/bin/bash -e
# Kind to the SD card, root still writable (the OS updates the admin
# schedules run apt on it):
#   - the journal in RAM (overrides install.sh's persistent one; see the file)
#   - swap in RAM only (zram), never a swap file on the card
#   - /tmp on tmpfs
#   - noatime on the root filesystem (pi-gen's fstab has it; checked)

install -d -m 0755 "${ROOTFS_DIR}/etc/systemd/journald.conf.d" "${ROOTFS_DIR}/etc/rpi/swap.conf.d"
install -m 0644 files/journald-95-homeframe-image.conf \
	"${ROOTFS_DIR}/etc/systemd/journald.conf.d/95-homeframe-image.conf"
install -m 0644 files/swap-95-homeframe-image.conf \
	"${ROOTFS_DIR}/etc/rpi/swap.conf.d/95-homeframe-image.conf"

FSTAB="${ROOTFS_DIR}/etc/fstab"
if ! awk '$2 == "/" && $4 ~ /(^|,)noatime(,|$)/ {ok=1} END {exit !ok}' "$FSTAB"; then
	sed -i -E '/^[^#][^ \t]*[ \t]+\/[ \t]/ s/(ext4[ \t]+)([^ \t]+)/\1\2,noatime/' "$FSTAB"
fi

on_chroot <<'CHROOT'
set -e
# Older bases had dphys-swapfile; it writes a swap file to the card.
if dpkg-query -W -f='${db:Status-Abbrev}' dphys-swapfile 2>/dev/null | grep -q '^ii'; then
	systemctl disable dphys-swapfile || true
	apt-get purge -y dphys-swapfile
fi
# /tmp in RAM. Debian ships tmp.mount; make sure nothing masks it.
for dir in /usr/lib/systemd/system /lib/systemd/system /usr/share/systemd; do
	if [ -f "$dir/tmp.mount" ]; then
		[ "$dir" = /usr/share/systemd ] && cp "$dir/tmp.mount" /etc/systemd/system/tmp.mount
		break
	fi
done
[ -L /etc/systemd/system/tmp.mount ] && [ "$(readlink /etc/systemd/system/tmp.mount)" = /dev/null ] \
	&& rm -f /etc/systemd/system/tmp.mount
systemctl enable tmp.mount 2>/dev/null || true
apt-get clean
CHROOT
rm -rf "${ROOTFS_DIR}/var/lib/apt/lists/"*_Packages* 2>/dev/null || true
