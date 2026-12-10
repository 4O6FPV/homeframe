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
	# The screen's own Wi-Fi setup (a card written without Imager's settings):
	# root's unit that turns the radio on and joins the network picked.
	{ [ -L "$R/etc/systemd/system/multi-user.target.wants/hadash-wifi.path" ] || [ -e "$R/etc/systemd/system/multi-user.target.wants/hadash-wifi.path" ]; } || bad "hadash-wifi.path is not enabled (the screen's own Wi-Fi setup needs it)"
	{ [ -L "$R/etc/systemd/system/timers.target.wants/hadash-wifi-keeper.timer" ] || [ -e "$R/etc/systemd/system/timers.target.wants/hadash-wifi-keeper.timer" ]; } || bad "the Wi-Fi keeper is not enabled"
	grep -q '^wifi.powersave = 2' "$R/etc/NetworkManager/conf.d/90-hadash-wifi-powersave.conf" 2>/dev/null || bad "Wi-Fi power saving is not off"
	grep -q 'radio.*==.*"on"' "$R/usr/lib/hadash-agent/hadash-helper" 2>/dev/null || bad "the root helper cannot turn the Wi-Fi radio on"
	[ -x "$R/usr/bin/nmcli" ] || bad "nmcli missing (the screen's own Wi-Fi setup needs it)"
	[ -x "$R/usr/sbin/iw" ] || bad "iw missing (the screen's own Wi-Fi setup sets the Wi-Fi country with it)"
	grep -q -- '-/etc/modprobe.d' "$R/etc/systemd/system/hadash-wifi.service" || bad "hadash-wifi.service cannot keep the Wi-Fi country"
	# The browser starts on the installer's dark "Starting" page (install.sh
	# --pair, kiosk/starting.html), and the file is still the agent user's
	# (it keeps the flags line).
	grep -qx 'HADASH_PANEL_URL=file:///usr/lib/hadash-kiosk/starting.html' "$R/etc/hadash-kiosk.env" || bad "the kiosk does not start on the starting page"
	[ -s "$R/usr/lib/hadash-kiosk/starting.html" ] || bad "the kiosk's starting page is missing"
	grep -q 'background:#0b0e13' "$R/usr/lib/hadash-kiosk/starting.html" || bad "the kiosk's starting page is not the dark one"
	grep -qx 'HADASH_PANEL_URL=about:blank' "$R/etc/hadash-kiosk.env" && bad "the kiosk starts on a white page (about:blank)"
	[ "$(stat -c %u "$R/etc/hadash-kiosk.env")" != 0 ] || bad "the kiosk's environment file is root's (the agent could not keep its flags)"
	[ "$(wc -l < "$R/etc/hadash-kiosk.env")" -ge 2 ] || bad "the kiosk's environment file lost its flags line"
fi

# The displays Raspberry Pi's firmware detects by itself (the 7-inch DSI
# touchscreens and their clones), and KMS: as Raspberry Pi OS ships them.
grep -q '^display_auto_detect=1' "$R/boot/firmware/config.txt" || bad "display_auto_detect=1 is not in config.txt (DSI touchscreens would stay dark)"
grep -q '^dtoverlay=vc4-kms-v3d' "$R/boot/firmware/config.txt" || bad "dtoverlay=vc4-kms-v3d is not in config.txt"

