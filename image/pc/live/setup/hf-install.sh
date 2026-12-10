#!/bin/bash
# Install Homeframe on one disk, from the stick itself: no network, no
# downloads. Started by hf_setup.py, as root, once the person has confirmed
# the disk by name.
#
#   hf-install.sh /dev/nvme0n1
#
# The disk is erased. It gets a GPT with a BIOS boot partition (legacy boot),
# an EFI system partition and one ext4 root; the stick's system is copied to
# it file by file; then it is made this PC's own: fstab by UUID, a new
# machine-id (and SSH host keys, where there is an SSH server), GRUB for UEFI
# (with the removable path, which some mini PCs' firmware starts when it has
# forgotten its boot entry) and for legacy BIOS. The Wi-Fi joined during
# setup is carried over as one root-only NetworkManager keyfile
# ($HF_WIFI_KEYFILE); the passphrase is never printed here. The keyboard
# layout and the language chosen on the first screen come along too
# ($HF_KEYBOARD_LAYOUT, $HF_KEYBOARD_VARIANT, $HF_LANGUAGE; hf_locale.py).
#
# Lines for the setup screen: "@step NAME" and "@pct N" (a real percentage:
# the copy is measured in bytes written). Everything else is the log.
#
# HF_SOURCE: the system to copy (the stick's, read-only). HF_SIZE_KB: its
# size. HF_TARGET: where the disk is mounted meanwhile.
set -euo pipefail
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
DISK="${1:?the disk to install on, e.g. /dev/nvme0n1}"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${HF_SOURCE:-/run/live/rootfs/filesystem.squashfs}"
T="${HF_TARGET:-/run/homeframe-setup/target}"
LOG="${HF_LOG:-/run/homeframe-setup/install.log}"
STEP=start
METER=""
# The progress meter is a background job. Never signal pid 0: that is this whole
# process group, the setup program included.
stop_meter() {
  if [[ -n "$METER" ]]; then kill "$METER" 2>/dev/null || true; wait "$METER" 2>/dev/null || true; fi
  METER=""
}

step() { STEP="$1"; echo "@step $1"; test_fail "$1"; }
pct() { echo "@pct $1"; }
# TEST builds only: fail at a named step, to see the "install failed" screen.
test_fail() {
  [[ -f "$HERE/TEST" && -f /run/homeframe-setup/test-fail-at ]] || return 0
  if [[ "$(cat /run/homeframe-setup/test-fail-at)" == "$1" ]]; then
    echo "test: failing at $1 on purpose"; return 1
  fi
}
unmount_target() {
  local m
  for m in "$T/sys/firmware/efi/efivars" "$T/sys" "$T/proc" "$T/dev/pts" "$T/dev" "$T/run" "$T/boot/efi" "$T"; do
    mountpoint -q "$m" 2>/dev/null && umount -l "$m" 2>/dev/null
  done
  return 0
}
# Whatever stops it (a failed command anywhere, a signal): say where, keep the
# log on the disk when there is a system there to hold it, let go of the disk.
on_exit() {
  local code=$?
  trap - EXIT
  stop_meter
  [[ "$code" -eq 0 ]] && return 0
  echo "@failed $STEP"
  echo "The install stopped at: $STEP (exit $code)"
  if mountpoint -q "$T" 2>/dev/null && [[ -d "$T/var/log" && -f "$LOG" ]]; then
    cp "$LOG" "$T/var/log/homeframe-install.log" 2>/dev/null && chmod 640 "$T/var/log/homeframe-install.log"
  fi
  # A half-made system keeps no Wi-Fi passphrase: overwritten where it lies,
  # so the next try (which formats the disk again) leaves no stale copy.
  if [[ -f "$T/etc/NetworkManager/system-connections/homeframe-wifi.nmconnection" ]] && mountpoint -q "$T" 2>/dev/null; then
    shred -u "$T/etc/NetworkManager/system-connections/homeframe-wifi.nmconnection" 2>/dev/null || true
  fi
  sync || true
  unmount_target
  exit 1
}
trap on_exit EXIT

