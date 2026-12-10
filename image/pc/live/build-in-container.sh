#!/usr/bin/env bash
# Runs inside debian:trixie (image/pc/build-live.sh starts it). Three stages:
#
#   1. base     Debian's base plus packages.txt, with mmdebstrap. Kept in the
#               cache volume by the list's hash: the slow part, done once.
#   2. system   the installed screen exactly as the Debian-installer path
#               makes it (accounts, NetworkManager, agent/install.sh --image
#               --pair), plus the setup program. Packed as a squashfs: the
#               stick runs it, and the setup copies it to the PC's disk.
#   3. stick    kernel, an initrd that can start from the stick (live-boot),
#               GRUB for UEFI (Debian's signed shim and GRUB) and for legacy
#               BIOS, as one hybrid ISO.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
APT=(apt-get -o Acquire::ForceIPv4=true)
"${APT[@]}" update -qq
"${APT[@]}" install -y -qq --no-install-recommends mmdebstrap squashfs-tools xorriso mtools dosfstools \
  ca-certificates grub-common zstd >/dev/null

SUITE=trixie
if [[ -n "$HF_SNAPSHOT" ]]; then
  MIRRORS=("deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/$HF_SNAPSHOT $SUITE main non-free-firmware"
           "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/$HF_SNAPSHOT $SUITE-updates main non-free-firmware"
           "deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/$HF_SNAPSHOT $SUITE-security main non-free-firmware")
else
  MIRRORS=("deb http://deb.debian.org/debian $SUITE main non-free-firmware"
           "deb http://deb.debian.org/debian $SUITE-updates main non-free-firmware"
           "deb http://security.debian.org/debian-security $SUITE-security main non-free-firmware")
fi
PACKAGES="$(sed -e 's/#.*//' -e '/^[[:space:]]*$/d' /src/live/packages.txt | tr '\n' ',' | sed 's/,$//')"
[[ "$HF_TEST" == 1 ]] && PACKAGES="$PACKAGES,hostapd,dnsmasq-base"
# A pinned day never changes; today's archive is good for the week.
WHEN="$HF_SNAPSHOT"; [[ -n "$WHEN" ]] || WHEN="$(date -u +%G-%V)"
KEY="$(printf '%s\n%s\n%s\n' "$PACKAGES" "${MIRRORS[*]}" "$WHEN" | sha256sum | cut -c1-16)"
BASE="/cache/base-$KEY.tar"

# --- 1. base -------------------------------------------------------------------
if [[ ! -s "$BASE" ]]; then
  echo "==> base system (mmdebstrap; cached as $BASE)"
  # Another list's base (a TEST build's, last month's) goes once it is old.
  rm -f /cache/base-*.tmp
  find /cache -maxdepth 1 -name 'base-*.tar' -mtime +14 -delete
  mmdebstrap --format=tar --variant=important --architectures=amd64 --include="$PACKAGES" \
    --aptopt='Acquire::ForceIPv4 "true"' --aptopt='APT::Install-Recommends "false"' \
    --dpkgopt='path-exclude=/usr/share/man/*' \
    --customize-hook='rm -f "$1"/etc/resolv.conf' \
    "$SUITE" "$BASE.tmp" "${MIRRORS[@]}"
  mv "$BASE.tmp" "$BASE"
else
  echo "==> base system: cached ($BASE)"
fi

W=/work; R=$W/root; ISO=$W/iso
mkdir -p "$R" "$ISO/live" "$ISO/boot/grub" "$ISO/.disk" "$ISO/homeframe"
tar -xpf "$BASE" --xattrs --xattrs-include='*' -C "$R"

in_root() { chroot "$R" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin DEBIAN_FRONTEND=noninteractive LC_ALL=C "$@"; }
mount -t proc proc "$R/proc"; mount -t sysfs -o ro sysfs "$R/sys"
mount --bind /dev "$R/dev"; mount -t devpts devpts "$R/dev/pts" 2>/dev/null || true
cleanup() { umount -R "$R/dev" "$R/sys" "$R/proc" 2>/dev/null || true; }
trap cleanup EXIT
cp /etc/resolv.conf "$R/etc/resolv.conf"
# Nothing starts in a chroot.
printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod 755 "$R/usr/sbin/policy-rc.d"

