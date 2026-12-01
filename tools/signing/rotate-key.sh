#!/usr/bin/env bash
# Rotate the TV and tablet apps' signing key (APK Signature Scheme v3 key
# rotation, docs/RELEASING.md "Rotating the app key"). Run once, by a maintainer,
# on the machine that holds the current key; nothing is installed on it (keytool
# and apksigner run in the Android toolchain image, tv-app/build-env).
#
#   tools/signing/rotate-key.sh [--keys DIR] [--backup DIR] [--dname DN] [--ask]
#
#   --keys DIR    where the current key is: DIR/keystore.properties and the keystore
#                 it names as /keys/<file> (the build scripts' layout).
#                 Default $HOMEFRAME_KEYS or ~/homeframe-keys.
#   --backup DIR  where to put the backup archive of the old key, the new key and
#                 the lineage. Default DIR/backup.
#   --dname DN    the new certificate's subject. Default "CN=Homeframe, O=Homeframe".
#   --ask         type the new keystore's password (twice) instead of a generated one.
#
# It makes, next to the current key (which it only reads):
#   homeframe-signing.jks        the new key: PKCS12, RSA 4096, 100 years, alias homeframe
#   homeframe-signing.lineage    the proof of rotation: the old key signs the new one and
#                                lets apps it signed take updates from it (installed data,
#                                shared UID, permissions, auth; no rollback to the old key)
#   signing.properties           storeFile, passwords, keyAlias and lineageFile for the
#                                build scripts (tv-app/scripts/build*.sh prefer it to
#                                keystore.properties)
# all mode 600, and DIR/backup/homeframe-keys-rotation-<date>.tar with every key
# file. Passwords are generated (or typed) straight into signing.properties: never
# printed, never on a command line (keytool and apksigner read them from the
# environment). It refuses to run twice over its own output.
set -euo pipefail

KEYS="${HOMEFRAME_KEYS:-$HOME/homeframe-keys}"
BACKUP=""
DNAME="CN=Homeframe, O=Homeframe"
ASK=0
while [ $# -gt 0 ]; do
  case "$1" in
    --keys) KEYS="$2"; shift 2 ;;
    --backup) BACKUP="$2"; shift 2 ;;
    --dname) DNAME="$2"; shift 2 ;;
    --ask) ASK=1; shift ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    *) echo "rotate-key: unknown argument $1 (--help)" >&2; exit 2 ;;
  esac
done
KEYS="$(cd "$KEYS" && pwd)"
BACKUP="${BACKUP:-$KEYS/backup}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
IMAGE=homeframe-android
AS=/opt/android-sdk/build-tools/35.0.0/apksigner
umask 077

die() { echo "rotate-key: $*" >&2; exit 1; }

