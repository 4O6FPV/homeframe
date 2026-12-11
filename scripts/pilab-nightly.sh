#!/usr/bin/env bash
# The Pi lab (tools/pilab) every night, in a slot of its own on the CI runner.
#
# The lab and CI share one runner and cannot run together: the lab's emulated
# kiosk and its VM are timed, and so are CI's crawls. So this takes the runner
# the way a CI run takes a lane, only all of it: every lane's lock
# (scripts/ci.sh, docs/CI.md "Lanes") and the demo capture's. CI runs that are
# going finish first; runs that start meanwhile queue, as they do behind any
# busy lane, and say that the lab has the runner. When the runner is not free
# within the wait, the night is skipped, with the reason recorded.
#
#   scripts/pilab-nightly.sh                    this checkout's HEAD
#   scripts/pilab-nightly.sh --ref shore-up     first check out REF (detached; a
#                                               clean, dedicated checkout only)
#   scripts/pilab-nightly.sh --stages "taps"    matrix taps adopt vm (default: all);
#                                               nav by name only
#   scripts/pilab-nightly.sh --wait 20          minutes to wait for the runner (60)
#   scripts/pilab-nightly.sh --limit 45         minutes the lab may hold it (120)
#
# It is a backstop, not a gate: nothing here writes runs/<sha>.json or
# NIGHTLY-RED, so a red night never stops a deploy. What it writes, under
# $HOMEFRAME_CI_STATE/pilab (default ~/.local/state/homeframe-ci/pilab):
#
#   <date>.json    {"date", "sha", "ref", "result": green|red|skipped, "reason",
#                   "waited_seconds", "seconds", "stages": [{"name", "status",
#                   "seconds", "detail"}], "runner", "log"}; last.json is a copy
#   SUMMARY        the last night in one line; summary.log has every night's
#   logs/<date>/   the run's output and each stage's log from the runner
#
# The exit status is 0 for green and skipped, 1 for red. HOMEFRAME_CI_NOTIFY,
# when set, is run with the record's path on a red night (as ci-nightly.sh's).
#
# Stopping it (^C, a TERM, a killed tool call) stops the lab on the runner and
# only then lets go of the lanes: a keeper process holds the locks, as ci.sh's
# does. PILAB_KEEP=1 leaves the VM and the lab server up on the runner after
# the run (for a look by hand; the next run removes them), PILAB_REUSE=1 runs
# the VM stages on what such a run left, and PILAB_VM_STAGES names them
# (tools/pilab/nightly.sh).
#
# Environment: HOMEFRAME_CI_STATE, HOMEFRAME_CI_RUNNER_CONF, CI_RUNNER
# (user@host; overrides the runner file), CI_RUNNER_LANES, HOMEFRAME_CI_NOTIFY,
# PILAB_KEEP, PILAB_REMOTE_HOME (the lab's directory on the runner, relative to
# its home; default pilab/nightly).

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
OUT="$STATE/pilab"
RUNNER_CONF="${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}"
RHOME="${PILAB_REMOTE_HOME:-pilab/nightly}"
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4)

STAGES="matrix taps adopt vm"; WAIT_MIN=60; LIMIT_MIN=120; REF=""; ARGS=("$@")
while [ $# -gt 0 ]; do
  case "$1" in
    --stages) shift; STAGES="${1:?--stages needs a list}" ;;
    --wait) shift; WAIT_MIN="${1:?--wait needs minutes}" ;;
    --limit) shift; LIMIT_MIN="${1:?--limit needs minutes}" ;;
    --ref) shift; REF="${1:?--ref needs a ref}" ;;
    *) echo "pilab-nightly.sh: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done
case "$WAIT_MIN$LIMIT_MIN" in *[!0-9]*) echo "pilab-nightly.sh: --wait and --limit take whole minutes" >&2; exit 2 ;; esac
case "${PILAB_VM_STAGES:-}" in *[!a-z\ ]*) echo "pilab-nightly.sh: PILAB_VM_STAGES takes names" >&2; exit 2 ;; esac
case "$STAGES" in *[!a-z\ ]*) echo "pilab-nightly.sh: --stages takes names (matrix taps adopt vm nav)" >&2; exit 2 ;; esac
if [ -n "$REF" ]; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "pilab-nightly.sh: --ref needs a clean checkout (a dedicated one: this one has changes)" >&2
    exit 2
  fi
  git checkout -q --detach "$REF" || { echo "pilab-nightly.sh: cannot check out $REF" >&2; exit 2; }
  # The ref's own copy of this script, without --ref.
  pass=(); skip=0
  for a in "${ARGS[@]}"; do
    if [ "$skip" -eq 1 ]; then skip=0; continue; fi
    if [ "$a" = --ref ]; then skip=1; continue; fi
    pass+=("$a")
  done
  PILAB_REF="$REF" exec "$ROOT/scripts/pilab-nightly.sh" "${pass[@]}"