# --- check ---------------------------------------------------------------------
step check
pct 0
[[ -b "$DISK" ]] || { echo "$DISK is not a disk"; false; }
NAME="$(basename "$DISK")"
# Only a disk the rules allow (internal, 8 GB, not USB, not this stick, not in
# a RAID or LVM set): asked again here, whatever started this script.
python3 "$HERE/hf_disks.py" check "$NAME" || { echo "$DISK is not a disk Homeframe may erase"; false; }
[[ -d "$SRC/usr" && -d "$SRC/etc" ]] || { echo "the stick's system is not at $SRC"; false; }
SIZE_KB="${HF_SIZE_KB:-$(cat /run/live/medium/live/filesystem.size 2>/dev/null || du -sk "$SRC" | cut -f1)}"
case "$NAME" in *[0-9]) P="${DISK}p" ;; *) P="$DISK" ;; esac
echo "installing on $DISK ($(($(cat "/sys/block/$NAME/size") / 2097152)) GB); $((SIZE_KB / 1024)) MB to copy"
unmount_target
mkdir -p "$T"

# --- partition and format --------------------------------------------------------
step partition
swapoff -a 2>/dev/null || true
for part in "$P"?*; do [[ -b "$part" ]] && wipefs -a -q "$part" 2>/dev/null || true; done
wipefs -a -q "$DISK"
# An SSD forgets everything that was on it (TRIM); a disk that cannot is
# formatted over as it is.
blkdiscard -f "$DISK" 2>/dev/null || true
sfdisk --quiet --wipe always --wipe-partitions always "$DISK" <<'EOF'
label: gpt
size=1MiB, type=21686148-6449-6E6F-744E-656564454649, name="bios"
size=512MiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="EFI"
type=4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709, name="homeframe"
EOF
udevadm settle --timeout=20 || true
for _ in $(seq 1 20); do [[ -b "${P}3" ]] && break; sleep 0.5; done
[[ -b "${P}2" && -b "${P}3" ]] || { echo "the new partitions did not appear"; false; }
pct 2
step format
mkfs.vfat -F 32 -n EFI "${P}2" >/dev/null
mkfs.ext4 -q -F -L homeframe "${P}3"
mount -o noatime "${P}3" "$T"
mkdir -p "$T/boot/efi"
mount -o umask=0077 "${P}2" "$T/boot/efi"
pct 4

# --- copy ----------------------------------------------------------------------
step copy
BASE_KB="$(df -k --output=used "$T" | tail -1 | tr -d ' ')"
(
  # 4 to 84 percent: bytes on the disk so far against the system's size.
  while sleep 1; do
    used="$(df -k --output=used "$T" 2>/dev/null | tail -1 | tr -d ' ')" || continue
    p=$((4 + (used - BASE_KB) * 80 / SIZE_KB))
    [[ "$p" -gt 84 ]] && p=84
    echo "@pct $p"
  done
) &
METER=$!
# Extended attributes (file capabilities) when the stick's system has any.
XA=()
if python3 -c 'import os, sys; os.listxattr(sys.argv[1])' "$SRC" 2>/dev/null; then
  XA=(--xattrs "--xattrs-include=*" --acls)
fi
tar -C "$SRC" "${XA[@]}" --numeric-owner -cf - . | tar -C "$T" "${XA[@]}" --numeric-owner -xpf -
sync
stop_meter
pct 85

