# shellcheck shell=bash
# A mini PC (x86-64 Debian): the GPU's firmware and video decoding. Sourced by
# install.sh. Nothing happens on a Raspberry Pi, or anything not x86-64.
#
# An AMD iGPU without its firmware never starts amdgpu: the kernel falls back
# to simpledrm and the kiosk draws every frame on the CPU (the light tier).
# The firmware is in Debian's non-free-firmware component, which the Debian
# installer enables by default since Debian 12; where it is not enabled the
# package has no candidate and this says so instead of failing the install.
# IPv4, as every apt call here (install.sh's note).
HADASH_PCI_ROOT="${HADASH_PCI_ROOT:-/sys/bus/pci/devices}"

# Display controllers by PCI vendor: "amd", "intel", "nvidia", one per line.
hadash_pc_gpu_vendors() {
  local dev class vendor
  for dev in "$HADASH_PCI_ROOT"/*; do
    [[ -r "$dev/class" && -r "$dev/vendor" ]] || continue
    class="$(cat "$dev/class")"
    [[ "$class" == 0x03* ]] || continue
    vendor="$(cat "$dev/vendor")"
    case "$vendor" in
      0x1002) echo amd ;;
      0x8086) echo intel ;;
      0x10de) echo nvidia ;;
    esac
  done | sort -u
}

_hadash_has_candidate() { # package
  # Captured first: `| grep -q` under pipefail fails on apt-cache's SIGPIPE.
  local policy
  policy="$(apt-cache policy "$1" 2>/dev/null || true)"
  [[ "$policy" == *"Candidate: "[0-9]* ]]
}

hadash_ensure_pc_graphics() {
  local arch
  arch="${HADASH_ARCH:-$(dpkg --print-architecture 2>/dev/null || uname -m)}"
  [[ "$arch" == amd64 || "$arch" == x86_64 ]] || return 0
  local apt=(apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends)
  local vendors want=() pkg
  # Building an image: the build machine's PCI devices say nothing about the
  # PC it will run on, so everything a mini PC may need (AMD and Intel alike).
  if [[ "${IMAGE:-0}" -eq 1 ]]; then
    vendors=$'amd\nintel'
  else
    vendors="$(hadash_pc_gpu_vendors)"
  fi
  if grep -qx amd <<<"$vendors"; then
    want+=(mesa-va-drivers firmware-amd-graphics)
  fi
  if grep -qx intel <<<"$vendors"; then
    # firmware-intel-graphics is trixie's name; bookworm's is firmware-misc-nonfree.
    want+=(intel-media-va-driver firmware-intel-graphics firmware-misc-nonfree)
  fi
  [[ ${#want[@]} -gt 0 ]] || return 0
  local have=()
  for pkg in "${want[@]}"; do
    if _hadash_has_candidate "$pkg"; then
      have+=("$pkg")
    elif [[ "$pkg" == firmware-* && "$pkg" != firmware-misc-nonfree ]]; then
      echo "    $pkg is not available: add 'non-free-firmware' to the apt sources for full graphics"
    fi
  done
  [[ ${#have[@]} -gt 0 ]] || return 0
  echo "    mini PC graphics: ${have[*]}"
  "${apt[@]}" "${have[@]}" || echo "    graphics packages not installed: the screen may draw in software"
}
