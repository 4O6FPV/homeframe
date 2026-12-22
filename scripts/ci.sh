#!/usr/bin/env bash
# Local CI: run the tests the change touches, not every test there is.
#
#   scripts/ci.sh                 changes since the last deployed build
#   scripts/ci.sh --base <ref>    changes since <ref>
#   scripts/ci.sh --full          every suite and the UI crawl's full set: the publish
#                                 gate (scripts/ci-nightly.sh runs it every week)
#   scripts/ci.sh --plan          print what would run and why; run nothing
#   scripts/ci.sh --keep-going    run every chosen step, whatever is red (CI_KEEP_GOING=1)
#   scripts/ci.sh --fail-fast     stop at the first red step (CI_KEEP_GOING=0)
#   scripts/ci.sh --report [REF]  print the last run's report for REF (default HEAD) again
#   scripts/ci.sh --crawl-only kitchen@larger-text[,phone,livingtab@*] [--repeat N] [--load[=LANES]]
#                                 only those UI crawl jobs (as the report names them; board@*: every
#                                 state of a board) on this tree as it is, N times, optionally beside
#                                 synthetic CPU load: a fix checked against the exact failing case;
#                                 never a green record for the deploy gate
#   scripts/ci.sh --preflight     the cheap checks only (lint, types, secrets, check-private,
#                                 the tools' and the targeted unit tests), in minutes: before a
#                                 full run; never a green record for the deploy gate
#   scripts/ci.sh --lint          the cheap checks HERE, in seconds, no runner and no lane:
#                                 check-private, US spelling, set-owner's list, the changelog
#                                 fragments, ruff, eslint, tsc, secrets, actionlint, shellcheck,
#                                 the add-on linter, the tools'
#                                 unit tests and the translation coverage, as the plan names them
#                                 for this branch's changes. The same step functions a run uses.
#                                 Run it before every ci.sh; no record
#   scripts/ci.sh --fast          a branch's check while it is worked on: what THIS BRANCH changed
#                                 (the diff from its merge base with --base), the tests those
#                                 changes reach (a shared backend module: the tests that name it;
#                                 vitest related plus the tests that read the tree; scripts/
#                                 ci_select.py --fast), and no browser steps (the crawls, the demo
#                                 site and drift, the outage check, the custom tiles' sandbox, the
#                                 Debian install). The whole
#                                 suites and the browser steps run once, on the merged batch;
#                                 never a green record for the deploy gate
#   scripts/ci.sh --no-reuse      diff against the base as asked, and run every step the
#                                 plan names, whatever earlier green runs passed (CI_REUSE=0)
#   scripts/ci.sh --check-publish [REF]   exit 0 when a --full run was green on REF's
#                                 tree (default HEAD), else 1: the publish gate; runs nothing
#
# Two gates (docs/CI.md, "Speed"): a default run is the deploy gate (what the
# change touches, cheapest checks first); `--full` is the publish gate. A red
# cheap check (lint, types, secrets, the tools' tests) stops the run before the
# suites; after that a red step does not: every other step still runs, and the
# run ends with ONE report (logs/<sha>/report.txt, scripts/ci_report.py) of what
# is red, flaky, warned about, reused and not run. A default run diffs against
# the nearest green tree when that is nearer than the base (scripts/ci_reuse.py:
# an identical tree runs only the always-run checks), skips a crawl whose exact
# inputs already passed, and skips a step that ran green in an earlier run, red
# or green, when nothing changed since would run it (per-step credit: its record
# says "reused" and from where). A failed step that passes one retry of what
# failed is FLAKY: green, said, and logged in flaky.log (scripts/ci_flaky.py;
# CI_RETRY=0: none).
#
# The changed files are `git diff BASE HEAD` plus anything uncommitted or
# untracked. scripts/ci_select.py maps them to test sets (the rules are in its
# docstring and in docs/CI.md); this script prints that choice, runs it one
# step at a time, prints CI-GREEN or CI-RED, exits nonzero when red, and writes
# the result to $HOMEFRAME_CI_STATE (default ~/.local/state/homeframe-ci):
#
#   runs/<sha>.json   this sha's last result: base, sets, steps (each: ran green
#                     here, or reused from which tree and when), green/red, time
#   logs/<sha>/report.txt, report.json   the run's one report (--report prints it)
#   last.json         a copy of the latest run
#   logs/<sha>/*.log  each step's full output
#   deployed-sha      written by the deploy (homelab.sh); the default base
#   passed/<step>/<key>  a crawl's inputs that passed (scripts/ci_reuse.py input-key)
#   flaky.log         steps that failed and passed their retry: to be fixed
#   nightly.json      the weekly full run's result; NIGHTLY-RED while it is red
#
# The deploy refuses a sha without a green record here. A run on a dirty tree
# is recorded but never counts as green for the sha: the tests did not run on
# what that sha contains.
#
# Where the steps run (docs/CI.md, "Runner"): on a CI runner host when one is
# configured, else here. The plan, check-private, the lock and the record stay
# on this host either way; a runner gets the tree (tracked + untracked files,
# no .git, no secrets), runs the steps in one of its lanes, streams the output
# back, and its logs are copied into logs/<sha>/ here.
#
#   CI_RUNNER=user@host   run on that host (an error if it cannot be reached)
#   CI_RUNNER=local       run here
#   (unset)               the host in ~/.config/homeframe-ci/runner when it
#                         answers, else here
#
# Here: one run at a time (a lock in the state dir), every container at reduced
# CPU weight, `nice`, and a hard cap of CI_CPUS cores (3; 0 lifts it): this box
# also serves the house. On a runner: one run per lane, no cap (the runner does
# nothing else). Lane 1 is the priority lane: runs from a priority worktree, or
# with CI_PRIORITY=1, go first; other runs borrow it only while no priority run
# waits. Of two runs queued for one worktree the older exits (exit 3,
# SUPERSEDED); a run that has started is never stopped (docs/CI.md, "Lanes").
#
# Environment: HOMEFRAME_CI_STATE, CI_CPU_SHARES (default 512), CI_NICE (10),
# CI_CPUS (3), CI_WORKERS (test workers; default: the cores a run may use, or
# CI_SHARED_WORKERS (4) for a run on a runner that is not the priority one),
# TAIL (lines of a failed step's log to print, 40), HOMEFRAME_CI_GRADLE_VOLUME
# (homeframe-gradle-merge), CI_VITEST_ARGS (extra vitest arguments), CI_RUNNER,
# CI_MIN_FREE_GB (free disk a run needs where its steps run; 10, 0 = no check),
# CI_RUNNER_LANES (else lanes= in the runner file, else 2), CI_PRIORITY (1|0),
# CI_GRADLE_SLOTS (Gradle builds at once on a runner; 1), CI_UIQA_SET (fast|full|none: the crawl's set, whatever the
# plan chose), UIQA_JOBS (board states crawled at once; default 1 here, `auto` on a
# runner: as the host has room), UIQA_MAX_JOBS and UIQA_HOST_SLOTS (auto's ceilings),
# CI_REUSE (1|0), CI_REUSE_MAX_AGE_H (72), CI_RETRY (1|0), CI_KEEP_GOING (1: never
# stop; 0: stop at the first red step; unset: stop only after a red cheap check),
# CI_LOAD_LOOPS (busy loops per simulated lane of --load; 4), CI_LOAD_MAX_S (1800).

set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

BASE_REF=""
FULL=0
PLAN_ONLY=0
# What a red step does to the rest of the run: `cheap` (the default: the cheap
# checks all run, and a red one stops the run before the suites), `never`
# (--keep-going, CI_KEEP_GOING=1: everything runs), `first` (--fail-fast,
# CI_KEEP_GOING=0: stop at the first red step).
ON_RED_ARG=""
PREFLIGHT=0
FAST=0
LINT=0
EXEC_PLAN=""
LIST_PLAN=""
CRAWL_ONLY=""
CRAWL_REPEAT=1
CRAWL_LOAD=""
while [ $# -gt 0 ]; do
  case "$1" in
    --base) shift; BASE_REF="${1:?--base needs a ref}" ;;
    --base=*) BASE_REF="${1#--base=}" ;;
    --full) FULL=1 ;;
    --plan) PLAN_ONLY=1 ;;
    --keep-going) ON_RED_ARG=never ;;
    --fail-fast) ON_RED_ARG=first ;;
    --crawl-only) shift; CRAWL_ONLY="${1:?--crawl-only needs board[@variant],...}" ;;
    --crawl-only=*) CRAWL_ONLY="${1#--crawl-only=}" ;;
    --repeat) shift; CRAWL_REPEAT="${1:?--repeat needs a count}" ;;
    --repeat=*) CRAWL_REPEAT="${1#--repeat=}" ;;
    --load) CRAWL_LOAD=3 ;;
    --load=*) CRAWL_LOAD="${1#--load=}" ;;
    --report)
      ref=HEAD
      if [ $# -gt 1 ] && [ "${2#-}" = "$2" ]; then shift; ref="$1"; fi
      cd "$(dirname "$0")/.."
      exec python3 scripts/ci_report.py show --state "${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}" --ref "$ref" ;;
    --preflight) PREFLIGHT=1 ;;
    --fast) FAST=1 ;;
    --lint) LINT=1 ;;
    # Internal: the runner side of a remote run (the plan comes from the client).
    --exec) shift; EXEC_PLAN="${1:?--exec needs a plan file}" ;;
    # Internal: print the steps a plan file runs, one name a line, and run none
    # (the plan's own list, and scripts/ci_reuse.py's per-step credit).
    --steps-of) shift; LIST_PLAN="${1:?--steps-of needs a plan file}" ;;
    --no-reuse) CI_REUSE=0 ;;
    --check-publish)
      ref=HEAD
      if [ $# -gt 1 ] && [ "${2#-}" = "$2" ]; then shift; ref="$1"; fi
      cd "$(dirname "$0")/.."
      exec python3 scripts/ci_reuse.py check-publish --state "${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}" --ref "$ref" ;;
    -h|--help) sed -n '2,104p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "ci.sh: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done

# A red ruff must not wait an hour for the crawls (a release did, 2026-12-05:
# red in 2 s, said after an hour). That protection stays, as a gate between the
# cheap checks and everything else: check-private, us-spelling, owner-files,
# changelog, ruff, npm-deps, eslint, tsc, secrets, actionlint, shellcheck,
# addon-lint and the tools'
# tests all run (so one run names every cheap failure), and when one is red the
# run stops there, in minutes. They are deterministic, fixed in a minute, and
# the fix often edits the very files the suites and crawls read; secrets and
# check-private also mean the commit itself has to change. Past that gate a red
# step no longer stops the run (it did until 2026-12-08: one intermittent crawl
# finding made a release run red three times, each time hiding whether the
# later steps were green, and each fix started every step again): the other
# steps run, their green results are kept as per-step credit, and the run ends
# with one report. The one exception later on: when npm-deps is red, the steps
# that need node_modules are not run (they could only fail for that reason).
ON_RED="${ON_RED_ARG:-}"
if [ -z "$ON_RED" ]; then
  case "${CI_KEEP_GOING:-}" in 1) ON_RED=never ;; 0) ON_RED=first ;; *) ON_RED=cheap ;; esac
fi
[ -n "$CRAWL_ONLY" ] && ON_RED=never      # every repeat runs: the findings are the point
[ "$LINT" -eq 1 ] && ON_RED=never         # every cheap check runs: one go names them all
if [ "$LINT" -eq 1 ] && { [ "$FULL" -eq 1 ] || [ "$PREFLIGHT" -eq 1 ] || [ "$FAST" -eq 1 ] || [ -n "$CRAWL_ONLY" ] || [ "$PLAN_ONLY" -eq 1 ]; }; then
  echo "ci.sh: --lint runs alone (with --base): not with --full, --fast, --preflight, --crawl-only or --plan" >&2; exit 2
fi
case "$CRAWL_REPEAT" in ''|*[!0-9]*|0) echo "ci.sh: --repeat needs a count of 1 or more" >&2; exit 2 ;; esac
case "$CRAWL_LOAD" in ''|[1-4]) ;; *) echo "ci.sh: --load=LANES simulates 1 to 4 busy lanes (default 3)" >&2; exit 2 ;; esac
if [ -n "$CRAWL_ONLY" ] && { [ "$FULL" -eq 1 ] || [ "$PREFLIGHT" -eq 1 ] || [ "$FAST" -eq 1 ]; }; then
  echo "ci.sh: --crawl-only runs the named crawl jobs alone: not with --full, --fast or --preflight" >&2; exit 2
fi
if [ -z "$CRAWL_ONLY" ] && { [ "$CRAWL_REPEAT" != 1 ] || [ -n "$CRAWL_LOAD" ]; }; then
  echo "ci.sh: --repeat and --load are for --crawl-only" >&2; exit 2
fi
STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
CPU_SHARES="${CI_CPU_SHARES:-512}"
NICE="${CI_NICE:-10}"
TAIL="${TAIL:-40}"
GRADLE_VOLUME="${HOMEFRAME_CI_GRADLE_VOLUME:-homeframe-gradle-merge}"

# Is there room for a run? (Runs where the steps run: sent to the runner over
# ssh before the tree is copied, as lane_claim is, or called here for a local
# run.) A run writes to two places: the lane's tree and logs under $HOME, and
# Docker's own directory (images, volumes, the build cache). When either file
# system has under MIN_GB free it says so in one line and returns 3; a full
# disk used to show as a crawl dying mid-run with no clear error (issue 205).
# Anything it cannot read (no df, no docker) is not a reason to stop a run.
disk_low() {
  local min_gb="${1:-10}" dir line mount free seen=" " low=""
  case "$min_gb" in ''|*[!0-9]*|0) return 0 ;; esac
  for dir in "$HOME" "$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || true)"; do
    [ -d "$dir" ] || continue
    line="$(df -Pk "$dir" 2>/dev/null | awk 'NR==2 {print $6, int($4/1048576)}')"
    mount="${line% *}"; free="${line##* }"
    case "$free" in ''|*[!0-9]*) continue ;; esac
    case "$seen" in *" $mount "*) continue ;; esac
    seen="$seen$mount "
    [ "$free" -lt "$min_gb" ] && low="${low:+$low, }$free GB free on $mount"
  done
  [ -z "$low" ] && return 0
  echo "ci.sh: the disk is nearly full on $(hostname -s 2>/dev/null || echo this host): $low; a run needs $min_gb GB (CI_MIN_FREE_GB). Nothing was run. Free some space (scripts/ci-runner-prune.sh; docs/CI.md, \"Disk\"), then run it again."
  return 3
}

# Make lane LANE on this runner free for a new run (runs on the runner: the
# client sends this function over ssh before it copies the tree, and the run
# calls it again under its run.lock with its own process group as SELF).
#   - an older run in the lane whose ssh session is gone (its parent is no
#     longer sshd: the client died) is stopped, by its own process group only,
#     and its containers are removed by its run id at once: a `docker run`
#     client outlives a TERM (it passes the signal on to the container and
#     waits for it), so it kept its container going and the lane's run.lock
#     held (issue 80, 2026-12-02);
#   - a run whose client is still connected is waited for (CI_LANE_WAIT s),
#     then this run gives up: return 1, nothing touched;
#   - the containers of runs in this lane that are gone are removed: by their
#     run id (homeframe.ci.run=<lane>.<pid>.<start>), and those of older
#     ci.sh versions by their lane label, once no run of theirs is left.
lane_claim() {
  local lane="$1" self="${2:-}" plan="$HOME/ci/lanes/$1/plan.sh" wait="${CI_LANE_WAIT:-120}" t=0
  local found live p pg pp id run rpid rst rid
  mkdir -p "$HOME/ci/lanes/$lane"
  while :; do
    found=""; live=""
    for p in $(pgrep -f -- "ci.sh --exec $plan( |\$)" || true); do
      pg="$(ps -o pgid= -p "$p" 2>/dev/null | tr -d ' ')"
      [ -n "$pg" ] && [ "$pg" = "$p" ] || continue     # a run's own shell leads its group
      [ "$pg" = "$self" ] && continue
      found="$found $p"
      pp="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"
      if [ -n "$pp" ] && ps -o comm= -p "$pp" 2>/dev/null | grep -Eq "${CI_LIVE_PARENT:-^sshd}"; then
        live="$live $p"
      else
        rid="$lane.$p.$(awk '{print $22}' "/proc/$p/stat" 2>/dev/null)"
        echo "ci.sh: lane $lane: stopping run $p, whose client is gone (its process group $pg, its containers homeframe.ci.run=$rid)"
        kill -TERM -- "-$pg" 2>/dev/null || true
        # Then its containers: their `docker run` clients end with them and let go of run.lock.
        docker ps -aq --filter "label=homeframe.ci.run=$rid" 2>/dev/null | xargs -r docker rm -f >/dev/null 2>&1 || true
      fi
    done
    [ -z "$found" ] && break
    if [ "$t" -ge "$wait" ]; then
      echo "ci.sh: lane $lane on the runner still runs pids$found${live:+ (client connected:$live)}: this run touches nothing there"
      return 1
    fi
    sleep 1; t=$((t + 1))
  done
  # Containers of runs in this lane that are gone, by run id: before the wait
  # for run.lock, since a gone run's `docker run` clients hold it as long as
  # their containers live.
  docker ps --filter label=homeframe.ci.run --format '{{.ID}} {{.Label "homeframe.ci.run"}}' 2>/dev/null \
    | while read -r id run; do
        case "$run" in "$lane".*) ;; *) continue ;; esac
        rpid="${run#*.}"; rst="${rpid#*.}"; rpid="${rpid%%.*}"
        [ "$(awk '{print $22}' "/proc/$rpid/stat" 2>/dev/null)" = "$rst" ] && continue   # that run is alive
        docker rm -f "$id" >/dev/null 2>&1 || true
      done
  # No other run's process is left in the lane: the client side also waits for its run.lock.
  if [ -z "$self" ] && ! flock -w "$wait" "$HOME/ci/lanes/$lane/run.lock" true; then
    echo "ci.sh: lane $lane on the runner is still held (run.lock): this run touches nothing there"
    return 1
  fi
  docker ps -q --filter "label=homeframe.ci.lane=$lane" 2>/dev/null | xargs -r docker rm -f >/dev/null 2>&1 || true
  return 0
}