# --- this PC's own system ----------------------------------------------------------
step configure
ROOT_UUID="$(blkid -s UUID -o value "${P}3")"
EFI_UUID="$(blkid -s UUID -o value "${P}2")"
[[ -n "$ROOT_UUID" && -n "$EFI_UUID" ]]
cat > "$T/etc/fstab" <<EOF
# Homeframe: written by the setup. SSD-friendly: noatime, weekly TRIM (fstrim.timer).
UUID=$ROOT_UUID /         ext4 noatime,errors=remount-ro 0 1
UUID=$EFI_UUID  /boot/efi vfat umask=0077 0 1
EOF
# Its own identity: nothing of the stick's, nothing shared with another PC.
tr -d '-' < /proc/sys/kernel/random/uuid > "$T/etc/machine-id"
chmod 444 "$T/etc/machine-id"
rm -f "$T/var/lib/dbus/machine-id" "$T/var/lib/systemd/random-seed" "$T/var/lib/systemd/credential.secret"
if [[ -x "$T/usr/sbin/sshd" ]]; then
  rm -f "$T"/etc/ssh/ssh_host_*
  chroot "$T" ssh-keygen -A >/dev/null
fi
# The image's name; the first start makes it homeframe-<4 hex of the MAC>
# (agent/systemd/hadash-hostname.sh).
echo homeframe > "$T/etc/hostname"
# The setup program is the stick's: not on the installed screen.
rm -rf "$T/usr/lib/homeframe-setup" "$T/usr/lib/systemd/system/homeframe-setup.service" \
  "$T/usr/lib/systemd/system/homeframe-setup-kiosk.service" \
  "$T/usr/lib/systemd/system-generators/homeframe-setup-generator" \
  "$T/etc/systemd/system/serial-getty@ttyS0.service.d/test-autologin.conf"
# The Wi-Fi joined during setup: one keyfile, root's, 0600. No other copy.
install -d -m 700 -o root -g root "$T/etc/NetworkManager/system-connections"
if [[ -n "${HF_WIFI_KEYFILE:-}" && -f "$HF_WIFI_KEYFILE" ]]; then
  install -m 600 -o root -g root "$HF_WIFI_KEYFILE" "$T/etc/NetworkManager/system-connections/homeframe-wifi.nmconnection"
  echo "Wi-Fi kept for NetworkManager (homeframe-wifi)"
fi
# The keyboard and the language chosen on the first screen (hf_locale.py),
# checked again here. The kiosk gets them as its environment (labwc and cage
# read XKB_DEFAULT_*; the browser prefers LANGUAGE where it has that
# language), in a drop-in of its own beside the agent's. US English with a US
# keyboard is the image as it is: nothing is written.
KB="${HF_KEYBOARD_LAYOUT:-us}"; KV="${HF_KEYBOARD_VARIANT:-}"; UI_LANG="${HF_LANGUAGE:-en}"
[[ "$KB" =~ ^[a-z]{2,8}$ ]] || { KB=us; KV=""; }
[[ "$KV" =~ ^[a-z0-9_-]{0,16}$ ]] || KV=""
[[ "$UI_LANG" =~ ^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$ ]] || UI_LANG=en
KEYBOARD_SET=0; [[ "$KB" == us && -z "$KV" ]] || KEYBOARD_SET=1
LANGUAGE_SET=0; [[ "$UI_LANG" == en || "$UI_LANG" == en-US ]] || LANGUAGE_SET=1
if [[ "$KEYBOARD_SET" -eq 1 || "$LANGUAGE_SET" -eq 1 ]]; then
  DROPIN="$T/etc/systemd/system/hadash-kiosk.service.d/30-homeframe-setup.conf"
  install -d -m 755 "$(dirname "$DROPIN")"
  {
    echo "# Homeframe setup: the keyboard layout and language chosen on the setup stick."
    echo "[Service]"
    if [[ "$KEYBOARD_SET" -eq 1 ]]; then
      echo "Environment=XKB_DEFAULT_LAYOUT=$KB"
      echo "Environment=XKB_DEFAULT_VARIANT=$KV"
    fi
    [[ "$LANGUAGE_SET" -eq 0 ]] || echo "Environment=LANGUAGE=${UI_LANG//-/_}"
  } > "$DROPIN"
  chmod 644 "$DROPIN"
  echo "keyboard: $KB${KV:+ ($KV)}; language: $UI_LANG"
