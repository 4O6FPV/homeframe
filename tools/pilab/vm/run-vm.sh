#!/bin/bash
# Boot the lab disk under QEMU. A virtio GPU gives the guest a real DRM/KMS
# output (one connector, 800x480, no EDID: `wlr-randr` prints no make or
# model, as for a DSI panel); SSH is forwarded to 127.0.0.1:$SSH_PORT.
#
#   run-vm.sh <work-dir> [amd64|arm64]     (foreground; console in <work-dir>/console.log)
#
# amd64 runs under KVM. arm64 is emulated: one host core per guest CPU, flat
# out, for as long as it runs. Either is kept off the rest of the machine:
# lowest priority, and only the cores named in PILAB_CORES (default: the last
# two). Do not run it beside anything that is timed (a CI run).
#
# The kernel line has what a Pi's has for its splash: the screen's own console
# (tty1) and `splash`, so once the installer has put Plymouth and the theme
# in, the guest's later starts show the wordmark on the virtio GPU and the
# kiosk takes the display from it (#217; vm/splash_watch.py watches). Without
# `quiet`: the serial console (console.log) keeps the boot's text.
set -euo pipefail
WORK=${1:?work dir}
ARCH=${2:-amd64}
SSH_PORT=${SSH_PORT:-12222}
last=$(( $(nproc) - 1 ))
CORES=${PILAB_CORES:-$(( last - 1 )),$last}
common=(-smp "${CPUS:-2}" -m "${MEM:-1536}"
  -kernel "$WORK/vmlinuz-$ARCH" -initrd "$WORK/initrd-$ARCH"
  -drive "file=$WORK/root-$ARCH.img,format=raw,if=virtio,cache=unsafe"
  -device "virtio-gpu-pci,edid=off,xres=800,yres=480" -device virtio-keyboard-pci
  -netdev "user,id=n0,hostfwd=tcp:127.0.0.1:${SSH_PORT}-:22" -device virtio-net-pci,netdev=n0
  -display none -serial "file:$WORK/console.log" -monitor "unix:$WORK/monitor.sock,server,nowait")
SPLASH=${PILAB_SPLASH-splash plymouth.ignore-serial-consoles vt.global_cursor_default=0}
case "$ARCH" in
  amd64) exec nice -n 19 taskset -c "$CORES" qemu-system-x86_64 -enable-kvm -cpu host -vga none \
           -append "root=LABEL=pilab rw console=tty1 console=ttyS0 $SPLASH" "${common[@]}" ;;
  arm64) exec nice -n 19 taskset -c "$CORES" qemu-system-aarch64 -M virt -cpu max -accel tcg,thread=multi \
           -append "root=LABEL=pilab rw console=tty1 console=ttyAMA0 $SPLASH" "${common[@]}" ;;
  *) echo "amd64 or arm64" >&2; exit 2 ;;
esac