# ============================================================================
# The runner side of a remote run: the client computed the plan and synced the
# tree; run the steps, say each step's result on a marker line, and exit.
# ============================================================================
if [ -n "$LIST_PLAN" ]; then
  # --steps-of: the plan's steps by name, from run_steps itself (nothing runs).
  MODE=list
  VOL_SUFFIX=""
  # shellcheck disable=SC1090
  . "$LIST_PLAN"
  LOGDIR=/nonexistent
  RED=0
elif [ -n "$EXEC_PLAN" ]; then
  MODE=runner
  # shellcheck disable=SC1090
  . "$EXEC_PLAN"      # the plan's assignments + LANE, LOGDIR, ON_RED, RED, ...
  CI_CPUS=0           # a dedicated host: no cap beyond its own
  VOL_SUFFIX="-lane$LANE"
  export HOMEFRAME_HA_TEST_VOLUME="homeframe-ha-tests-venv$VOL_SUFFIX"
  # Containers carry this run's own id (lane, pid, start time), so a cleanup
  # takes exactly one run's containers, never another run's in the same lane
  # (a run's cleanup by the lane's label once removed the next run's crawl).
  RUN_ID="$LANE.$$.$(awk '{print $22}' "/proc/$$/stat")"
  export CI_DOCKER_LABEL="homeframe.ci.run=$RUN_ID"
  # One run in a lane at a time, on the runner too. The client's lane lock
  # frees when the client dies (^C, TaskStop, a killed tool call), but this
  # side used to run on: through the next run's tree copy, its clearing of the
  # lane's logs and its steps (a lane's logs "vanished" mid-run, 2026-12-02).
  # Now a run holds run.lock for its life, stops itself when its client is
  # gone (the keepalive below), and lane_claim stops an older run that cannot.
  RUN_LOCK="$HOME/ci/lanes/$LANE/run.lock"
  exec 7>"$RUN_LOCK"
  if ! flock -w "${CI_LANE_WAIT:-120}" 7; then
    echo "ci.sh: lane $LANE on this runner still runs another run (pids: $(fuser "$RUN_LOCK" 2>/dev/null | tr -s ' ')); this run touches nothing there"
    exit 2      # no ::ci-done:: line: the client reports the runner failing, red
  fi
  lane_claim "$LANE" "$$" || exit 2
  # A keepalive line every 20 s: when the client is gone the write fails, and
  # the run removes its own containers and stops (sshd made this run a process
  # group of its own, so `kill 0` reaches only it).
  # It keeps the lane's run.lock until it has cleaned up (its sleep does not).
  (
    trap '' PIPE
    # The run ending normally stops this first (its EXIT trap); a run that
    # died on a write to the closed channel (SIGPIPE: no trap runs) is
    # cleaned up here like one whose write here failed.
    while :; do
      sleep "${CI_KEEPALIVE:-20}" >/dev/null 2>&1 7>&-
      if ! kill -0 "$$" 2>/dev/null || ! printf '::ci-alive::\n' 2>/dev/null; then
        c="$(docker ps -q --filter "label=$CI_DOCKER_LABEL")"
        [ -n "$c" ] && docker rm -f $c >/dev/null 2>&1
        kill -TERM 0
        exit 0
      fi
    done
  ) </dev/null &
  KEEPALIVE=$!
  # Its stdout is the ssh channel: the client's ssh would wait for it to end.
  trap 'kill "$KEEPALIVE" 2>/dev/null || true' EXIT
  # The lane's tree is exactly the client's file list: drop what is not in it
  # (a file another branch had), keeping the lane's caches.
  python3 - "$ROOT" "$EXEC_FILES" <<'PY'
import os, sys
root, listing = os.fsencode(sys.argv[1]), sys.argv[2]
with open(listing, "rb") as fh:
    keep = {p for p in fh.read().split(b"\0") if p}
# Caches and build output the lane keeps between runs; nothing in the list is under them
# that the client did not just send.
PROTECT = {b"node_modules", b".gradle", b"build", b".cxx", b".kotlin", b"__pycache__"}
for d, dirs, files in os.walk(root, topdown=True):
    rel = os.path.relpath(d, root)
    sub = []
    for name in dirs:
        full = os.path.join(d, name)
        if os.path.islink(full):
            files.append(name)
        elif name not in PROTECT:
            sub.append(name)
    dirs[:] = sub
    for name in files:
        p = os.path.normpath(os.path.join(rel, name))
        if p not in keep:
            os.unlink(os.path.join(d, name))
# Then the directories left empty, deepest first; never into a cache (Gradle's
# build output there is root's).
found = []
for d, dirs, _ in os.walk(root, topdown=True):
    dirs[:] = [x for x in dirs if x not in PROTECT and not os.path.islink(os.path.join(d, x))]
    found.append(d)
for d in reversed(found):
    if d != root and not os.listdir(d):
        os.rmdir(d)
