#!/usr/bin/env bash
# Install a TEST ISO into a QEMU/KVM virtual PC, then boot it from its disk:
#
#   image/pc/test-vm.sh install out/homeframe-pc-amd64-text-TEST.iso   # until the installer reboots
#   image/pc/test-vm.sh boot                                      # the installed PC
#   image/pc/test-vm.sh shot NAME                                 # out/vm/NAME.png of the screen
#   image/pc/test-vm.sh key down down ret                         # press keys (QEMU's names)
#   image/pc/test-vm.sh type 'some text'                          # type text (US keyboard)
#   image/pc/test-vm.sh link on|off                               # plug or unplug the network cable
#   image/pc/test-vm.sh wait 'TEXT' [SECONDS]                     # until the serial log has TEXT
#   image/pc/test-vm.sh stop                                      # remove the VM's container
#
# UEFI (OVMF), virtio GPU and disk, 4 GB, user networking; also joined to
# $HF_TEST_NETWORK when set (a staging server's network). Niced, CI_CPUS cores.
#
# HF_VM_NET, for install and boot, is the PC's network:
#   user    (default) one network card, cable in
#   nolink  one network card, no cable (`link on` plugs it in)
#   nodhcp  one network card, cable in, nothing at its other end that gives
#           an address ("Your network did not give this PC an address")
#   offline one network card, cable in, an address, a router and a name
#           server, no way out to the internet ("This PC cannot reach the
#           internet")
#   static  one network card, cable in, no DHCP, but a router at 10.0.2.2
#           (the VM's container, passing on to the internet) and the
#           addresses 10.0.2.0/24: type the network settings by hand
#           (address 10.0.2.50/24, router 10.0.2.2, name server 1.1.1.1)
#   wifi    for an ISO built with HF_TEST_WIFI=1 (build.sh): two cards, one
#           with no cable, the other taken by the ISO's pretend access point
#           as its uplink, so the installer has Wi-Fi only. Such an ISO also
#           writes the installer's log to out/vm/serial-install.log.
# test-wifi.sh runs a whole Wi-Fi install this way.
set -euo pipefail
cd "$(dirname "$0")"
VM="$PWD/out/vm"; mkdir -p "$VM"
mode="${1:?install|boot|shot|key|type|link|wait|stop}"
monitor() { docker exec -i homeframe-test-vm socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null; }
case "$mode" in
  stop) docker rm -f homeframe-test-vm >/dev/null 2>&1 || true; exit 0 ;;
  shot)
    docker exec homeframe-test-vm sh -c "echo 'screendump /vm/${2:-screen}.ppm' | socat - UNIX-CONNECT:/vm/monitor.sock >/dev/null; \
      pnmtopng /vm/${2:-screen}.ppm > /vm/${2:-screen}.png && rm /vm/${2:-screen}.ppm"
    echo "$VM/${2:-screen}.png"; exit 0 ;;
  key)
    shift
    for k in "$@"; do echo "sendkey $k" | monitor; sleep 0.2; done
    exit 0 ;;
  type)
    text="${2?the text to type}"
    for ((i = 0; i < ${#text}; i++)); do
      c="${text:i:1}"
      case "$c" in
        [a-z0-9]) k="$c" ;;
        [A-Z]) k="shift-${c,,}" ;;
        ' ') k=spc ;; '-') k=minus ;; '_') k=shift-minus ;; ',') k=comma ;; '.') k=dot ;;
        '/') k=slash ;; ';') k=semicolon ;; ':') k=shift-semicolon ;; "'") k=apostrophe ;; '=') k=equal ;; '!') k=shift-1 ;;
        *) echo "type: no key for '$c'" >&2; exit 2 ;;
      esac
      echo "sendkey $k" | monitor; sleep 0.1
    done
    exit 0 ;;
  link)
    echo "set_link n0 ${2:?on|off}" | monitor; exit 0 ;;
  wait)
    text="${2:?the text to wait for}"; left="${3:-600}"
    until grep -qF -e "$text" "$VM"/serial-*.log 2>/dev/null; do
      left=$((left - 2)); [[ $left -gt 0 ]] || { echo "not seen: $text" >&2; exit 1; }
      sleep 2
    done
    exit 0 ;;
esac
iso_args=()
if [[ "$mode" == install ]]; then
  iso="$(realpath "${2:?the ISO to install}")"
  rm -f "$VM/disk.qcow2" "$VM/vars.fd"
  iso_args=(-v "$iso:/install.iso:ro")
