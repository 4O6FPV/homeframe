#!/bin/bash
# In the lab VM, as root: give the machine the two devices a wall panel has
# and this VM lacks, as services that start before the kiosk and the agent:
#
#   pilab-touch      a uinput multitouch screen (touchscreen.py)
#   pilab-backlight  a backlight directory that can be made to misbehave
#                    (fake-backlight.py), shown to the agent where the
#                    kernel's /sys/class/backlight is
#
# Idempotent. Undo: systemctl disable --now pilab-touch pilab-backlight, and
# remove /etc/systemd/system/hadash-agent.service.d/90-pilab-backlight.conf.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
install -d /opt/pilab
install -m 0755 "$HERE/touchscreen.py" "$HERE/fake-backlight.py" /opt/pilab/
if ! python3 -c 'import fusepy' 2>/dev/null && ! python3 -c 'import fuse' 2>/dev/null; then
  DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends python3-fusepy fuse3 >/dev/null
fi
cat > /etc/systemd/system/pilab-touch.service <<UNIT
[Unit]
Description=pilab: a virtual touchscreen (uinput)
DefaultDependencies=no
After=systemd-udevd.service systemd-modules-load.service
Before=hadash-kiosk.service hadash-agent.service lightdm.service
[Service]
ExecStartPre=-/sbin/modprobe uinput
ExecStart=/usr/bin/python3 /opt/pilab/touchscreen.py serve ${PILAB_SCREEN:-800 480}
Restart=on-failure
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/pilab-backlight.service <<UNIT
[Unit]
Description=pilab: a backlight that can misbehave (FUSE)
Before=hadash-agent.service
[Service]
ExecStartPre=-/sbin/modprobe fuse
ExecStartPre=/bin/mkdir -p /run/pilab-backlight
ExecStart=/usr/bin/python3 /opt/pilab/fake-backlight.py /run/pilab-backlight ${PILAB_BACKLIGHT:-10-0045} ${PILAB_HANG:-40}
ExecStop=/bin/umount -l /run/pilab-backlight
Restart=on-failure
[Install]
WantedBy=multi-user.target
UNIT
# The agent sees the fake where the kernel's backlight class is; nothing in
# the agent is changed to make that so.
install -d /etc/systemd/system/hadash-agent.service.d
cat > /etc/systemd/system/hadash-agent.service.d/90-pilab-backlight.conf <<UNIT
[Unit]
Wants=pilab-backlight.service
After=pilab-backlight.service
[Service]
BindPaths=/run/pilab-backlight:/sys/class/backlight
UNIT
systemctl daemon-reload
systemctl reset-failed pilab-backlight.service 2>/dev/null || true
systemctl enable pilab-touch.service pilab-backlight.service
systemctl restart pilab-touch.service pilab-backlight.service
sleep 2
grep -A4 'pilab touchscreen' /proc/bus/input/devices | grep -E 'Name|Handlers'
ls /run/pilab-backlight/*/ && cat /run/pilab-backlight/mode