PY
else
  MODE=local
  VOL_SUFFIX=""
  mkdir -p "$STATE/runs" "$STATE/logs"

  SHA="$(git rev-parse HEAD)"
  SHORT="$(git rev-parse --short HEAD)"

  # --- the base ---------------------------------------------------------------
  commit_of() { git rev-parse --verify --quiet "$1^{commit}" 2>/dev/null; }

  deployed_sha() {
    # 1. what homelab.sh recorded on its last deploy or rollback
    if [ -s "$STATE/deployed-sha" ]; then
      local s; s="$(tr -d '[:space:]' < "$STATE/deployed-sha")"
      if commit_of "$s" >/dev/null; then commit_of "$s"; return 0; fi
    fi
    # 2. the tag of the image the `screens` container runs (homelab.sh tags by sha)
    if command -v docker >/dev/null 2>&1; then
      local img tag
      img="$(docker inspect -f '{{.Image}}' screens 2>/dev/null || true)"
      if [ -n "$img" ]; then
        for tag in $(docker images hadash/backend --format '{{.Tag}} {{.ID}}' 2>/dev/null \
                     | awk -v id="${img#sha256:}" 'index(id, $2) == 1 && $1 != "latest" {print $1}'); do
          if commit_of "$tag" >/dev/null; then commit_of "$tag"; return 0; fi
        done
      fi
    fi
    return 1
  }

  if [ -n "$BASE_REF" ]; then
    BASE="$(commit_of "$BASE_REF")" || { echo "ci.sh: --base $BASE_REF is not a commit here" >&2; exit 2; }
    BASE_SOURCE="--base $BASE_REF"
  elif BASE="$(deployed_sha)"; then
    BASE_SOURCE="last deployed build"
  elif BASE="$(commit_of HEAD~1)"; then
    BASE_SOURCE="HEAD~1 (no deployed build found)"
  else
    BASE="$SHA"; BASE_SOURCE="HEAD (no parent)"
  fi

  # --fast and --lint check what this branch changed: the diff from its merge
  # base with the base, not from the base's tip. `git diff shore-up HEAD` on a
  # branch behind shore-up also lists everything shore-up gained since, turned
  # around (a branch 7 behind: 113 files instead of its own 65, and the whole
  # backend suite for a models/ file it never touched; 2026-12-09).
  MB_NOTE=""
  if { [ "$FAST" -eq 1 ] || [ "$LINT" -eq 1 ]; } && [ "$BASE" != "$SHA" ]; then
    if mb="$(git merge-base "$BASE" HEAD 2>/dev/null)" && [ -n "$mb" ] && [ "$mb" != "$BASE" ]; then
      MB_NOTE="this branch's own changes: the diff from ${mb:0:7}, its merge base with ${BASE:0:7} ($BASE_SOURCE), which is $(git rev-list --count "HEAD..$BASE") commit(s) ahead of it"
      BASE="$mb"
    fi
  fi

  # The nearest green tree (scripts/ci_reuse.py base): when an earlier green run's
  # commit is an ancestor of HEAD and nearer than the base, diff against it. The
  # record keeps covering what was asked: its `base` is COVERS (the deploy gate
  # reads it), its `diff_base` what this run diffed against.
  COVERS="$BASE"; DIFF_BASE_NOTE=""; REUSE_FROM=""; REUSE_SAME_TREE=""; REUSE_LOGS=""
  REUSE_KIND=(); [ "$FAST" -eq 1 ] && REUSE_KIND=(--fast)      # a --fast run also builds on --fast runs
  if [ "$FULL" -eq 0 ] && [ "$LINT" -eq 0 ] && [ "${CI_REUSE:-1}" != 0 ] && [ "$BASE" != "$SHA" ]; then
    if reuse="$(python3 scripts/ci_reuse.py base --state "$STATE" --head "$SHA" --base "$BASE" "${REUSE_KIND[@]}" 2>&1)"; then
      eval "$reuse"
      if [ -n "$REUSE_FROM" ]; then
        BASE="$REUSE_DIFF_BASE"; COVERS="$REUSE_COVERS"
        DIFF_BASE_NOTE="$REUSE_WHY"
      fi
    else
      echo "ci.sh: the reuse check failed (running as asked): $(printf '%s' "$reuse" | tail -n 1)"
    fi
  fi

  # --- the changed files --------------------------------------------------------
  UNCOMMITTED="$( { git diff --name-only HEAD; git ls-files --others --exclude-standard; } | sort -u)"
  DIRTY=0; [ -n "$UNCOMMITTED" ] && DIRTY=1
  CHANGED="$( { git diff --name-only "$BASE" HEAD; printf '%s\n' "$UNCOMMITTED"; } | sed '/^$/d' | sort -u)"

  SELECT_ARGS=(--format sh)
  [ "$FULL" -eq 1 ] && SELECT_ARGS+=(--full)
  { [ "$FAST" -eq 1 ] || [ "$LINT" -eq 1 ]; } && SELECT_ARGS+=(--fast)
  PLAN_SH="$(printf '%s\n' "$CHANGED" | python3 scripts/ci_select.py "${SELECT_ARGS[@]}")"
  eval "$PLAN_SH"
  # CI_DEB13 (install.sh for real on Debian 13 amd64, image mode: when the
  # installer or what it installs changed) is the plan's own now (ci_select.py).

  # The crawls and the demo site are content-addressed (docs/CI.md, "Speed"):
  # each runs exactly when the inputs it reads (scripts/ci_reuse.py input-key:
  # git ls-tree of its paths, tests and docs left out) have not passed it yet,
  # on any branch, in any run: $STATE/passed/<step>/<key>. A diff that touched
  # those inputs but came back to a tree that passed runs nothing again; a merge
  # whose own diff touched no board but ships board code the crawl never passed
  # together runs it (8e1586e, 2026-11-28, UI sign-off). With uncommitted changes
  # the key is not the tree's, so the plan's own choice also stands then.
  # `--full` (and CI_REUSE=0) runs them whatever passed.
  FULL_NOTE=""; [ "$FULL" -eq 1 ] && FULL_NOTE=" (--full: always)"
  # Like every reused result, a passed key counts for CI_REUSE_MAX_AGE_H hours
  # (it had no age before). PASSED_SHA and PASSED_WHEN: where and when it passed.
  KEYED_REUSED=()      # "step sha when": content-addressed steps not run, for the record
  passed() {   # $1 step, $2 key
    PASSED_SHA=""; PASSED_WHEN=""
    [ "$FULL" -eq 0 ] && [ "${CI_REUSE:-1}" != 0 ] && [ -s "$STATE/passed/$1/$2" ] || return 1
    local t
    read -r PASSED_SHA PASSED_WHEN _ < "$STATE/passed/$1/$2" || true
    t="$(date -d "$PASSED_WHEN" +%s 2>/dev/null)" || return 1
    awk -v now="$(date +%s)" -v t="$t" -v h="${CI_REUSE_MAX_AGE_H:-72}" 'BEGIN { exit !(now - t <= h * 3600) }'
  }
  UIQA_SET_DEFAULT=fast; [ "${CI_UIQA_MODE:-none}" = full ] && UIQA_SET_DEFAULT=full
  UI_KEY="$(python3 scripts/ci_reuse.py input-key uiqa-crawl --extra "$UIQA_SET_DEFAULT")"
  if [ "$FULL" -eq 0 ]; then
    if passed uiqa-crawl "$UI_KEY" && { [ "$DIRTY" -eq 0 ] || [ "${CI_UIQA_MODE:-none}" = none ]; }; then
      [ "${CI_UIQA_MODE:-none}" != none ] && CI_WHY+=("uiqa crawl: skipped, these exact inputs passed it ($UI_KEY)")
      CI_UIQA_MODE=none
      [ -z "${CI_UIQA_SET:-}" ] && KEYED_REUSED+=("uiqa-crawl $PASSED_SHA $PASSED_WHEN")
    elif [ "${CI_UIQA_MODE:-none}" = none ]; then
      CI_UIQA_MODE=fast
      CI_WHY+=("uiqa crawl: fast set (the boards' code $UI_KEY has not passed the crawl)")
    fi
  fi

  # CI_UIQA_SET (fast|full|webkit-phone|none) picks the crawl's set whatever the plan says:
  # `--full` with CI_UIQA_SET=fast is every suite with the fast crawl (the full
  # set is 26 board states, hours even several at once).
  if [ -n "${CI_UIQA_SET:-}" ]; then
    CI_UIQA_MODE="$CI_UIQA_SET"
    CI_WHY+=("uiqa crawl: the $CI_UIQA_SET set, because CI_UIQA_SET=$CI_UIQA_SET")
  fi
  UI_KEY="$(python3 scripts/ci_reuse.py input-key uiqa-crawl --extra "${CI_UIQA_MODE}")"

  # The admin crawl (tools/admincrawl, ADMIN-UX-PLAN §14.1): what the admin is
  # made of: the admin's code, the API routes and the verdicts it reads, the
  # crawl itself. Tests and docs do not count, nor the rest of the backend: the
  # crawl is three containers on a shared host, so it runs for what can change
  # an admin page, not for every backend edit.
  ADMIN_KEY="$(python3 scripts/ci_reuse.py input-key admin-crawl)"
  CI_ADMIN_CRAWL=0
  # An uncommitted change is not in the key (it reads HEAD): the same inputs,
  # the crawl's own code and baseline included (ci_reuse.py STEP_INPUTS).
  if ! passed admin-crawl "$ADMIN_KEY" || { [ "$DIRTY" -eq 1 ] \
      && python3 scripts/ci_reuse.py touches admin-crawl <<< "$UNCOMMITTED" >/dev/null; }; then
    CI_ADMIN_CRAWL=1
    CI_WHY+=("admin crawl: what the admin is made of ($ADMIN_KEY) has not passed it$FULL_NOTE")
  else
    KEYED_REUSED+=("admin-crawl $PASSED_SHA $PASSED_WHEN")
  fi

  # The in-browser demo (docs/DEMO.md, "In-browser demo"): built and booted
  # headless when what it is made of has not passed: the screens and the admin
  # it wraps, its stand-in server and its house.
  DEMO_KEY="$(python3 scripts/ci_reuse.py input-key demo-site)"
  CI_DEMO_SITE=0
  if ! passed demo-site "$DEMO_KEY" || { [ "$DIRTY" -eq 1 ] \
      && grep -qE '^(frontend/(demo|src|runtime|admin)|tools/demo|backend/homeframe/pages)/' <<< "$UNCOMMITTED"; }; then
    CI_DEMO_SITE=1
    CI_WHY+=("demo site: what the demo is made of ($DEMO_KEY) has not passed it$FULL_NOTE")
  else
    KEYED_REUSED+=("demo-site $PASSED_SHA $PASSED_WHEN")
  fi

  # The demo drift check captures the demo afresh and compares it with the
  # committed capture. When that capture was itself captured from this very
  # tree (scripts/demo-capture.sh stamps it; the release chain re-captures and
  # commits just before its run), the step would capture the same tree twice
  # (about 220 s): left out, and recorded as reused (scripts/ci_reuse.py).
  if [ "${CI_DEMO_DRIFT:-}" = 1 ] && [ "$FULL" -eq 0 ] && [ "${CI_REUSE:-1}" != 0 ] && [ "$DIRTY" -eq 0 ] \
     && cap="$(python3 scripts/ci_reuse.py capture-check --state "$STATE" --clock "${HOMEFRAME_DEMO_NOW:-}" 2>/dev/null)"; then
    read -r c_sha c_when <<< "$cap"
    CI_DEMO_DRIFT=""
    CI_WHY+=("demo drift: not run: the committed capture was captured from this very tree (scripts/demo-capture.sh, ${c_when:0:16})")
    KEYED_REUSED+=("demo-drift $c_sha $c_when")
  fi

  dirty_note=""; [ "$DIRTY" -eq 1 ] && dirty_note=" + uncommitted changes"
  if [ -n "$DIFF_BASE_NOTE" ]; then
    echo "ci.sh: $SHORT$dirty_note vs ${BASE:0:7}, the nearest green tree; covers changes since ${COVERS:0:7} ($BASE_SOURCE)"
    echo "  reuse: $DIFF_BASE_NOTE"
  else
    echo "ci.sh: $SHORT$dirty_note vs ${BASE:0:7} ($BASE_SOURCE)"
  fi
  [ -n "$MB_NOTE" ] && echo "  $MB_NOTE"
  [ "$PREFLIGHT" -eq 1 ] && echo "ci.sh: --preflight: the cheap checks only (not a deploy gate: no green record)"
  # A red full run (weekly: scripts/ci-nightly.sh) is said on every run until one is green again.
  if [ -f "$STATE/NIGHTLY-RED" ]; then
    echo "ci.sh: NIGHTLY RED: $(head -n 1 "$STATE/NIGHTLY-RED") (scripts/ci-nightly.sh; $STATE/nightly.json)"
  fi
  for line in "${CI_WHY[@]}"; do echo "  $line"; done

  if [ "$PREFLIGHT" -eq 1 ]; then
    CI_UIQA_MODE=none; CI_ADMIN_CRAWL=0; CI_DEMO_SITE=0; CI_DEB13=0; CI_DEMO_DRIFT=""; CI_OUTAGE=""; CI_TILES_SANDBOX=""; CI_OIDC_PROVIDERS=""; CI_REALTIME_BROWSER=""
    KEYED_REUSED=()
    CI_HA_MODE=none; CI_TV_MODE=none; CI_TABLET_MODE=none; CI_DOCS_MODE=none; CI_ESPHOME_CONFIG=""; CI_BUNDLE_BUDGET=""; CI_HASSFEST=""
    CI_ANDROID_NOTICES=""
    [ "$CI_BACKEND_MODE" = full ] && CI_BACKEND_MODE=none   # the full suite is not cheap: the run's job
    [ "$CI_AGENT_MODE" = full ] && CI_AGENT_MODE=none
    CI_FE_MODE=none                                          # vitest is the whole suite: the run's job
  fi
  # --fast: the unit suites, lint, types and budgets as planned; the browser
  # steps wait for the merged batch's own run (docs/CI.md, "Fast").
  if [ "$FAST" -eq 1 ]; then
    echo "ci.sh: --fast: no crawls, demo site, demo drift, outage check, custom tiles' sandbox, identity providers, realtime voice browser check or Debian install; the tests this branch's changes reach, not the whole suites (not a deploy gate: no green record)"
    CI_UIQA_MODE=none; CI_ADMIN_CRAWL=0; CI_DEMO_SITE=0; CI_DEB13=0; CI_DEMO_DRIFT=""; CI_OUTAGE=""; CI_TILES_SANDBOX=""; CI_OIDC_PROVIDERS=""; CI_REALTIME_BROWSER=""
    KEYED_REUSED=()
  fi
  # --lint: only the cheap checks of the plan, here (run_steps stops after them).
  if [ "$LINT" -eq 1 ]; then
    echo "ci.sh: --lint: the cheap checks only, on this host (no runner, no record; then scripts/ci.sh --fast)"
    CI_UIQA_MODE=none; CI_ADMIN_CRAWL=0; CI_DEMO_SITE=0; CI_DEB13=0; CI_DEMO_DRIFT=""; CI_OUTAGE=""; CI_TILES_SANDBOX=""; CI_OIDC_PROVIDERS=""; CI_REALTIME_BROWSER=""; KEYED_REUSED=()
    CI_HA_MODE=none; CI_TV_MODE=none; CI_TABLET_MODE=none; CI_DOCS_MODE=none; CI_ESPHOME_CONFIG=""; CI_BUNDLE_BUDGET=""; CI_IMAGE_MODE=none
    CI_ANDROID_NOTICES=""
    CI_BACKEND_MODE=none; CI_AGENT_MODE=none; CI_FE_MODE=none; CI_HASSFEST=""
  fi
  # --crawl-only: nothing but the named crawl jobs, on the set a run would crawl
  # (fast; CI_UIQA_SET=full for a job only the full set has).
  if [ -n "$CRAWL_ONLY" ]; then
    CI_UIQA_MODE="${CI_UIQA_SET:-fast}"
    case "$CI_UIQA_MODE" in fast|full) ;; *) echo "ci.sh: --crawl-only crawls the fast or the full set (CI_UIQA_SET=$CI_UIQA_MODE)" >&2; exit 2 ;; esac
    echo "ci.sh: --crawl-only: $CRAWL_ONLY of the $CI_UIQA_MODE set, $CRAWL_REPEAT time(s)${CRAWL_LOAD:+, beside the load of $CRAWL_LOAD busy lane(s)} (not a deploy gate: no green record)"
    CI_ADMIN_CRAWL=0; CI_DEMO_SITE=0; CI_DEB13=0; CI_DEMO_DRIFT=""; CI_OUTAGE=""; CI_TILES_SANDBOX=""; CI_OIDC_PROVIDERS=""; CI_REALTIME_BROWSER=""; KEYED_REUSED=()
    CI_HA_MODE=none; CI_TV_MODE=none; CI_TABLET_MODE=none; CI_DOCS_MODE=none; CI_ESPHOME_CONFIG=""; CI_BUNDLE_BUDGET=""
    CI_ANDROID_NOTICES=""
    CI_BACKEND_MODE=none; CI_AGENT_MODE=none; CI_FE_MODE=none; CI_FE_LINT_MODE=none; CI_FE_TSC=""
    CI_RUFF_MODE=none; CI_ACTIONLINT=""; CI_IMAGE_MODE=none; CI_TRANSLATION_COVERAGE=""; CI_TOOLS_SUITES=()
    CI_SHELLCHECK=""; CI_ADDON_LINT=""; CI_HASSFEST=""
  fi

  # The plan as a file of assignments: what a runner sources (--exec), and what
  # `--steps-of` lists the steps of.
  CI_UIQA_MODE="${CI_UIQA_MODE:-none}"
  CI_REUSED_STEPS=" "; CI_UNNEEDED_STEPS=" "; CI_UIQA_FIRST=""
  CI_SHELLCHECK="${CI_SHELLCHECK:-}"; CI_ADDON_LINT="${CI_ADDON_LINT:-}"; CI_HASSFEST="${CI_HASSFEST:-}"
  CI_ANDROID_NOTICES="${CI_ANDROID_NOTICES:-}"
  plan_vars() {
    printf '%s\n' "$PLAN_SH"
    declare -p CI_UIQA_MODE CI_ADMIN_CRAWL CI_DEMO_SITE ON_RED RED CI_DEB13 PREFLIGHT FULL \
      CI_DEMO_DRIFT CI_OUTAGE CI_TILES_SANDBOX CI_OIDC_PROVIDERS CI_REALTIME_BROWSER CI_HA_MODE CI_TV_MODE CI_TABLET_MODE CI_DOCS_MODE CI_ESPHOME_CONFIG CI_BUNDLE_BUDGET CI_TRANSLATION_COVERAGE CI_TOOLS_SUITES \
      CI_BACKEND_MODE CI_AGENT_MODE CI_FE_MODE CI_FE_LINT_MODE CI_FE_TSC CI_RUFF_MODE CI_ACTIONLINT CI_IMAGE_MODE \
      CI_SHELLCHECK CI_ADDON_LINT CI_HASSFEST CI_ANDROID_NOTICES \
      CI_REUSED_STEPS CI_UNNEEDED_STEPS CI_UIQA_FIRST CRAWL_ONLY CRAWL_REPEAT CRAWL_LOAD
  }
  RED=0
  PLAN_TMP="$(mktemp)"
  plan_vars > "$PLAN_TMP"
  if ! PLANNED_STEPS="$(bash scripts/ci.sh --steps-of "$PLAN_TMP" 2>/dev/null | tr '\n' ' ')"; then
    echo "ci.sh: could not list the plan's steps: no per-step credit this run"
    PLANNED_STEPS=""
  fi
  rm -f "$PLAN_TMP"

  # Credit for green steps of earlier runs, red or green (scripts/ci_reuse.py
  # steps; docs/CI.md): a step that ran green on a tree since which nothing
  # changed that would run it is not run again. Its record says "reused", from
  # which tree and when. Never with --full, --no-reuse, a dirty tree (it earns
  # none and uses none), --fast, --preflight or --crawl-only.
  REUSED_INFO=()       # "step sha tree when"
  # A --fast run takes credit too, from --fast runs as well (they never give
  # any to a deploy-gate run): after a red fast run and a fix, only the steps the
  # fix touches run again.
  if [ "$FULL" -eq 0 ] && [ "${CI_REUSE:-1}" != 0 ] && [ "$DIRTY" -eq 0 ] && [ "$PREFLIGHT" -eq 0 ] \
     && [ "$LINT" -eq 0 ] && [ -z "$CRAWL_ONLY" ] && [ -n "${PLANNED_STEPS// /}" ]; then
    if credit="$(python3 scripts/ci_reuse.py steps --state "$STATE" --head "$SHA" --covers "$COVERS" --planned "$PLANNED_STEPS" "${REUSE_KIND[@]}" 2>&1)"; then
      while read -r r_name r_sha r_tree r_when r_files r_run; do
        [ -n "$r_name" ] || continue
        CI_REUSED_STEPS+="$r_name "
        REUSED_INFO+=("$r_name $r_sha $r_tree $r_when")
        echo "  reuse: $r_name ran green on tree ${r_tree:0:8} (${r_sha:0:8}, ${r_when:0:16}, a $r_run run); none of the $r_files file(s) changed since would run it"
      done <<< "$credit"
    else
      echo "ci.sh: the per-step credit check failed (running every step): $(printf '%s' "$credit" | tail -n 1)"
    fi
  fi
  for k in "${KEYED_REUSED[@]}"; do
    read -r r_name r_sha r_when <<< "$k"
    if [ "$r_name" = demo-drift ]; then echo "  reuse: demo-drift not run: the committed capture is this tree's own (${r_when:0:16})"
    else echo "  reuse: $r_name not run: these exact inputs passed it (${r_sha:0:8}, ${r_when:0:16})"; fi
  done
  # npm-deps only prepares node_modules: not needed when every step that reads
  # them is reused.
  NPM_USERS="eslint tsc vitest vitest-clock uiqa-crawl admin-crawl demo-site tiles-sandbox android-tablet"
  need_npm=0
  for st in $PLANNED_STEPS; do
    case " $NPM_USERS " in *" $st "*) case "$CI_REUSED_STEPS" in *" $st "*) ;; *) need_npm=1 ;; esac ;; esac
  done
  case " $PLANNED_STEPS " in *" npm-deps "*) [ "$need_npm" -eq 0 ] && [ -z "$CRAWL_ONLY" ] && CI_UNNEEDED_STEPS=" npm-deps " ;; esac

  # The crawl after a red crawl (docs/CI.md, "The crawl after a fix"): the jobs
  # that were red in the last crawl of this line of commits run first, and the
  # rest only when they are green, so a fix that did not work is red in minutes.
  # CI_UIQA_PHASES=0: all at once, as before.
  CRAWL_PREV=""
  case "$CI_UIQA_MODE" in
    fast|full)
      if [ -z "$CRAWL_ONLY" ] && [ "$FULL" -eq 0 ] && [ "${CI_UIQA_PHASES:-1}" != 0 ] && [ -z "${UIQA_BOARDS:-}" ]; then
        CRAWL_PREV="$(mktemp)"
        if CI_UIQA_FIRST="$(python3 scripts/ci_report.py crawl-prev --state "$STATE" --head "$SHA" --out "$CRAWL_PREV" 2>/dev/null)" \
           && [ -n "$CI_UIQA_FIRST" ]; then
          echo "  uiqa crawl: first the job(s) red in the last crawl ($(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sha"][:8])' "$CRAWL_PREV" 2>/dev/null || echo '?')): $CI_UIQA_FIRST; the rest only if they are green"
        else
          CI_UIQA_FIRST=""; rm -f "$CRAWL_PREV"; CRAWL_PREV=""
        fi
      fi ;;
  esac

  # Nothing for the runner (docs and scripts only, or a tree that already
  # passed): no lane taken, no lock waited for; the always-run checks run here.
  NO_WORK=0
  if [ "$CI_RUFF_MODE" = none ] && [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] \
     && [ "$CI_BACKEND_MODE" = none ] && [ "$CI_AGENT_MODE" = none ] && [ "$CI_DEB13" -eq 0 ] \
     && [ "${CI_UIQA_MODE:-none}" = none ] && [ "$CI_ADMIN_CRAWL" -eq 0 ] && [ "$CI_DEMO_SITE" -eq 0 ] \
     && [ -z "${CI_DEMO_DRIFT:-}" ] && [ -z "${CI_OUTAGE:-}" ] && [ -z "${CI_BUNDLE_BUDGET:-}" ] \
     && [ -z "${CI_TILES_SANDBOX:-}" ] && [ -z "${CI_OIDC_PROVIDERS:-}" ] && [ -z "${CI_REALTIME_BROWSER:-}" ] \
     && [ -z "${CI_TRANSLATION_COVERAGE:-}" ] \
     && [ -z "${CI_ESPHOME_CONFIG:-}" ] && [ -z "${CI_ANDROID_NOTICES:-}" ] \
     && [ "$CI_HA_MODE" = none ] && [ "${CI_DOCS_MODE:-none}" = none ] && [ "${CI_IMAGE_MODE:-none}" = none ] \
     && [ -z "${CI_ACTIONLINT:-}" ] && [ "${#CI_TOOLS_SUITES[@]}" -eq 0 ] \
     && [ -z "${CI_SHELLCHECK:-}" ] && [ -z "${CI_ADDON_LINT:-}" ] && [ -z "${CI_HASSFEST:-}" ] \
     && [ "$CI_TV_MODE" = none ] && [ "$CI_TABLET_MODE" = none ]; then
    NO_WORK=1
    echo "  nothing to run on a runner: the always-run checks only"
  else
    # Or every step for the runner is reused.
    left=""
    for st in $PLANNED_STEPS; do
      case " check-private us-spelling owner-files changelog secrets $CI_REUSED_STEPS $CI_UNNEEDED_STEPS " in *" $st "*) ;; *) left="$left $st" ;; esac
    done
    if [ -z "$left" ] && [ -n "${PLANNED_STEPS// /}" ]; then
      NO_WORK=1
      echo "  nothing to run on a runner: every other step is reused; the always-run checks only"
    fi
  fi

  if [ "$PLAN_ONLY" -eq 1 ]; then
    rm -f "$CRAWL_PREV"
    exit 0
  fi

  # --- where it runs ------------------------------------------------------------
  SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
  RUNNER_CONF="${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}"
  runner_ok() { ssh "${SSH_OPTS[@]}" "$1" 'docker info >/dev/null 2>&1 && command -v rsync >/dev/null && command -v python3 >/dev/null' 2>/dev/null; }
  RUNNER=""
  [ "$LINT" -eq 1 ] && CI_RUNNER=local
  case "$NO_WORK:${CI_RUNNER:-}" in
    1:*|0:local) ;;
    0:)
      conf="$(sed -n '/^[^#[:space:]][^=]*$/{p;q}' "$RUNNER_CONF" 2>/dev/null || true)"
      if [ -n "$conf" ]; then
        if runner_ok "$conf"; then RUNNER="$conf"
        else echo "ci.sh: the runner $conf does not answer: running here (CPU cap ${CI_CPUS:-3})"; fi
      fi ;;
    *)
      runner_ok "$CI_RUNNER" || { echo "ci.sh: CI_RUNNER=$CI_RUNNER does not answer (ssh, docker, rsync, python3)" >&2; exit 2; }
      RUNNER="$CI_RUNNER" ;;
  esac
  [ -n "$RUNNER" ] && MODE=remote

  # The runner file's settings, after its user@host line (docs/CI.md, "Lanes"):
  #   lanes=3                     how many lanes (CI_RUNNER_LANES wins; default 2)
  #   priority=~/hf-wt-prod       a worktree whose runs are priority (repeatable)
  #   gradle_slots=1              Gradle builds at once across the lanes
  conf_get() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$RUNNER_CONF" 2>/dev/null | sed 's/[[:space:]]*$//'; }

  # --- locks --------------------------------------------------------------------
  # Here: one heavy job at a time. On a runner: one run per lane, the locks kept
  # here (this host is the runner's only client). Lane 1 is the priority lane.
  SHA_LOCKED=0
  mkdir -p "$STATE/sha-locks"
  exec 8>"$STATE/sha-locks/$SHA"
  if [ "$LINT" -eq 1 ]; then
    # Seconds of lint beside whatever else runs: no lock, and its own logs.
    exec 8>/dev/null 9>/dev/null
    SHA_LOCKED=1
  elif [ "$MODE" = local ] && [ "$NO_WORK" -eq 1 ]; then
    exec 9>/dev/null
  elif [ "$MODE" = local ]; then
    exec 9>"$STATE/lock"
    if ! flock -n 9; then
      echo "ci.sh: another CI run holds $STATE/lock; waiting for it (one heavy job at a time)"
      flock 9
    fi
  else
    LANES="${CI_RUNNER_LANES:-$(conf_get lanes | tail -n 1)}"
    case "$LANES" in ''|*[!0-9]*|0) LANES=2 ;; esac
    if [ -z "${CI_GRADLE_SLOTS:-}" ]; then
      CI_GRADLE_SLOTS="$(conf_get gradle_slots | tail -n 1)"
      case "$CI_GRADLE_SLOTS" in ''|*[!0-9]*|0) CI_GRADLE_SLOTS="" ;; esac
    fi
    lockname="$(printf '%s' "$RUNNER" | tr -c 'A-Za-z0-9.' '_')"
    # Priority: CI_PRIORITY=1, or a run from a priority= worktree (CI_PRIORITY=0 says no).
    PRIORITY=0
    case "${CI_PRIORITY:-}" in
      1) PRIORITY=1 ;;
      0) ;;
      *)
        here="$(pwd -P)"
        while IFS= read -r p; do
          [ -n "$p" ] || continue
          p="${p/#\~/$HOME}"
          p="$(cd "$p" 2>/dev/null && pwd -P)" || continue
          [ "$p" = "$here" ] && PRIORITY=1
        done < <(conf_get priority)
        ;;
    esac
    # A run that is not the priority one shares the runner: it gets a few test
    # workers, not every core. Each run took them all before, and two at once
    # put a load of 50 on 11 cores (2026-12-08: a landing's crawl went red on it).
    # CI_WORKERS says otherwise; CI_SHARED_WORKERS changes the share (4).
    if [ "$PRIORITY" -eq 0 ] && [ -z "${CI_WORKERS:-}" ]; then
      CI_WORKERS="${CI_SHARED_WORKERS:-4}"
    fi
    # The queue: each waiting run holds a lock on its own file in queue-<runner>/,
    # so a file nobody holds is a run that went away (^C, killed): dropped.
    QDIR="$STATE/queue-$lockname"
    mkdir -p "$QDIR"
    QFILE="$QDIR/$(date +%s%N)-$$"
    # Locked before it has its name, so no scan ever sees it unheld.
    printf 'prio=%s\nroot=%s\nsha=%s\n' "$PRIORITY" "$(pwd -P)" "$SHORT" > "$QDIR/.new-$$"
    exec 7<"$QDIR/.new-$$"
    flock -n 7
    mv "$QDIR/.new-$$" "$QFILE"
    queue_leave() { exec 7<&-; rm -f "$QFILE"; }
    # Reads the queue: PRIO_WAITING (other priority runs waiting), QUEUED (runs
    # waiting, this one too), NEWER (pid of a newer run from this worktree, or "").
    queue_scan() {
      PRIO_WAITING=0; QUEUED=0; NEWER=""
      local f me root
      me="$(basename "$QFILE")"
      for f in "$QDIR"/*; do
        [ -e "$f" ] || continue
        if [ "$f" != "$QFILE" ] && flock -n "$f" true 2>/dev/null; then
          rm -f "$f"; continue     # nobody holds it: that run is gone
        fi
        QUEUED=$((QUEUED + 1))
        [ "$f" = "$QFILE" ] && continue
        grep -qx 'prio=1' "$f" 2>/dev/null && PRIO_WAITING=$((PRIO_WAITING + 1))
        root="$(sed -n 's/^root=//p' "$f" 2>/dev/null)"
        # Names sort by time (fixed-width nanoseconds): a later name is a newer run.
        if [ "$root" = "$(pwd -P)" ] && [[ "$(basename "$f")" > "$me" ]]; then
          NEWER="${f##*-}"
        fi
      done
    }
    # Who holds a lane's lock file open: when none of them is a ci.sh, its run is
    # gone and what is left (pipeline helpers of a ci.sh from before the keeper
    # below, ppid 1) holds the lane forever. Prints how to free it.
    lane_orphans() {
      local f="$1" n="$2" pids="" pid cmd any_ci=0 since=""
      for pid in $(find /proc/[0-9]*/fd -maxdepth 1 -lname "$f" 2>/dev/null | cut -d/ -f3 | sort -un); do
        [ "$pid" = "$$" ] && continue
        cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null)" || continue
        case "$cmd" in *ci.sh*) any_ci=1 ;; esac
        pids="$pids $pid"
      done
      [ -n "$pids" ] && [ "$any_ci" -eq 0 ] || return 0
      local list; list="$(echo $pids | tr ' ' ,)"
      since="$(ps -o lstart= -p "$list" 2>/dev/null | head -n 1 | sed 's/^ *//')"
      echo "ci.sh: lane $n is held by orphaned pids${pids} (no ci.sh among them; ppids $(ps -o ppid= -p "$list" 2>/dev/null | tr -s ' \n' ' ' | sed 's/^ //; s/ $//'); since ${since:-?}): the run that took it is gone, and the lane stays busy until they exit. Free it with: kill${pids}"
    }
    LANE=""; said=""; poll=5; [ "$PRIORITY" -eq 1 ] && poll=2
    [ "$PRIORITY" -eq 1 ] && echo "ci.sh: a priority run (lane 1 is kept for these)"
    while [ -z "$LANE" ]; do
      queue_scan
      # Two runs queued for one worktree: the older tests a tree that is no longer
      # there (the lane copies the tree as it is when the run starts). It steps
      # aside; a run already going is never stopped.
      if [ -n "$NEWER" ]; then
        queue_leave
        echo "ci.sh: SUPERSEDED: a newer ci.sh run for this worktree (pid $NEWER) is queued; this queued one exits without testing (no record written). Follow that run instead."
        exit 3
      fi
      # Lane 1 first for a priority run; the others first for the rest, and lane 1
      # only while no priority run waits.
      if [ "$PRIORITY" -eq 1 ] || [ "$LANES" -eq 1 ]; then order="$(seq 1 "$LANES")"
      elif [ "$PRIO_WAITING" -gt 0 ]; then order="$(seq 2 "$LANES")"
      else order="$(seq 2 "$LANES") 1"
      fi
      why=""
      for n in $order; do
        exec 9>"$STATE/lane-$lockname-$n.lock"
        if flock -n 9; then
          # The same sha in two worktrees would share logs/<sha>: one at a time,
          # and no lane held while waiting for it.
          if flock -n 8; then LANE="$n"; SHA_LOCKED=1; break; fi
          exec 9>&-
          why="ci.sh: $SHORT is already being tested; waiting for that run"
          break
        fi
        exec 9>&-
      done
      if [ -z "$LANE" ]; then
        if [ -z "$why" ]; then
          if [ "$PRIORITY" -eq 0 ] && [ "$PRIO_WAITING" -gt 0 ] && [ "$LANES" -gt 1 ]; then
            why="ci.sh: lanes 2-$LANES on $RUNNER are busy and lane 1 is kept for a priority run; waiting"
          else
            why="ci.sh: all $LANES lanes on $RUNNER are busy; waiting for one"
          fi
          # The Pi lab's slot (scripts/pilab-nightly.sh) holds every lane at once.
          if [ -s "$STATE/pilab-$lockname.lock" ] && ! flock -n "$STATE/pilab-$lockname.lock" true 2>/dev/null; then
            why="ci.sh: the Pi lab has $RUNNER to itself (scripts/pilab-nightly.sh, since $(sed -n 's/^since=//p' "$STATE/pilab-$lockname.lock"), at most $(sed -n 's/^limit_min=//p' "$STATE/pilab-$lockname.lock") min); this run waits for it"
          fi
        fi
        # Said when it changes, with the queue's length then.
        [ "$why" = "$said" ] || echo "$why ($QUEUED queued)"
        said="$why"
        # A lane whose lock only orphans hold never frees: say so (once a
        # minute), never kill them.
        if [ $(( SECONDS - ${orphan_checked:-0} )) -ge 60 ] || [ -z "${orphan_checked:-}" ]; then
          orphan_checked=$SECONDS
          for n in $(seq 1 "$LANES"); do lane_orphans "$STATE/lane-$lockname-$n.lock" "$n"; done
        fi
        sleep "$poll"
      fi
    done
    queue_leave
  fi
  if [ "$SHA_LOCKED" -eq 0 ]; then
    flock -n 8 || { echo "ci.sh: $SHORT is already being tested; waiting for that run"; flock 8; }
  fi
  # The locks go to a keeper that lives exactly as long as this shell, and this
  # shell lets go of them: every child (ssh, tee, grep, docker, rsync) would
  # inherit fds 8 and 9 and hold the lane after a run died. An orphaned `tee`
  # and `grep` held lane 2 for four hours on 2026-12-01. The keeper's own
  # children (sleep) get neither.
  CI_PID=$$
  # When this shell ends early (^C, TaskStop, a killed tool call), the keeper
  # also ends the ssh that streams the runner's output, before it lets go of
  # the lane: a stream left going kept the runner side going into the next
  # run in the lane (2026-12-02). With the ssh gone the runner side stops
  # itself within 20 s (its keepalive), and the next run's lane_claim waits.
  SSH_PIDF="$STATE/.stream-$$"
  rm -f "$SSH_PIDF"
  # (A killed shell its parent has not reaped yet is a zombie: gone, for this.)
  ( while kill -0 "$CI_PID" 2>/dev/null && [ "$(cut -d' ' -f3 "/proc/$CI_PID/stat" 2>/dev/null)" != Z ]; do
      sleep 2 8>&- 9>&-
    done
    sp="$(cat "$SSH_PIDF" 2>/dev/null)"
    if [ -n "$sp" ] && tr '\0' ' ' < "/proc/$sp/cmdline" 2>/dev/null | grep -q -- '--exec'; then
      kill -TERM "$sp" 2>/dev/null
      # The lane is let go only once the runner side has stopped and cleaned
      # up (it holds run.lock until then): an older ci.sh would take the lane
      # at once and not wait for it.
      ssh -n "${SSH_OPTS[@]}" "$RUNNER" "flock -w 60 ci/lanes/$LANE/run.lock true" 8>&- 9>&- || true
    fi
    rm -f "$SSH_PIDF" ) </dev/null >/dev/null 2>&1 &
  exec 8>&- 9>&-

  LOGDIR="$STATE/logs/$SHA"
  # A preflight keeps its own logs and record: it never clears or replaces a real run's.
  [ "$PREFLIGHT" -eq 1 ] && LOGDIR="$STATE/logs/$SHA-preflight"
  [ "$FAST" -eq 1 ] && [ "$PREFLIGHT" -ne 1 ] && LOGDIR="$STATE/logs/$SHA-fast"
  [ -n "$CRAWL_ONLY" ] && LOGDIR="$STATE/logs/$SHA-crawl-only"
  [ "$LINT" -eq 1 ] && LOGDIR="$STATE/logs/$SHA-lint"
  rm -rf "$LOGDIR" 2>/dev/null \
    || docker run --rm -v "$STATE/logs:/p" alpine rm -rf "/p/${LOGDIR##*/}"
  mkdir -p "$LOGDIR"
  # The last red crawl's findings, for the report's "was red, now ..." lines
  # (read before this run's logs replace them when it is the same sha).
  [ -n "$CRAWL_PREV" ] && mv "$CRAWL_PREV" "$LOGDIR/crawl-prev.json"
  STARTED="$(date +%s)"
  STARTED_ISO="$(date -Is)"
  RED=0
