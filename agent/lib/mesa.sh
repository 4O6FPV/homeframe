# shellcheck shell=bash
# Mesa on a Pi 5: 24.2 or newer, from the Raspberry Pi repository. Sourced by
# install.sh and by hadash-helper (os-update), so there is one copy of the rule.
#
# With 23.2.1 (bookworm's first Pi 5 Mesa) the last two frames of every change
# reached the glass only once two more frames were drawn: a held press never
# showed, a closed menu stayed on, every fade stopped two frames short
# (docs/UI-QUALITY.md, "Frames that never reached the glass"). Only the Mesa
# packages, never a blanket upgrade for this: the others are not proven here.
# IPv4: apt hung on IPv6 to archive.raspberrypi.com on a wall (2026-11-29).
hadash_ensure_mesa() {
  grep -q "Raspberry Pi 5" /proc/device-tree/model 2>/dev/null || return 0
  local min=24.2 have
  have=$(dpkg-query -W -f='${Version}' libgl1-mesa-dri 2>/dev/null || true)
  if [[ -z "$have" ]] || dpkg --compare-versions "${have#*:}" lt "$min"; then
    echo "    Mesa ${have:-none} -> the repository's (>= $min)"
    apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends --only-upgrade \
      libgl1-mesa-dri libegl-mesa0 libgbm1 libglapi-mesa libglx-mesa0 mesa-vulkan-drivers mesa-vdpau-drivers \
      || echo "    Mesa not upgraded: the tail of frames in the frontend covers it"
    apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends mesa-libgallium 2>/dev/null || true
  fi
}
