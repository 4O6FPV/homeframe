#!/usr/bin/env bash
# Install a TEST ISO into a QEMU/KVM virtual PC, then boot it from its disk:
#
#   image/pc/test-vm.sh install out/homeframe-pc-amd64-TEST.iso   # until the installer reboots
#   image/pc/test-vm.sh boot                                      # the installed PC
#   image/pc/test-vm.sh shot NAME                                 # out/vm/NAME.png of the screen
#
# UEFI (OVMF), virtio GPU and disk, 4 GB, user networking; also joined to
# $HF_TEST_NETWORK when set (a staging server's network). Niced, CI_CPUS cores.
set -euo pipefail
cd "$(dirname "$0")"
VM="$PWD/out/vm"; mkdir -p "$VM"
mode="${1:?install|boot|shot}"
if [[ "$mode" == shot ]]; then
  docker exec homeframe-test-vm sh -c "echo 'screendump /vm/${2:-screen}.ppm' | socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null; \
    pnmtopng /vm/${2:-screen}.ppm > /vm/${2:-screen}.png && rm /vm/${2:-screen}.ppm"
  echo "$VM/${2:-screen}.png"; exit 0
fi
iso_args=()
if [[ "$mode" == install ]]; then
  iso="$(realpath "${2:?the ISO to install}")"
  rm -f "$VM/disk.qcow2" "$VM/vars.fd"
  iso_args=(-v "$iso:/install.iso:ro")
fi
docker rm -f homeframe-test-vm >/dev/null 2>&1 || true
docker run -d --name homeframe-test-vm --cpus="${CI_CPUS:-3}" --cpu-shares=512 --device /dev/kvm \
  -v "$VM:/vm" "${iso_args[@]}" debian:trixie bash -euo pipefail -c '
    apt-get -o Acquire::ForceIPv4=true update -qq
    apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends qemu-system-x86 qemu-utils ovmf socat netpbm >/dev/null
    [ -f /vm/disk.qcow2 ] || qemu-img create -f qcow2 /vm/disk.qcow2 16G >/dev/null
    [ -f /vm/vars.fd ] || cp /usr/share/OVMF/OVMF_VARS_4M.fd /vm/vars.fd
    cd=(); [ -f /install.iso ] && cd=(-drive file=/install.iso,media=cdrom,readonly=on -boot order=dc)
    exec nice -n 10 qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 2 -m 4096 \
      -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
      -drive if=pflash,format=raw,file=/vm/vars.fd \
      -drive file=/vm/disk.qcow2,if=virtio "${cd[@]}" \
      -vga virtio -display none -monitor unix:/vm/monitor.sock,server,nowait \
      -nic user,model=virtio-net-pci -serial file:/vm/serial-'"$mode"'.log -no-reboot
  ' >/dev/null
[[ -n "${HF_TEST_NETWORK:-}" ]] && docker network connect "$HF_TEST_NETWORK" homeframe-test-vm
echo "started ($mode); docker logs -f homeframe-test-vm"
