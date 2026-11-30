#!/usr/bin/env bash
# Make a Home Assistant add-on repository from this checkout that builds the
# add-on on the Home Assistant machine, for trying an add-on change before a
# release has published its image.
#
#   scripts/addon-test-repo.sh [<ref>] <new-dir>
#
# The published add-on (repository.yaml + addon/) pulls a prebuilt image from
# GHCR (addon/config.yaml `image:`). Before that image exists, or to test an
# unreleased change, this writes <new-dir> as a git repository holding:
#
#   repository.yaml                 the same add-on repository, named "(test)"
#   homeframe/config.yaml           addon/config.yaml without `image:`, so the
#                                   Supervisor builds it from the Dockerfile
#   homeframe/Dockerfile            deploy/Dockerfile (its last stage is `addon`)
#   homeframe/<build context>       backend, frontend, agent, docs/help, …
#
# Then, either:
#   - serve it with git's own daemon and add the URL in Home Assistant
#     (Settings → Apps → Install app → ⋮ → Repositories → Add). The Supervisor
#     clones shallowly, which a plain static HTTP server cannot serve:
#         git daemon --export-all --reuseaddr --port=9418 \
#           --base-path="$(dirname <new-dir>)" <new-dir>
#     URL: git://<this-host>/<basename of new-dir>
#   - or copy <new-dir>/homeframe to Home Assistant's /addons folder (with the Samba
#     or SSH app) and it appears in the app store under "Local apps".
# The build on the Home Assistant machine takes a few minutes (it builds the
# admin with npm), and needs about 2 GB of free memory.
set -euo pipefail

usage() { sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
[ $# -ge 1 ] && [ $# -le 2 ] || usage
case "${1:-}" in -h|--help) usage ;; esac
if [ $# -eq 2 ]; then ref="$1"; dest="$2"; else ref=HEAD; dest="$1"; fi

src="$(cd "$(dirname "$0")/.." && pwd)"
sha="$(git -C "$src" rev-parse --verify --quiet "$ref^{commit}")" || {
  echo "addon-test-repo: $ref is not a commit in $src." >&2; exit 1; }
if [ -e "$dest" ] && { [ ! -d "$dest" ] || [ -n "$(ls -A "$dest")" ]; }; then
  echo "addon-test-repo: $dest exists and is not empty; refusing." >&2; exit 1
fi
mkdir -p "$dest/homeframe"
dest="$(cd "$dest" && pwd)"

# The build context: what deploy/Dockerfile copies, from the commit (never the
# working tree's untracked files or data).
git -C "$src" archive --format=tar "$sha" \
  backend frontend agent docs/help deploy/entrypoint.sh deploy/Dockerfile .dockerignore \
  LICENSE NOTICE THIRD_PARTY_NOTICES.md \
  | tar -x -C "$dest/homeframe"
mv "$dest/homeframe/deploy/Dockerfile" "$dest/homeframe/Dockerfile"
mkdir -p "$dest/homeframe/tv-apk" "$dest/homeframe/tablet-apk"
# Bundled APKs, if this checkout has any built (they are git-ignored); without
# them the server works, it just cannot install the apps on a TV or tablet.
cp "$src"/tv-apk/*.apk "$dest/homeframe/tv-apk/" 2>/dev/null || true
cp "$src"/tablet-apk/*.apk "$dest/homeframe/tablet-apk/" 2>/dev/null || true
touch "$dest/homeframe/tv-apk/.keep" "$dest/homeframe/tablet-apk/.keep"
for f in DOCS.md README.md icon.png logo.png; do
  git -C "$src" show "$sha:addon/$f" > "$dest/homeframe/$f"
done
git -C "$src" show "$sha:CHANGELOG.md" > "$dest/homeframe/CHANGELOG.md"

# config.yaml without `image:` (so it is built here), versioned by the commit
# so the Supervisor sees each new export as an update.
short="$(git -C "$src" rev-parse --short=8 "$sha")"
git -C "$src" show "$sha:addon/config.yaml" \
  | sed -e '/^image:/d' \
        -e "s/^version: \"\{0,1\}\([^\"]*\)\"\{0,1\}$/version: \"\1-test.$short\"/" \
        -e 's/^name: Homeframe$/name: Homeframe (test build)/' \
  > "$dest/homeframe/config.yaml"
cat > "$dest/repository.yaml" <<EOF
name: Homeframe (test build of $short)
url: https://example.invalid/homeframe-test
maintainer: The Homeframe contributors
EOF

git -C "$dest" init -q -b main
git -C "$dest" add -A
GIT_AUTHOR_NAME=homeframe GIT_AUTHOR_EMAIL=homeframe@example.invalid \
GIT_COMMITTER_NAME=homeframe GIT_COMMITTER_EMAIL=homeframe@example.invalid \
  git -C "$dest" commit -q -m "Homeframe add-on test build of $short"
echo "addon-test-repo: $dest (add-on version $(sed -n 's/^version: //p' "$dest/homeframe/config.yaml"))"
