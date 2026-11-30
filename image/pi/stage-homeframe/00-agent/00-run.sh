#!/bin/bash -e
# The Homeframe agent, installed the way the admin's one line installs it, in
# image mode: install.sh --image only writes and enables (no service started,
# no reboot, no Wi-Fi poke: there is no running system in a chroot), and
# --pair without a server address leaves the server to be found on the screen's first
# boot (mDNS, _homeframe._tcp). Nothing about any server is baked in: its
# address and update key are pinned when the screen is adopted.
#
# build.sh copies the repository's agent/ into files/agent. The copy goes to
# /root, not /tmp: every on_chroot mounts a fresh tmpfs over the chroot's /tmp.

SRC="files/agent"
DEST="/root/homeframe-agent"

[ -f "${SRC}/install.sh" ] || { echo "00-agent: ${SRC}/install.sh missing (build.sh copies it)" >&2; exit 1; }

# What Lite had before the agent, for the package list build.sh reports.
dpkg-query --admindir="${ROOTFS_DIR}/var/lib/dpkg" -W -f '${Package} ${Version}\n' \
	| sort > "${STAGE_WORK_DIR}/packages-lite.txt"

if ! grep -q -- '--image)' "${SRC}/install.sh"; then
	if [ "${HOMEFRAME_ALLOW_NO_AGENT:-0}" = "1" ]; then
		echo "00-agent: WARNING install.sh has no --image yet; this image has NO agent (test build only)" >&2
		echo "agent=none" > "${ROOTFS_DIR}/etc/homeframe-image.agent"
		exit 0
	fi
	echo "00-agent: install.sh does not support --image; refusing to build an image without the agent" >&2
	exit 1
fi

rm -rf "${ROOTFS_DIR:?}${DEST}"
install -d -m 0700 "${ROOTFS_DIR}${DEST}"
cp -a "${SRC}/." "${ROOTFS_DIR}${DEST}/"

on_chroot <<CHROOT
set -e
bash ${DEST}/install.sh --image --pair
rm -rf /root/.cache/pip
CHROOT

rm -rf "${ROOTFS_DIR:?}${DEST}"
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "${SRC}/hadash_agent/__init__.py")"
echo "agent=${version}" > "${ROOTFS_DIR}/etc/homeframe-image.agent"
