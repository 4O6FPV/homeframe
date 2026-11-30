#!/bin/bash -e
# The first start, made safe for a card anyone can pick up or a USB port
# anyone can reach:
#
#   - cloud-init (Imager's customisation) reads the boot partition only, never
#     a "cidata" USB stick (files/99_zz-homeframe.cfg);
#   - after the first start it finished, Imager's secrets (user-data's password
#     hash, network-config's Wi-Fi password) are emptied and cloud-init is
#     disabled (files/seed-cleanup, once the Wi-Fi is NetworkManager's);
#   - the boot partition is root's alone (fmask/dmask 0077): it held them;
#   - the default user is locked: build.sh sets DISABLE_FIRST_BOOT_USER_RENAME=1,
#     so no console wizard makes a sudo user for whoever has a keyboard, and
#     pi-gen then needs FIRST_USER_PASS (a random one, thrown away here).
#     Imager's user is still made: Raspberry Pi's cloud-init renames this
#     user to it (cloudinit/distros/raspberry_pi_os.py, userconf-pi).

install -d -m 0755 "${ROOTFS_DIR}/etc/cloud/cloud.cfg.d" "${ROOTFS_DIR}/usr/lib/homeframe-image"
install -m 0644 files/99_zz-homeframe.cfg "${ROOTFS_DIR}/etc/cloud/cloud.cfg.d/99_zz-homeframe.cfg"
install -m 0755 files/seed-cleanup "${ROOTFS_DIR}/usr/lib/homeframe-image/seed-cleanup"
install -m 0644 files/homeframe-seed-cleanup.service "${ROOTFS_DIR}/etc/systemd/system/homeframe-seed-cleanup.service"

FSTAB="${ROOTFS_DIR}/etc/fstab"
awk '$2 == "/boot/firmware" && $4 !~ /(^|,)fmask=/ {$4 = $4 ",fmask=0077,dmask=0077"} {print}' "$FSTAB" > "$FSTAB.new"
mv "$FSTAB.new" "$FSTAB"
chmod 0644 "$FSTAB"

on_chroot <<CHROOT
set -e
systemctl enable homeframe-seed-cleanup.service
usermod -p '!' "${FIRST_USER_NAME}"
CHROOT
