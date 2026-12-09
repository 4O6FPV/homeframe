#!/usr/bin/env bash
# The full run: every suite (`scripts/ci.sh --full`), the publish gate's run.
# Weekly since 2026-12-08 (nightly before; the name and the files it writes,
# nightly.json and NIGHTLY-RED, stay: other tooling reads them). `scripts/ci.sh`
# runs what a change touches and reuses what passed; this catches what the
# targeting misses (a test that depends on a module through a path the import
# scan cannot see, a flaky suite, ruff over the whole tree, the full crawl, the
# apps' own builds) and what changed under a reused result (a floating image,
# a tool on the runner: what per-step credit and the passed keys cannot see).
# It never reuses (CI_REUSE=0) and its green full record is what lets
# publish-public.sh publish that tree (`scripts/ci.sh --check-publish`).
#
#   scripts/ci-nightly.sh                 this checkout as it is
#   scripts/ci-nightly.sh --ref shore-up  first check out REF (detached; a clean,
#                                         dedicated checkout only), then run its own copy
#   scripts/ci-nightly.sh --force         run whatever the load (local runs only)
#
# Scheduled from cron on the house server, on Sundays, and skipped there while
# a CI run or a release is going (docs/CI.md, "Weekly full run"): with a CI
# runner configured the steps run there, in a normal lane, so the house
# server's load does not matter and the run is never skipped for it; without
# one it skips when this box's 15-minute load is too high.
#
# A red run is loud: $HOMEFRAME_CI_STATE/NIGHTLY-RED holds what failed, and
# every scripts/ci.sh run prints it until a full run is green again.
#
# It is `scripts/ci.sh --full --keep-going` under `nice -n 15 ionice -c3`, with
# the containers at the lowest CPU weight (CI_CPU_SHARES=64): the house's own
# containers (screens, Frigate) win every contended cycle. ci.sh's lock keeps it
# from overlapping an interactive run (it waits for one to finish).
#
# Writes $HOMEFRAME_CI_STATE/nightly.json (default ~/.local/state/homeframe-ci):
#   {"date", "sha", "result": green|red|skipped, "reason", "load15",
#    "max_load", "seconds", "log"}
# and appends its output to nightly.log there. A green full run also records
# the sha as green for the deploy gate, as any ci.sh run does.
#
# Telling someone: the Homeframe backend has no authenticated endpoint that
# takes an external failure (docs/CI.md says what one would need), so the
# status file is the record. If HOMEFRAME_CI_NOTIFY is set, it is run as a
# command with the status file's path as its argument when the result is red,
# so a notifier can be plugged in without editing this script.
#
# Environment: HOMEFRAME_CI_STATE, HOMEFRAME_CI_MAX_LOAD (default: half the
# CPU count), HOMEFRAME_CI_NOTIFY.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
mkdir -p "$STATE"
STATUS="$STATE/nightly.json"
LOG="$STATE/nightly.log"

FORCE=0; REF=""
while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1 ;;
    --ref) shift; REF="${1:?--ref needs a ref}" ;;
    *) echo "ci-nightly.sh: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done
if [ -n "$REF" ]; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "ci-nightly.sh: --ref needs a clean checkout (a dedicated one: this one has changes)" | tee -a "$LOG"
    exit 2
  fi
  git checkout -q --detach "$REF" || { echo "ci-nightly.sh: cannot check out $REF" | tee -a "$LOG"; exit 2; }
  # The ref's own nightly script, so tonight's run is the one that ref ships.
  if [ "$FORCE" -eq 1 ]; then exec "$ROOT/scripts/ci-nightly.sh" --force; fi
  exec "$ROOT/scripts/ci-nightly.sh"
fi

CPUS="$(nproc 2>/dev/null || echo 4)"
MAX_LOAD="${HOMEFRAME_CI_MAX_LOAD:-$(awk -v c="$CPUS" 'BEGIN { printf "%.1f", c / 2 }')}"
LOAD15="$(awk '{print $3}' /proc/loadavg)"
SHA="$(git rev-parse HEAD)"
STARTED="$(date +%s)"

write_status() {
  RESULT="$1" REASON="$2" SHA="$SHA" LOAD15="$LOAD15" MAX_LOAD="$MAX_LOAD" \
  SECONDS_TAKEN="$(( $(date +%s) - STARTED ))" LOGFILE="$LOG" STATUS="$STATUS" python3 - <<'PY'
import json, os
from datetime import datetime, timezone
record = {
    "date": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    "sha": os.environ["SHA"],
    "result": os.environ["RESULT"],
    "reason": os.environ["REASON"],
    "load15": float(os.environ["LOAD15"]),
    "max_load": float(os.environ["MAX_LOAD"]),
    "seconds": int(os.environ["SECONDS_TAKEN"]),
    "log": os.environ["LOGFILE"],
}
tmp = os.environ["STATUS"] + ".tmp"
with open(tmp, "w") as fh:
    json.dump(record, fh, indent=2)
    fh.write("\n")
os.replace(tmp, os.environ["STATUS"])
PY
}

{
  echo "=== ci-nightly $(date -Is) on ${SHA:0:7} (load15 $LOAD15, max $MAX_LOAD)"
} >>"$LOG"

RUNNER_CONF="${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}"
ON_RUNNER=0
[ "${CI_RUNNER:-}" != local ] && { [ -n "${CI_RUNNER:-}" ] || grep -q '^[^#[:space:]][^=]*$' "$RUNNER_CONF" 2>/dev/null; } && ON_RUNNER=1
if [ "$FORCE" -eq 0 ] && [ "$ON_RUNNER" -eq 0 ] && awk -v l="$LOAD15" -v m="$MAX_LOAD" 'BEGIN { exit !(l > m) }'; then
  echo "skipped: 15-minute load $LOAD15 is above $MAX_LOAD" | tee -a "$LOG"
  write_status skipped "load15 $LOAD15 > $MAX_LOAD"
  exit 0
fi

# Full suites over the whole tree; the base does not matter to --full but is
# recorded, so use the deployed build like an interactive run would.
CI_REUSE=0 CI_PRIORITY=0 CI_CPU_SHARES=64 CI_NICE=15 nice -n 15 ionice -c3 \
  "$ROOT/scripts/ci.sh" --full --keep-going >>"$LOG" 2>&1
status=$?
tail -n 1 "$LOG"

# This sha's own record (last.json may be another worktree's run by now).
REC="$STATE/runs/$SHA.json"
if [ "$status" -eq 0 ]; then
  flaky="$(python3 -c 'import json,sys; print(", ".join(json.load(open(sys.argv[1])).get("flaky", [])))' "$REC" 2>/dev/null || true)"
  write_status green "every suite passed${flaky:+ (flaky: $flaky, in flaky.log)}"
  rm -f "$STATE/NIGHTLY-RED"
else
  failed="$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(", ".join(s["name"] for s in r["steps"] if s["status"]=="fail") or "see log")' "$REC" 2>/dev/null || echo "see log")"
  write_status red "failed: $failed"
  printf '%s %s failed: %s (log %s, step logs %s)\n' "$(date -Is)" "${SHA:0:8}" "$failed" "$LOG" "$STATE/logs/$SHA" > "$STATE/NIGHTLY-RED"
  if [ -n "${HOMEFRAME_CI_NOTIFY:-}" ]; then
    $HOMEFRAME_CI_NOTIFY "$STATUS" >>"$LOG" 2>&1 || echo "notify command failed" >>"$LOG"
  fi
  exit 1
fi
