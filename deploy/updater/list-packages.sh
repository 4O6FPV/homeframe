# What the updater image contains, one `name version` per line, read from the
# image itself (release.yml "Package lists", docs/SOURCE-OFFER.md): run inside
# it as `docker run --rm -i --entrypoint sh <image> -s < deploy/updater/list-packages.sh`.
# Alpine's package database, then the two programs that are not Alpine
# packages: the base image's CPython and cosign.
set -eu
awk -F: '/^P:/ { p = $2 } /^V:/ { print p, $2 }' /lib/apk/db/installed
# Each read on its own line: a failure stops the list (set -e), never an empty version.
py="$(python -c 'import platform; print(platform.python_version())')"
cosign="$(cosign version --json 2>/dev/null | python -c 'import json, sys; print(json.load(sys.stdin)["gitVersion"])')"
[ -n "$py" ] && [ -n "$cosign" ]
echo "python $py (python.org build, the base image)"
echo "cosign $cosign (Sigstore release binary)"