fi

# --- steps --------------------------------------------------------------------
STEPS_JSON=()
# A crawl stopped midway leaves its output root-owned (the Playwright image runs
# as root and hands the files back only at its end): clear that through docker.
clear_logdir() {
  rm -rf "$LOGDIR" 2>/dev/null \
    || docker run --rm -v "$(dirname "$LOGDIR"):/p" alpine rm -rf "/p/$(basename "$LOGDIR")"
  mkdir -p "$LOGDIR"
}
[ "$MODE" = runner ] && clear_logdir

# The retry of a failed step (what: ci_flaky.py's lines): the failed tests, the
# failed test files, the failed boards, or ("all") the step again as it ran.
retry_step() {
  local name="$1" what="$2"; shift 2
  local items=()
  mapfile -t items <<< "$what"
  case "$name" in
    pytest-backend) pytest_in backend "${items[@]}" ;;
    pytest-agent) pytest_in agent "${items[@]}" ;;
    vitest) VITEST_LOG=vitest-retry VITEST_FILES="${items[*]}" vitest_run ;;
    vitest-clock) VITEST_LOG=vitest-clock-retry VITEST_FILES="${items[*]}" HOMEFRAME_TEST_TZ=Australia/Lord_Howe \
                    HOMEFRAME_TEST_CLOCK=2026-04-05T01:45:00 vitest_run ;;
    uiqa-crawl) env CI_CPU_SHARES="$CPU_SHARES" UIQA_JOBS="${UIQA_JOBS:-$([ "$CI_CPUS" = 0 ] && echo auto || echo 1)}" \
                  UIQA_BOARDS="$(IFS=,; echo "${items[*]}")" UIQA_FIRST="" UIQA_ONLY="" \
                  UIQA_STATE_DIR="${UIQA_STATE_DIR:-$([ "$CI_CPUS" = 0 ] && [ -n "${LANE:-}" ] && echo "$HOME/ci/uiqa")}" \
                  scripts/uiqa-crawl.sh "$CI_UIQA_MODE" "$LOGDIR/uiqa-retry" ;;
    *) "$@" ;;
  esac
}

# What stops the rest of a run (ON_RED, near the top): STOP is 1 from then on
# and every later step is "skipped", with STOP_WHY in the record and the report.
# The words of STOP_WHY go into JSON as they are: no quotes or backslashes.
ON_RED="${ON_RED:-cheap}"
STOP=0; STOP_WHY=""; RED_STEPS="${RED_STEPS:-}"; NPM_RED=0
[ "$RED" -eq 1 ] && [ "$ON_RED" = first ] && { STOP=1; STOP_WHY="an earlier step is red (--fail-fast)"; }
# The end of the cheap checks (run_steps calls it before the first suite).
cheap_gate() {
  if [ "$RED" -eq 1 ] && [ "$ON_RED" = cheap ] && [ "$STOP" -eq 0 ]; then
    STOP=1
    STOP_WHY="a cheap check is red (${RED_STEPS:-one that ran before the runner}): the run stops before the suites; CI_KEEP_GOING=1 runs on"
    echo "ci.sh: $STOP_WHY"
  fi
  return 0
}

step() {
  local name="$1"; shift
  local json
  if [ "$MODE" = list ]; then
    echo "$name"
    return 0
  fi
  case "${CI_UNNEEDED_STEPS:- }" in *" $name "*) return 0 ;; esac
  if [ "$STOP" -eq 1 ]; then
    printf 'STEP %-14s skipped (%s)\n' "$name" "$STOP_WHY"
    json="{\"name\":\"$name\",\"status\":\"skipped\",\"seconds\":0,\"why\":\"$STOP_WHY\"}"
  elif [ "$NPM_RED" -eq 1 ] && case "$name" in eslint | tsc | vitest | vitest-clock | uiqa-crawl | admin-crawl | demo-site | tiles-sandbox | android-tablet) true ;; *) false ;; esac; then
    printf 'STEP %-14s skipped (npm-deps is red: no node_modules to run it with)\n' "$name"
    json="{\"name\":\"$name\",\"status\":\"skipped\",\"seconds\":0,\"why\":\"npm-deps is red: no node_modules to run it with\"}"
  elif case "${CI_REUSED_STEPS:- }" in *" $name "*) true ;; *) false ;; esac; then
    # Per-step credit (scripts/ci_reuse.py steps): green on an earlier tree, and
    # nothing changed since would run it. The record names the tree and the time.
    printf 'STEP %-14s reused (it ran green on an earlier tree; nothing changed since runs it)\n' "$name"
    json="{\"name\":\"$name\",\"status\":\"reused\",\"seconds\":0}"
  else
    local t0 t1 status log="$LOGDIR/$name.log" what
    t0="$(date +%s)"
    printf 'STEP %-14s ...\n' "$name"
    if "$@" >"$log" 2>&1; then status=ok; else status=FAIL; fi
    # One retry of what failed (scripts/ci_flaky.py says what, or that it is not
    # retried): passing it makes the step FLAKY, green but said and logged.
    if [ "$status" = FAIL ] && [ "${CI_RETRY:-1}" != 0 ] \
       && what="$(python3 scripts/ci_flaky.py retry "$name" "$log" 2>/dev/null)"; then
      printf 'STEP %-14s FAIL, retrying once: %s\n' "$name" "$(printf '%s' "$what" | tr '\n' ' ' | cut -c1-200)"
      cp "$log" "$LOGDIR/$name.first-try.log"
      if retry_step "$name" "$what" "$@" >"$LOGDIR/$name.retry.log" 2>&1; then
        status=FLAKY
        { echo "===== FLAKY: failed once (first try: $name.first-try.log), then passed its retry of: $what"
          cat "$LOGDIR/$name.retry.log"; } >>"$log"
      else
        cat "$LOGDIR/$name.retry.log" >>"$log"
      fi
    fi
    if [ "$status" = FAIL ]; then
      RED=1; RED_STEPS="${RED_STEPS:+$RED_STEPS, }$name"
      [ "$name" = npm-deps ] && NPM_RED=1
      if [ "$ON_RED" = first ]; then STOP=1; STOP_WHY="$name is red (--fail-fast)"; fi
    fi
    t1="$(date +%s)"
    printf 'STEP %-14s %-4s %5ss\n' "$name" "$status" "$((t1 - t0))"
    if [ "$status" = FAIL ]; then
      echo "----- last $TAIL lines of $log"
      tail -n "$TAIL" "$log" | sed 's/^/  | /'
      echo "-----"
    elif [ "$status" = FLAKY ]; then
      echo "----- FLAKY $name: it failed, then passed a retry of $(printf '%s' "$what" | tr '\n' ' ' | cut -c1-200); the first try: $LOGDIR/$name.first-try.log"
    fi
    json="{\"name\":\"$name\",\"status\":\"$(case "$status" in ok) echo ok ;; FLAKY) echo flaky ;; *) echo fail ;; esac)\",\"seconds\":$((t1 - t0))}"
  fi
  STEPS_JSON+=("$json")
  # The client reads these off the stream to build the record.
  [ "$MODE" = runner ] && printf '::ci-step:: %s\n' "$json"
  return 0
}

# A hard cap as well as a low share: two CI runs at once (agents in parallel) took all
# 8 cores on 2026-11-27 and voice replies went from 0.4 s to 7.7 s. The house's own
# services (voice, Frigate, screens) must always have room. CI_CPUS=0 lifts the cap
# (a runner always runs with 0: it is a host of its own).
CI_CPUS="${CI_CPUS:-3}"
# --init: a small init as the container's pid 1 passes a TERM on to the step
# (a shell or nice as pid 1 ignores it), so a stopped run's containers end.
DOCKER_RUN=(docker run --rm --init --cpu-shares="$CPU_SHARES")
[ "$CI_CPUS" != 0 ] && DOCKER_RUN+=(--cpus="$CI_CPUS")
[ -n "${CI_DOCKER_LABEL:-}" ] && DOCKER_RUN+=(--label "$CI_DOCKER_LABEL")
export CI_CPUS