fi
if [[ "$KEYBOARD_SET" -eq 1 ]]; then
  # The console's keyboard (keyboard(5)); its keymap is made further down,
  # once the new system can run its own tools.
  printf '%s\n' "# KEYBOARD CONFIGURATION FILE (keyboard(5)). Homeframe: chosen during setup." \
    'XKBMODEL="pc105"' "XKBLAYOUT=\"$KB\"" "XKBVARIANT=\"$KV\"" 'XKBOPTIONS=""' 'BACKSPACE="guess"' \
    > "$T/etc/default/keyboard"
fi
# A server named on the stick's command line (homeframe.server=URL): used
# instead of looking on the network. For a test machine or an unusual network;
# the key is still pinned at adoption, after the code and its check.
server="$(sed -n 's/.*homeframe\.server=\([^ ]*\).*/\1/p' /proc/cmdline)"
case "$server" in *[!A-Za-z0-9.:/_~-]*) server="" ;; esac
case "$server" in
  http://*|https://*)
    printf '{"url": "%s"}\n' "$server" > "$T/etc/hadash-agent/server-hint.json"
    chmod 0644 "$T/etc/hadash-agent/server-hint.json" ;;
esac
pct 88

# --- boot loader -------------------------------------------------------------------
step bootloader
mount --bind /dev "$T/dev"; mount --bind /dev/pts "$T/dev/pts"
mount -t proc proc "$T/proc"; mount -t sysfs sysfs "$T/sys"
mount -t tmpfs tmpfs "$T/run"
UEFI=0
if [[ -d /sys/firmware/efi ]]; then
  UEFI=1
  mount -t efivarfs efivarfs "$T/sys/firmware/efi/efivars" 2>/dev/null || true
fi
if [[ "$KEYBOARD_SET" -eq 1 ]]; then
  # The console (tty2) types in the chosen layout: its keymap is made now and
  # loaded at each start. Only the keymap: the console's font and the splash
  # are left alone (console-setup.service stays off). A PC where this fails
  # keeps the US layout at the console and installs all the same.
  if chroot "$T" setupcon --save-only 2>&1; then
    if [[ "$(readlink "$T/etc/systemd/system/keyboard-setup.service" 2>/dev/null)" == /dev/null ]]; then
      rm -f "$T/etc/systemd/system/keyboard-setup.service"
    fi
  else
    echo "the console keeps the US keyboard layout (its keymap could not be made)"
  fi
fi
# Later GRUB updates keep the removable path too.
echo "grub-efi-amd64 grub2/force_efi_extra_removable boolean true" | chroot "$T" debconf-set-selections
nvram=(); [[ "$UEFI" -eq 1 ]] || nvram=(--no-nvram)
chroot "$T" grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=debian \
  --uefi-secure-boot --force-extra-removable --recheck "${nvram[@]}" 2>&1 || {
    # A firmware that refuses a new boot entry still starts the removable path.
    echo "retrying without a firmware boot entry"
    chroot "$T" grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=debian \
      --uefi-secure-boot --force-extra-removable --recheck --no-nvram 2>&1
  }
[[ -f "$T/boot/efi/EFI/BOOT/BOOTX64.EFI" ]] || { echo "no removable boot loader was written"; false; }
pct 93
if [[ "$UEFI" -eq 1 ]]; then
  chroot "$T" grub-install --target=i386-pc --recheck "$DISK" 2>&1 || echo "legacy BIOS boot loader not written (this PC starts with UEFI)"
else
  chroot "$T" grub-install --target=i386-pc --recheck "$DISK" 2>&1
fi
pct 95
chroot "$T" update-grub 2>&1
grep -q "$ROOT_UUID" "$T/boot/grub/grub.cfg" || { echo "the boot menu does not name this disk"; false; }
pct 98

# --- finish ------------------------------------------------------------------------
step finish
if [[ -f "$LOG" ]]; then
  cp "$LOG" "$T/var/log/homeframe-install.log"; chmod 640 "$T/var/log/homeframe-install.log"
fi
sync
unmount_target
sync
pct 100
echo "@done"
