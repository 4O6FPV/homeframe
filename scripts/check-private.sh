#!/usr/bin/env bash
# Fail if the tree contains any word from a private deny-list: the names,
# addresses and ids of a real household that must never reach the public repo.
#
#   scripts/check-private.sh            check tracked and untracked (not ignored) files
#   scripts/check-private.sh --counts   also print how many lines hit each word
#
# The deny-list itself is private, so it is never in the repo. It is read from,
# in order:
#   HOMEFRAME_PRIVATE_WORDS_LIST   the list itself, newline-separated (CI passes
#                                  a repository secret here)
#   HOMEFRAME_PRIVATE_WORDS        a path to the list
#   ~/.config/homeframe-private-words
# With none of them present the check is skipped (exit 0) and says so.
#
# One term per line; blank lines and lines starting with # are ignored. Matching
# is case-insensitive, and a term only matches whole: it may not continue into a
# letter or digit on either side (so "art" does not match "start"), but `_`, `.`
# and `-` count as edges, so "alex" still matches inside `person.alex_doe`.

set -euo pipefail
cd "$(dirname "$0")/.."

counts=0
[ "${1:-}" = "--counts" ] && counts=1

list=""
if [ -n "${HOMEFRAME_PRIVATE_WORDS_LIST:-}" ]; then
  list="$HOMEFRAME_PRIVATE_WORDS_LIST"
  source_name="HOMEFRAME_PRIVATE_WORDS_LIST"
else
  file="${HOMEFRAME_PRIVATE_WORDS:-$HOME/.config/homeframe-private-words}"
  if [ -r "$file" ]; then
    list="$(cat "$file")"
    source_name="$file"
  fi
fi
if [ -z "${list//[[:space:]]/}" ]; then
  echo "check-private: no deny-list (HOMEFRAME_PRIVATE_WORDS_LIST, HOMEFRAME_PRIVATE_WORDS or ~/.config/homeframe-private-words); skipped."
  exit 0
fi

LIST="$list" COUNTS="$counts" SOURCE_NAME="$source_name" python3 - <<'PY'
import os, re, subprocess, sys

terms = []
for raw in os.environ["LIST"].splitlines():
    t = raw.strip()
    if t and not t.startswith("#"):
        terms.append(t)
if not terms:
    print("check-private: the deny-list is empty; skipped.")
    sys.exit(0)

# Documented exceptions: stripped from a line before matching.
def edge(t):
    return r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?![A-Za-z0-9])"

rx = {t: re.compile(edge(t), re.I) for t in terms}

out = subprocess.run(
    ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
    capture_output=True, check=True,
).stdout.split(b"\0")
files = [f.decode() for f in out if f]

hits, per_term = [], {t: 0 for t in terms}
for path in files:
    if not os.path.isfile(path):
        continue
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        continue
    if b"\0" in data[:8192]:
        continue  # binary
    text = data.decode("utf-8", "replace")
    # A term can only match where its letters occur. A substring test per term
    # and then one single-term regex per candidate is ~20x faster than the
    # many-term alternation (which tried every term at every offset: ~20 s a run).
    low = text.lower()
    cand = [t for t in terms if t.lower() in low]
    cand = [t for t in cand if rx[t].search(text)]
    if not cand:
        continue
    for n, line in enumerate(text.splitlines(), 1):
        checked = line
        found = [t for t in cand if rx[t].search(checked)]
        if found:
            hits.append((path, n, found, line.strip()))
            for t in found:
                per_term[t] += 1

if os.environ.get("COUNTS") == "1" and os.environ["SOURCE_NAME"] != "HOMEFRAME_PRIVATE_WORDS_LIST":
    for t in terms:
        print(f"{per_term[t]:6d}  {t}")

# A list passed in the environment is a CI secret: a public job log must show
# where a hit is, never the word or the line that would repeat it.
quiet = os.environ["SOURCE_NAME"] == "HOMEFRAME_PRIVATE_WORDS_LIST"
if hits:
    for path, n, found, line in hits:
        print(f"{path}:{n}" if quiet else f"{path}:{n}: [{', '.join(found)}] {line[:160]}")
    print(f"check-private: {len(hits)} line(s) contain private words "
          f"(list: {os.environ['SOURCE_NAME']}).", file=sys.stderr)
    sys.exit(1)
print(f"check-private: clean ({len(terms)} terms, {len(files)} files).")
PY
