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
#
# And shorter (#257), by leaving out what does not have to happen then:
#
#   - the card is not trimmed in the middle of the first start
#     (files/fstrim-10-homeframe-first-boot.conf);
#   - systemd's "after an update" jobs do not run again for what this build
#     has just done (the stamps at the end of this file).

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

install -d -m 0755 "${ROOTFS_DIR}/etc/systemd/system/fstrim.service.d"
install -m 0644 files/fstrim-10-homeframe-first-boot.conf \
	"${ROOTFS_DIR}/etc/systemd/system/fstrim.service.d/10-homeframe-first-boot.conf"

# systemd runs its "after an update" jobs when /usr is newer than the stamps
# /etc/.updated and /var/.updated (ConditionNeedsUpdate=), and a new image has
# no stamps: at the first start ldconfig rebuilds the library cache,
# systemd-sysusers and the journal's catalog run again, all before
# sysinit.target, which everything else waits for. The packages' own scripts
# did that work in this build (pi-gen's later export stage installs with dpkg
# too, which keeps the cache right), so the stamps say so, the way
# systemd-update-done writes them. Checked first: no cache or no catalog, no
# stamp. A stamp older than /usr only means the jobs run as they did before.
on_chroot <<'CHROOT'
set -e
systemd-sysusers
test -s /etc/ld.so.cache
test -s /var/lib/systemd/catalog/database
ls /usr/lib/udev/hwdb.bin >/dev/null
CHROOT
usr_ns="$(stat -c %.9Y "${ROOTFS_DIR}/usr" | tr -d .)"
for dir in etc var; do
	printf '# Written by the Homeframe image build, as systemd-update-done writes it.\nTIMESTAMP_NSEC=%s\n' \
		"$usr_ns" > "${ROOTFS_DIR}/${dir}/.updated"
	chmod 0644 "${ROOTFS_DIR}/${dir}/.updated"
done