fi
docker_net=()
case "${HF_VM_NET:-user}" in
  user) net="-netdev user,id=n0 -device virtio-net-pci,netdev=n0"; unplug="" ;;
  nolink) net="-netdev user,id=n0 -device virtio-net-pci,netdev=n0"; unplug="n0" ;;
  nodhcp) net="-netdev hubport,id=n0,hubid=1 -device virtio-net-pci,netdev=n0"; unplug="" ;;
  # Not QEMU's restrict=on: that gives an address with no router and no name
  # server, which is "no address" to the installer. Here the PC gets all
  # three, and the VM's container has no network to pass anything on to.
  offline) net="-netdev user,id=n0 -device virtio-net-pci,netdev=n0"; unplug=""; docker_net=(--network none) ;;
  wifi) net="-netdev user,id=n0 -device virtio-net-pci,netdev=n0,mac=52:54:00:aa:bb:02"
        net+=" -netdev user,id=n1 -device virtio-net-pci,netdev=n1,mac=52:54:00:aa:bb:01"; unplug="n0" ;;
  static) net="-netdev tap,id=n0,ifname=tap0,script=no,downscript=no -device virtio-net-pci,netdev=n0"; unplug=""
          docker_net=(--cap-add NET_ADMIN --device /dev/net/tun --sysctl net.ipv4.ip_forward=1) ;;
  *) echo "HF_VM_NET: user, nolink, nodhcp, offline, static or wifi" >&2; exit 2 ;;
esac
docker rm -f homeframe-test-vm >/dev/null 2>&1 || true
rm -f "$VM/monitor.sock" "$VM/serial-$mode.log"
# QEMU and its tools, installed once (a local image, never pushed; test-vm-live.sh's).
docker image inspect homeframe-local/vm-tools >/dev/null 2>&1 || docker build -q -t homeframe-local/vm-tools - >/dev/null <<'DOCKERFILE'
FROM debian:trixie
RUN apt-get -o Acquire::ForceIPv4=true update -qq && apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends \
    qemu-system-x86 qemu-utils ovmf socat netpbm && rm -rf /var/lib/apt/lists/*
DOCKERFILE
docker run -d --name homeframe-test-vm --cpus="${CI_CPUS:-3}" --cpu-shares=512 --device /dev/kvm \
  -e NET="$net" -e UNPLUG="$unplug" -e HF_VM_MEM="${HF_VM_MEM:-4096}" "${docker_net[@]}" \
  -v "$VM:/vm" "${iso_args[@]}" homeframe-local/vm-tools bash -euo pipefail -c '
    if [ "${NET#*tap0}" != "$NET" ]; then
      command -v iptables >/dev/null && command -v ip >/dev/null || { apt-get -o Acquire::ForceIPv4=true update -qq && apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends iptables iproute2; } >/dev/null 2>&1
      ip tuntap add tap0 mode tap; ip addr add 10.0.2.2/24 dev tap0; ip link set tap0 up
      iptables -t nat -A POSTROUTING -s 10.0.2.0/24 -j MASQUERADE
    fi
    [ -f /vm/disk.qcow2 ] || qemu-img create -f qcow2 /vm/disk.qcow2 16G >/dev/null
    [ -f /vm/vars.fd ] || cp /usr/share/OVMF/OVMF_VARS_4M.fd /vm/vars.fd
    cd=(); [ -f /install.iso ] && cd=(-drive file=/install.iso,media=cdrom,readonly=on -boot order=dc)
    # A card with no cable: unplugged before the PC starts (-S, then the monitor).
    hold=(); [ -z "$UNPLUG" ] || hold=(-S)
    # shellcheck disable=SC2086
    exec nice -n 10 qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 2 -m ${HF_VM_MEM:-4096} \
      -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
      -drive if=pflash,format=raw,file=/vm/vars.fd \
      -drive file=/vm/disk.qcow2,if=virtio "${cd[@]}" "${hold[@]}" \
      -vga virtio -display none -monitor unix:/vm/monitor.sock,server,nowait \
      $NET -serial file:/vm/serial-'"$mode"'.log -no-reboot
  ' >/dev/null
if [[ -n "$unplug" ]]; then
  for _ in $(seq 1 150); do [[ -S "$VM/monitor.sock" ]] && break; sleep 2; done
  [[ -S "$VM/monitor.sock" ]] || { echo "the VM did not start: docker logs homeframe-test-vm" >&2; exit 1; }
  printf 'set_link %s off\ncont\n' "$unplug" | monitor
fi
[[ -n "${HF_TEST_NETWORK:-}" ]] && docker network connect "$HF_TEST_NETWORK" homeframe-test-vm
echo "started ($mode); docker logs -f homeframe-test-vm"
