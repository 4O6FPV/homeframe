#!/usr/bin/env bash
# Pictures of every setup screen (setup-ui/mock.js's states) at 800x480,
# 1280x800 and 1920x1080, plus a few tall, 4K, right-to-left and long-word
# ones, and the boot pictures (boot/render.html) as PNG files.
#
#   image/brand/tools/shoot.sh              into image/brand/out/
#   image/brand/tools/shoot.sh --out DIR    into DIR instead
#   image/brand/tools/shoot.sh --boot       only the boot pictures, into boot/
#
# Where it runs, as scripts/demo-capture.sh (docs/CI.md, "Runner"):
#   CI_RUNNER=user@host   on that host
#   CI_RUNNER=local       here, capped at CI_CPUS cores (3; 0 lifts it)
#   (unset)               the host in ~/.config/homeframe-ci/runner when it answers, else here
# One container: the Playwright image the screen crawl uses (scripts/uiqa-crawl.sh),
# with nothing listening outside it. On a runner only image/brand is copied over.
set -euo pipefail
cd "$(dirname "$0")/.."
BRAND="$(pwd)"
OUT="$BRAND/out"
MODE=screens
while [ $# -gt 0 ]; do
  case "$1" in
    --out) shift; OUT="${1:?--out needs a directory}" ;;
    --boot) MODE=boot ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "shoot: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

PW_PIN=1.49.1
PW_BASE=mcr.microsoft.com/playwright/python:v$PW_PIN-jammy

SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
runner_ok() { ssh "${SSH_OPTS[@]}" "$1" 'docker info >/dev/null 2>&1 && command -v rsync >/dev/null' 2>/dev/null; }
RUNNER=""
case "${CI_RUNNER:-}" in
  local) ;;
  "")
    conf="$(sed -n '/^[^#[:space:]][^=]*$/{p;q}' "${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}" 2>/dev/null || true)"
    if [ -n "$conf" ]; then
      if runner_ok "$conf"; then RUNNER="$conf"
      else echo "shoot: the runner $conf does not answer: running here (CPU cap ${CI_CPUS:-3})"; fi
    fi ;;
  *)
    runner_ok "$CI_RUNNER" || { echo "shoot: CI_RUNNER=$CI_RUNNER does not answer (ssh, docker, rsync)" >&2; exit 2; }
    RUNNER="$CI_RUNNER" ;;
esac

if [ -n "$RUNNER" ]; then
  RDIR="ci/brand-shots-$(id -un)-$$"     # relative to the runner user's home; never a ci.sh lane
  trap 'ssh "${SSH_OPTS[@]}" "$RUNNER" "rm -rf $RDIR" >/dev/null 2>&1 || true' EXIT
  echo "shoot: on ${RUNNER#*@} (~/$RDIR)"
  ssh "${SSH_OPTS[@]}" "$RUNNER" "mkdir -p $RDIR/brand $RDIR/out"
  rsync -a --delete --exclude out/ -e "ssh ${SSH_OPTS[*]}" "$BRAND/" "$RUNNER:$RDIR/brand/"
  args=(--out "\$HOME/$RDIR/out")
  [ "$MODE" = boot ] && args+=(--boot)
  rc=0
  ssh "${SSH_OPTS[@]}" "$RUNNER" "CI_RUNNER=local CI_CPUS=${CI_CPUS:-0} bash $RDIR/brand/tools/shoot.sh ${args[*]}" || rc=$?
  rsync -a -e "ssh ${SSH_OPTS[*]}" "$RUNNER:$RDIR/out/" "$OUT/"
  if [ "$MODE" = boot ]; then
    cp -r "$OUT/boot/grub/." "$BRAND/boot/grub/"
    cp -r "$OUT/boot/plymouth/." "$BRAND/boot/plymouth/homeframe/"
    echo "shoot: wrote the boot pictures into $BRAND/boot"
  else
    echo "shoot: wrote $OUT"
  fi
  exit "$rc"
fi

LIMITS=(--cpu-shares="${CI_CPU_SHARES:-512}")
[ "${CI_CPUS:-3}" != 0 ] && LIMITS+=(--cpus="${CI_CPUS:-3}")
IMAGE="$(docker images --format '{{.Repository}}:{{.Tag}}' 'homeframe-uiqa-crawl' | grep ":pw$PW_PIN-" | head -1 || true)"
PIP=""
if [ -z "$IMAGE" ]; then
  IMAGE="$PW_BASE"
  PIP="pip -q install --root-user-action=ignore playwright==$PW_PIN >/dev/null 2>&1; "
fi
docker run --rm --label homelab.ephemeral=true "${LIMITS[@]}" --ipc=host \
  -v "$BRAND:/brand:ro" -v "$OUT:/out" -w /brand "$IMAGE" \
  sh -c "$PIP"'nice -n 10 python3 -I /brand/tools/shoot.py /brand /out "$0"; rc=$?; chown -R '"$(id -u):$(id -g)"' /out; exit $rc' "$MODE" || rc=$?
if [ "$MODE" = boot ] && [ -w "$BRAND/boot" ] && [ -d "$OUT/boot" ] && [ "$OUT" = "$BRAND/out" ]; then
  cp -r "$OUT/boot/grub/." "$BRAND/boot/grub/"
  cp -r "$OUT/boot/plymouth/." "$BRAND/boot/plymouth/homeframe/"
fi
echo "shoot: wrote $OUT"
exit "${rc:-0}"
