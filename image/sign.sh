#!/usr/bin/env bash
#
# Sign one built image (.github/workflows/images.yml, a step after the build):
#
#   FILE=homeframe-pi-arm64.img.xz [OUT=out] [TAG=vX.Y.Z] image/sign.sh
#
# ed25519 over OUT/FILE.sha256 (small, and it names the image's hash), written
# to OUT/FILE.sig, and the key's public half to OUT/homeframe-images.pub.pem
# (attached to the release). Check with:
#
#   openssl pkeyutl -verify -pubin -inkey homeframe-images.pub.pem -rawin \
#     -in FILE.sha256 -sigfile FILE.sig
#
# The private key comes in HOMEFRAME_IMAGE_SIGNING_KEY (PEM text) and lives
# only in a temporary file that is removed however this ends. A release (TAG
# set) without a key fails: nothing unsigned is published. Without a tag the
# image stays unsigned (a workflow artifact only).

set -euo pipefail

OUT="${OUT:-out}"
: "${FILE:?FILE names the image in OUT}"
TAG="${TAG:-}"
sum="$OUT/$FILE.sha256"
sig="$OUT/$FILE.sig"
pub="$OUT/homeframe-images.pub.pem"

[[ -s "$sum" ]] || { echo "sign.sh: no $sum" >&2; exit 1; }
(cd "$OUT" && sha256sum -c "$FILE.sha256")
rm -f "$sig"

if [[ -z "${HOMEFRAME_IMAGE_SIGNING_KEY:-}" ]]; then
  if [[ -n "$TAG" ]]; then
    echo "::error::HOMEFRAME_IMAGE_SIGNING_KEY is not set; refusing to publish $TAG unsigned" >&2
    exit 1
  fi
  echo "sign.sh: no signing key and no tag; $FILE stays unsigned (workflow artifact only)"
  exit 0
fi

key="$(umask 077 && mktemp -p "${RUNNER_TEMP:-${TMPDIR:-/tmp}}")"
trap 'rm -f "$key"' EXIT
printf '%s\n' "$HOMEFRAME_IMAGE_SIGNING_KEY" > "$key"
info="$(openssl pkey -in "$key" -noout -text 2>/dev/null || true)"
if [[ "$info" != ED25519* ]]; then
  echo "::error::HOMEFRAME_IMAGE_SIGNING_KEY is not an ed25519 private key" >&2
  exit 1
fi
openssl pkey -in "$key" -pubout -out "$pub"
openssl pkeyutl -sign -inkey "$key" -rawin -in "$sum" -out "$sig"
openssl pkeyutl -verify -pubin -inkey "$pub" -rawin -in "$sum" -sigfile "$sig" >/dev/null
echo "sign.sh: signed $FILE ($(basename "$sig")); public key in $(basename "$pub")"
