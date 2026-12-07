#!/bin/bash
# Build the boot lab's disk: Raspberry Pi OS Trixie's userland made bootable,
# with a desktop that logs in by itself the way a Pi's does (lightdm,
# autologin into a labwc session), on Debian's kernel. A Pi's own kernel and
# firmware do not boot under QEMU's generic machines; the userland, systemd,
# seatd, lightdm, DRM/KMS (virtio-gpu) and libinput do.
#
#   build-rootfs.sh <work-dir> [amd64|arm64]
#
# amd64 (the default on an x86 host): the same package versions from the same
# archives (archive.raspberrypi.com publishes labwc, wlroots, cage and lightdm
# for amd64 too), run under KVM at full speed. arm64: the Pi's own binaries,
# emulated, ten or more times slower; for what must be the arm64 build.
#
# Needs root (loop mount, chroot), Docker (for the base system), and for arm64
# qemu-user binfmt. About 1.6 GB of a sparse 3 GB file; <work-dir> may be a tmpfs.
set -euo pipefail
WORK=${1:?work dir}
ARCH=${2:-amd64}
DESKTOP_USER=${DESKTOP_USER:-pi}
SIZE=${SIZE:-3000M}
KEYRING=${KEYRING:-raspberrypi-archive-keyring_2025.1+rpt1_all.deb}
mkdir -p "$WORK/mnt"
IMG=$WORK/root-$ARCH.img
MNT=$WORK/mnt

cleanup() {
  for m in dev/pts dev proc sys; do sudo umount -q "$MNT/$m" 2>/dev/null || true; done
  sudo umount -q "$MNT" 2>/dev/null || true
}
trap cleanup EXIT

rm -f "$IMG"; truncate -s "$SIZE" "$IMG"
PATH=$PATH:/usr/sbin:/sbin mkfs.ext4 -q -F -L pilab "$IMG"
sudo mount -o loop "$IMG" "$MNT"
cid=$(docker create --platform "linux/$ARCH" debian:trixie true)
docker export "$cid" | sudo tar -x -C "$MNT"
docker rm "$cid" >/dev/null
# Docker's marker file: with it systemd takes the machine for a container and
# skips what a container does not do (the clock, among others).
sudo rm -f "$MNT/.dockerenv"
for m in proc sys dev dev/pts; do sudo mount --bind "/$m" "$MNT/$m"; done
sudo cp /etc/resolv.conf "$MNT/etc/resolv.conf"
[ -f "$WORK/id.pub" ] || ssh-keygen -q -t ed25519 -N "" -f "$WORK/id"
sudo install -D -m 0600 "$WORK/id.pub" "$MNT/root/.ssh/authorized_keys"

sudo chroot "$MNT" /bin/bash -euo pipefail <<CHROOT
export DEBIAN_FRONTEND=noninteractive
# No services start inside the chroot.
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl >/dev/null
# Raspberry Pi's archive, by its keyring package (the key behind
# raspberrypi.gpg.key is bound with SHA-1, which Trixie's apt refuses).
curl -fsSLo /tmp/k.deb "https://archive.raspberrypi.com/debian/pool/main/r/raspberrypi-archive-keyring/$KEYRING"
dpkg -i /tmp/k.deb >/dev/null && rm /tmp/k.deb
echo "deb [signed-by=/usr/share/keyrings/raspberrypi-archive-keyring.pgp] http://archive.raspberrypi.com/debian/ trixie main" > /etc/apt/sources.list.d/raspi.list
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  systemd-sysv udev dbus dbus-user-session libpam-systemd kmod iproute2 sudo procps \
  systemd-resolved systemd-timesyncd openssh-server python3 python3-venv python3-pip \
  linux-image-$ARCH initramfs-tools \
  labwc cage seatd wlr-randr wlopm wlrctl xwayland \
  lightdm lightdm-gtk-greeter chromium fonts-dejavu-core \
  python3-fusepy fuse3 >/dev/null
rm -f /usr/sbin/policy-rc.d
apt-get clean; rm -rf /var/lib/apt/lists/*

echo pilab > /etc/hostname
echo "127.0.1.1 pilab" >> /etc/hosts
echo "LABEL=pilab / ext4 defaults 0 1" > /etc/fstab
printf '[Match]\nName=en*\n[Network]\nDHCP=yes\n' > /etc/systemd/network/20-lab.network
systemctl enable systemd-networkd systemd-resolved ssh >/dev/null 2>&1
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config

# Raspberry Pi OS's lightdm waits for the DRM devices as systemd units; on a
# Pi a udev rule of its own tags them. Without it lightdm starts 90 s late.
echo 'SUBSYSTEM=="drm", TAG+="systemd"' > /etc/udev/rules.d/90-lab-drm-units.rules

# The desktop a Pi boots into: the display manager logs the desktop user in
# by itself, into a Wayland session run by labwc.
id $DESKTOP_USER >/dev/null 2>&1 || useradd -m -s /bin/bash -G video,input,render,sudo $DESKTOP_USER
echo "$DESKTOP_USER ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/010_lab-nopasswd
mkdir -p /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nautologin-user=$DESKTOP_USER\nautologin-session=labwc\nuser-session=labwc\n' > /etc/lightdm/lightdm.conf.d/10-autologin.conf
systemctl set-default graphical.target >/dev/null
systemctl enable lightdm >/dev/null 2>&1 || true
dpkg-query -W labwc libwlroots-0.20 cage chromium lightdm seatd linux-image-$ARCH
CHROOT

sudo cp "$MNT"/boot/vmlinuz-* "$WORK/vmlinuz-$ARCH"
sudo cp "$MNT"/boot/initrd.img-* "$WORK/initrd-$ARCH"
sudo chown "$(id -u)" "$WORK/vmlinuz-$ARCH" "$WORK/initrd-$ARCH"
sudo df -h "$MNT" | tail -1
echo "built $IMG"
