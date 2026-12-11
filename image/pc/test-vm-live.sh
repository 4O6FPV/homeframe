#!/usr/bin/env bash
# Drive the setup stick (image/pc/build-live.sh) in a QEMU/KVM virtual PC:
#
#   image/pc/test-vm-live.sh live out/homeframe-pc-amd64-TEST.iso
#                                    start from the stick (a USB disk), with a
#                                    blank 16 GB internal disk and NO network
#   image/pc/test-vm-live.sh boot    start the installed PC from its disk (no stick)
#   image/pc/test-vm-live.sh shot NAME          out/vm/NAME.png of the screen
#   image/pc/test-vm-live.sh click X Y          a tap at X,Y (pixels of the screenshot)
#   image/pc/test-vm-live.sh key ret|tab|...    one key (QEMU's names)
#   image/pc/test-vm-live.sh type 'text'        typed on the keyboard
#   image/pc/test-vm-live.sh sh 'command'       TEST builds: run it in the root shell
#                                               on the serial port, print what it said
#   image/pc/test-vm-live.sh stop
#
# FIRMWARE=bios   legacy BIOS (SeaBIOS) rather than UEFI (OVMF)
# FIRMWARE=secure UEFI with Secure Boot on (Microsoft's keys enrolled)
# DISKS=0         no internal disk (the "no disk" screen); DISKS=2 adds a second
# VGA=virtio      the virtio GPU (default std: with virtio, QEMU's screenshots miss
#                 partial screen updates, so they can show a stale picture)
# KEEP=1          `live` keeps the disk that is there (start the stick again)
# NET=user        `boot` only: QEMU's user network (the installed PC online)
# HF_VM_NAME=...  the VM's container name (default homeframe-test-vm-live), so two
#                 people's VMs on one machine do not stop each other
#
# Niced, CI_CPUS cores, 4 GB (HF_VM_MEM in MB). Never on the CI runner.
set -euo pipefail
cd "$(dirname "$0")"
VM="$PWD/out/vm"; mkdir -p "$VM"
C="${HF_VM_NAME:-homeframe-test-vm-live}"
mode="${1:?live|boot|shot|click|key|type|sh|stop}"
hmp() { docker exec "$C" sh -c "echo '$1' | socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null"; }
keyname() { # one character -> QEMU's sendkey name
  case "$1" in
    [a-z0-9]) echo "$1" ;; [A-Z]) echo "shift-$(echo "$1" | tr 'A-Z' 'a-z')" ;;
    ' ') echo spc ;; -) echo minus ;; .) echo dot ;; /) echo slash ;; _) echo shift-minus ;;
    :) echo shift-semicolon ;; '=') echo equal ;; ,) echo comma ;; '!') echo shift-1 ;; '@') echo shift-2 ;;
    *) echo "no key for '$1'" >&2; return 1 ;;
  esac
}
case "$mode" in
  shot)
    docker exec "$C" sh -c "echo 'screendump /vm/${2:-screen}.ppm' | socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null; sleep 0.5; \
      pnmtopng /vm/${2:-screen}.ppm > /vm/${2:-screen}.png 2>/dev/null && rm /vm/${2:-screen}.ppm"
    echo "$VM/${2:-screen}.png"; exit 0 ;;
  key) hmp "sendkey $2"; exit 0 ;;
  type)
    text="$2"
    for ((i = 0; i < ${#text}; i++)); do hmp "sendkey $(keyname "${text:i:1}")"; sleep 0.08; done
    exit 0 ;;
  click)
    # Absolute pointer (the USB tablet): 0..32767 across the screen.
    docker exec "$C" sh -c "
      size=\$(echo 'screendump /vm/.size.ppm' | socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null; sleep 0.3; sed -n 2p /vm/.size.ppm)
      w=\${size% *}; h=\${size#* }; x=\$(( $2 * 32767 / w )); y=\$(( $3 * 32767 / h ))
      { echo '{\"execute\":\"qmp_capabilities\"}'; sleep 0.2
        echo '{\"execute\":\"input-send-event\",\"arguments\":{\"events\":[{\"type\":\"abs\",\"data\":{\"axis\":\"x\",\"value\":'\$x'}},{\"type\":\"abs\",\"data\":{\"axis\":\"y\",\"value\":'\$y'}}]}}'; sleep 0.3
        echo '{\"execute\":\"input-send-event\",\"arguments\":{\"events\":[{\"type\":\"btn\",\"data\":{\"down\":true,\"button\":\"left\"}}]}}'; sleep 0.15
        echo '{\"execute\":\"input-send-event\",\"arguments\":{\"events\":[{\"type\":\"btn\",\"data\":{\"down\":false,\"button\":\"left\"}}]}}'; sleep 0.2
      } | socat - UNIX-CONNECT:/vm/qmp.sock >/dev/null"
    exit 0 ;;
  sh)
    # A marker before and after, then what the serial log holds between them.
    tag="hf$RANDOM$RANDOM"
    docker exec -e CMD="$2" -e TAG="$tag" -e WAIT="${WAIT:-60}" "$C" sh -c '
      printf "echo %s-st\"\"art; %s; echo %s-e\"\"nd-\$?\n" "$TAG" "$CMD" "$TAG" | socat - UNIX-CONNECT:/vm/serial.sock
      for _ in $(seq 1 $((WAIT * 2))); do grep -aq "$TAG-end-" /vm/serial.log && break; sleep 0.5; done
      tr -d "\r" < /vm/serial.log | sed -n "/$TAG-start/,/$TAG-end-/p" | sed "1d"'
    exit 0 ;;
  stop) docker rm -f "$C" >/dev/null 2>&1 || true; exit 0 ;;
esac
args=()
if [[ "$mode" == live ]]; then
  iso="$(realpath "${2:?the ISO to start from}")"
  [[ "${KEEP:-0}" == 1 ]] || rm -f "$VM"/live-disk*.qcow2 "$VM/live-vars.fd"
  args=(-v "$iso:/install.iso:ro")
fi
docker rm -f "$C" >/dev/null 2>&1 || true
rm -f "$VM/serial.log" "$VM/monitor.sock"
# QEMU and its tools, installed once (a local image, never pushed).
docker image inspect homeframe-local/vm-tools >/dev/null 2>&1 || docker build -q -t homeframe-local/vm-tools - >/dev/null <<'DOCKERFILE'
FROM debian:trixie
RUN apt-get -o Acquire::ForceIPv4=true update -qq && apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends \
    qemu-system-x86 qemu-utils ovmf socat netpbm && rm -rf /var/lib/apt/lists/*
DOCKERFILE
docker run -d --name "$C" --cpus="${CI_CPUS:-3}" --cpu-shares=512 --device /dev/kvm \
  -e VGA="${VGA:-std}" -e FIRMWARE="${FIRMWARE:-uefi}" -e DISKS="${DISKS:-1}" -e NET="${NET:-none}" -e MODE="$mode" -e HF_VM_MEM="${HF_VM_MEM:-4096}" \
  -v "$VM:/vm" "${args[@]}" homeframe-local/vm-tools bash -euo pipefail -c '
    fw=()
    if [ "$FIRMWARE" != bios ]; then
      code=/usr/share/OVMF/OVMF_CODE_4M.fd; vars=/usr/share/OVMF/OVMF_VARS_4M.fd
      if [ "$FIRMWARE" = secure ]; then code=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd; vars=/usr/share/OVMF/OVMF_VARS_4M.ms.fd; fi
      [ -f /vm/live-vars.fd ] || cp "$vars" /vm/live-vars.fd
      fw=(-drive if=pflash,format=raw,readonly=on,file=$code -drive if=pflash,format=raw,file=/vm/live-vars.fd)
      [ "$FIRMWARE" = secure ] && fw+=(-global driver=cfi.pflash01,property=secure,value=on -machine smm=on)
    fi
    disks=()
    for n in $(seq 1 "$DISKS"); do
      [ -f /vm/live-disk$n.qcow2 ] || qemu-img create -f qcow2 /vm/live-disk$n.qcow2 16G >/dev/null
      disks+=(-drive file=/vm/live-disk$n.qcow2,if=none,id=d$n -device virtio-blk-pci,drive=d$n,bootindex=$((n + 1)))
    done
    stick=()
    [ -f /install.iso ] && stick=(-drive if=none,id=stick,file=/install.iso,format=raw,readonly=on -device usb-storage,drive=stick,bootindex=1)
    nic=(-nic none); [ "$NET" = user ] && nic=(-nic user,model=virtio-net-pci)
    exec nice -n 10 qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 2 -m ${HF_VM_MEM:-4096} \
      "${fw[@]}" -device qemu-xhci -device usb-tablet -device usb-kbd "${stick[@]}" "${disks[@]}" \
      -vga "$VGA" -display none -monitor unix:/vm/monitor.sock,server,nowait -qmp unix:/vm/qmp.sock,server,nowait \
      "${nic[@]}" -chardev socket,id=ser,path=/vm/serial.sock,server=on,wait=off,logfile=/vm/serial.log -serial chardev:ser
  ' >/dev/null
# A staging server's Docker network, for the installed PC to find one (NET=user).
[[ -n "${HF_TEST_NETWORK:-}" ]] && docker network connect "$HF_TEST_NETWORK" "$C"
for _ in $(seq 1 40); do [[ -S "$VM/monitor.sock" ]] && break; sleep 0.25; done
echo "started ($mode); docker logs -f $C"
