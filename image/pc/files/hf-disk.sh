#!/bin/sh
# partman/early_command: choose the disk and ask once. Runs in the installer
# (busybox). A candidate is an internal disk: not removable, not USB, not the
# medium this installer started from, not part of a RAID/LVM set (holders),
# at least 8 GB. NVMe is preferred, then the largest. One obvious disk: one
# yes/no question. Several: the same question as a list, the person picks.
# HF_ROOT: a test's fake /sys, /proc and debconf (image/tests); empty here.
R="${HF_ROOT:-}"
. "$R/usr/share/debconf/confmodule"
debconf-loadtemplate homeframe "$R/hf/hf.templates"
# Never carry on past "No" (poweroff -f does not come back on a real PC).
stop() { poweroff -f; exit 1; }

# The installer's own medium: the disk behind /cdrom, whatever its naming
# (sdb1, nvme1n1p1, mmcblk1p1), through loop/dm if it is an ISO on a stick.
media_dev=$(sed -n 's#^\(/dev/[^ ]*\) /cdrom .*#\1#p' "$R/proc/mounts" | head -1)
media=""
if [ -n "$media_dev" ]; then
  m=$(basename "$(readlink -f "$media_dev")")
  for s in "$R/sys/class/block/$m/slaves/"*; do [ -e "$s" ] && m=${s##*/}; done
  media=$(basename "$(readlink -f "$R/sys/class/block/$m/..")")
  [ -d "$R/sys/block/$m" ] && media=$m
fi

# One line per candidate: "rank size name bus"; rank 1 = NVMe, 2 = the rest.
list=""
for dev in "$R"/sys/block/*; do
  name=${dev##*/}
  case "$name" in nvme[0-9]*n[0-9]*|sd*|vd*|mmcblk[0-9]|hd*) ;; *) continue ;; esac
  case "$name" in *boot*|*rpmb*|nvme*c[0-9]*n*) continue ;; esac
  # Never a USB disk (a backup drive, a USB SSD holding this installer).
  case "$(readlink -f "$dev")" in */usb*) continue ;; esac
  [ "$name" = "$media" ] && continue
  [ "$(cat "$dev/removable" 2>/dev/null)" = 1 ] && continue
  # A member of a RAID or LVM set (something holds the whole disk).
  [ -n "$(ls -A "$dev/holders" 2>/dev/null)" ] && continue
  size=$(cat "$dev/size" 2>/dev/null || echo 0)
  # At least 8 GB (512-byte sectors).
  [ "$size" -ge 16777216 ] || continue
  case "$name" in
    nvme*) rank=1 bus=NVMe ;;
    mmcblk*) rank=2 bus=eMMC ;;
    vd*) rank=2 bus=virtio ;;
    *) rank=2
       case "$(readlink -f "$dev")" in */ata[0-9]*) bus=SATA ;; *) bus=SCSI ;; esac ;;
  esac
  list="$list$rank $size $name $bus
"
done
list=$(printf '%s' "$list" | sed '/^$/d' | sort -k1,1n -k2,2nr)

if [ -z "$list" ]; then
  db_input critical homeframe/nodisk || true
  db_go || true
  stop
fi

# "Model - 500 GB NVMe - /dev/nvme0n1"; no commas (", " separates debconf choices).
describe() {
  model=$(cat "$R/sys/block/$1/device/model" 2>/dev/null || cat "$R/sys/block/$1/device/name" 2>/dev/null)
  model=$(printf '%s' "$model" | tr -d ',\\' | sed 's/^ *//; s/ *$//')
  echo "${model:-Disk} - $(($2 / 2097152)) GB $3 - /dev/$1"
}

best=$(echo "$list" | head -1 | cut -d' ' -f3)
count=$(echo "$list" | wc -l)
nvme=$(echo "$list" | grep -c '^1 ')

# A test build answers on the kernel command line (homeframe/erase=true): no
# question at all, the preferred disk.
db_fget homeframe/erase seen
answered=$RET

if [ "$count" -eq 1 ] || [ "$nvme" -eq 1 ]; then
  # One obvious disk (the only one, or the only NVMe).
  # shellcheck disable=SC2046
  set -- $(echo "$list" | head -1)
  db_subst homeframe/erase DISK "$(describe "$3" "$2" "$4")"
  if [ "$answered" != true ]; then
    db_input critical homeframe/erase || true
    db_go || true
  fi
  db_get homeframe/erase
  [ "$RET" = true ] || stop
else
  # Several: every candidate on one list, the preferred one first and chosen.
  choices=""; first=""
  while read -r _rank size name bus; do
    d=$(describe "$name" "$size" "$bus")
    [ -n "$first" ] || first="$d"
    choices="$choices$d, "
  done <<EOF
$list
EOF
  none="Do not install: switch the PC off"
  if [ "$answered" != true ]; then
    db_subst homeframe/erase_which CHOICES "$choices$none"
    db_set homeframe/erase_which "$first"
    db_input critical homeframe/erase_which || true
    db_go || true
    db_get homeframe/erase_which
    best=$(echo "$RET" | sed -n 's#.* - /dev/\([^ ]*\)$#\1#p')
    # Only a disk from the list (never whatever the answer happens to name).
    if [ -z "$best" ] || ! echo "$list" | cut -d' ' -f3 | grep -qx "$best"; then stop; fi
  fi
fi

db_set partman-auto/disk "/dev/$best"
db_set grub-installer/bootdev "/dev/$best"