fi

mkdir -p "$OUT"
SHA="$(git rev-parse HEAD)"
DAY="$(date +%F)"
STARTED="$(date +%s)"
LOGDIR="$OUT/logs/$DAY"
LOG="$LOGDIR/run.log"
rm -rf "$LOGDIR"; mkdir -p "$LOGDIR"
WAITED=0
RUNNER="${CI_RUNNER:-$(sed -n '/^[[:space:]]*[^#[:space:]][^=]*$/{s/^[[:space:]]*//;s/[[:space:]]*$//;p;q}' "$RUNNER_CONF" 2>/dev/null)}"

say() { echo "pilab-nightly: $*" | tee -a "$LOG"; }

# The night's record and its one line. $1 result, $2 reason; the stages are
# read from the run's log.
record() {
  RESULT="$1" REASON="$2" SHA="$SHA" REF="${PILAB_REF:-}" DAY="$DAY" OUT="$OUT" LOG="$LOG" RUNNER="$RUNNER" \
  WAITED="$WAITED" TOOK="$(( $(date +%s) - STARTED ))" python3 - <<'PY'
import json, os, re
from datetime import datetime, timezone
env = os.environ
stages = []
try:
    with open(env["LOG"], errors="replace") as fh:
        for line in fh:
            m = re.match(r"::pilab-stage:: (\S+) (ok|fail|skipped) (\d+) ?(.*)", line.strip())
            if m:
                stages.append({"name": m[1], "status": m[2], "seconds": int(m[3]), "detail": m[4].strip()})
except OSError:
    pass
now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
record = {
    "date": now, "sha": env["SHA"], "ref": env["REF"] or None, "result": env["RESULT"], "reason": env["REASON"],
    "waited_seconds": int(env["WAITED"]), "seconds": int(env["TOOK"]), "stages": stages,
    "runner": env["RUNNER"].split("@")[-1] or None, "log": env["LOG"],
}
out = env["OUT"]
for name in (env["DAY"] + ".json", "last.json"):
    tmp = os.path.join(out, name + ".tmp")
    with open(tmp, "w") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, os.path.join(out, name))
ok = sum(1 for s in stages if s["status"] == "ok")
line = f"{now} pilab {env['SHA'][:8]} {env['RESULT'].upper()}: {env['REASON']}"
if stages:
    line += f" ({ok} of {len(stages)} stages ok, {int(env['TOOK']) // 60} min, waited {int(env['WAITED']) // 60} min for the runner)"
with open(os.path.join(out, "SUMMARY.tmp"), "w") as fh:
    fh.write(line + "\n")
os.replace(os.path.join(out, "SUMMARY.tmp"), os.path.join(out, "SUMMARY"))
with open(os.path.join(out, "summary.log"), "a") as fh:
    fh.write(line + "\n")
print(line)
PY
  # A fortnight of logs is enough.
  find "$OUT/logs" -mindepth 1 -maxdepth 1 -type d -mtime +14 -exec rm -rf {} + 2>/dev/null
}
skip() { say "skipped: $1"; record skipped "$1" | tee -a "$LOG"; exit 0; }

say "$(date -Is) on ${SHA:0:8}: $STAGES"
[ -n "$RUNNER" ] || skip "no CI runner is configured ($RUNNER_CONF): the lab runs only there"
[ "$RUNNER" = local ] && skip "CI_RUNNER=local: the lab runs only on a runner"
ssh -n "${SSH_OPTS[@]}" "$RUNNER" 'command -v docker >/dev/null && test -e /dev/kvm' 2>>"$LOG" \
  || skip "the runner ${RUNNER#*@} does not answer (ssh, docker, /dev/kvm)"

