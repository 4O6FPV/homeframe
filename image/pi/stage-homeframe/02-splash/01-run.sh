#!/bin/bash -e
# Homeframe boot splash: a plymouth "script" theme showing a wordmark that is
# rendered here, in the build (Pillow and a font are installed for it and
# removed again; nothing is fetched from outside the package archive).
#
# The pieces are the agent's (agent/lib/quietboot.sh and agent/splash, which
# build.sh copies beside 00-agent): install.sh sets up the same splash and the
# same quiet boot on a Raspberry Pi OS that is already running (#249), so the
# theme, the kernel-line words and the config.txt line have one source.

AGENT="../00-agent/files/agent"
[ -f "${AGENT}/lib/quietboot.sh" ] || { echo "02-splash: ${AGENT}/lib/quietboot.sh missing (build.sh copies it)" >&2; exit 1; }
# shellcheck source=../../../../agent/lib/quietboot.sh
. "${AGENT}/lib/quietboot.sh"
export HADASH_ROOT="${ROOTFS_DIR}"

THEME="/usr/share/plymouth/themes/${HADASH_QUIETBOOT_THEME}"
hadash_quietboot_install_theme "${AGENT}"
install -m 0644 "${AGENT}/splash/render-wordmark.py" "${ROOTFS_DIR}/root/render-wordmark.py"
install -m 0644 "${AGENT}/lib/quietboot.sh" "${ROOTFS_DIR}/root/quietboot.sh"

on_chroot <<CHROOT
set -e
ls /usr/lib/*/plymouth/script.so >/dev/null
. /root/quietboot.sh
hadash_quietboot_render_wordmark /root/render-wordmark.py ${THEME}/wordmark.png
rm -f /root/render-wordmark.py /root/quietboot.sh
plymouth-set-default-theme ${HADASH_QUIETBOOT_THEME}
CHROOT
test -s "${ROOTFS_DIR}${THEME}/wordmark.png"

# The kiosk takes the display from the splash with the wordmark still up, and
# the splash's own end waits for the kiosk (#217): no black screen between
# the two. Both drop-ins, or the build fails (2: one could not be written).
rc=0
hadash_quietboot_handoff_on "${AGENT}" || rc=$?
[ "$rc" -ne 2 ]

# Between the splash and the kiosk the console shows for a moment: no login
# prompt on it (#255). Nobody can log in on an image screen's console anyway
# (every account is locked until Imager's customisation makes one), and the
# other consoles (Ctrl+Alt+F2) and the admin's remote access are as they were.
hadash_quietboot_console_off

# After the splash the browser starts on the dark "Starting" page, not
# about:blank (white), until the agent puts the first screen on it: that is
# the installer's doing (agent/install.sh --pair, kiosk/starting.html), and
# 99-checks holds the image to it.

# Kernel line (one line): splash on, boot text and the console cursor off.
# A cmdline.txt that is not one kernel line fails the build.
hadash_quietboot_cmdline_add "${ROOTFS_DIR}/boot/firmware/cmdline.txt" >/dev/null
# And no firmware rainbow before it.
hadash_quietboot_config_add "${ROOTFS_DIR}/boot/firmware/config.txt" || true
grep -q "^${HADASH_QUIETBOOT_CONFIG_LINE}\$" "${ROOTFS_DIR}/boot/firmware/config.txt"
