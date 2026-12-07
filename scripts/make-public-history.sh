#!/usr/bin/env bash
# Make the public repository: one commit holding a ref's tree, no history.
#
#   scripts/make-public-history.sh [options] <ref> <new-dir>
#
#   --owner <owner> --repo <name>   also fill the publish-time placeholders
#                                   (scripts/set-owner.sh) in the new tree
#   --author "Name <email>"         the commit's author; default: git config
#                                   user.name / user.email in <new-dir>
#   --message <text>                default: "Homeframe <version>"
#
# Why: the development history is full of the household it was built in
# (names, addresses, devices), and the tree has been cleaned of them but the
# old commits have not. So the public repository starts from a single commit
# (docs/RELEASING.md).
#
# What it does, refusing at the first problem and never touching this
# repository:
#   1. <new-dir> must not exist, or be an empty directory;
#   2. `git archive <ref>` is unpacked there (only tracked files: no .env, no
#      data, no build output) and `git init` makes it a repository;
#   3. changelog fragments still in changelog.d/ are folded into CHANGELOG.md
#      (scripts/changelog.py assemble), so the published changelog is complete;
#   4. the placeholders are filled, if --owner/--repo were given;
#   5. scripts/check-private.sh runs over that tree, and must say "clean": a
#      hit, or no deny-list to check against ("skipped"), stops here;
#   6. one commit. No remote is added; pushing is a separate, deliberate step.
# On a refusal the new directory is left as it is, uncommitted, to look at.

set -euo pipefail

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

owner="" repo="" author="" message=""
while [ $# -gt 0 ]; do
  case "$1" in
    --owner) owner="${2:?}"; shift 2 ;;
    --repo) repo="${2:?}"; shift 2 ;;
    --author) author="${2:?}"; shift 2 ;;
    --message) message="${2:?}"; shift 2 ;;
    -h|--help) usage ;;
    --*) echo "make-public-history: unknown option $1" >&2; usage ;;
    *) break ;;
  esac
done
[ $# -eq 2 ] || usage
ref="$1"
dest="$2"
if { [ -n "$owner" ] && [ -z "$repo" ]; } || { [ -z "$owner" ] && [ -n "$repo" ]; }; then
  echo "make-public-history: --owner and --repo go together." >&2
  exit 2
fi

src="$(cd "$(dirname "$0")/.." && pwd)"
sha="$(git -C "$src" rev-parse --verify --quiet "$ref^{commit}")" || {
  echo "make-public-history: $ref is not a commit in $src." >&2
  exit 1
}

if [ -e "$dest" ]; then
  if [ ! -d "$dest" ] || [ -n "$(ls -A "$dest")" ]; then
    echo "make-public-history: $dest exists and is not an empty directory; refusing." >&2
    exit 1
  fi
fi
dest="$(realpath -m "$dest")"
case "$dest/" in
  "$src/"*) echo "make-public-history: $dest is inside this repository; refusing." >&2; exit 1 ;;
esac
mkdir -p "$dest"

echo "make-public-history: exporting $ref (${sha:0:12}) to $dest"
git -C "$src" archive --format=tar "$sha" | tar -x -C "$dest"
git -C "$dest" init -q -b main

if [ -f "$dest/scripts/changelog.py" ]; then
  python3 "$dest/scripts/changelog.py" assemble
fi

if [ -n "$owner" ]; then
  "$dest/scripts/set-owner.sh" "$owner" "$repo"
fi

git -C "$dest" add -A
# The tree's own check, run inside the new repository: it lists the files with
# git ls-files there, so it sees exactly what the commit will hold.
set +e
out="$(cd "$dest" && bash scripts/check-private.sh 2>&1)"
rc=$?
set -e
printf '%s\n' "$out"
if [ $rc -ne 0 ]; then
  echo "make-public-history: private words found; nothing committed in $dest." >&2
  exit 1
fi
if ! printf '%s\n' "$out" | grep -q "check-private: clean"; then
  echo "make-public-history: the private-words check did not run (no deny-list?); nothing committed in $dest." >&2
  exit 1
fi

if [ -z "$message" ]; then
  version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$dest/backend/homeframe/__init__.py")"
  message="Homeframe ${version:-$(date -u +%Y-%m-%d)}"
fi
if [ -n "$author" ]; then
  # The same person as committer too, so no git identity is needed here.
  if ! [[ "$author" =~ ^(.+)\ \<([^<>]+)\>$ ]]; then
    echo "make-public-history: --author must be \"Name <email>\"." >&2
    exit 2
  fi
  export GIT_AUTHOR_NAME="${BASH_REMATCH[1]}" GIT_AUTHOR_EMAIL="${BASH_REMATCH[2]}"
  export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
fi
if ! git -C "$dest" commit -q -m "$message"; then
  echo "make-public-history: the commit failed (set user.name/user.email, or pass --author)." >&2
  exit 1
fi
files="$(git -C "$dest" ls-files | wc -l)"
echo "make-public-history: $dest has one commit ($(git -C "$dest" rev-parse --short HEAD), $files files), no remote."