# --- the runner, all of it ------------------------------------------------------
lockname="$(printf '%s' "$RUNNER" | tr -c 'A-Za-z0-9.' '_')"
exec 6>>"$STATE/pilab-$lockname.lock"
flock -n 6 || skip "another Pi lab run has the runner"
printf 'pid=%s\nsince=%s\nlimit_min=%s\n' "$$" "$(date +%H:%M)" "$LIMIT_MIN" > "$STATE/pilab-$lockname.lock"

LANES="${CI_RUNNER_LANES:-$(sed -n 's/^[[:space:]]*lanes[[:space:]]*=[[:space:]]*//p' "$RUNNER_CONF" 2>/dev/null | sed 's/[^0-9].*$//' | tail -n 1)}"
case "$LANES" in ''|*[!0-9]*|0) LANES=2 ;; esac
# A lane some run was once given beyond that (CI_RUNNER_LANES on its command line) counts too.
for f in "$STATE/lane-$lockname-"*.lock; do
  [ -e "$f" ] || continue
  n="${f##*-}"; n="${n%.lock}"
  case "$n" in ''|*[!0-9]*) ;; *) [ "$n" -gt "$LANES" ] && LANES="$n" ;; esac
done
# fd 20+n holds lane n; fd 19 the demo capture's lock.
want=(capture); for n in $(seq 1 "$LANES"); do want+=("$n"); done
lock_of() { [ "$1" = capture ] && echo "$STATE/capture-$lockname.lock" || echo "$STATE/lane-$lockname-$1.lock"; }
fd_of() { [ "$1" = capture ] && echo 19 || echo $((20 + $1)); }
deadline=$(( STARTED + WAIT_MIN * 60 ))
said=""
while :; do
  left=()
  for w in "${want[@]}"; do
    fd="$(fd_of "$w")"
    eval "exec $fd>>\"\$(lock_of \"\$w\")\""
    if flock -n "$fd"; then continue; fi
    eval "exec $fd>&-"
    left+=("$w")
  done
  [ "${#left[@]}" -eq 0 ] && break
  want=("${left[@]}")
  busy="$(printf '%s ' "${left[@]}" | sed 's/capture/the demo capture/; s/ $//')"
  if [ "$(date +%s)" -ge "$deadline" ]; then
    WAITED=$(( $(date +%s) - STARTED ))
    skip "the runner was not free within $WAIT_MIN min: CI still had lane(s) $busy"
  fi
  [ "$busy" = "$said" ] || say "waiting for CI to finish on ${RUNNER#*@}: lane(s) $busy (up to $WAIT_MIN min; new runs queue behind the lab)"
  said="$busy"
  sleep 2
done
WAITED=$(( $(date +%s) - STARTED ))
say "the runner is the lab's: $LANES lanes and the demo capture held (waited ${WAITED} s)"

# The locks go to a keeper, as in ci.sh: it lives as long as this shell, then
# stops the lab on the runner, and only then lets go. This shell's children
# (ssh, python) inherit none of them.
MAIN=$$
SSH_PIDF="$OUT/.ssh-$$"; DONEF="$OUT/.done-$$"
rm -f "$SSH_PIDF" "$DONEF"
( while kill -0 "$MAIN" 2>/dev/null && [ "$(cut -d' ' -f3 "/proc/$MAIN/stat" 2>/dev/null)" != Z ]; do
    sleep 1 6>&- 19>&- 2>/dev/null
  done
  if [ ! -e "$DONEF" ]; then
    sp="$(cat "$SSH_PIDF" 2>/dev/null)"
    if [ -n "$sp" ] && tr '\0' ' ' < "/proc/$sp/cmdline" 2>/dev/null | grep -q 'pilab/nightly\.sh'; then
      kill -TERM "$sp" 2>/dev/null
    fi
    timeout 180 ssh -n "${SSH_OPTS[@]}" "$RUNNER" "sleep 3; bash $RHOME/repo/tools/pilab/nightly.sh --cleanup" || true
  fi
  rm -f "$SSH_PIDF" "$DONEF"
  : > "$STATE/pilab-$lockname.lock" ) </dev/null >/dev/null 2>&1 &
exec 6>&- 19>&-
for n in $(seq 1 "$LANES"); do eval "exec $((20 + n))>&-"; done