# SD card and splash.
[ -f "$R/etc/systemd/journald.conf.d/95-homeframe-image.conf" ] || bad "journal drop-in missing"
grep -q 'Mechanism=zram' "$R/etc/rpi/swap.conf.d/95-homeframe-image.conf" || bad "swap drop-in missing"
[ "$(readlink "$R/etc/systemd/system/tmp.mount" 2>/dev/null)" != /dev/null ] || bad "tmp.mount is masked"
[ -s "$R/usr/share/plymouth/themes/homeframe/wordmark.png" ] || bad "splash wordmark missing"
grep -qw splash "$R/boot/firmware/cmdline.txt" || bad "splash not on the kernel line"
[ "$(wc -l < "$R/boot/firmware/cmdline.txt")" -le 1 ] || bad "cmdline.txt is more than one line"
# The wordmark stays up until the kiosk has the display (#217): the kiosk
# tells the splash to let go with its picture left up and ends it afterwards,
# and the splash's own end waits for the kiosk. Never the two units waiting
# for each other (the kiosk after the splash's end, as it was before).
K="$R/etc/systemd/system/hadash-kiosk.service.d/05-homeframe-splash.conf"
Q="$R/etc/systemd/system/plymouth-quit.service.d/10-homeframe-after-kiosk.conf"
grep -q '^ExecStartPre=+-.*plymouth deactivate' "$K" 2>/dev/null || bad "the kiosk does not take the display from the splash (no 'plymouth deactivate' in its drop-in)"
grep -q '^ExecStartPost=+-.*plymouth quit --retain-splash' "$K" 2>/dev/null || bad "the kiosk does not end the splash once it has the display"
grep -qx 'After=hadash-kiosk.service' "$Q" 2>/dev/null || bad "the splash's end does not wait for the kiosk (it would go black before the kiosk draws)"
if grep -hE '^(After|Requires|Wants|BindsTo)=.*plymouth-quit' "$R"/etc/systemd/system/hadash-kiosk.service "$R"/etc/systemd/system/hadash-kiosk.service.d/*.conf 2>/dev/null | grep -q .; then
	bad "the kiosk waits for the splash's end, which waits for the kiosk"
fi
[ -x "$R/usr/bin/plymouth" ] || bad "/usr/bin/plymouth is missing (the kiosk's drop-in calls it)"
# One dark paper from the splash to the first page (#217): the splash's
# ground, the ground the kiosk paints under labwc before the browser has drawn
# (swaybg, started by hadash-browser), and the starting page (checked above).
grep -q 'SetBackgroundTopColor(0.043, 0.055, 0.075)' "$R/usr/share/plymouth/themes/homeframe/homeframe.script" 2>/dev/null || bad "the splash is not on the starting page's ground (#0b0e13)"
if [ -x "$R/usr/bin/labwc" ] && ! grep -q '^agent=none' "$R/etc/homeframe-image.agent"; then
	[ -x "$R/usr/bin/swaybg" ] || bad "swaybg is missing (the screen would be black between the splash and the first page)"
	grep -q "swaybg -c '#0b0e13'" "$R/usr/lib/hadash-kiosk/hadash-browser" 2>/dev/null || bad "the kiosk's launcher does not paint its ground"
fi
# No login prompt on the screen between the splash and the kiosk (#255); the
# other consoles keep theirs (logind starts one when a console is switched to).
[ "$(readlink "$R/etc/systemd/system/getty@tty1.service" 2>/dev/null)" = /dev/null ] || bad "getty@tty1 is not masked (a login prompt would flash after the splash)"
[ ! -e "$R/etc/systemd/system/getty@.service" ] && [ ! -L "$R/etc/systemd/system/getty@.service" ] || bad "getty@.service is overridden (no console could be logged in on)"
[ ! -e "$R/etc/systemd/system/autovt@.service" ] && [ ! -L "$R/etc/systemd/system/autovt@.service" ] || bad "autovt@.service is overridden (Ctrl+Alt+F2 would give no console)"

# The first start is not made longer than it has to be (#257): no trim of the
# whole card in the middle of it, and systemd's "after an update" jobs find
# the work done (a stamp not older than /usr).
grep -qx 'ConditionFirstBoot=no' "$R/etc/systemd/system/fstrim.service.d/10-homeframe-first-boot.conf" 2>/dev/null \
	|| bad "fstrim would run at the first start"
{ [ -L "$R/etc/systemd/system/timers.target.wants/fstrim.timer" ] || [ -e "$R/etc/systemd/system/timers.target.wants/fstrim.timer" ]; } || bad "fstrim.timer is not enabled (the card would never be trimmed)"
for dir in etc var; do
	{ [ -f "$R/$dir/.updated" ] && grep -q '^TIMESTAMP_NSEC=[0-9]' "$R/$dir/.updated" \
		&& [ "$(stat -c %Y "$R/$dir/.updated")" -ge "$(stat -c %Y "$R/usr")" ]; } \
		|| bad "/$dir/.updated is missing or older than /usr (ldconfig and friends would run at the first start)"
done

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
