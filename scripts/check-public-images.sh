#!/usr/bin/env bash
# Check that the published container images can be pulled by anyone, signed
# out: the README's `docker run ghcr.io/<owner>/homeframe-demo`, the release
# compose file and Home Assistant's Supervisor all pull without credentials.
# A new GHCR package starts private, and nothing else notices until a visitor
# gets "unauthorized".
#
#   scripts/check-public-images.sh <owner> <version>
#   scripts/check-public-images.sh homeframe 0.3.5
#
# Asks the registry the way a signed-out `docker pull` does (an anonymous
# token, then the manifest), so Docker's stored logins do not matter. Checks
# every image at <version>, and `latest` where the docs use it. Exits 1 and
# names each image that did not answer.

set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <owner> <version>" >&2
  exit 2
fi
owner="${1,,}"
version="${2#v}"

accept="application/vnd.oci.image.index.v1+json"
accept="$accept, application/vnd.docker.distribution.manifest.list.v2+json"
accept="$accept, application/vnd.oci.image.manifest.v1+json"
accept="$accept, application/vnd.docker.distribution.manifest.v2+json"

fail=0
check() {  # package, tag
  local repo="$owner/$1" token status
  token="$(curl -fsS "https://ghcr.io/token?scope=repository:$repo:pull" 2>/dev/null \
    | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')" || token=""
  status="$(curl -s -o /dev/null -w '%{http_code}' \
    -H "Authorization: Bearer $token" -H "Accept: $accept" \
    "https://ghcr.io/v2/$repo/manifests/$2")" || status="000"
  if [ "$status" = "200" ]; then
    echo "ok       ghcr.io/$repo:$2"
  else
    echo "MISSING  ghcr.io/$repo:$2 (HTTP $status signed out: is the package public?)"
    fail=1
  fi
}

check homeframe "$version"
check homeframe latest
check homeframe-addon "$version"
check homeframe-demo "$version"
check homeframe-demo latest
check homeframe-updater "$version"
check homeframe-updater latest

if [ "$fail" -ne 0 ]; then
  echo "Make each missing package public: GitHub → Packages → the package →" >&2
  echo "Package settings → Change visibility (docs/RELEASING.md)." >&2
fi
exit "$fail"
