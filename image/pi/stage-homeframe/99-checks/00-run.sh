#!/bin/bash -e
# What this image promises, checked on the finished root before it is exported.
# A failed check fails the build.

fail=0
bad() { echo "99-checks: $*" >&2; fail=1; }
R="${ROOTFS_DIR}"

# No secret, no server, no remote access by default.
for f in /etc/hadash-agent/update-key.pem /etc/hadash-agent/update.json /var/lib/hadash-agent/pin.json; do
	[ ! -e "$R$f" ] || bad "$f is in the image (pinned at adoption, never baked)"
done
ls "$R"/etc/ssh/ssh_host_*_key >/dev/null 2>&1 && bad "SSH host keys are in the image"
{ [ ! -L "$R/etc/systemd/system/multi-user.target.wants/ssh.service" ] && [ ! -e "$R/etc/systemd/system/multi-user.target.wants/ssh.service" ]; } || bad "SSH is on (Imager's customisation turns it on)"
awk -F: '$2 !~ /^[*!]/ && $2 != "" {print $1}' "$R/etc/shadow" | grep -q . && bad "an account has a password"
# The example config's placeholder (install.sh leaves it in pairing mode; the
# agent keeps the token it is handed in its state directory) or nothing: any
# other value is a real token.
if awk '/^[[:space:]]*device_token[[:space:]]*=/ && !/^[[:space:]]*device_token[[:space:]]*=[[:space:]]*"(CHANGE-ME)?"[[:space:]]*(#.*)?$/ {found=1} END {exit !found}' \
	"$R/etc/hadash-agent.toml" 2>/dev/null; then
	bad "a device token is in the image"
fi
grep -qE '^[[:space:]]*discovery_secret[[:space:]]*=[[:space:]]*"[^"]' "$R/etc/hadash-agent.toml" 2>/dev/null \
	&& bad "a discovery secret is in the image"
for f in /var/lib/hadash-agent/paired.json /var/lib/hadash-agent/server.json /etc/hadash-agent/server-hint.json; do
	[ ! -e "$R$f" ] || bad "$f is in the image (written when a screen is adopted)"
done
{ [ ! -L "$R/etc/systemd/system/sockets.target.wants/ssh.socket" ] && [ ! -e "$R/etc/systemd/system/sockets.target.wants/ssh.socket" ]; } || bad "ssh.socket is enabled"
keys="$(find "$R" -xdev \( -name authorized_keys -o -name authorized_keys2 \) 2>/dev/null | sed "s|^$R||")"
[ -z "$keys" ] || bad "authorized_keys in the image: $keys"

# Imager's customisation path: cloud-init's files on the boot partition.
for f in user-data meta-data network-config; do
	[ -f "$R/boot/firmware/$f" ] || bad "/boot/firmware/$f missing (Imager customisation needs it)"
done
# The default user exists only to be renamed by cloud-init (Imager's user) and
# is locked; no first-boot console wizard that makes a sudo user.
awk -F: '$1 == "pi" && $2 ~ /^[!*]+$/ {ok=1} END {exit !ok}' "$R/etc/shadow" || bad "the default user pi is not locked (or missing)"
{ [ ! -L "$R/etc/systemd/system/multi-user.target.wants/userconfig.service" ] && [ ! -e "$R/etc/systemd/system/multi-user.target.wants/userconfig.service" ]; } || bad "userconfig.service (console user wizard) is enabled"
[ ! -e "$R/etc/xdg/autostart/piwiz.desktop" ] || bad "the first-boot wizard is in the image"
# cloud-init reads the boot partition only (no cidata-labelled USB stick), stops
# after the first boot, and the boot partition is root's alone.
grep -qE '^[[:space:]]+fs_label:[[:space:]]*null' "$R/etc/cloud/cloud.cfg.d/99_zz-homeframe.cfg" 2>/dev/null \
	|| bad "cloud-init still scans for a cidata filesystem"
{ [ -L "$R/etc/systemd/system/cloud-init.target.wants/homeframe-seed-cleanup.service" ] || [ -e "$R/etc/systemd/system/cloud-init.target.wants/homeframe-seed-cleanup.service" ]; } || bad "homeframe-seed-cleanup is not enabled"
[ -x "$R/usr/lib/homeframe-image/seed-cleanup" ] || bad "seed-cleanup missing"
[ ! -e "$R/etc/cloud/cloud-init.disabled" ] || bad "cloud-init is disabled in the image (Imager customisation needs it)"
awk '$2 == "/boot/firmware" && $4 ~ /(^|,)fmask=0077(,|$)/ && $4 ~ /(^|,)dmask=0077(,|$)/ {ok=1} END {exit !ok}' "$R/etc/fstab" \
	|| bad "/boot/firmware is not mounted fmask=0077,dmask=0077"

