#!/usr/bin/env bash
#
# Build the Homeframe Raspberry Pi image (docs/help/images.md).
#
#   image/pi/build.sh [--out DIR] [--cpus N] [--keep] [--no-lock]
#
# Raspberry Pi OS Lite (64-bit) from Raspberry Pi's own builder, pi-gen, pinned
# below, plus one stage of ours (stage-homeframe: the agent in pairing mode,
# Mesa, the boot splash, SD-card settings, checks). pi-gen runs in Docker
# (its build-docker.sh) and needs a privileged container; on an x86 machine
# the arm64 root runs under QEMU (binfmt), which is slow: 1-3 hours.
#
# Writes to DIR (default image/pi/out):
#   homeframe-pi-arm64.img.xz         the image (Imager writes it as it is)
#   homeframe-pi-arm64.img.xz.sha256  its SHA-256, `sha256sum -c` format
#   homeframe-pi-arm64.img.xz.sig     ed25519 signature of the .sha256 file,
#                                     only when a signing key is given
#   os_list_homeframe.json            the Imager list (image/imager), and the
#   homeframe.rpi-imager-manifest     same list as a file Imager opens
#   homeframe-icon.svg                the list's icon
#   homeframe-pi-arm64.info, packages-homeframe-pi-arm64.diff: what is in it
#   pi-arm64-packages.txt             every package and version in the image
#                                     (`name version`), attached to the release
#
# Environment:
#   HOMEFRAME_IMAGE_SIGNING_KEY       ed25519 private key (PEM text), or
#   HOMEFRAME_IMAGE_SIGNING_KEY_FILE  a path to one. Never committed.
#   HOMEFRAME_IMAGES_URL              where the files will be downloaded from
#                                     (the Imager list's addresses)
#   HOMEFRAME_IMAGE_VERSION           written to /etc/homeframe-image (default:
#                                     the agent's version)
#   HOMEFRAME_CI_STATE                the CI state dir whose lock this holds
#                                     (scripts/ci.sh; default ~/.local/state/homeframe-ci)
#   HOMEFRAME_MAX_LOAD                wait while the 1-minute load is above it (8)
#   HOMEFRAME_ALLOW_NO_AGENT=1        test builds only: go on when install.sh
#                                     cannot install in image mode
#   HOMEFRAME_ALLOW_DIRTY=1           test builds only: build although tracked
#                                     files have uncommitted changes. The image
#                                     is always the committed HEAD (git archive);
#                                     the changes are NOT in it.
#   HOMEFRAME_PIGEN_CACHE             where pi-gen is checked out
#                                     (default ~/.cache/homeframe-image)
#
# Shared machines: the build holds the same lock as scripts/ci.sh (one heavy
# job at a time), runs nice -n 19, and the container gets at most --cpus cores
# (default 3) at a low CPU weight.

set -euo pipefail

# pi-gen, arm64 branch, at a release tag (the one Raspberry Pi built the
# 2026-10-06 Raspberry Pi OS Trixie images from). The commit is checked: a
# moved tag stops the build.
PI_GEN_REPO="https://github.com/RPi-Distro/pi-gen"
PI_GEN_TAG="2026-10-06-raspios-trixie-arm64"
PI_GEN_COMMIT="b2cd98a9ee08a31ef7d0110ed09f2492bbd972ec"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUT="$HERE/out"
CPUS=3
KEEP=0
LOCK=1
NAME=homeframe-pi-arm64

