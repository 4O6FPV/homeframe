#!/usr/bin/env bash
# Sign a release APK, in place, with the key PROPS names and, when PROPS also names a
# lineageFile, the proof that this key took over from the one before it (APK Signature
# Scheme v3 key rotation; tools/signing/rotate-key.sh, docs/RELEASING.md "Rotating the
# app key"). In the toolchain container (build-env/Dockerfile.android):
#
#   scripts/sign-apk.sh PROPS APK
#
# Without a lineageFile the APK is left as Gradle signed it. With one, apksigner signs
# it again: v3 with the lineage, the rotation in effect from Android 9 (API 28, the
# first with v3) rather than apksigner's default of Android 13, so the Shields on
# Android 11 take it too. No v1/v2: the apps need Android 11 (minSdk 30), which reads
# v3. Passwords go to apksigner through the environment, never the command line.
# Last, it prints the APK's signer (and lineage), which is public.
set -euo pipefail
PROPS="$1"; APK="$2"
BT=/opt/android-sdk/build-tools/35.0.0
prop() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$PROPS" | tail -1 | tr -d '\r'; }
LINEAGE="$(prop lineageFile)"
if [ -n "$LINEAGE" ]; then
  [ -f "$LINEAGE" ] || { echo "sign-apk: no lineage file $LINEAGE" >&2; exit 1; }
  HF_KS_PASS="$(prop storePassword)" HF_KEY_PASS="$(prop keyPassword)" \
    "$BT/apksigner" sign --ks "$(prop storeFile)" --ks-key-alias "$(prop keyAlias)" \
      --ks-pass env:HF_KS_PASS --key-pass env:HF_KEY_PASS \
      --lineage "$LINEAGE" --rotation-min-sdk-version 28 \
      --v1-signing-enabled false --v2-signing-enabled false --v3-signing-enabled true \
      --v4-signing-enabled false \
      --out "$APK.signing" "$APK"
  mv "$APK.signing" "$APK"
fi
"$BT/apksigner" verify "$APK"
# Uncompressed entries (the tablet's wake word models are memory-mapped) stay aligned
"$BT/zipalign" -c 4 "$APK"
"$BT/apksigner" verify --print-certs "$APK" | grep -E 'Signer #1 certificate (DN|SHA-256)' | sed 's/^/sign-apk: /'
if [ -n "$LINEAGE" ]; then
  "$BT/apksigner" lineage --in "$APK" --print-certs | grep -E 'certificate (DN|SHA-256)' | sed 's/^/sign-apk: lineage: /'
fi
