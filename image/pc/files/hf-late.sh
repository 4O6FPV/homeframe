#!/bin/sh
# preseed/late_command: Homeframe's layer, in the installed system. The
# installer's network is up; install.sh runs in image mode (nothing started).
set -e
. /usr/share/debconf/confmodule
# The installer leaves the USB stick in the apt sources; it is gone after
# this, and apt (install.sh, the OS updates) must only use the network.
sed -i -E '/^deb(-src)? cdrom:/s/^/# /' /target/etc/apt/sources.list 2>/dev/null || true
mkdir -p /target/tmp/homeframe
cp -a /cdrom/homeframe/agent /target/tmp/homeframe/agent
in-target bash /tmp/homeframe/agent/install.sh --image --pair \
  > /target/var/log/homeframe-install.log 2>&1 || {
  cat /target/var/log/homeframe-install.log | tail -20 >&2
  exit 1
}
rm -rf /target/tmp/homeframe

# A server named on the installer's command line (homeframe.server=URL): used
# instead of looking on the network. For a test machine or an unusual network;
# the key is still pinned at adoption, after the code and its check.
server=$(sed -n 's/.*homeframe\.server=\([^ ]*\).*/\1/p' /proc/cmdline)
# Checked as root's helper checks a server (no quotes, no spaces).
case "$server" in
  *[!A-Za-z0-9.:/_~-]*) server="" ;;
esac
case "$server" in
  http://*|https://*)
    # Root's, beside the pins: the agent reads it and cannot change it.
    printf '{"url": "%s"}\n' "$server" > /target/etc/hadash-agent/server-hint.json
    chmod 0644 /target/etc/hadash-agent/server-hint.json ;;
esac

# Quiet, fast boot straight to the screen; no console blanking in between.
sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=1/' \
  -e 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3 consoleblank=0"/' \
  /target/etc/default/grub
in-target update-grub
# SSD-friendly: weekly TRIM is Debian's default (fstrim.timer); noatime.
sed -i -E 's#^(UUID=[^ ]+ +/ +ext4 +)([^ ]+)#\1noatime,\2#' /target/etc/fstab