usage() { sed -n '2,/^set -euo/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --cpus) CPUS="$2"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --no-lock) LOCK=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[[ "$CPUS" =~ ^[1-9][0-9]*$ ]] || { echo "--cpus takes a number" >&2; exit 2; }
for tool in docker git xz sha256sum python3 flock tar; do
  command -v "$tool" >/dev/null || { echo "build.sh needs $tool" >&2; exit 1; }
done
# The image is the committed tree, named by its commit in /etc/homeframe-image.
COMMIT="$(git -C "$REPO" rev-parse --verify HEAD)"
if [[ -n "$(git -C "$REPO" status --porcelain --untracked-files=no)" ]]; then
  if [[ "${HOMEFRAME_ALLOW_DIRTY:-0}" != "1" ]]; then
    echo "build.sh: tracked files have uncommitted changes; commit them (the image is built from HEAD)," >&2
    echo "          or set HOMEFRAME_ALLOW_DIRTY=1 for a test build of HEAD without them" >&2
    exit 1
  fi
  echo "build.sh: WARNING uncommitted changes are NOT in this image (HEAD $COMMIT)" >&2
fi
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

# One heavy job at a time on this machine (the lock scripts/ci.sh takes).
if [[ "$LOCK" -eq 1 ]]; then
  STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
  mkdir -p "$STATE"
  exec 9>"$STATE/lock"
  if ! flock -n 9; then
    echo "build.sh: waiting for $STATE/lock (another heavy job is running)"
    flock 9
  fi
fi
max_load="${HOMEFRAME_MAX_LOAD:-8}"
while awk -v max="$max_load" '{exit !($1 > max)}' /proc/loadavg; do
  echo "build.sh: load $(cut -d' ' -f1 /proc/loadavg) is above $max_load; waiting"
  sleep 60
done

# pi-gen, checked out once and reset to the pinned commit each build.
CACHE="${HOMEFRAME_PIGEN_CACHE:-$HOME/.cache/homeframe-image}"
PIGEN="$CACHE/pi-gen"
if [[ ! -d "$PIGEN/.git" ]]; then
  mkdir -p "$CACHE"
  git clone --quiet --branch "$PI_GEN_TAG" --depth 1 "$PI_GEN_REPO" "$PIGEN"
fi
git -C "$PIGEN" fetch --quiet --depth 1 origin "refs/tags/$PI_GEN_TAG:refs/tags/$PI_GEN_TAG" 2>/dev/null || true
git -C "$PIGEN" checkout --quiet --force "$PI_GEN_TAG"
git -C "$PIGEN" clean --quiet -fdx -e work -e deploy
have="$(git -C "$PIGEN" rev-parse HEAD)"
if [[ "$have" != "$PI_GEN_COMMIT" ]]; then
  echo "build.sh: $PI_GEN_TAG is $have, expected $PI_GEN_COMMIT; refusing a moved tag" >&2
  exit 1
fi

# Our stage and the agent as committed at HEAD (git archive, as image/pc does;
# no tests): docker builds the pi-gen directory into its image, so it goes
# inside.
rm -rf "$PIGEN/stage-homeframe"
mkdir -p "$PIGEN/stage-homeframe"
git -C "$REPO" archive --format=tar "$COMMIT" image/pi/stage-homeframe \
  | tar -x -C "$PIGEN/stage-homeframe" --strip-components=3
AGENT_COPY="$PIGEN/stage-homeframe/00-agent/files"
mkdir -p "$AGENT_COPY"
git -C "$REPO" archive --format=tar "$COMMIT" agent ':(exclude)agent/tests' \
  | tar -x -C "$AGENT_COPY"
# Only our stage is exported; stage3 and later are not built.
touch "$PIGEN/stage2/SKIP_IMAGES"

AGENT_VERSION="$(git -C "$REPO" show "$COMMIT:agent/hadash_agent/__init__.py" | sed -n 's/^__version__ = "\(.*\)"/\1/p')"
# pi-gen insists on a first-user password when the first-boot rename wizard is
# off. A random one, never kept: stage-homeframe/04-first-boot locks the user.
FIRST_PASS="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
cat > "$PIGEN/config" <<CONFIG
IMG_NAME=$NAME
IMG_FILENAME=$NAME
ARCHIVE_FILENAME=$NAME
PI_GEN_RELEASE="Homeframe (Raspberry Pi OS Lite)"
RELEASE=trixie
STAGE_LIST="stage0 stage1 stage2 stage-homeframe"
DEPLOY_COMPRESSION=xz
COMPRESSION_LEVEL=6
TARGET_HOSTNAME=homeframe
FIRST_USER_NAME=pi
FIRST_USER_PASS="$FIRST_PASS"
DISABLE_FIRST_BOOT_USER_RENAME=1
ENABLE_SSH=0
ENABLE_CLOUD_INIT=1
export HOMEFRAME_IMAGE_VERSION="${HOMEFRAME_IMAGE_VERSION:-$AGENT_VERSION}"
export HOMEFRAME_PI_GEN_TAG="$PI_GEN_TAG"
export HOMEFRAME_COMMIT="$COMMIT"
export HOMEFRAME_ALLOW_NO_AGENT="${HOMEFRAME_ALLOW_NO_AGENT:-0}"
CONFIG
# The first user (pi) is locked in the image (04-first-boot, checked in
# 99-checks): Imager's customisation renames it to the person's user. No
# console wizard: with DISABLE_FIRST_BOOT_USER_RENAME=0 a card written without
# customisation asks whoever has a keyboard for a new sudo user.
# Not set, on purpose: WPA_COUNTRY, keys of any kind. Locale, keyboard and time
# zone stay pi-gen's defaults; Imager sets them.

# Cores: the last $CPUS of the machine, at a low weight, so production keeps
# the rest. nice applies to what runs here; the container gets the weight.
ncpu="$(nproc)"
first=$(( ncpu > CPUS ? ncpu - CPUS : 0 ))
export PIGEN_DOCKER_OPTS="--cpuset-cpus=${first}-$((ncpu - 1)) --cpu-shares=32"
export CONTAINER_NAME=homeframe_pigen
export PRESERVE_CONTAINER="$KEEP"
if [[ -n "$(docker ps -aq --filter "name=^${CONTAINER_NAME}$")" ]]; then
  echo "build.sh: removing the previous build's container"
  docker rm -v "$CONTAINER_NAME" >/dev/null
fi

started=$(date +%s)
rm -rf "$PIGEN/deploy"
(cd "$PIGEN" && nice -n 19 ./build-docker.sh -c config)
rm -f "$PIGEN/config"  # it names the throwaway first-user password
echo "build.sh: pi-gen took $(( ($(date +%s) - started) / 60 )) minutes"

# Results.
deploy="$PIGEN/deploy"
[[ -s "$deploy/$NAME.img.xz" ]] || { echo "build.sh: no $NAME.img.xz in $deploy" >&2; exit 1; }
mv -f "$deploy/$NAME.img.xz" "$OUT/"
for extra in "$NAME.info" "$NAME.img.bmap" "packages-$NAME.diff" pi-arm64-packages.txt build.log; do
  if [[ -f "$deploy/$extra" ]]; then mv -f "$deploy/$extra" "$OUT/"; fi
done
(cd "$OUT" && nice -n 19 sha256sum "$NAME.img.xz" > "$NAME.img.xz.sha256")

# Signature over the .sha256 file (small, and it names the image's hash):
#   openssl pkeyutl -verify -pubin -inkey homeframe-images.pub.pem -rawin \
#     -in homeframe-pi-arm64.img.xz.sha256 -sigfile homeframe-pi-arm64.img.xz.sig
rm -f "$OUT/$NAME.img.xz.sig"
key_file="${HOMEFRAME_IMAGE_SIGNING_KEY_FILE:-}"
tmp_key=""
if [[ -z "$key_file" && -n "${HOMEFRAME_IMAGE_SIGNING_KEY:-}" ]]; then
  tmp_key="$(umask 077 && mktemp)"
  trap 'rm -f "$tmp_key"' EXIT
  printf '%s\n' "$HOMEFRAME_IMAGE_SIGNING_KEY" > "$tmp_key"
  key_file="$tmp_key"
fi
if [[ -n "$key_file" ]]; then
  openssl pkeyutl -sign -inkey "$key_file" -rawin \
    -in "$OUT/$NAME.img.xz.sha256" -out "$OUT/$NAME.img.xz.sig"
  echo "build.sh: signed ($NAME.img.xz.sig)"
else
  echo "build.sh: no signing key given; not signed"
fi
[[ -z "$tmp_key" ]] || { rm -f "$tmp_key"; trap - EXIT; }

python3 -I "$REPO/image/imager/fill_os_list.py" --image "$OUT/$NAME.img.xz" --out "$OUT/os_list_homeframe.json"
cp "$REPO/image/imager/homeframe-icon.svg" "$OUT/"

ls -l "$OUT"
echo "build.sh: done in $(( ($(date +%s) - started) / 60 )) minutes"
