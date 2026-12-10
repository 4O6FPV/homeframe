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

# After the splash the browser starts, and the agent puts the first screen on
# it a little later (on a Pi 3, a good many seconds). Until then it shows a
# dark page that says "Starting Homeframe", not about:blank, which is white.
# One line with no spaces or quotes (files/starting-url): systemd reads it
# from the kiosk's environment file. Written in place: the file stays the
# agent user's, who keeps the flags line in it.
ENV="${ROOTFS_DIR}/etc/hadash-kiosk.env"
if [ -f "$ENV" ] && grep -qx 'HADASH_PANEL_URL=about:blank' "$ENV"; then
	url="$(cat files/starting-url)"
	lines="$(awk -v url="$url" '$0 == "HADASH_PANEL_URL=about:blank" {print "HADASH_PANEL_URL=" url; next} {print}' "$ENV")"
	printf '%s\n' "$lines" > "$ENV"
fi

# Kernel line (one line): splash on, boot text and the console cursor off.
CMDLINE="${ROOTFS_DIR}/boot/firmware/cmdline.txt"
for word in quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0; do
	grep -qw -- "$word" "$CMDLINE" || sed -i "1 s/\$/ $word/" "$CMDLINE"
done
# And no firmware rainbow before it.
CONFIG="${ROOTFS_DIR}/boot/firmware/config.txt"
grep -q '^disable_splash=1' "$CONFIG" || printf '\n[all]\n# Homeframe: the boot splash replaces the firmware rainbow\ndisable_splash=1\n' >> "$CONFIG"
