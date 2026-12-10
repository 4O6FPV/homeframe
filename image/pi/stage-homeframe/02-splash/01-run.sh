#!/bin/bash -e
# Homeframe boot splash: a plymouth "script" theme showing a wordmark that is
# rendered here, in the build (Pillow and a font are installed for it and
# removed again; nothing is fetched from outside the package archive).

THEME=/usr/share/plymouth/themes/homeframe
install -d -m 0755 "${ROOTFS_DIR}${THEME}"
install -m 0644 files/homeframe.plymouth files/homeframe.script "${ROOTFS_DIR}${THEME}/"
install -m 0644 files/render-wordmark.py "${ROOTFS_DIR}/root/render-wordmark.py"

on_chroot <<CHROOT
set -e
ls /usr/lib/*/plymouth/script.so >/dev/null
before="\$(dpkg-query -W -f '\${Package}\n' | sort)"
apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends python3-pil fonts-dejavu-core
python3 /root/render-wordmark.py ${THEME}/wordmark.png
added="\$(comm -13 <(echo "\$before") <(dpkg-query -W -f '\${Package}\n' | sort))"
[ -z "\$added" ] || apt-get purge -y \$added
rm -f /root/render-wordmark.py
plymouth-set-default-theme homeframe
CHROOT
test -s "${ROOTFS_DIR}${THEME}/wordmark.png"

# The kiosk waits for the splash to let go of the display.
install -d -m 0755 "${ROOTFS_DIR}/etc/systemd/system/hadash-kiosk.service.d"
install -m 0644 files/05-homeframe-splash.conf "${ROOTFS_DIR}/etc/systemd/system/hadash-kiosk.service.d/"

# After the splash the browser starts on the dark "Starting" page, not
# about:blank (white), until the agent puts the first screen on it: that is
# the installer's doing (agent/install.sh --pair, kiosk/starting.html), and
# 99-checks holds the image to it.

# Kernel line (one line): splash on, boot text and the console cursor off.
CMDLINE="${ROOTFS_DIR}/boot/firmware/cmdline.txt"
for word in quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0; do
	grep -qw -- "$word" "$CMDLINE" || sed -i "1 s/\$/ $word/" "$CMDLINE"
done
# And no firmware rainbow before it.
CONFIG="${ROOTFS_DIR}/boot/firmware/config.txt"
grep -q '^disable_splash=1' "$CONFIG" || printf '\n[all]\n# Homeframe: the boot splash replaces the firmware rainbow\ndisable_splash=1\n' >> "$CONFIG"