# --- the tree, then the lab -----------------------------------------------------
# HEAD as committed (the lab needs no build output), swapped in whole.
if ! git archive --format=tar HEAD | ssh "${SSH_OPTS[@]}" "$RUNNER" \
     "set -e; mkdir -p $RHOME; rm -rf $RHOME/repo.new; mkdir $RHOME/repo.new; tar -x -C $RHOME/repo.new; rm -rf $RHOME/repo; mv $RHOME/repo.new $RHOME/repo" 2>>"$LOG"; then
  say "the tree could not be copied to the runner"
  record red "the tree could not be copied to ${RUNNER#*@}" | tee -a "$LOG"
  touch "$DONEF"
  exit 1
fi

# -tt: the runner side gets a hangup when this connection ends, and stops.
RAW="$LOGDIR/.raw"
ssh -tt "${SSH_OPTS[@]}" "$RUNNER" \
  "cd $RHOME/repo && PILAB_KEEP=${PILAB_KEEP:-0} PILAB_REUSE=${PILAB_REUSE:-0} ${PILAB_VM_STAGES:+PILAB_VM_STAGES='$PILAB_VM_STAGES'} PILAB_HOME=\$HOME/$RHOME exec tools/pilab/nightly.sh $STAGES" </dev/null >"$RAW" 2>&1 &
SSH_PID=$!
echo "$SSH_PID" > "$SSH_PIDF"
stop_lab() {
  kill -TERM "$SSH_PID" 2>/dev/null
  timeout 180 ssh -n "${SSH_OPTS[@]}" "$RUNNER" "sleep 3; bash $RHOME/repo/tools/pilab/nightly.sh --cleanup" >/dev/null 2>&1 || true
}
trap 'tr -d "\r" < "$RAW" >> "$LOG" 2>/dev/null; stop_lab; touch "$DONEF"; record red "stopped (a signal)" | tee -a "$LOG"; exit 1' INT TERM HUP
limit=$(( $(date +%s) + LIMIT_MIN * 60 ))
shown=0; over=0
while kill -0 "$SSH_PID" 2>/dev/null; do
  # Each stage's line as it lands.
  total="$(grep -c '^::pilab-stage::' "$RAW" 2>/dev/null || true)"
  if [ "${total:-0}" -gt "$shown" ]; then
    grep '^::pilab-stage::' "$RAW" | tr -d '\r' | sed -n "$((shown + 1)),${total}p"
    shown="$total"
  fi
  if [ "$(date +%s)" -ge "$limit" ]; then over=1; stop_lab; break; fi
  sleep 2
done
wait "$SSH_PID" 2>/dev/null; rc=$?
trap - INT TERM HUP
tr -d '\r' < "$RAW" >> "$LOG"; rm -f "$RAW"
total="$(grep -c '^::pilab-stage::' "$LOG" || true)"
[ "${total:-0}" -gt "$shown" ] && grep '^::pilab-stage::' "$LOG" | sed -n "$((shown + 1)),${total}p"
# Each stage's own log, small; a failure is read there.
rsync -a -e "ssh ${SSH_OPTS[*]}" "$RUNNER:$RHOME/logs/" "$LOGDIR/" >/dev/null 2>&1 || true
touch "$DONEF"

failed="$(sed -n 's/^::pilab-stage:: \([^ ]*\) fail .*/\1/p' "$LOG" | tr '\n' ' ' | sed 's/ $//')"
done_line="$(grep -c '^::pilab-done::' "$LOG" || true)"
if [ "$over" -eq 1 ]; then
  record red "stopped after $LIMIT_MIN min, the most it may hold the runner${failed:+; failed: $failed}" | tee -a "$LOG"
elif [ "${done_line:-0}" -eq 0 ]; then
  record red "the run on ${RUNNER#*@} ended without its closing line (ssh exit $rc)${failed:+; failed: $failed}" | tee -a "$LOG"
elif [ -n "$failed" ]; then
  first="$(sed -n 's/^::pilab-stage:: \([^ ]*\) fail [0-9]* \(.*\)/\1: \2/p' "$LOG" | head -n 1 | cut -c1-200)"
  record red "failed: $failed. $first" | tee -a "$LOG"
else
  record green "every stage passed" | tee -a "$LOG"
  exit 0
fi
if [ -n "${HOMEFRAME_CI_NOTIFY:-}" ]; then
  $HOMEFRAME_CI_NOTIFY "$OUT/$DAY.json" >>"$LOG" 2>&1 || echo "notify command failed" >>"$LOG"
fi
exit 1
