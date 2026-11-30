#!/usr/bin/env bash
# Switch the project's own licence between MIT and Apache-2.0.
#
#   scripts/set-licence.sh MIT|Apache-2.0   rewrite LICENSE (and NOTICE) and every
#                                           line that names the licence
#   scripts/set-licence.sh --check          print the licence LICENSE says and
#                                           every other place that names one
#
# LICENSE is the one source of truth: scripts/third-party-notices.py reads its
# first line, so THIRD_PARTY_NOTICES.md and the server image follow it. The
# other places that name the licence in words are the PLACES below; this script
# rewrites them, then lists any mention it does not know about, and refuses to
# finish while one is left (docs/LICENSING.md, "Changing the project licence").
#
# Apache-2.0 also adds a NOTICE file at the root (the attribution notice
# section 4(d) asks redistributors to keep); MIT removes it.
# After running it: regenerate THIRD_PARTY_NOTICES.md (its first paragraph names
# the licence) and the apps' licences.json (`scripts/third-party-notices.py
# apps`: they carry LICENSE and NOTICE), review `git diff`, and commit.
set -euo pipefail
cd "$(dirname "$0")/.."

YEAR_HOLDER="2026 The Homeframe contributors"

# file|MIT wording|Apache-2.0 wording. Exact text, one occurrence each.
PLACES=(
  "docs/ROADMAP.md|Local, open source (MIT), no subscription.|Local, open source (Apache-2.0), no subscription."
  "docs/ROADMAP.md|Open-source docs, CI, MIT licence, secret scan.|Open-source docs, CI, Apache-2.0 licence, secret scan."
  "tv-app/third_party/ava/NOTICE|Homeframe is MIT-licensed (LICENSE at the repository root).|Homeframe is licensed under Apache-2.0 (LICENSE at the repository root)."
  "mkdocs.yml|copyright: Homeframe is MIT-licensed open source.|copyright: Homeframe is open source under the Apache License 2.0."
  "README.md|[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)|[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)"
  "README.md|Open source under the MIT License ([LICENSE](LICENSE)).|Open source under the Apache License 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE))."
  "deploy/Dockerfile|COPY LICENSE THIRD_PARTY_NOTICES.md /app/|COPY LICENSE NOTICE THIRD_PARTY_NOTICES.md /app/"
  "scripts/addon-test-repo.sh|  LICENSE THIRD_PARTY_NOTICES.md \\|  LICENSE NOTICE THIRD_PARTY_NOTICES.md \\"
  "frontend/package.json|\"license\": \"MIT\",|\"license\": \"Apache-2.0\","
  "backend/pyproject.toml|license = \"MIT\"|license = \"Apache-2.0\""
)

current() {
  local first; first="$(grep -m1 -v '^[[:space:]]*$' LICENSE | sed 's/^[[:space:]]*//')"
  case "$first" in
    "MIT License"*) echo MIT ;;
    "Apache License"*) echo Apache-2.0 ;;
    *) echo "unknown ($first)" ;;
  esac
}

# Mentions of the project's licence outside the known places and the files that
# describe them (third-party licences are expected everywhere else).
leftovers() {
  local want="$1" other
  [ "$want" = MIT ] && other="Apache-2.0" || other="MIT"
  git ls-files -z -- '*.md' '*.yaml' '*.yml' '*.json' '*.toml' '*.kt' '*.py' '*.tsx' '*.ts' '*.html' NOTICE \
    | xargs -0 grep -nIE "(Homeframe|project|open source|licen[cs]e)[^|]{0,40}\b${other}\b|\b${other}\b[- ]licen[cs]|^${other}( —| -) see" -- 2>/dev/null \
    | grep -vE '^(THIRD_PARTY_NOTICES\.md|licensing/|docs/LICENSING\.md|scripts/set-licence\.sh|scripts/third-party-notices\.py|tools/licences/|frontend/package-lock\.json|tv-app/(app|tablet)/src/main/assets/licences\.json|tv-app/third_party/ava/NOTICE:[0-9]+:.*Otto Winter|docs/COMPETITIVE\.md)' || true
}

if [ "${1:-}" = "--check" ]; then
  echo "LICENSE says: $(current)"
  left="$(leftovers "$(current)")"
  if [ -n "$left" ]; then
    echo "$left"
    echo "set-licence: the lines above name another licence than LICENSE." >&2
    exit 1
  fi
  echo "set-licence: nothing names another licence."
  exit 0
fi

want="${1:-}"
case "$want" in MIT|Apache-2.0) ;; *) echo "usage: scripts/set-licence.sh MIT|Apache-2.0 | --check" >&2; exit 2 ;; esac
if [ "$(current)" = "$want" ]; then
  echo "set-licence: LICENSE is already $want." >&2
  exit 1
fi

if [ "$want" = MIT ]; then
  cat > LICENSE <<EOF
MIT License

Copyright (c) $YEAR_HOLDER

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
EOF
  rm -f NOTICE
else
  # The Apache License 2.0 text, verbatim (licensing/texts/Apache-2.0.txt),
  # without its optional appendix; the copyright line lives in NOTICE.
  sed '/^   END OF TERMS AND CONDITIONS/q' licensing/texts/Apache-2.0.txt > LICENSE
  cat > NOTICE <<EOF
Homeframe
Copyright $YEAR_HOLDER

This product includes software, fonts, sounds and models developed by third
parties, under their own licences: see THIRD_PARTY_NOTICES.md.
EOF
fi

for place in "${PLACES[@]}"; do
  IFS='|' read -r file mit apache <<<"$place"
  if [ "$want" = MIT ]; then from="$apache"; to="$mit"; else from="$mit"; to="$apache"; fi
  [ -f "$file" ] || { echo "set-licence: $file is missing" >&2; exit 1; }
  if grep -qF -- "$from" "$file"; then
    FROM="$from" TO="$to" python3 - "$file" <<'PY'
import os, sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
open(p, "w", encoding="utf-8").write(s.replace(os.environ["FROM"], os.environ["TO"], 1))
PY
    echo "set: $file"
  elif ! grep -qF -- "$to" "$file"; then
    echo "set-licence: $file no longer has \"$from\"; update PLACES in this script." >&2
    exit 1
  fi
done

left="$(leftovers "$want")"
if [ -n "$left" ]; then
  echo "$left"
  echo "set-licence: the lines above still name the old licence; change them by hand (and add them to PLACES)." >&2
  exit 1
fi
echo "set-licence: the project is now $want. Regenerate THIRD_PARTY_NOTICES.md and the apps' licences.json (scripts/third-party-notices.py apps; docs/LICENSING.md), review git diff, commit."
