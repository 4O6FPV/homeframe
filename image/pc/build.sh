#!/usr/bin/env bash
# Build the Homeframe mini PC installer: official Debian 13 netinst (amd64),
# checked against Debian's signed checksums, plus our preseed and the agent.
#
#   image/pc/build.sh                 -> image/pc/out/homeframe-pc-amd64.iso (+ .sha256)
#                                        and pc-amd64-packages.txt: every package
#                                        the ISO carries (`name version`): the
#                                        installer's own (its initrd) and the
#                                        ISO's pool. What the installer fetches
#                                        from Debian at install time is Debian's.
#   HF_EXTRA="homeframe/erase=true homeframe.server=http://host:8080" image/pc/build.sh
#                                     a TEST build (answers the erase question; never publish)
#
# Runs in Docker (debian:trixie), niced, on at most CI_CPUS cores. Signing is
# the release workflow's job (it has the key); this writes the sha256.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT="${OUT:-image/pc/out}"
NAME="${NAME:-homeframe-pc-amd64.iso}"
mkdir -p "$OUT"
# A build that answers the erase question must never look like a release.
if [[ "${HF_EXTRA:-}" == *homeframe/erase* && "$NAME" != *TEST* ]]; then
  echo "HF_EXTRA answers the erase question: NAME must contain TEST" >&2
  exit 2
fi
docker volume create homeframe-debian-iso >/dev/null
AGENT_TAR="$(mktemp)"; trap 'rm -f "$AGENT_TAR"' EXIT
git archive --format=tar HEAD agent > "$AGENT_TAR"
docker run --rm --cpus="${CI_CPUS:-3}" --cpu-shares=512 \
  -e HF_EXTRA="${HF_EXTRA:-}" -e NAME="$NAME" -e OWNER="$(id -u):$(id -g)" \
  -v "$AGENT_TAR:/src/agent.tar:ro" -v "$PWD/image/pc/files:/src/files:ro" \
  -v "$PWD/$OUT:/out" -v homeframe-debian-iso:/cache debian:trixie bash -euo pipefail -c '
    apt-get -o Acquire::ForceIPv4=true update -qq
    apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends \
      xorriso cpio gzip wget ca-certificates gpg gpgv debian-keyring >/dev/null
    base=https://cdimage.debian.org/debian-cd/current/amd64/iso-cd
    cd /cache
    wget -4 -q -O SHA512SUMS "$base/SHA512SUMS"
    wget -4 -q -O SHA512SUMS.sign "$base/SHA512SUMS.sign"
    # Debian CD signing key (in debian-keyring): the checksums are Debian'"'"'s.
    gpgv --keyring /usr/share/keyrings/debian-role-keys.gpg SHA512SUMS.sign SHA512SUMS
    iso=$(awk "/debian-13[.0-9]*-amd64-netinst.iso\$/ {print \$2}" SHA512SUMS | head -1)
    [ -n "$iso" ] || { echo "no Debian 13 netinst in SHA512SUMS"; exit 1; }
    sha512sum -c --ignore-missing --quiet SHA512SUMS 2>/dev/null || {
      echo "downloading $iso"; wget -4 -q -O "$iso" "$base/$iso"; sha512sum -c --ignore-missing --quiet SHA512SUMS; }
    echo "base: $iso"
    work=$(mktemp -d)
    # The preseed and our scripts ride in the initrd (loaded before anything asks).
    mkdir -p "$work/initrd/hf"
    cp /src/files/preseed.cfg "$work/initrd/preseed.cfg"
    cp /src/files/hf-disk.sh /src/files/hf-late.sh /src/files/hf-lib.sh /src/files/hf.templates "$work/initrd/hf/"
    # After netcfg (55) and the log copy (94save-logs): NetworkManager, no passphrase left.
    mkdir -p "$work/initrd/usr/lib/finish-install.d"
    install -m 0755 /src/files/hf-finish.sh "$work/initrd/usr/lib/finish-install.d/94zz-homeframe"
    xorriso -osirrox on -indev "/cache/$iso" -extract /install.amd/initrd.gz "$work/initrd.gz" >/dev/null 2>&1
    chmod u+w "$work/initrd.gz"
    # The package list (docs/SOURCE-OFFER.md): the installer'"'"'s udebs, from
    # Debian'"'"'s own initrd (before ours is appended), and the ISO'"'"'s pool.
    mkdir -p "$work/di"
    zcat "$work/initrd.gz" | (cd "$work/di" && cpio -id --quiet var/lib/dpkg/status)
    {
      awk "/^Package:/ {p=\$2} /^Version:/ {print p, \$2}" "$work/di/var/lib/dpkg/status"
      xorriso -indev "/cache/$iso" -find /pool -type f -name "*deb" 2>/dev/null \
        | sed -E "s|^.*/||; s|.\$||; s|_[^_]*\$||; s|_| |; s|%3a|:|g"
    } | sort -u > "$work/packages.txt"
    [ "$(wc -l < "$work/packages.txt")" -gt 50 ] || { echo "the package list is too short"; exit 1; }
    (cd "$work/initrd" && find . | cpio -o -H newc --quiet | gzip -9) >> "$work/initrd.gz"
    # The agent, without tests or caches; no key and no server in it.
    mkdir -p "$work/iso/homeframe"
    # Only what git tracks (an archive made on the host): no local venv, token or key.
    tar -xf /src/agent.tar -C "$work/iso/homeframe"
    rm -rf "$work/iso/homeframe/agent/tests" "$work/iso/homeframe/agent/update-key.pem"
    sed "s#__EXTRA__#$HF_EXTRA#" /src/files/grub.cfg > "$work/grub.cfg"
    sed "s#__EXTRA__#$HF_EXTRA#" /src/files/isolinux.cfg > "$work/isolinux.cfg"
    rm -f "/out/$NAME" "/out/$NAME.sha256"
    # Same boot records as Debian'"'"'s (BIOS and UEFI, hybrid USB), our files mapped in.
    xorriso -indev "/cache/$iso" -outdev "/out/$NAME" \
      -map "$work/initrd.gz" /install.amd/initrd.gz \
      -map "$work/grub.cfg" /boot/grub/grub.cfg \
      -map "$work/isolinux.cfg" /isolinux/isolinux.cfg \
      -map "$work/iso/homeframe" /homeframe \
      -volid HOMEFRAME -boot_image any replay 2>&1 | grep -E "^xorriso : (FAILURE|SORRY)" && exit 1
    cp "$work/packages.txt" /out/pc-amd64-packages.txt
    cd /out && sha256sum "$NAME" > "$NAME.sha256"
    chown "$OWNER" "/out/$NAME" "/out/$NAME.sha256" /out/pc-amd64-packages.txt
    ls -l "/out/$NAME"; cat "$NAME.sha256"
  '
