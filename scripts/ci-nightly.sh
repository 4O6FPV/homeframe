#!/usr/bin/env bash
# Nightly: every suite, serially, at the lowest priority this box offers, and
# only when the box is quiet. `scripts/ci.sh` runs what a change touches; this
# catches what the targeting misses (a test that depends on a module through a
# path the import scan cannot see, a flaky suite, ruff over the whole tree).
#
#   scripts/ci-nightly.sh            skip if the 15-minute load is too high
#   scripts/ci-nightly.sh --force    run whatever the load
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

FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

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

if [ "$FORCE" -eq 0 ] && awk -v l="$LOAD15" -v m="$MAX_LOAD" 'BEGIN { exit !(l > m) }'; then
  echo "skipped: 15-minute load $LOAD15 is above $MAX_LOAD" | tee -a "$LOG"
  write_status skipped "load15 $LOAD15 > $MAX_LOAD"
  exit 0
fi

# Full suites over the whole tree; the base does not matter to --full but is
# recorded, so use the deployed build like an interactive run would.
CI_CPU_SHARES=64 CI_NICE=15 nice -n 15 ionice -c3 \
  "$ROOT/scripts/ci.sh" --full --keep-going >>"$LOG" 2>&1
status=$?
tail -n 1 "$LOG"

if [ "$status" -eq 0 ]; then
  write_status green "every suite passed"
else
  failed="$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(", ".join(s["name"] for s in r["steps"] if s["status"]=="fail") or "see log")' "$STATE/last.json" 2>/dev/null || echo "see log")"
  write_status red "failed: $failed"
  if [ -n "${HOMEFRAME_CI_NOTIFY:-}" ]; then
    $HOMEFRAME_CI_NOTIFY "$STATUS" >>"$LOG" 2>&1 || echo "notify command failed" >>"$LOG"
  fi
  exit 1
fi