# The agent, waiting to pair.
if grep -q '^agent=none' "$R/etc/homeframe-image.agent"; then
	echo "99-checks: WARNING no agent in this image (HOMEFRAME_ALLOW_NO_AGENT)" >&2
else
	{ [ -L "$R/etc/systemd/system/multi-user.target.wants/hadash-agent.service" ] || [ -e "$R/etc/systemd/system/multi-user.target.wants/hadash-agent.service" ]; } || bad "hadash-agent is not enabled"
	{ [ -L "$R/etc/systemd/system/multi-user.target.wants/hadash-kiosk.service" ] || [ -e "$R/etc/systemd/system/multi-user.target.wants/hadash-kiosk.service" ]; } || bad "hadash-kiosk is not enabled"
	{ [ -L "$R/etc/systemd/system/sysinit.target.wants/hadash-hostname.service" ] || [ -e "$R/etc/systemd/system/sysinit.target.wants/hadash-hostname.service" ]; } || bad "hadash-hostname is not enabled (every screen would be homeframe.local)"
	[ "$(cat "$R/etc/hostname")" = homeframe ] || bad "the image hostname is not homeframe (hadash-hostname renames only that)"
	[ ! -e "$R/etc/hadash-agent/hostname-set" ] || bad "the hostname marker is in the image"
	grep -qE '^pair\s*=\s*true' "$R/etc/hadash-agent.toml" || bad "the agent is not in pairing mode"
	grep -qE '^url\s*=\s*""' "$R/etc/hadash-agent.toml" || bad "a server address is in the image"
	[ -f "$R/etc/hadash-agent/discover" ] || bad "the discover marker is missing (the server's key could never be pinned)"
fi

# SD card and splash.
[ -f "$R/etc/systemd/journald.conf.d/95-homeframe-image.conf" ] || bad "journal drop-in missing"
grep -q 'Mechanism=zram' "$R/etc/rpi/swap.conf.d/95-homeframe-image.conf" || bad "swap drop-in missing"
[ "$(readlink "$R/etc/systemd/system/tmp.mount" 2>/dev/null)" != /dev/null ] || bad "tmp.mount is masked"
[ -s "$R/usr/share/plymouth/themes/homeframe/wordmark.png" ] || bad "splash wordmark missing"
grep -qw splash "$R/boot/firmware/cmdline.txt" || bad "splash not on the kernel line"
[ "$(wc -l < "$R/boot/firmware/cmdline.txt")" -le 1 ] || bad "cmdline.txt is more than one line"

[ "$fail" -eq 0 ]

# The package list against Lite, and what the image says it is.
dpkg-query --admindir="$R/var/lib/dpkg" -W -f '${Package} ${Version}\n' | sort > "${STAGE_WORK_DIR}/packages-homeframe.txt"
mkdir -p "${DEPLOY_DIR}"
diff "${STAGE_WORK_DIR}/packages-lite.txt" "${STAGE_WORK_DIR}/packages-homeframe.txt" \
	> "${DEPLOY_DIR}/packages-${IMG_FILENAME}.diff" || true
# Every package in the image and its version, for the release (docs/SOURCE-OFFER.md).
cp "${STAGE_WORK_DIR}/packages-homeframe.txt" "${DEPLOY_DIR}/pi-arm64-packages.txt"
{
	echo "name=Homeframe"
	echo "version=${HOMEFRAME_IMAGE_VERSION:-dev}"
	echo "built=${IMG_DATE}"
	echo "base=${HOMEFRAME_PI_GEN_TAG:-unknown}"
	echo "commit=${HOMEFRAME_COMMIT:-unknown}"
	cat "$R/etc/homeframe-image.agent"
} > "$R/etc/homeframe-image"
rm -f "$R/etc/homeframe-image.agent"