# Test workers (pytest-xdist, vitest forks): the cores this run may use. Inside a
# container every core of the host is visible whatever --cpus says, so the
# frameworks' own "auto" would start eight workers under a three-core cap.
if [ -n "${CI_WORKERS:-}" ]; then
  WORKERS="$CI_WORKERS"
elif [ "$CI_CPUS" != 0 ]; then
  WORKERS="$(awk -v c="$CI_CPUS" 'BEGIN { n = int(c); print (n < 1) ? 1 : n }')"
else
  WORKERS="$(nproc 2>/dev/null || echo 2)"
fi

# check-private prints the matching line and the word; keep only where.
privacy() {
  local out s=0
  out="$(scripts/check-private.sh 2>&1)" || s=$?
  printf '%s\n' "$out" | sed -E 's/^([^: ]+:[0-9]+): .*/\1/'
  return "$s"
}

# US English (docs/TRANSLATING.md): a British spelling in a changed file's words,
# comments or docs fails the run. Standard library only, so here, like check-private.
spelling() {
  local files=()
  while IFS= read -r f; do [ -f "$f" ] && files+=("$f"); done <<< "$CHANGED"
  [ "${#files[@]}" -eq 0 ] || python3 scripts/us_spelling.py check "${files[@]}"
}

# The backend's venv, kept in a volume and rebuilt when the lockfile changes.
PY_IMAGE=python:3.12-slim
# Its own volume, not homeframe-ci-py312: branches still on the old ci.sh share
# this host, and two stamps on one venv would reinstall it at every turn.
PY_VOLUME="homeframe-ci-py312-xdist$VOL_SUFFIX"
PY_EXTRAS='pytest>=8.3 pytest-asyncio>=0.24 httpx aiohttp pytest-xdist>=3.6 setuptools>=68 mcp==1.30.0'
py_stamp() { { cat backend/requirements.lock; echo "$PY_EXTRAS"; } | sha256sum | cut -c1-16; }
# The admin crawl runs its server from this venv and checks it is this one.
export HOMEFRAME_CI_PY_VOLUME="$PY_VOLUME" HOMEFRAME_CI_PY_STAMP
HOMEFRAME_CI_PY_STAMP="$(py_stamp)"
export HOMEFRAME_CI_PW_VOLUME="homeframe-admincrawl-pw$VOL_SUFFIX"
pytest_in() {
  local dir="$1"; shift
  local par=()
  # The slowest tests, at the end of every log (nobody knew where the backend's
  # 500 s went: no run had kept them).
  [ "${1:-}" = --version ] || par=(--durations=20 --durations-min=2.0)
  # Spread over the workers: one process each (pytest-xdist), work-stealing so a
  # slow file does not hold a worker's queue. One worker: in-process, as before.
  [ "$WORKERS" -gt 1 ] && par+=(-n "$WORKERS" --dist worksteal)
  docker volume create "$PY_VOLUME" >/dev/null
  "${DOCKER_RUN[@]}" -e PYTHONPATH="/repo/$dir" -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$ROOT:/repo" -v "$PY_VOLUME:/venv" -w "/repo/$dir" "$PY_IMAGE" sh -c '
      want="$1"; nice="$2"; uid="$3"; gid="$4"; extras="$5"; shift 5
      if [ "$(cat /venv/.ci-stamp 2>/dev/null)" != "$want" ]; then
        echo "installing the test venv (requirements.lock changed or first run)"
        { [ -x /venv/bin/python ] || python -m venv /venv; } &&
        /venv/bin/pip -q install -r /repo/backend/requirements.lock $extras &&
        echo "$want" > /venv/.ci-stamp || exit 3
      fi
      # Tests run as the invoking user, not root: root writes anywhere, which hides
      # permission behaviour the agent tests check, and leaves root-owned files in the
      # repo. Only the venv install above needs root (the shared volume).
      exec setpriv --reuid="$uid" --regid="$gid" --clear-groups env HOME=/tmp \
        nice -n "$nice" /venv/bin/python -m pytest -p no:cacheprovider -W ignore "$@"' \
    sh "$(py_stamp)" "$NICE" "$(id -u)" "$(id -g)" "$PY_EXTRAS" "${par[@]}" "$@"
}

# The backend as it is published. scripts/make-public-history.sh exports the
# tracked tree and runs scripts/set-owner.sh, which fills the placeholders
# (the owner and repository words) in its FILES: code that only
# breaks once they are filled (server_update's _UNSET, the gallery's address)
# passed here and failed on GitHub. So: this tree copied (no .git, no
# node_modules), set-owner run on the copy as the publish runs it (owner and
# repo "homeframe"), and the backend tests that touch those files run there:
# the test files naming a FILES module, its route or its path, or a
# placeholder. Not make-public-history itself: its private-words check needs
# the deny-list, which never leaves the house server, and its commit tests nothing.
PUBLIC_OWNER=homeframe
PUBLIC_REPO=homeframe
public_backend() {
  local pub rc=0 f rel mod stem pkg tests=()
  # Spelled in parts so the publish check (set-owner) does not read them as unfilled placeholders.
  local pats=("REPLACE_""OWNER" "replace_""owner" "REPLACE_""REPO" set-owner)
  pub="$(mktemp -d "${TMPDIR:-/tmp}/homeframe-public.XXXXXX")"
  tar -C "$ROOT" --exclude=./.git --exclude=./frontend/node_modules --exclude=./tv-app/.gradle --exclude=./tv-app/.kotlin \
    --exclude='*/build' -cf - . | tar -C "$pub" -xf - || rc=$?
  if [ "$rc" -eq 0 ]; then
    (cd "$pub" && bash scripts/set-owner.sh "$PUBLIC_OWNER" "$PUBLIC_REPO" | tail -1) || rc=$?
  fi
  if [ "$rc" -eq 0 ]; then
    while IFS= read -r f; do
      case "$f" in
        backend/*.py)
          rel="${f#backend/}"; mod="${rel%.py}"; stem="${mod##*/}"; pkg="${mod%/*}"
          pats+=("${mod//\//.}" "${pkg//\//.} import $stem")
          case "$pkg" in homeframe/api) pats+=("/api/$stem") ;; esac ;;
        *) pats+=("$f") ;;
      esac
    done < <(sed -n '/^FILES=(/,/^)/p' scripts/set-owner.sh | sed '1d;$d' | tr -d ' ')
    mapfile -t tests < <(grep -rlF "${pats[@]/#/-e}" backend/tests --include='test_*.py' | sort)
    echo "public tree: owner $PUBLIC_OWNER, repo $PUBLIC_REPO; ${#tests[@]} test file(s): ${tests[*]#backend/}"
    if [ "${#tests[@]}" -gt 0 ]; then
      ROOT="$pub" pytest_in backend "${tests[@]#backend/}" || rc=$?
    fi
  fi
  rm -rf "$pub" 2>/dev/null || true
  return "$rc"
}

# The root helper (agent/systemd/hadash-helper) runs on the Pi's own Python and
# OpenSSL: Raspberry Pi OS Bookworm has Python 3.11 and OpenSSL 3.0, older than
# the test image's. Its tests run again on that pair, so a newer-only call
# (an openssl flag, a Python 3.12 API) is red here, not on a wall.
BOOKWORM_IMAGE=python:3.11-slim-bookworm
bookworm_helper() {
  docker volume create "homeframe-ci-py311$VOL_SUFFIX" >/dev/null
  "${DOCKER_RUN[@]}" -e PYTHONDONTWRITEBYTECODE=1 -v "$ROOT:/repo:ro" -v "homeframe-ci-py311$VOL_SUFFIX:/venv" \
    -w /repo/agent "$BOOKWORM_IMAGE" sh -c '
      uid="$1"; gid="$2"; nice="$3"
      [ -x /venv/bin/pytest ] || { python -m venv /venv && /venv/bin/pip -q install "pytest>=8.3"; } || exit 3
      python -V && openssl version
      exec setpriv --reuid="$uid" --regid="$gid" --clear-groups env HOME=/tmp \
        nice -n "$nice" /venv/bin/python -m pytest -p no:cacheprovider -W ignore tests/test_root_helper.py' \
    sh "$(id -u)" "$(id -g)" "$NICE"
}

ruff_run() {
  docker volume create "homeframe-ci-ruff$VOL_SUFFIX" >/dev/null
  "${DOCKER_RUN[@]}" -v "$ROOT:/repo:ro" -v "homeframe-ci-ruff$VOL_SUFFIX:/venv" -w /repo \
    -e RUFF_CACHE_DIR=/tmp/ruff python:3.13-slim sh -c '
      [ -x /venv/bin/ruff ] || { python -m venv /venv && /venv/bin/pip -q install "ruff>=0.7"; } || exit 3
      /venv/bin/ruff --version
      exec /venv/bin/ruff check --force-exclude "$@"' sh "$@"
}

# The frontend runs as the invoking user, so nothing it writes is root-owned.
NODE_IMAGE=node:22-bookworm
LINT_NM=""    # --lint: the volume that holds node_modules for this lockfile (lint_deps)
node_in() {
  local nm=()
  [ -n "$LINT_NM" ] && nm=(-v "$LINT_NM:/repo/frontend/node_modules:ro")
  "${DOCKER_RUN[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e CI=1 -e NO_COLOR=1 \
    -e HOMEFRAME_TEST_TZ -e HOMEFRAME_TEST_CLOCK \
    -v "$ROOT:/repo" "${nm[@]}" -w /repo/frontend "$NODE_IMAGE" nice -n "$NICE" "$@"
}
# --lint's node_modules: this worktree's when they are this lockfile's, else a
# docker volume per lockfile (homeframe-lint-nm-<hash>), installed once and read
# by every worktree: the worktrees here have no current node_modules (the
# runner's lanes do), and an install in each would be 250 MB a worktree.
lint_deps() {
  local want vol old made
  want="$(sha256sum frontend/package-lock.json 2>/dev/null | cut -c1-16)"
  [ -n "$want" ] || { echo "no frontend/package-lock.json: no node_modules to lint with"; return 1; }
  if [ -x frontend/node_modules/.bin/tsc ] && [ "$(cat frontend/node_modules/.ci-stamp 2>/dev/null)" = "$want" ]; then
    echo "node_modules current (this worktree's)"; return 0
  fi
  vol="homeframe-lint-nm-$want"
  if [ "$(docker run --rm -v "$vol:/nm:ro" alpine cat /nm/.ci-stamp 2>/dev/null)" != "$want" ]; then
    echo "npm ci for lockfile $want into the volume $vol (once per lockfile, for every worktree's --lint)"
    "${DOCKER_RUN[@]}" -e HOME=/tmp -e CI=1 -e NO_COLOR=1 -v "$ROOT/frontend/package.json:/in/package.json:ro" \
      -v "$ROOT/frontend/package-lock.json:/in/package-lock.json:ro" -v "$vol:/out" "$NODE_IMAGE" sh -c '
        mkdir /tmp/b && cp /in/package.json /in/package-lock.json /tmp/b/ && cd /tmp/b &&
        nice -n "$2" npm ci --no-audit --no-fund --loglevel=error &&
        find /out -mindepth 1 -maxdepth 1 -exec rm -rf {} + && cp -a node_modules/. /out/ && echo "$1" > /out/.ci-stamp' \
      sh "$want" "$NICE" || return 1
    # Volumes of other lockfiles, two weeks after they were made.
    for old in $(docker volume ls -q --filter name=homeframe-lint-nm- 2>/dev/null); do
      [ "$old" = "$vol" ] && continue
      made="$(date -d "$(docker volume inspect -f '{{.CreatedAt}}' "$old" 2>/dev/null)" +%s 2>/dev/null || echo 0)"
      [ $(( $(date +%s) - made )) -gt 1209600 ] && { docker volume rm "$old" >/dev/null 2>&1 || true; }
    done
  else
    echo "node_modules current (volume $vol)"
  fi
  LINT_NM="$vol"
  # The volume's mount point inside the worktree, made here so it is not root's.
  mkdir -p frontend/node_modules
}
fe_deps() {
  # node_modules/.ci-stamp holds the lockfile hash of the last install made here.
  local want; want="$(sha256sum frontend/package-lock.json | cut -c1-16)"
  if [ -x frontend/node_modules/.bin/vitest ] && [ ! -f frontend/node_modules/.ci-stamp ]; then
    echo "$want" > frontend/node_modules/.ci-stamp   # an install made by hand: trust it once
  fi
  if [ "$(cat frontend/node_modules/.ci-stamp 2>/dev/null)" != "$want" ]; then
    echo "npm ci (lockfile changed or no node_modules)"
    node_in npm ci --no-audit --no-fund --loglevel=error && echo "$want" > frontend/node_modules/.ci-stamp
  else
    echo "node_modules current"
  fi
}
vitest_run() {
  local s=0 log="$LOGDIR/${VITEST_LOG:-vitest}.out"
  # vitest's default is one worker per visible core less one: every core of the host.
  # (Vitest 4 replaced --poolOptions.forks.maxForks/minForks with --maxWorkers.)
  # No --pool here: frontend/vitest.config.js gives each of its two projects its
  # own (vmForks, and forks for the files that need a process each), and a pool
  # on the command line would put every file in one (docs/CI.md, "In parallel").
  local par=(--maxWorkers="$WORKERS")
  if [ -n "${VITEST_FILES:-}" ]; then
    # shellcheck disable=SC2086  # a retry's test files, one word each
    node_in npx vitest run "${par[@]}" ${CI_VITEST_ARGS:-} $VITEST_FILES >"$log" 2>&1 || s=$?
  elif [ "$CI_FE_MODE" = full ]; then
    node_in npx vitest run "${par[@]}" ${CI_VITEST_ARGS:-} >"$log" 2>&1 || s=$?
  else
    node_in npx vitest related --run --passWithNoTests "${par[@]}" ${CI_VITEST_ARGS:-} \
      "${CI_FE_RELATED[@]#frontend/}" >"$log" 2>&1 || s=$?
  fi
  if [ -z "${VITEST_LOG:-}" ]; then cp "$log" frontend/.last-vitest.log 2>/dev/null || true; fi
  cat "$log"
  # vitest exits 1 on an unhandled error even when every test passed; say so,
  # and never let one through even if a future version exits 0 on it.
  if sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -qE 'Vitest caught [0-9]+ unhandled|Unhandled (Errors?|Rejection) ⎯|^ *Errors +[0-9]+ errors?'; then
    echo "ci.sh: vitest reported unhandled errors: red, whatever the test count says"
    return 1
  fi
  return "$s"
}

android() {
  local module="$1" demo="${2:-}"
  # Only the demo house changed (ci_select.py, mode "demo"): the tablet's demo
  # board built (what it bundles), no Gradle; the TV's DemoHouseTest on the
  # rebuilt house.json, without the module's lint and release bundle.
  if [ "$demo" = demo ] && [ "$module" = tablet ]; then
    env CI_CPU_SHARES="$CPU_SHARES" tv-app/scripts/demo-assets.sh tablet
    return
  fi
  # The amazon flavor (docs/store/AMAZON.md, "If a reviewer objects"): linted, bundled, and its
  # manifest held to what it drops, beside the play build's that keeps it.
  local tasks=(":$module:testDirectDebugUnitTest" ":$module:lintDirectDebug" ":$module:lintPlayDebug" ":$module:bundlePlayRelease"
    ":$module:lintAmazonDebug" ":$module:bundleAmazonRelease" ":$module:checkAmazonReleaseStoreManifest" ":$module:checkPlayReleaseStoreManifest")
  [ "$demo" = demo ] && tasks=(":$module:testDirectDebugUnitTest" --tests "app.homeframe.tv.DemoHouseTest")
  # The demo house the module bundles ("Try a demo house", docs/DEMO.md "In the apps"):
  # made from the web demo's fixtures before the build, as a release makes it.
  env CI_CPU_SHARES="$CPU_SHARES" tv-app/scripts/demo-assets.sh "$([ "$module" = app ] && echo tv || echo tablet)" || return 1
  gradle_run "${tasks[@]}"
}

# The lane's Gradle home (a volume): on a runner each lane has its own.
gradle_home() {
  if [ -n "$VOL_SUFFIX" ]; then echo "$GRADLE_VOLUME$VOL_SUFFIX"; else echo "$GRADLE_VOLUME"; fi
}

# Gradle in the Android toolchain image on tv-app/, in this lane's Gradle home
# and a Gradle slot (the android lanes and the android-notices step).
gradle_run() {
  local gw="${CI_GRADLE_WORKERS:-$([ "$CI_CPUS" = 0 ] && echo "$WORKERS" || echo 2)}"
  docker build -q -t homeframe-android -f tv-app/build-env/Dockerfile.android tv-app/build-env >/dev/null
  # On a runner each lane has its own Gradle home: two lanes in one home clashed
  # on its cache locks (2026-12-01). A new lane's home starts as a copy of the
  # shared one (its downloads), so it does not fetch the world again.
  local home rc=0
  home="$(gradle_home)"
  if [ -n "$VOL_SUFFIX" ]; then
    if ! docker volume inspect "$home" >/dev/null 2>&1 && docker volume inspect "$GRADLE_VOLUME" >/dev/null 2>&1; then
      echo "a Gradle home for this lane: $home, from $GRADLE_VOLUME" >&2
      docker volume create "$home" >/dev/null
      "${DOCKER_RUN[@]}" -v "$GRADLE_VOLUME:/from:ro" -v "$home:/to" alpine sh -c \
        'cd /from && tar cf - --exclude="*.lock" --exclude="*.lck" --exclude=./daemon . | tar xf - -C /to' \
        || echo "(the copy failed part way: Gradle fetches what is missing)" >&2
    fi
  fi
  # Gradle builds at once across the runner's lanes (CI_GRADLE_SLOTS, 1): one
  # build peaks near 3 GB, and the runner has 10 GB for every lane.
  if [ "$MODE" = runner ]; then
    local slots="${CI_GRADLE_SLOTS:-1}" k got="" said=0
    mkdir -p "$HOME/ci/locks"
    while [ -z "$got" ]; do
      for k in $(seq 1 "$slots"); do
        exec 6>"$HOME/ci/locks/gradle-$k.lock"
        if flock -n 6; then got="$k"; break; fi
        exec 6>&-
      done
      if [ -z "$got" ]; then
        [ "$said" -eq 1 ] || echo "waiting for a Gradle slot ($slots at once on this runner, CI_GRADLE_SLOTS)" >&2
        said=1; sleep 3
      fi
    done
  fi
  "${DOCKER_RUN[@]}" -v "$ROOT/tv-app:/src" -v "$home:/home/gradle/.gradle" \
    -e GRADLE_USER_HOME=/home/gradle/.gradle -w /src homeframe-android \
    nice -n "$NICE" gradle --no-daemon -q --max-workers="$gw" "$@" || rc=$?
  [ "$MODE" = runner ] && exec 6>&-
  return "$rc"
}

# The device test kits' own unit tests (stdlib, on the host, seconds).
tools_run() {
  local s rc=0
  for s in "$@"; do
    echo "== tools/$s"
    nice -n "$NICE" python3 -m unittest discover -t . -s "tools/$s/tests" || rc=1
  done
  return "$rc"
}

# The docs site (mkdocs.yml): built strict, so a broken link or a nav entry
# with no page is red. MkDocs lives in its own volume, reinstalled when
# docs/requirements.txt changes; the site goes to a tmpfs and is thrown away.
DOCS_VOLUME="homeframe-ci-mkdocs$VOL_SUFFIX"
docs_build() {
  docker volume create "$DOCS_VOLUME" >/dev/null
  "${DOCKER_RUN[@]}" -e PYTHONDONTWRITEBYTECODE=1 -v "$ROOT:/repo:ro" -v "$DOCS_VOLUME:/venv" \
    --tmpfs /site -w /repo "$PY_IMAGE" sh -c '
      want="$(sha256sum docs/requirements.txt | cut -c1-16)"
      if [ "$(cat /venv/.ci-stamp 2>/dev/null)" != "$want" ]; then
        echo "installing MkDocs (docs/requirements.txt changed or first run)"
        { [ -x /venv/bin/python ] || python -m venv /venv; } &&
        /venv/bin/pip -q install -r docs/requirements.txt && echo "$want" > /venv/.ci-stamp || exit 3
      fi
      exec nice -n "$1" /venv/bin/mkdocs build --strict --site-dir /site' sh "$NICE"
}

# The ESPHome configs Homeframe writes for small ESP32 touchscreens (#58,
# backend/homeframe/esp): `esphome config` on every sample room and board, in
# ESPHome's own container at the version boards.py names (a pin: the image tag).
# No toolchain and no build: seconds once the image is there. Its downloads
# (the fonts) stay in a volume per lane.
esphome_config() {
  NICE="$NICE" CI_CPU_SHARES="$CPU_SHARES" CI_DOCKER_LABEL="${CI_DOCKER_LABEL:-}" \
    ESPHOME_CHECK_VOLUME="homeframe-ci-esphome$VOL_SUFFIX" scripts/esphome-check.sh
}

# THIRD_PARTY_NOTICES.md and the licence policy over npm and pip, as the GitHub
# licences job (.github/workflows/ci.yml) does: npm from this tree's
# node_modules, pip from the backend venv, Android from the committed snapshot
# (licensing/android-deps.json; the Gradle side is GitHub's job). The
# regenerated file lands in logs/<sha>/notices/: copy it over the committed one.
notices_check() {
  fe_deps || return 1
  WORKERS=1 pytest_in backend --version >/dev/null || return 1   # the venv is this lockfile's
  mkdir -p "$LOGDIR/notices"
  "${DOCKER_RUN[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv:ro" -v "$LOGDIR/notices:/out" -w /repo "$PY_IMAGE" sh -c '
      set -e
      n="python3 -I scripts/third-party-notices.py"
      $n npm -o /out/npm.json
      $n pip --python /venv/bin/python -o /out/pip.json
      $n report --in /out/npm.json --in /out/pip.json --check
      $n report --in /out/npm.json --in /out/pip.json --out /out/THIRD_PARTY_NOTICES.md
      if ! cmp -s /out/THIRD_PARTY_NOTICES.md THIRD_PARTY_NOTICES.md; then
        diff -u THIRD_PARTY_NOTICES.md /out/THIRD_PARTY_NOTICES.md | head -60
        echo "ci.sh: THIRD_PARTY_NOTICES.md is out of date; the current one is in this run'"'"'s logs (notices/THIRD_PARTY_NOTICES.md)"
        exit 1
      fi
      $n apps --check'
}

# licensing/android-deps.json and the apps' licences.json, as GitHub's licences
# job checks them with the tv-app job's android-licences artifact: the TV and
# tablet release runtime classpaths resolved in this lane's Gradle home (the one
# the android lanes just built in, so the POMs are there), each library's
# license read from its POM. From that list: the list itself, THIRD_PARTY_NOTICES.md
# (it lists the Android libraries from the committed list) and both apps'
# licences.json, each compared with the committed copy. Stale: red, and the
# current files are in logs/<sha>/notices/ at their own paths.
android_notices() {
  local out="$LOGDIR/notices" m
  mkdir -p "$out/gradle" "$out/licensing"
  fe_deps || return 1
  WORKERS=1 pytest_in backend --version >/dev/null || return 1
  for m in app tablet; do
    echo "== :$m:dependencies (directReleaseRuntimeClasspath)"
    gradle_run ":$m:dependencies" --configuration directReleaseRuntimeClasspath > "$out/gradle/$m-deps.txt" || {
      tail -n 30 "$out/gradle/$m-deps.txt"; return 1; }
  done
  "${DOCKER_RUN[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$ROOT:/repo:ro" -v "$PY_VOLUME:/venv:ro" -v "$(gradle_home):/gradle:ro" -v "$out:/out" -w /repo "$PY_IMAGE" sh -c '
      set -e
      n="python3 -I scripts/third-party-notices.py"
      $n gradle --deps app=/out/gradle/app-deps.txt --deps tablet=/out/gradle/tablet-deps.txt \
        --cache /gradle/caches/modules-2/files-2.1 -o /out/licensing/android-deps.json
      [ -f /out/npm.json ] || $n npm -o /out/npm.json
      [ -f /out/pip.json ] || $n pip --python /venv/bin/python -o /out/pip.json
      $n report --in /out/npm.json --in /out/pip.json --in /out/licensing/android-deps.json --check
      $n report --in /out/npm.json --in /out/pip.json --android /out/licensing/android-deps.json --out /out/THIRD_PARTY_NOTICES.md
      $n apps --android /out/licensing/android-deps.json --out-dir /out
      stale=0
      for f in licensing/android-deps.json THIRD_PARTY_NOTICES.md \
               tv-app/app/src/main/assets/licences.json tv-app/tablet/src/main/assets/licences.json; do
        if ! cmp -s "/out/$f" "$f"; then
          diff -u "$f" "/out/$f" | head -40
          echo "ci.sh: $f is out of date (the Android libraries changed); the current one is in this run'"'"'s logs (notices/$f)"
          stale=1
        fi
      done
      exit "$stale"'
}

# GitHub's workflow files, linted as ci.yml's `workflows` job lints them, with
# the same actionlint (its image tag is read from ci.yml, so the two never part).
actionlint_run() {
  local image f files=()
  image="$(grep -o 'rhysd/actionlint:[0-9][0-9.]*' "$ROOT/.github/workflows/ci.yml" | head -n 1)"
  # Named one by one: a runner lane's copy has no .git, where actionlint finds
  # no project to search on its own.
  for f in "$ROOT"/.github/workflows/*.yml "$ROOT"/.github/workflows/*.yaml; do
    [ -e "$f" ] && files+=(".github/workflows/${f##*/}")
  done
  "${DOCKER_RUN[@]}" -v "$ROOT:/repo:ro" -w /repo "${image:-rhysd/actionlint:1.7.7}" -no-color "${files[@]}"
}