# --- 2. the system -------------------------------------------------------------
echo "==> system: locale, accounts, network, apt"
echo "en_US.UTF-8 UTF-8" > "$R/etc/locale.gen"
in_root locale-gen >/dev/null
echo 'LANG=en_US.UTF-8' > "$R/etc/default/locale"
echo 'Etc/UTC' > "$R/etc/timezone"; ln -sf /usr/share/zoneinfo/Etc/UTC "$R/etc/localtime"
echo homeframe > "$R/etc/hostname"
printf '127.0.0.1\tlocalhost\n127.0.1.1\thomeframe\n\n::1     localhost ip6-localhost ip6-loopback\nff02::1 ip6-allnodes\nff02::2 ip6-allrouters\n' > "$R/etc/hosts"
# Accounts, as the preseed: no root password (sudo), one local user with a
# locked password. Nobody logs in to a screen.
in_root usermod -p '!' root
in_root useradd --create-home --shell /bin/bash --comment Homeframe --uid 1000 --user-group homeframe
in_root usermod -p '!' homeframe
for g in sudo cdrom floppy audio dip video plugdev users netdev; do
  in_root getent group "$g" >/dev/null && in_root usermod -aG "$g" homeframe
done
# The network is NetworkManager's, for every interface (hf-lib.sh's file).
# shellcheck source=../files/hf-lib.sh
. /src/files/hf-lib.sh
hf_loopback_only "$R/etc/network/interfaces"
install -d -m 700 "$R/etc/NetworkManager/system-connections"
# apt: the official Debian archive, with security updates and firmware.
rm -f "$R"/etc/apt/sources.list.d/*
cat > "$R/etc/apt/sources.list" <<EOF
deb http://deb.debian.org/debian/ $SUITE main non-free-firmware
deb http://security.debian.org/debian-security $SUITE-security main non-free-firmware
deb http://deb.debian.org/debian/ $SUITE-updates main non-free-firmware
EOF
# A pinned build installs from the pinned day only, then gets the archive back.
if [[ -n "$HF_SNAPSHOT" ]]; then
  mv "$R/etc/apt/sources.list" "$W/sources.list"
  printf '%s\n' "${MIRRORS[@]}" > "$R/etc/apt/sources.list"
fi

echo "==> system: Homeframe's layer (agent/install.sh --image --pair)"
mkdir -p "$R/tmp/homeframe"
tar -xf /src/agent.tar -C "$R/tmp/homeframe"
rm -rf "$R/tmp/homeframe/agent/tests" "$R/tmp/homeframe/agent/update-key.pem"
in_root bash /tmp/homeframe/agent/install.sh --image --pair > /out/build-live-install.log 2>&1 || {
  tail -30 /out/build-live-install.log >&2; exit 1; }
rm -rf "$R/tmp/homeframe"
[[ -z "$HF_SNAPSHOT" ]] || mv "$W/sources.list" "$R/etc/apt/sources.list"
grep -q snapshot "$R"/etc/apt/sources.list "$R"/etc/apt/sources.list.d/* 2>/dev/null && { echo "the build's snapshot is in the system's apt sources"; exit 1; }

echo "==> system: boot settings, splash"
# The start menu's theme (image/brand/boot/grub), built once: for the stick's
# menu and for the installed system's GRUB, which shows no menu but draws one
# frame, on the same dark paper.
HOMEFRAME_FONT_DIR=/src/fonts sh /src/brand/boot/grub/build-theme.sh "$W/grub-theme" >/dev/null
mkdir -p "$R/boot/grub/themes"
cp -r "$W/grub-theme" "$R/boot/grub/themes/homeframe"
# Quiet, straight to the screen, no text on the way (image/brand/boot/README.md).
# The menu is hidden, not gone: Esc in the first second still opens it.
QUIET="quiet splash loglevel=3 rd.udev.log_level=3 udev.log_level=3 systemd.show_status=false rd.systemd.show_status=false vt.global_cursor_default=0 consoleblank=0"
sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=1/' \
  -e "s/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=\"$QUIET\"/" "$R/etc/default/grub"
grep -q '^GRUB_CMDLINE_LINUX_DEFAULT="quiet splash' "$R/etc/default/grub"
cat >> "$R/etc/default/grub" <<'GRUBDEFAULT'

# Homeframe: no menu and no text between the firmware and the splash.
GRUB_TIMEOUT_STYLE=hidden
GRUB_TERMINAL_OUTPUT=gfxterm
GRUB_GFXMODE=1920x1080,1280x800,1280x720,1024x768,800x480,auto
GRUB_GFXPAYLOAD_LINUX=keep
GRUB_THEME=/boot/grub/themes/homeframe/theme.txt
GRUB_DISABLE_OS_PROBER=true
GRUBDEFAULT
# GRUB's bare terminal (the moment before the kernel draws) on the same paper.
printf '%s\n' '#!/bin/sh' "echo 'insmod gfxterm_background'" "echo 'background_color 11,14,19'" > "$R/etc/grub.d/06_homeframe_paper"
chmod 755 "$R/etc/grub.d/06_homeframe_paper"
# GRUB's own "Loading Linux ..." lines are the text that flashes.
sed -i -E '/^[[:space:]]*echo[[:space:]].*\$message.*grub_quote/d' "$R/etc/grub.d/10_linux"
if grep -q 'echo "\$message" | grub_quote' "$R/etc/grub.d/10_linux"; then echo "GRUB still prints its loading lines"; exit 1; fi
# No swap partition is made, so nothing to resume from (and no wait for one).
echo 'RESUME=none' > "$R/etc/initramfs-tools/conf.d/resume"
# The splash (image/brand/boot/plymouth), early and in the initrd.
mkdir -p "$R/usr/share/plymouth/themes/homeframe"
cp -r /src/brand/boot/plymouth/homeframe/. "$R/usr/share/plymouth/themes/homeframe/"
echo 'FRAMEBUFFER=y' > "$R/etc/initramfs-tools/conf.d/splash"
printf '[Daemon]\nTheme=homeframe\nShowDelay=0\nDeviceTimeout=8\n' > "$R/etc/plymouth/plymouthd.conf"
# Nothing repaints or prints on the console under the splash.
# The first console belongs to the kiosk: no login prompt flashes there (no
# account on this image can log in at it anyway). tty2 still answers.
for unit in console-setup.service keyboard-setup.service getty@tty1.service; do ln -sf /dev/null "$R/etc/systemd/system/$unit"; done
echo 'kernel.printk = 3 3 3 3' > "$R/etc/sysctl.d/20-homeframe-quiet-printk.conf"
# The kiosk takes the screen from the splash with the picture still up, and
# the splash ends only once the kiosk has started (or at once without one).
install -d "$R/etc/systemd/system/hadash-kiosk.service.d" "$R/etc/systemd/system/plymouth-quit.service.d"
install -m 644 /src/live/files/40-homeframe-splash.conf "$R/etc/systemd/system/hadash-kiosk.service.d/"
install -m 644 /src/live/files/plymouth-quit-after-kiosk.conf "$R/etc/systemd/system/plymouth-quit.service.d/homeframe.conf"

echo "==> system: the setup program"
S="$R/usr/lib/homeframe-setup"
install -d "$S" "$S/ui"
install -m 755 /src/live/setup/hf_setup.py /src/live/setup/hf-install.sh /src/live/setup/browser "$S/"
install -m 644 /src/live/setup/hf_disks.py /src/live/setup/hf_net.py /src/live/setup/hf_locale.py "$S/"
cp -r /src/live/setup/labwc "$S/labwc"
# The setup screens (image/brand/setup-ui), without the stand-in computer.
cp -r /src/brand/setup-ui/. "$S/ui/"
rm -f "$S/ui/mock.js" "$S/ui/API.md"
echo "$VERSION" > "$S/VERSION"
install -m 644 /src/live/files/homeframe-setup.service /src/live/files/homeframe-setup-kiosk.service \
  "$R/usr/lib/systemd/system/"
install -m 755 /src/live/files/homeframe-setup-generator "$R/usr/lib/systemd/system-generators/"
if [[ "$HF_TEST" == 1 ]]; then
  # TEST only: a root shell on the serial port, for the VM tests.
  install -d "$R/etc/systemd/system/serial-getty@ttyS0.service.d"
  printf '[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin root --noclear --keep-baud 115200 ttyS0 vt220\n' \
    > "$R/etc/systemd/system/serial-getty@ttyS0.service.d/test-autologin.conf"
  : > "$S/TEST"
  install -m 755 /src/live/files/test-wifi.sh "$S/test-wifi.sh"
fi

echo "==> stick: kernel and initrd"
KVER="$(basename "$R"/lib/modules/*)"
# The stick's initrd (live-boot in it), then live-boot goes and the system
# keeps an ordinary initrd: nothing of the stick is left in what is installed.
in_root dpkg-query -W -f '${Package} ${Version}\n' live-boot live-boot-initramfs-tools > "$W/live-packages.txt"
in_root mkinitramfs -o /tmp/live-initrd.img "$KVER"
mv "$R/tmp/live-initrd.img" "$ISO/live/initrd.img"
cp "$R/boot/vmlinuz-$KVER" "$ISO/live/vmlinuz"
in_root dpkg --purge live-boot-initramfs-tools live-boot >/dev/null
in_root update-initramfs -u -k "$KVER" >/dev/null

# The package list (docs/SOURCE-OFFER.md), read from the system itself, plus
# the two packages whose scripts are only in the stick's initrd.
{ in_root dpkg-query -W -f '${Package} ${Version}\n'; cat "$W/live-packages.txt"; } | sort -u > "$W/packages.txt"
[ "$(wc -l < "$W/packages.txt")" -gt 300 ] || { echo "the package list is too short"; exit 1; }
for p in chromium network-manager firmware-iwlwifi firmware-realtek firmware-mediatek firmware-amd-graphics \
         firmware-intel-graphics firmware-linux-nonfree intel-media-va-driver shim-signed live-boot; do
  grep -q "^$p " "$W/packages.txt" || { echo "missing from the image: $p"; exit 1; }
done

echo "==> system: clean, pack"
rm -f "$R/usr/sbin/policy-rc.d" "$R/etc/resolv.conf"
in_root apt-get clean
rm -rf "$R"/var/lib/apt/lists/* "$R"/var/cache/apt/*.bin "$R"/tmp/* "$R"/var/tmp/* "$R"/root/.cache
find "$R/var/log" -type f -exec truncate -s 0 {} +
# The SSH server is carried but off (#235): only the root helper turns it on,
# for a request the server signed (agent/systemd/hadash-helper `ssh`).
in_root systemctl disable ssh.service ssh.socket >/dev/null 2>&1 || true
# Its own identity is made on each PC: empty here (the stick runs with a
# passing one), written by the setup on the disk.
: > "$R/etc/machine-id"; rm -f "$R/var/lib/dbus/machine-id" "$R"/etc/ssh/ssh_host_*
# Checks on what is about to ship.
[[ -x "$R/usr/sbin/sshd" ]] || { echo "the SSH server is not in the image"; exit 1; }
for unit in ssh.service ssh.socket sshd.service; do
  [ -z "$(find "$R/etc/systemd/system" -name "$unit" -print -quit)" ] || { echo "the SSH server is switched on: $unit"; exit 1; }
done
[ -z "$(find "$R/etc/ssh" -maxdepth 1 -name 'ssh_host_*' -print -quit)" ] || { echo "an SSH host key is in the image"; exit 1; }
grep -q '^root:[!*]' "$R/etc/shadow" || [[ "$HF_TEST" == 1 ]] || { echo "root has a password"; exit 1; }
grep -q '^homeframe:!' "$R/etc/shadow" || { echo "the homeframe user is not locked"; exit 1; }
[ -z "$(ls -A "$R/etc/NetworkManager/system-connections")" ] || { echo "a network connection is in the image"; exit 1; }
[ -f "$R/etc/hadash-agent/image" ] && [ -f "$R/etc/hadash-agent/discover" ] || { echo "the agent is not in image mode"; exit 1; }
[ ! -e "$R/etc/hadash-agent/update-key.pem" ] || { echo "an update key is in the image"; exit 1; }
cleanup; trap - EXIT
COMP=(-comp zstd -Xcompression-level 19 -b 1M)
[[ "$HF_FAST" == 1 ]] && COMP=(-comp zstd -Xcompression-level 3 -b 256K)
# SOURCE_DATE_EPOCH (set by build-live.sh) is the time of every file in it.
mksquashfs "$R" "$ISO/live/filesystem.squashfs" "${COMP[@]}" -noappend -quiet -no-progress -processors "$(nproc)"
# How much the setup copies (its progress is measured against this).
du -sk --apparent-size "$R" | cut -f1 > "$ISO/live/filesystem.size"

echo "==> stick: boot loader"
G="$ISO/boot/grub"
TEST_ARGS=""; [[ "$HF_TEST" == 1 ]] && TEST_ARGS="console=ttyS0,115200 console=tty0 plymouth.ignore-serial-consoles"
sed -e "s#__EXTRA__#$HF_EXTRA $TEST_ARGS#" /src/live/files/grub.cfg > "$G/grub.cfg"
echo "Homeframe setup $VERSION (Debian 13 amd64)" > "$ISO/.disk/info"
echo "$VERSION" > "$ISO/homeframe/VERSION"
mkdir -p "$G/themes" "$G/fonts"
cp -r "$W/grub-theme" "$G/themes/homeframe"
cp "$R/usr/share/grub/unicode.pf2" "$G/fonts/"
# Legacy BIOS: GRUB's CD image and modules, from the system's own grub-pc-bin.
mkdir -p "$G/i386-pc" "$G/x86_64-efi"
cp "$R"/usr/lib/grub/i386-pc/*.mod "$R"/usr/lib/grub/i386-pc/*.lst "$G/i386-pc/"
cp "$R"/usr/lib/grub/x86_64-efi/*.mod "$R"/usr/lib/grub/x86_64-efi/*.lst "$G/x86_64-efi/"
chroot "$R" grub-mkimage -O i386-pc-eltorito -p /boot/grub -o /tmp/eltorito.img biosdisk iso9660 part_msdos part_gpt
mv "$R/tmp/eltorito.img" "$G/i386-pc/eltorito.img"
cp "$R/usr/lib/grub/i386-pc/boot_hybrid.img" "$W/boot_hybrid.img"
# UEFI: Debian's signed shim and signed GRUB (Secure Boot stays on), in a
# small FAT image; they read /boot/grub/grub.cfg from the stick.
cat > "$W/efi-grub.cfg" <<'EOF'
search --no-floppy --set=root --file /homeframe/VERSION
set prefix=($root)/boot/grub
configfile ($root)/boot/grub/grub.cfg
EOF
cp "$W/efi-grub.cfg" "$G/x86_64-efi/grub.cfg"
truncate -s 12M "$W/efi.img"; mkfs.vfat -n HFEFI "$W/efi.img" >/dev/null
mmd -i "$W/efi.img" ::/EFI ::/EFI/boot ::/EFI/debian ::/boot ::/boot/grub
mcopy -i "$W/efi.img" "$R/usr/lib/shim/shimx64.efi.signed" ::/EFI/boot/bootx64.efi
mcopy -i "$W/efi.img" "$R/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed" ::/EFI/boot/grubx64.efi
mcopy -i "$W/efi.img" "$R/usr/lib/shim/mmx64.efi.signed" ::/EFI/boot/mmx64.efi
mcopy -i "$W/efi.img" "$W/efi-grub.cfg" ::/EFI/debian/grub.cfg
mcopy -i "$W/efi.img" "$W/efi-grub.cfg" ::/boot/grub/grub.cfg
mkdir -p "$ISO/EFI/boot" "$ISO/EFI/debian"
cp "$R/usr/lib/shim/shimx64.efi.signed" "$ISO/EFI/boot/bootx64.efi"
cp "$R/usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed" "$ISO/EFI/boot/grubx64.efi"
cp "$W/efi-grub.cfg" "$ISO/EFI/debian/grub.cfg"

echo "==> stick: ISO"
rm -f "/out/$NAME" "/out/$NAME.sha256"
xorriso -as mkisofs -r -V HOMEFRAME -o "/out/$NAME" \
  -J -joliet-long -iso-level 3 \
  --grub2-mbr "$W/boot_hybrid.img" --mbr-force-bootable -partition_offset 16 \
  -b boot/grub/i386-pc/eltorito.img -c boot/boot.cat -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -append_partition 2 0xef "$W/efi.img" -appended_part_as_gpt \
  -eltorito-alt-boot -e --interval:appended_partition_2:all:: -no-emul-boot \
  "$ISO" 2>&1 | grep -E "^xorriso : (FAILURE|SORRY)" && exit 1
cp "$W/packages.txt" "/out/$MANIFEST"
cd /out && sha256sum "$NAME" > "$NAME.sha256"
chown "$OWNER" "/out/$NAME" "/out/$NAME.sha256" "/out/$MANIFEST" /out/build-live-install.log
ls -l "/out/$NAME"; cat "$NAME.sha256"