# The current key, as the build scripts use it
OLD_PROPS="$KEYS/keystore.properties"
[ -f "$OLD_PROPS" ] || die "no $OLD_PROPS"
prop() {  # file key: the value, unprinted (no Java escapes: the build scripts' files have none)
  sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$1" | tail -1 | tr -d '\r'
}
OLD_STORE="$(prop "$OLD_PROPS" storeFile)"
OLD_ALIAS="$(prop "$OLD_PROPS" keyAlias)"
case "$OLD_STORE" in
  /keys/*) OLD_FILE="${OLD_STORE#/keys/}" ;;
  *) die "storeFile in $OLD_PROPS is not /keys/<file> (the build scripts' layout)" ;;
esac
[ -f "$KEYS/$OLD_FILE" ] || die "no $KEYS/$OLD_FILE (storeFile in $OLD_PROPS)"
[ -n "$OLD_ALIAS" ] || die "no keyAlias in $OLD_PROPS"
OLD_STORE_PASS="$(prop "$OLD_PROPS" storePassword)"
OLD_KEY_PASS="$(prop "$OLD_PROPS" keyPassword)"
[ -n "$OLD_STORE_PASS" ] && [ -n "$OLD_KEY_PASS" ] || die "no storePassword/keyPassword in $OLD_PROPS"
export OLD_STORE_PASS OLD_KEY_PASS

NEW_JKS=homeframe-signing.jks
LINEAGE=homeframe-signing.lineage
NEW_PROPS=signing.properties
for f in "$NEW_JKS" "$LINEAGE" "$NEW_PROPS"; do
  [ -e "$KEYS/$f" ] && die "$KEYS/$f already exists: the key was rotated already (move it away to start over)"
done

command -v docker >/dev/null || die "needs docker"
docker build -q -t "$IMAGE" -f "$REPO/tv-app/build-env/Dockerfile.android" "$REPO/tv-app/build-env" >/dev/null

# The new password: generated, or typed (never echoed)
if [ "$ASK" = 1 ]; then
  read -rsp "New keystore password (12+ characters): " NEW_PASS; echo
  read -rsp "Again: " again; echo
  [ "$NEW_PASS" = "$again" ] || die "the two passwords differ"
  [ "${#NEW_PASS}" -ge 12 ] || die "too short"
  case "$NEW_PASS" in *[\\=:\ ]*) die "no spaces, backslashes, = or : (a properties file holds it)" ;; esac
  unset again
else
  NEW_PASS="$(python3 -I -c 'import secrets; print(secrets.token_urlsafe(30))')"
fi
export NEW_PASS

# The old key only ever mounted read-only; its fingerprint before and after proves it untouched
before="$(sha256sum "$KEYS/$OLD_FILE" "$OLD_PROPS")"
OUT="$(mktemp -d "$KEYS/.rotate.XXXXXX")"
trap 'rm -rf "$OUT"' EXIT
run() {
  docker run --rm -u "$(id -u):$(id -g)" -e OLD_STORE_PASS -e OLD_KEY_PASS -e NEW_PASS \
    -v "$KEYS/$OLD_FILE":"/keys/$OLD_FILE":ro -v "$OUT":/out "$IMAGE" "$@"
}

echo "1/4 the new key ($DNAME, RSA 4096, 100 years)"
run keytool -genkeypair -keystore "/out/$NEW_JKS" -storetype PKCS12 -alias homeframe \
  -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 36525 -dname "$DNAME" \
  -storepass:env NEW_PASS -keypass:env NEW_PASS 2>&1 | grep -vE '^(Generating|[[:space:]]*for: )' || true
[ -s "$OUT/$NEW_JKS" ] || die "keytool made no keystore"
{
  echo "storeFile=/keys/$NEW_JKS"
  echo "storePassword=$NEW_PASS"
  echo "keyAlias=homeframe"
  echo "keyPassword=$NEW_PASS"
  echo "lineageFile=/keys/$LINEAGE"
} > "$OUT/$NEW_PROPS"

echo "2/4 the lineage: the old key hands over to the new one"
run "$AS" rotate --out "/out/$LINEAGE" \
  --old-signer --ks "/keys/$OLD_FILE" --ks-key-alias "$OLD_ALIAS" \
    --ks-pass env:OLD_STORE_PASS --key-pass env:OLD_KEY_PASS \
    --set-installed-data true --set-shared-uid true --set-permission true \
    --set-rollback false --set-auth true \
  --new-signer --ks "/out/$NEW_JKS" --ks-key-alias homeframe \
    --ks-pass env:NEW_PASS --key-pass env:NEW_PASS
[ -s "$OUT/$LINEAGE" ] || die "apksigner made no lineage"

echo "3/4 check"
lineage="$(run "$AS" lineage --in "/out/$LINEAGE" --print-certs -v)"
n="$(printf '%s\n' "$lineage" | grep -c 'certificate DN:')"
[ "$n" = 2 ] || die "the lineage has $n certificates, not 2"
new_sha="$(run keytool -list -keystore "/out/$NEW_JKS" -alias homeframe -storepass:env NEW_PASS -v \
  | sed -n 's/^[[:space:]]*SHA256: //p' | tr -d ':' | tr 'A-F' 'a-f')"
printf '%s\n' "$lineage" | grep -q "Signer #2 in lineage certificate SHA-256 digest: $new_sha" \
  || die "the lineage does not end in the new key"
printf '%s\n' "$lineage" | sed -n '/Signer #1/,/Signer #2/p' | grep -q 'Has installed data capability: true' \
  || die "the old key does not grant installed data in the lineage"
printf '%s\n' "$lineage" | grep -E 'certificate DN|certificate SHA-256|capability' | sed 's/^/    /'
chmod 600 "$OUT"/*
mv -n "$OUT/$NEW_JKS" "$OUT/$LINEAGE" "$OUT/$NEW_PROPS" "$KEYS/"
for f in "$NEW_JKS" "$LINEAGE" "$NEW_PROPS"; do [ -f "$KEYS/$f" ] || die "could not move $f into $KEYS"; done
[ "$before" = "$(sha256sum "$KEYS/$OLD_FILE" "$OLD_PROPS")" ] || die "the old key files changed (they must not)"

echo "4/4 backup"
mkdir -p "$BACKUP"; chmod 700 "$BACKUP"
TAR="$BACKUP/homeframe-keys-rotation-$(date +%Y%m%d-%H%M%S).tar"
tar -C "$KEYS" -cf "$TAR" "$OLD_FILE" keystore.properties "$NEW_JKS" "$LINEAGE" "$NEW_PROPS"
chmod 600 "$TAR"
check="$(mktemp -d)"; tar -C "$check" -xf "$TAR"
for f in "$OLD_FILE" keystore.properties "$NEW_JKS" "$LINEAGE" "$NEW_PROPS"; do
  cmp -s "$KEYS/$f" "$check/$f" || { rm -rf "$check"; die "the backup's $f differs"; }
done
rm -rf "$check"
echo "    $TAR"

cat <<EOF

Done. New key certificate SHA-256: $new_sha
  $KEYS/$NEW_JKS, $KEYS/$LINEAGE, $KEYS/$NEW_PROPS (mode 600)
  The old $OLD_FILE and keystore.properties are unchanged; keep them (offline is fine):
  the lineage cannot be made again without the old key.

Next (docs/RELEASING.md, "Rotating the app key"):
  - tv-app/scripts/build.sh and build-tablet.sh now sign with the new key and the lineage.
    Put one such build on every TV and tablet; then any build signed by the new key
    updates them, with or without the lineage.
  - Copy $TAR somewhere offline as well.
  - The GitHub secrets (the new key only; the lineage stays private):
    docs/RELEASING.md, "The app release key".
EOF