# An image a step runs, on this host: used as it is when it is here (so the step
# works with no network), pulled once when it is not, and red with the reason
# when neither works. Never a silent pass: five publishes went out red on
# GitHub (2026-12-09) because no local step ran shellcheck at all.
ci_image() {
  local image="$1"
  if ! command -v docker >/dev/null 2>&1; then
    echo "ci.sh: docker is not installed on $(hostname): $image cannot run, so this is NOT checked"
    return 1
  fi
  docker image inspect "$image" >/dev/null 2>&1 && return 0
  echo "ci.sh: $image is not on $(hostname) yet: pulling it"
  docker pull -q "$image" >/dev/null && return 0
  echo "ci.sh: $image is not on $(hostname) and could not be pulled (no network, or no Docker daemon): NOT checked."
  echo "ci.sh: with a network, run: docker pull $image"
  return 1
}

# The shell scripts, as ci.yml's `shell` job checks them: `bash -n`, then
# `shellcheck -S warning`, over the same globs (tools/ci/tests keeps the two
# lists the same). (No comment line here may begin with the tool's name: it
# reads such a line as a directive to itself, and said so on its first run.) GitHub's job runs the shellcheck its hosted runner
# ships (ubuntu-latest: 0.11.0, printed by the job's `shellcheck --version`);
# no host here has one, so this is that release's image. THE PIN: when the
# job's log prints another version, change this tag to it (docs/CI.md). Not
# `:stable`: it is newer and reports SC2337, which GitHub's does not.
SHELLCHECK_IMAGE="koalaman/shellcheck:v0.11.0"
shellcheck_run() {
  local f rc=0 files=()
  for f in agent/*.sh deploy/*.sh tv-app/scripts/*.sh scripts/*.sh; do
    [ -f "$f" ] && files+=("$f")
  done
  if [ "${#files[@]}" -eq 0 ]; then echo "ci.sh: no shell script found to check (run from the repository root)"; return 1; fi
  for f in "${files[@]}"; do
    bash -n "$f" || { echo "bash -n $f: syntax error"; rc=1; }
  done
  ci_image "$SHELLCHECK_IMAGE" || return 1
  "${DOCKER_RUN[@]}" --network none -v "$ROOT:/repo:ro" -w /repo "$SHELLCHECK_IMAGE" --color=never -S warning "${files[@]}" || rc=1
  echo "bash -n and shellcheck -S warning (${SHELLCHECK_IMAGE##*:}) over ${#files[@]} script(s): $([ "$rc" -eq 0 ] && echo clean || echo RED)"
  return "$rc"
}

# The Home Assistant add-on's config (addon/config.yaml) against the
# Supervisor's schema, with the linter ci.yml's `addon-lint` job uses. That
# action has no published image: GitHub builds it from the action's own
# Dockerfile at the pinned commit, and so does this, once per commit (the
# commit is read from ci.yml, so the two never part). The first use on a host
# needs a network; after that the built image is used.
addon_lint() {
  local ref tag
  ref="$(grep -o 'frenck/action-addon-linter@[0-9a-f]\{40\}' "$ROOT/.github/workflows/ci.yml" | head -n 1)"
  ref="${ref#*@}"
  if [ -z "$ref" ]; then echo "ci.sh: ci.yml names no frenck/action-addon-linter@<commit>: NOT checked"; return 1; fi
  tag="homeframe-ci/addon-linter:${ref:0:12}"
  if ! command -v docker >/dev/null 2>&1; then
    echo "ci.sh: docker is not installed on $(hostname): the add-on linter cannot run, so this is NOT checked"
    return 1
  fi
  if ! docker image inspect "$tag" >/dev/null 2>&1; then
    echo "ci.sh: building the add-on linter at $ref (first use on $(hostname))"
    if ! docker build -q -t "$tag" "https://github.com/frenck/action-addon-linter.git#$ref:src" >/dev/null; then
      echo "ci.sh: the add-on linter ($tag) is not on $(hostname) and could not be built (no network, or no Docker daemon): NOT checked."
      return 1
    fi
  fi
  "${DOCKER_RUN[@]}" --network none -e INPUT_PATH=./addon -e INPUT_COMMUNITY=false \
    -v "$ROOT:/github/workspace:ro" -w /github/workspace "$tag" || return 1
  echo "add-on linter (${ref:0:12}) on addon/: clean"
}

# Home Assistant's validator on custom_components/homeframe, as ci.yml's
# `hassfest` job runs it (home-assistant/actions/hassfest: this image, the
# newest, over the checkout). GitHub pulls the image at every run; here it is
# refreshed when the registry answers and used as it is when not, with its
# build date printed: an older copy can pass what GitHub's newer one refuses.
HASSFEST_IMAGE="ghcr.io/home-assistant/hassfest:latest"
hassfest_run() {
  if docker image inspect "$HASSFEST_IMAGE" >/dev/null 2>&1; then
    timeout "${CI_HASSFEST_PULL_S:-120}" docker pull -q "$HASSFEST_IMAGE" >/dev/null 2>&1 \
      || echo "ci.sh: could not refresh $HASSFEST_IMAGE: using the copy on $(hostname)"
  fi
  ci_image "$HASSFEST_IMAGE" || return 1
  echo "hassfest image built $(docker image inspect --format '{{.Created}}' "$HASSFEST_IMAGE" | cut -c1-10)"
  "${DOCKER_RUN[@]}" --network none -v "$ROOT:/github/workspace:ro" "$HASSFEST_IMAGE"
}

# The admin crawl serves from the backend venv: make sure it is this lockfile's
# even when no backend test ran (a fresh runner lane).
admin_crawl() {
  WORKERS=1 pytest_in backend --version || return 1
  CI_CPU_SHARES="$CPU_SHARES" scripts/admin-crawl.sh "$LOGDIR/admin-crawl"
}

# The demo drift check (docs/CI.md, "Demo drift"): the demo house captured afresh
# from this tree's server (scripts/demo-capture.sh, here: in this lane) and
# compared by shape with the committed capture. The fresh capture stays in the
# logs (demo-drift/fresh/), ready to commit when the change is meant.
demo_drift() {
  local out="$LOGDIR/demo-drift"
  mkdir -p "$out"
  CI_RUNNER=local CI_CPU_SHARES="$CPU_SHARES" HOMEFRAME_DEMO_PY_VOLUME="homeframe-demo-py312$VOL_SUFFIX" \
    scripts/demo-capture.sh --out "$out/fresh" || return 1
  python3 tools/demo/drift.py frontend/demo/fixtures/capture.json "$out/fresh/capture.json"
}

# The screens' start-up bundle and the admin's bundle against their budgets (frontend/scripts/check-bundle-budget.mjs),
# as the deploy's Docker build checks it: a deploy failed on it when nothing else
# ran it (issue 76). The builds of this run's admin crawl or demo drift
# (both `npm run build:runtime` and `build:admin`, into backend/homeframe/web) are
# reused; else both are built here.
RUNTIME_BUILT=""
bundle_budget() {
  if [ -n "$RUNTIME_BUILT" ]; then
    echo "the runtime as this run's $RUNTIME_BUILT step built it"
  else
    fe_deps || return 1
    node_in npm run --silent build:runtime || return 1
    node_in npm run --silent build:admin || return 1
  fi
  node_in node scripts/check-bundle-budget.mjs
}
# A language is listed only with enough of the screens' words (docs/TRANSLATING.md,
# "Coverage"): the same module the admin's language page reads (no npm install, no browser).
translation_coverage() { node_in node tools/i18n-languages.js --check; }
# Did the step just run end ok? (Its build output is this tree's, then.)
last_step_ok() { [ "${#STEPS_JSON[@]}" -gt 0 ] || return 1; case "${STEPS_JSON[${#STEPS_JSON[@]}-1]:-}" in *'"status":"ok"'*) return 0 ;; esac; return 1; }

# set-owner's list (scripts/set-owner.sh FILES): every file with a publish-time
# placeholder must be in it, or the publish stops on that file (it did three
# times). Needs git, so it runs on this host.
owner_files() { bash scripts/set-owner.sh --check-listed; }

# The changelog fragments (changelog.d/, scripts/changelog.py): each well formed,
# so the assembly into CHANGELOG.md never stops on one.
changelog_check() { python3 scripts/changelog.py check; }

# Secret-like strings (gitleaks, the version and .gitleaks.toml GitHub's job and
# publish-public.sh use) in this run's changed files; with --full, every tracked
# file. publish-public.sh found them only at the publish before.
secrets_scan() {
  local dir rc=0 f n=0
  dir="$(mktemp -d "${TMPDIR:-/tmp}/homeframe-secrets.XXXXXX")"
  if [ "${FULL:-0}" -eq 1 ] && [ -n "${EXEC_FILES:-}" ] && [ -f "$EXEC_FILES" ]; then
    (cd "$ROOT" && tr '\0' '\n' < "$EXEC_FILES" | grep -v '^$' | while IFS= read -r f; do
       [ -f "$f" ] && [ ! -L "$f" ] && mkdir -p "$dir/$(dirname "$f")" && cp "$f" "$dir/$f"; done)
  else
    while IFS= read -r f; do
      [ -n "$f" ] && [ -f "$ROOT/$f" ] && [ ! -L "$ROOT/$f" ] || continue
      mkdir -p "$dir/$(dirname "$f")"; cp "$ROOT/$f" "$dir/$f"; n=$((n + 1))
    done <<< "${CI_CHANGED_FILES:-${CHANGED:-}}"
  fi
  [ -f "$ROOT/.gitleaks.toml" ] && cp "$ROOT/.gitleaks.toml" "$dir/.gitleaks.toml"
  echo "gitleaks over $(find "$dir" -type f | wc -l) file(s)"
  "${DOCKER_RUN[@]}" -v "$dir:/repo:ro" -w /repo zricethezav/gitleaks:v8.21.2 dir /repo --no-banner --redact \
    --verbose --no-color --exit-code 1 || rc=$?
  rm -rf "$dir"
  return "$rc"
}

# --crawl-only: the named crawl jobs once (repeat $1), as the gate's crawl runs
# them, optionally beside synthetic load. Several of the findings of 2026-12-08
# only showed with the host busy (the crawl's own "host load" was 10 to 17 on 8
# cores, from the other lanes). --load=LANES stands in for that many busy
# lanes: a container each, CI_LOAD_LOOPS (4, a shared lane's workers) busy
# loops in it at the CPU weight of any CI step, so it competes as a lane's
# suite does, not harder. Bounded: each ends by itself after CI_LOAD_MAX_S
# (1800 s), is removed when the crawl ends, and carries this run's label, so a
# lane's cleanup takes it with the rest.
crawl_only_run() {
  local i="$1" rc=0 k names=() jobs state=""
  jobs="${UIQA_JOBS:-$([ "$CI_CPUS" = 0 ] && echo auto || echo 1)}"
  [ "$CI_CPUS" = 0 ] && [ -n "${LANE:-}" ] && state="$HOME/ci/uiqa"
  if [ -n "${CRAWL_LOAD:-}" ]; then
    for k in $(seq 1 "$CRAWL_LOAD"); do
      names+=("homeframe-ci-load-$$-$i-$k")
      "${DOCKER_RUN[@]}" -d --name "homeframe-ci-load-$$-$i-$k" --label homelab.ephemeral=true alpine sh -c '
        n=0; while [ "$n" -lt "$1" ]; do (while :; do :; done) & n=$((n + 1)); done; sleep "$2"' \
        sh "${CI_LOAD_LOOPS:-4}" "${CI_LOAD_MAX_S:-1800}" >/dev/null || rc=1
    done
    echo "load: $CRAWL_LOAD container(s) of ${CI_LOAD_LOOPS:-4} busy loops; host load before: $(cut -d' ' -f1-3 /proc/loadavg) on $(nproc) cores"
    sleep "${CI_LOAD_SETTLE_S:-30}"     # the 1-minute load the crawl records takes a while to show it
    echo "host load as the crawl starts: $(cut -d' ' -f1-3 /proc/loadavg)"
  fi
  if [ "$rc" -eq 0 ]; then
    env CI_CPU_SHARES="$CPU_SHARES" UIQA_JOBS="$jobs" UIQA_STATE_DIR="${UIQA_STATE_DIR:-$state}" UIQA_FIRST="" \
      UIQA_ONLY="$CRAWL_ONLY" scripts/uiqa-crawl.sh "$CI_UIQA_MODE" "$LOGDIR/crawl-$i" || rc=$?
  else
    echo "ci.sh: the load containers did not start: not crawled"
  fi
  if [ "${#names[@]}" -gt 0 ]; then
    echo "host load as the crawl ends: $(cut -d' ' -f1-3 /proc/loadavg)"
    docker rm -f "${names[@]}" >/dev/null 2>&1 || true
  fi
  return "$rc"
}

# Every step but check-private, in order: here, or on the runner.
run_steps() {
  if [ -n "${CRAWL_ONLY:-}" ]; then
    local i
    step npm-deps fe_deps
    for i in $(seq 1 "${CRAWL_REPEAT:-1}"); do step "crawl-$i" crawl_only_run "$i"; done
    return 0
  fi
  case "$CI_RUFF_MODE" in
    full) step ruff ruff_run backend agent ;;
    targeted) step ruff ruff_run "${CI_RUFF_FILES[@]}" ;;
  esac

  if [ "$CI_FE_MODE" != none ] || [ "$CI_FE_LINT_MODE" != none ] || [ -n "$CI_FE_TSC" ]; then
    if [ "${LINT:-0}" -eq 1 ]; then step npm-deps lint_deps; else step npm-deps fe_deps; fi
  fi
  case "$CI_FE_LINT_MODE" in
    full) step eslint node_in npm run --silent lint ;;
    targeted) step eslint node_in npx eslint --no-warn-ignored "${CI_FE_LINT[@]#frontend/}" ;;
  esac
  # Cheap and deterministic first: types, then secrets, before any suite.
  [ -n "$CI_FE_TSC" ] && step tsc node_in npx tsc --noEmit
  step secrets secrets_scan
  # The workflow lint and the tools' unit tests (stdlib, about 80 s): seconds
  # to a minute, so before the suites and long before a crawl (a red `tools`
  # came after 30 minutes of crawls before).
  [ -n "${CI_ACTIONLINT:-}" ] && step actionlint actionlint_run
  # GitHub's `shell` and `addon-lint` jobs (docs/CI.md, "On GitHub"): 12 s and 1 s.
  [ -n "${CI_SHELLCHECK:-}" ] && step shellcheck shellcheck_run
  [ -n "${CI_ADDON_LINT:-}" ] && step addon-lint addon_lint
  if [ "${LINT:-0}" -eq 1 ]; then
    # --lint: every tools suite but ci's own (lanes and locks run for real:
    # 334 s on the house server, measured 2026-12-09; the others take 0.2-8 s).
    local lint_suites=() t
    for t in "${CI_TOOLS_SUITES[@]}"; do
      if [ "$t" = ci ]; then echo "ci.sh: --lint: tools/ci's tests (minutes) are left to the run on the runner"; else lint_suites+=("$t"); fi
    done
    [ "${#lint_suites[@]}" -gt 0 ] && step tools tools_run "${lint_suites[@]}"
  else
    [ "${#CI_TOOLS_SUITES[@]}" -gt 0 ] && step tools tools_run "${CI_TOOLS_SUITES[@]}"
  fi
  # The cheap checks end here: a red one stops the run before the suites
  # (ON_RED, near the top: the 2026-12-05 release waited an hour for a red ruff).
  cheap_gate
  # --lint ends here, with the one cheap check that otherwise runs later.
  if [ "${LINT:-0}" -eq 1 ]; then
    [ "${CI_TRANSLATION_COVERAGE:-}" = 1 ] && step translation-coverage translation_coverage
    return 0
  fi

  case "$CI_BACKEND_MODE" in
    full) step pytest-backend pytest_in backend ;;
    targeted) step pytest-backend pytest_in backend "${CI_BACKEND_TESTS[@]#backend/}" ;;
  esac
  # CI_PUBLIC, CI_BOOKWORM: the plan's (ci_select.py; --fast runs them only for
  # the files they are about). A plan without them: whenever the suite runs.
  [ "$CI_BACKEND_MODE" != none ] && [ "${CI_PUBLIC-1}" = 1 ] && [ "${PREFLIGHT:-0}" -ne 1 ] && step pytest-public public_backend
  case "$CI_AGENT_MODE" in
    full) step pytest-agent pytest_in agent ;;
    targeted) step pytest-agent pytest_in agent "${CI_AGENT_TESTS[@]#agent/}" ;;
  esac
  [ "$CI_AGENT_MODE" != none ] && [ "${CI_BOOKWORM-1}" = 1 ] && [ "${PREFLIGHT:-0}" -ne 1 ] && step pytest-bookworm bookworm_helper
  [ "${PREFLIGHT:-0}" -eq 1 ] && return 0
  # install.sh for real on Debian 13 amd64 (image mode: no systemd running, no
  # hardware): layout, enabled units, root-owned config and trust.
  if [ "${CI_DEB13:-0}" -eq 1 ]; then
    step install-debian13 env CI_CPUS="$CI_CPUS" nice -n "$NICE" agent/tests/container/install-debian13.sh
  fi

  [ "$CI_FE_MODE" != none ] && step vitest vitest_run
  # The same tests at another hour, in another zone (frontend/test-clock.js): night,
  # inside the hour a DST change repeats, ten and a half hours from UTC. A test that
  # passes only at the suite's default noon leans on a time it never set, and goes
  # red here instead of on the evening someone runs CI (window.test.js, 2026-11-27).
  if [ "$CI_FE_MODE" != none ]; then
    vitest_clock() (
      export VITEST_LOG=vitest-clock HOMEFRAME_TEST_TZ=Australia/Lord_Howe \
        HOMEFRAME_TEST_CLOCK=2026-04-05T01:45:00
      vitest_run
    )
    step vitest-clock vitest_clock
  fi
  # Before the crawls, not after: branches that each fit can be over together,
  # and a merged batch found that out after an hour of crawling (2026-12-08).
  # It builds here (about a minute); the admin crawl builds again for itself.
  [ "${CI_BUNDLE_BUDGET:-}" = 1 ] && step bundle-budget bundle_budget
  # The UI regression gate (tools/uiqa/crawl): headless, every board of its set.
  if [ "${CI_UIQA_MODE:-none}" != none ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && step npm-deps fe_deps
    # Board states at once, a browser each: one here. On a runner, `auto`: the
    # crawl starts another browser only while the host has the cores and memory
    # for it (tools/uiqa/crawl/capacity.py), within slots every lane's crawl
    # shares (~/ci/uiqa). Splitting a fixed count by the busy lanes left three
    # crawls at one browser each on an idle runner (load 1.3, 55 min each,
    # 2026-12-02); before that, two lanes at four browsers each beside pytest
    # sat at load 14-16 and the timings went red on the host (2026-12-01).
    local jobs="${UIQA_JOBS:-$([ "$CI_CPUS" = 0 ] && echo auto || echo 1)}"
    local state=""
    [ "$CI_CPUS" = 0 ] && [ -n "${LANE:-}" ] && state="$HOME/ci/uiqa"
    # UIQA_FIRST: the jobs red in the last crawl, first (gate.py --first).
    step uiqa-crawl env CI_CPU_SHARES="$CPU_SHARES" UIQA_JOBS="$jobs" UIQA_STATE_DIR="${UIQA_STATE_DIR:-$state}" \
      UIQA_FIRST="${CI_UIQA_FIRST:-}" scripts/uiqa-crawl.sh "$CI_UIQA_MODE" "$LOGDIR/uiqa"
  fi

  if [ "$CI_ADMIN_CRAWL" -eq 1 ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && step npm-deps fe_deps
    step admin-crawl admin_crawl
    last_step_ok && RUNTIME_BUILT="admin-crawl"
  fi
  if [ "${CI_DEMO_SITE:-0}" -eq 1 ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && [ "$CI_ADMIN_CRAWL" -ne 1 ] \
      && [ "${CI_UIQA_MODE:-none}" = none ] && step npm-deps fe_deps
    step demo-site env CI_CPU_SHARES="$CPU_SHARES" scripts/demo-site.sh "$LOGDIR/demo-site"
  fi
  if [ "${CI_DEMO_DRIFT:-}" = 1 ]; then
    step demo-drift demo_drift
    [ -z "$RUNTIME_BUILT" ] && last_step_ok && RUNTIME_BUILT="demo-drift"
  fi
  # A screen with its server, then Home Assistant, stopped under it (#134).
  [ "${CI_OUTAGE:-}" = 1 ] && step outage env CI_CPU_SHARES="$CPU_SHARES" scripts/uiqa-outage.sh "$LOGDIR/outage"
  # Custom tiles (#42): hostile tiles in a browser, against the frame the server
  # builds and the board's bridge (frontend/e2e/custom-tiles-sandbox.spec.mjs).
  if [ "${CI_TILES_SANDBOX:-}" = 1 ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && [ "$CI_ADMIN_CRAWL" -ne 1 ] \
      && [ "${CI_UIQA_MODE:-none}" = none ] && [ "${CI_DEMO_SITE:-0}" -ne 1 ] && step npm-deps fe_deps
    step tiles-sandbox env CI_CPU_SHARES="$CPU_SHARES" scripts/tiles-sandbox.sh "$LOGDIR/tiles-sandbox"
  fi
  # Signing in and out against real identity providers (#239): Keycloak and
  # Authentik in containers, this branch's server beside them.
  [ "${CI_OIDC_PROVIDERS:-}" = 1 ] && step oidc-providers env CI_CPU_SHARES="$CPU_SHARES" scripts/oidc-providers.sh "$LOGDIR/oidc-providers"
  # Realtime voice on a wall screen (#241): the demo server and headless
  # Chromium with a WAV for a microphone, against the pretend provider.
  [ "${CI_REALTIME_BROWSER:-}" = 1 ] && step realtime-browser env CI_CPU_SHARES="$CPU_SHARES" scripts/realtime-voice-browser.sh "$LOGDIR/realtime-browser"
  [ "${CI_TRANSLATION_COVERAGE:-}" = 1 ] && step translation-coverage translation_coverage
  [ "$CI_HA_MODE" != none ] && step ha-integration nice -n "$NICE" scripts/test-ha-integration.sh
  [ -n "${CI_HASSFEST:-}" ] && step hassfest hassfest_run
  [ "${CI_DOCS_MODE:-none}" != none ] && step docs-site docs_build
  # The small ESP32 touchscreens' configs (#58), read by ESPHome's own checker.
  [ "${CI_ESPHOME_CONFIG:-}" = 1 ] && step esphome-config esphome_config
  # The device images' build files (image/, and the workflows image/tests reads):
  # their checks, no build. In the backend's venv (it has pytest).
  [ "${CI_IMAGE_MODE:-none}" != none ] && step image-tests pytest_in image tests

  # THIRD_PARTY_NOTICES.md as GitHub's licences job writes it (npm and pip too,
  # which the licences suite (step tools) cannot see): a lockfile bump without the
  # notices regenerated is red here, not after publishing.
  case " ${CI_TOOLS_SUITES[*]:-} " in *" licences "*) step notices notices_check ;; esac

  # Gradle last: the slowest, and one module at a time.
  case "$CI_TV_MODE" in
    none) ;;
    demo) step android-tv android app demo ;;
    *) step android-tv android app ;;
  esac
  if [ "$CI_TABLET_MODE" != none ]; then
    # the tablet bundles the demo board, built with the frontend's node_modules
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && [ "$CI_ADMIN_CRAWL" -ne 1 ] \
      && [ "${CI_UIQA_MODE:-none}" = none ] && [ "${CI_DEMO_SITE:-0}" -ne 1 ] && step npm-deps fe_deps
    step android-tablet android tablet "$([ "$CI_TABLET_MODE" = demo ] && echo demo)"
  fi
  # After the lanes: their Gradle home has the libraries (and POMs) to read.
  [ "${CI_ANDROID_NOTICES:-}" = 1 ] && step android-notices android_notices
  return 0
}

if [ "$MODE" = list ]; then
  if [ -z "${CRAWL_ONLY:-}" ]; then
    for n in check-private us-spelling owner-files changelog; do echo "$n"; done
  fi
  run_steps
  exit 0
fi
if [ "$MODE" = runner ]; then
  run_steps
  # The client takes a run without this line as the runner failing, not the tests.
  echo "::ci-done:: $RED $WORKERS"
  [ "$RED" -eq 0 ]
  exit
fi

# Cheapest and most likely to fail first; always here: the deny-list never
# leaves this host.
# (Not for --crawl-only: it tests one thing, and makes no record a gate reads.)
if [ -z "$CRAWL_ONLY" ]; then
  step check-private privacy
  step us-spelling spelling
  step owner-files owner_files
  step changelog changelog_check
fi

RUNNER_JSON='null'
if [ "$LINT" -eq 1 ]; then
  run_steps
  rmdir frontend/node_modules 2>/dev/null || true      # lint_deps' mount point, when it made it
  ELAPSED=$(( $(date +%s) - STARTED ))
  if [ "$RED" -eq 0 ]; then
    echo "LINT-GREEN $SHORT in ${ELAPSED}s (the cheap checks, here; now scripts/ci.sh --fast${BASE_REF:+ --base $BASE_REF})"
    exit 0
  fi
  echo "LINT-RED $SHORT in ${ELAPSED}s: $RED_STEPS (logs: $LOGDIR)"
  exit 1
fi
MIN_FREE_GB="${CI_MIN_FREE_GB:-10}"
if [ "$MODE" = local ]; then
  if disk_low "$MIN_FREE_GB"; then
    run_steps
  else
    STEPS_JSON+=('{"name":"runner","status":"fail","seconds":0}')    # the host failing, as below
    RED=1; RED_STEPS="${RED_STEPS:+$RED_STEPS, }runner (disk)"
  fi
else
  # --- the runner ---------------------------------------------------------------
  RDIR="ci/lanes/$LANE"            # relative to the runner user's home
  RHOST="${RUNNER#*@}"
  echo "ci.sh: running on $RHOST, lane $LANE"
  t0="$(date +%s)"
  LIST="$(mktemp)"; PLANF="$(mktemp)"; STREAM="$(mktemp)"
  trap 'rm -f "$LIST" "$PLANF" "$STREAM"' EXIT
  # What the tests see: tracked and untracked (not ignored) files that exist,
  # exactly what a run here sees minus .git and ignored files (node_modules,
  # build output: the lane keeps its own).
  git ls-files -z -co --exclude-standard \
    | python3 -c 'import os,sys; sys.stdout.buffer.write(b"".join(p+b"\0" for p in sys.stdin.buffer.read().split(b"\0") if p and os.path.lexists(p)))' > "$LIST"
  {
    # The plan, with RED and RED_STEPS as the checks that ran here left them.
    plan_vars
    declare -p RED_STEPS
    # The changed files, for the secrets step (one per line).
    printf 'CI_CHANGED_FILES=%q\n' "$CHANGED"
    # LOGDIR and EXEC_FILES are expanded on the runner, where $HOME is the runner's.
    printf 'LANE=%q\nTAIL=%q\n' "$LANE" "$TAIL"
    printf 'LOGDIR="$HOME/%s/logs"\nEXEC_FILES="$HOME/%s/files.list"\n' "$RDIR" "$RDIR"
    for v in CI_VITEST_ARGS CI_WORKERS CI_GRADLE_WORKERS CI_GRADLE_SLOTS UIQA_BOARDS UIQA_JOBS UIQA_MAX_JOBS CI_RETRY \
      UIQA_HOST_SLOTS; do
      [ -n "${!v:-}" ] && printf 'export %s=%q\n' "$v" "${!v}"
    done
  } > "$PLANF"
  sync_rc=0
  # Room first, before a lane's tree is touched: under CI_MIN_FREE_GB (10; 0
  # turns the check off) the run stops here, red, and says where the disk is
  # full. Only disk_low's own answer (3) counts: a runner that cannot be asked
  # shows in the copy below.
  disk_rc=0
  disk_said="$(ssh "${SSH_OPTS[@]}" "$RUNNER" "bash -s" <<<"$(declare -f disk_low); disk_low $MIN_FREE_GB" 2>/dev/null)" || disk_rc=$?
  # The lane's tree is copied only once no run holds the lane there (lane_claim:
  # a run whose client died is stopped; one whose client is connected waited for).
  [ "$disk_rc" -ne 3 ] \
    && ssh "${SSH_OPTS[@]}" "$RUNNER" "mkdir -p $RDIR/repo $RDIR/logs && CI_LANE_WAIT=${CI_LANE_WAIT:-120} bash -s" \
      <<<"$(declare -f lane_claim); lane_claim $LANE" \
    && rsync -a -0 --files-from="$LIST" --ignore-missing-args -e "ssh ${SSH_OPTS[*]}" ./ "$RUNNER:$RDIR/repo/" \
    && rsync -a -e "ssh ${SSH_OPTS[*]}" "$LIST" "$RUNNER:$RDIR/files.list" \
    && rsync -a -e "ssh ${SSH_OPTS[*]}" "$PLANF" "$RUNNER:$RDIR/plan.sh" || sync_rc=$?
  SYNC_SECONDS=$(( $(date +%s) - t0 ))
  if [ "$disk_rc" -eq 3 ]; then
    echo "${disk_said:-ci.sh: the disk is nearly full on $RHOST. Nothing was run.}"
    STEPS_JSON+=("{\"name\":\"runner\",\"status\":\"fail\",\"seconds\":$SYNC_SECONDS}")
    RED=1; RED_STEPS="${RED_STEPS:+$RED_STEPS, }runner (disk)"
  elif [ "$sync_rc" -ne 0 ]; then
    echo "ci.sh: could not copy the tree to $RHOST (rsync/ssh exit $sync_rc)"
    STEPS_JSON+=("{\"name\":\"runner\",\"status\":\"fail\",\"seconds\":$SYNC_SECONDS}")
    RED=1
  else
    echo "ci.sh: tree copied in ${SYNC_SECONDS}s"
    # Stream the runner's output; its ::ci-step:: lines are the steps' results.
    set +e
    # The ssh's pid goes to the keeper (above), which ends it if this shell dies.
    { ssh -n "${SSH_OPTS[@]}" "$RUNNER" "cd $RDIR/repo && exec bash scripts/ci.sh --exec \$HOME/$RDIR/plan.sh" 2>&1 &
      echo "$!" > "$SSH_PIDF"
      wait "$!"; } \
      | tee "$STREAM" | grep --line-buffered -v '^::ci-\(step\|done\|alive\)::'
    ssh_rc="${PIPESTATUS[0]}"
    rm -f "$SSH_PIDF"
    set -e
    while IFS= read -r line; do
      STEPS_JSON+=("${line#::ci-step:: }")
    done < <(grep '^::ci-step:: ' "$STREAM" || true)
    for j in "${STEPS_JSON[@]}"; do case "$j" in *'"status":"fail"'*) RED=1 ;; esac; done
    # The runner exits 0 green, 1 red; anything else (ssh's 255, a crash) is the
    # runner failing, not the tests: red, and said.
    if [ "$ssh_rc" -gt 1 ] || ! grep -q '^::ci-done:: ' "$STREAM"; then
      echo "ci.sh: the run on $RHOST ended before its last step (exit $ssh_rc): red"
      STEPS_JSON+=("{\"name\":\"runner\",\"status\":\"fail\",\"seconds\":0}")
      RED=1
    elif [ "$ssh_rc" -eq 1 ]; then
      RED=1
    fi
    # The runner's worker count, for the record.
    w="$(sed -n 's/^::ci-done:: [0-9]* \([0-9]*\)$/\1/p' "$STREAM")"
    [ -n "$w" ] && WORKERS="$w"
    # Logs (and the crawls' screenshots) come back here, where agents and the
    # deploy look for them.
    rsync -a -e "ssh ${SSH_OPTS[*]}" "$RUNNER:$RDIR/logs/" "$LOGDIR/" \
      || echo "ci.sh: could not copy the logs back from $RHOST"
    [ -f "$LOGDIR/vitest.out" ] && cp "$LOGDIR/vitest.out" frontend/.last-vitest.log 2>/dev/null || true
  fi
  RUNNER_JSON="{\"host\":\"$RHOST\",\"lane\":$LANE,\"sync_seconds\":$SYNC_SECONDS}"
fi

# The crawls' "last passed tree", recorded only for a committed tree that passed.
step_ok() {
  local j
  for j in "${STEPS_JSON[@]}"; do
    [ "$j" = "${j#\{\"name\":\"$1\",\"status\":\"ok\"}" ] || return 0
    [ "$j" = "${j#\{\"name\":\"$1\",\"status\":\"flaky\"}" ] || return 0
  done
  return 1
}
mark_passed() {   # $1 step, $2 key
  mkdir -p "$STATE/passed/$1" && printf '%s %s\n' "$SHA" "$(date -Is)" > "$STATE/passed/$1/$2"
}
if [ "$DIRTY" -eq 0 ] && [ -z "$CRAWL_ONLY" ]; then
  # Only the Chromium crawl's sets pass; the WebKit phone set alone does not. A
  # full set that passed also passes the fast set's key.
  case "${CI_UIQA_MODE:-none}" in
    fast) step_ok uiqa-crawl && mark_passed uiqa-crawl "$UI_KEY" ;;
    full) step_ok uiqa-crawl && mark_passed uiqa-crawl "$UI_KEY" \
            && mark_passed uiqa-crawl "$(python3 scripts/ci_reuse.py input-key uiqa-crawl --extra fast)" ;;
  esac
  step_ok admin-crawl && mark_passed admin-crawl "$ADMIN_KEY"
  step_ok demo-site && mark_passed demo-site "$DEMO_KEY"
fi

# --- result -------------------------------------------------------------------
ELAPSED=$(( $(date +%s) - STARTED ))
RESULT=green; [ "$RED" -eq 1 ] && RESULT=red

STEPS_LIST="$(IFS=,; echo "${STEPS_JSON[*]:-}")"
# What ran on the runner: nothing (an identical tree that passed) keeps the
# source record's test time, so reuse never makes an old result look new.
RAN_REMOTE=0; [ "${NO_WORK:-0}" -eq 0 ] && RAN_REMOTE=1
RECORD="$STATE/runs/$SHA$( { [ "$PREFLIGHT" -eq 1 ] && echo .preflight; } || { [ "$FAST" -eq 1 ] && echo .fast; } || { [ -n "$CRAWL_ONLY" ] && echo .crawl-only; } || true).json"
# The prefix assignments are for python3 below.
# shellcheck disable=SC2097,SC2098
SHA="$SHA" BASE="$COVERS" DIFF_BASE="$BASE" BASE_SOURCE="$BASE_SOURCE" FULL="$FULL" DIRTY="$DIRTY" RESULT="$RESULT" \
REUSE_FROM="$REUSE_FROM" REUSE_SAME_TREE="$REUSE_SAME_TREE" RAN_REMOTE="$RAN_REMOTE" STATE="$STATE" PREFLIGHT="$PREFLIGHT" FAST="$FAST" \
STARTED_ISO="$STARTED_ISO" ELAPSED="$ELAPSED" STEPS="[$STEPS_LIST]" PLAN_SH="$PLAN_SH" \
OUT="$RECORD" LAST="$STATE/last.json" LOGDIR="$LOGDIR" CHANGED="$CHANGED" \
RUNNER_JSON="$RUNNER_JSON" WORKERS="$WORKERS" CRAWL_ONLY="$CRAWL_ONLY" CRAWL_REPEAT="$CRAWL_REPEAT" CRAWL_LOAD="$CRAWL_LOAD" \
REUSED_INFO="$(printf '%s\n' "${REUSED_INFO[@]}")" KEYED_REUSED="$(printf '%s\n' "${KEYED_REUSED[@]}")" ON_RED="$ON_RED" \
CI_UIQA_FIRST="$CI_UIQA_FIRST" \
python3 - <<'PY'
import json, os, shlex, socket, subprocess
from datetime import datetime, timezone
sets = {}
for line in os.environ["PLAN_SH"].splitlines():
    key, _, value = line.partition("=")
    if key == "CI_WHY":
        continue
    words = shlex.split(value[1:-1]) if value.startswith("(") else shlex.split(value)
    sets[key[3:].lower()] = words if value.startswith("(") else (words[0] if words else "")
why = shlex.split(next(l for l in os.environ["PLAN_SH"].splitlines() if l.startswith("CI_WHY="))[8:-1])
finished = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
steps = json.loads(os.environ["STEPS"])
tested_at = finished
reused_from = os.environ["REUSE_FROM"]
if reused_from and os.environ["REUSE_SAME_TREE"] == "1" and os.environ["RAN_REMOTE"] == "0":
    # (A --fast run's source may be a --fast record: reuse never makes it look new either.)
    for suffix in ((".fast.json", ".json") if os.environ["FAST"] == "1" else (".json",)):
        try:
            with open(os.path.join(os.environ["STATE"], "runs", reused_from + suffix)) as fh:
                src = json.load(fh)
            tested_at = min(tested_at, src.get("tested_at") or src.get("finished") or finished)
        except (OSError, ValueError):
            pass
def tree_of(sha):
    got = subprocess.run(["git", "rev-parse", "--verify", "--quiet", sha + "^{tree}"], capture_output=True, text=True)
    return got.stdout.strip() if got.returncode == 0 else ""
tree = tree_of(os.environ["SHA"])
# Per step: it ran green here ("ok", "flaky"), or it is "reused": from which
# tree, which run and when (scripts/ci_reuse.py steps, or a content-addressed
# step's passed key). The deploy gate takes a sha whose every step is one of
# the two; anything else ("fail", "skipped") is red.
credit = {}
for line in os.environ["REUSED_INFO"].splitlines():
    name, sha, from_tree, when = (line.split() + ["", "", "", ""])[:4]
    if name:
        credit[name] = {"from_sha": sha, "from_tree": from_tree, "when": when, "by": "step credit"}
for step in steps:
    if step.get("status") == "reused":
        step.update(credit.get(step["name"], {}))
# A reused step the stream did not name (the runner was not reached for it) is still in the record.
for name, c in credit.items():
    if not any(s["name"] == name for s in steps):
        steps.append({"name": name, "status": "reused", "seconds": 0, **c})
for line in os.environ["KEYED_REUSED"].splitlines():
    name, sha, when = (line.split() + ["", "", ""])[:3]
    if name and not any(s["name"] == name for s in steps):
        steps.append({"name": name, "status": "reused", "seconds": 0, "from_sha": sha, "from_tree": tree_of(sha) if sha else "",
                      "when": when, "by": "fresh capture" if name == "demo-drift" else "input key"})
# A step marked reused with no source is not credit: red (never expected).
all_green = all(s.get("status") in ("ok", "flaky") or (s.get("status") == "reused" and s.get("when")) for s in steps)
if os.environ["RESULT"] == "green" and not all_green:
    os.environ["RESULT"] = "red"
# Reuse never makes an old result look new: a record with reused steps is as
# old as the oldest of them (the next run's max age counts from there).
for s in steps:
    if s.get("status") == "reused" and s.get("when"):
        try:
            if datetime.fromisoformat(s["when"]) < datetime.fromisoformat(tested_at):
                tested_at = s["when"]
        except ValueError:
            pass
crawl_only = bool(os.environ["CRAWL_ONLY"])
record = {
    "sha": os.environ["SHA"],
    "tree": tree,
    # The oldest commit whose changes this run covers (the deploy gate reads it);
    # diff_base: what it diffed against (an earlier green run's commit when nearer).
    "base": os.environ["BASE"],
    "diff_base": os.environ["DIFF_BASE"],
    "reused_from": reused_from,
    "base_source": os.environ["BASE_SOURCE"],
    "full": os.environ["FULL"] == "1",
    "dirty": os.environ["DIRTY"] == "1",
    "result": os.environ["RESULT"],
    # What the deploy gate reads: green, on exactly this sha's tree.
    # A preflight ran the cheap checks only: never green for the deploy gate.
    "green_for_sha": (os.environ["RESULT"] == "green" and os.environ["DIRTY"] != "1" and os.environ["PREFLIGHT"] != "1"
                      and os.environ["FAST"] != "1" and not crawl_only and all_green),
    # --crawl-only ran the named crawl jobs alone: never green for the deploy gate.
    "crawl_only": ({"jobs": os.environ["CRAWL_ONLY"], "repeat": int(os.environ["CRAWL_REPEAT"]),
                    "load_lanes": int(os.environ["CRAWL_LOAD"] or 0)} if crawl_only else False),
    "on_red": os.environ["ON_RED"],
    # The crawl jobs run first because the last crawl of this line was red on them.
    "uiqa_first": [j for j in os.environ["CI_UIQA_FIRST"].split(",") if j],
    "preflight": os.environ["PREFLIGHT"] == "1",
    # --fast left the browser steps to the merged batch: never green for the deploy gate.
    "fast": os.environ["FAST"] == "1",
    "changed": [c for c in os.environ["CHANGED"].splitlines() if c],
    "sets": sets,
    "why": why,
    "steps": steps,
    "flaky": [s["name"] for s in steps if s.get("status") == "flaky"],
    "reused_steps": [s["name"] for s in steps if s.get("status") == "reused"],
    # Environment that makes a run cover less than its plan: such a run is never
    # reused, nor a publish gate (scripts/ci_reuse.py).
    "overrides": {k: os.environ[k] for k in ("CI_UIQA_SET", "UIQA_BOARDS", "CI_VITEST_ARGS") if os.environ.get(k)},
    "started": os.environ["STARTED_ISO"],
    "finished": finished,
    "tested_at": tested_at,
    "seconds": int(os.environ["ELAPSED"]),
    "host": socket.gethostname(),
    # Where the steps ran: null here, else {host, lane, sync_seconds}.
    "runner": json.loads(os.environ["RUNNER_JSON"]),
    "workers": int(os.environ["WORKERS"]),
    "logs": os.environ["LOGDIR"],
}
text = json.dumps(record, indent=2) + "\n"
for path in (os.environ["OUT"],) + (() if "1" in (os.environ["PREFLIGHT"], os.environ["FAST"]) or crawl_only else (os.environ["LAST"],)):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)
PY

# Flaky steps: said at the end, and kept in flaky.log to be fixed.
FLAKY_STEPS=""
for j in "${STEPS_JSON[@]}"; do
  case "$j" in *'"status":"flaky"'*) n="${j#\{\"name\":\"}"; FLAKY_STEPS="$FLAKY_STEPS ${n%%\"*}" ;; esac
done
if [ -n "$FLAKY_STEPS" ]; then
  for n in $FLAKY_STEPS; do
    printf '%s %s %s %s\n' "$(date -Is)" "$SHA" "$n" "$LOGDIR/$n.log" >> "$STATE/flaky.log"
  done
fi
# The record's own word (a step reused without a source turns it red there).
RESULT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["result"])' "$RECORD" 2>/dev/null || echo "$RESULT")"

# One report for the run (scripts/ci_report.py): every red step with its
# findings, every FLAKY, every WARN of the crawls, what was reused and what was
# not run and why. Kept as report.txt and report.json beside the logs
# (`scripts/ci.sh --report` prints it again), and printed here, above the verdict.
python3 scripts/ci_report.py write --record "$RECORD" --logs "$LOGDIR" || echo "ci.sh: the report could not be written (the logs: $LOGDIR)"

if [ -n "$CRAWL_ONLY" ]; then
  if [ "$RESULT" = green ]; then
    echo "CRAWL-ONLY-GREEN $SHORT in ${ELAPSED}s ($CRAWL_ONLY, $CRAWL_REPEAT time(s)${CRAWL_LOAD:+, load of $CRAWL_LOAD lane(s)}; never a deploy gate record)"
    exit 0
  fi
  echo "CRAWL-ONLY-RED $SHORT in ${ELAPSED}s ($CRAWL_ONLY; report: $LOGDIR/report.txt)"
  exit 1
fi
if [ "$RESULT" = green ] && [ "$PREFLIGHT" -eq 1 ]; then
  echo "PREFLIGHT-GREEN $SHORT in ${ELAPSED}s (the cheap checks; now run scripts/ci.sh for the deploy gate)"
  exit 0
fi
if [ "$RESULT" = green ] && [ "$FAST" -eq 1 ]; then
  echo "FAST-GREEN $SHORT in ${ELAPSED}s (no browser steps: the merged batch's run is the deploy gate)"
  exit 0
fi
if [ "$RESULT" = green ]; then
  note=""; [ "$DIRTY" -eq 1 ] && note=" (uncommitted changes: not recorded as green for $SHORT; commit and rerun to deploy)"
  [ -n "$FLAKY_STEPS" ] && note="$note (FLAKY:$FLAKY_STEPS: each failed once and passed its retry; logged in $STATE/flaky.log, fix it)"
  [ -n "$REUSE_FROM" ] && [ "$REUSE_SAME_TREE" = 1 ] && note="$note (the same tree passed as ${REUSE_FROM:0:8}: logs ${REUSE_LOGS:-?})"
  echo "CI-GREEN $SHORT in ${ELAPSED}s$note"
else
  echo "CI-RED $SHORT in ${ELAPSED}s (report: $LOGDIR/report.txt; logs: $LOGDIR)"
  exit 1
fi
