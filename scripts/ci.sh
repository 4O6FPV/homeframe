#!/usr/bin/env bash
# Local CI: run the tests the change touches, not every test there is.
#
#   scripts/ci.sh                 changes since the last deployed build
#   scripts/ci.sh --base <ref>    changes since <ref>
#   scripts/ci.sh --full          every suite and the UI crawl's full set: on demand, before a
#                                 release or after a big UI change (nothing runs it on a schedule)
#   scripts/ci.sh --plan          print what would run and why; run nothing
#   scripts/ci.sh --keep-going    run every chosen step even after one is red
#
# The changed files are `git diff BASE HEAD` plus anything uncommitted or
# untracked. scripts/ci_select.py maps them to test sets (the rules are in its
# docstring and in docs/CI.md); this script prints that choice, runs it one
# step at a time, prints CI-GREEN or CI-RED, exits nonzero when red, and writes
# the result to $HOMEFRAME_CI_STATE (default ~/.local/state/homeframe-ci):
#
#   runs/<sha>.json   this sha's last result: base, sets, steps, green/red, time
#   last.json         a copy of the latest run
#   logs/<sha>/*.log  each step's full output
#   deployed-sha      written by the deploy (homelab.sh); the default base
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
# CI_CPUS (3), CI_WORKERS (test workers; default: the cores a run may use),
# TAIL (lines of a failed step's log to print, 40), HOMEFRAME_CI_GRADLE_VOLUME
# (homeframe-gradle-merge), CI_VITEST_ARGS (extra vitest arguments), CI_RUNNER,
# CI_RUNNER_LANES (else lanes= in the runner file, else 2), CI_PRIORITY (1|0),
# CI_GRADLE_SLOTS (Gradle builds at once on a runner; 1), CI_UIQA_SET (fast|full|none: the crawl's set, whatever the
# plan chose), UIQA_JOBS (board states crawled at once; default 1 here, `auto` on a
# runner: as the host has room), UIQA_MAX_JOBS and UIQA_HOST_SLOTS (auto's ceilings).

set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

BASE_REF=""
FULL=0
PLAN_ONLY=0
KEEP_GOING=0
EXEC_PLAN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --base) shift; BASE_REF="${1:?--base needs a ref}" ;;
    --base=*) BASE_REF="${1#--base=}" ;;
    --full) FULL=1 ;;
    --plan) PLAN_ONLY=1 ;;
    --keep-going) KEEP_GOING=1 ;;
    # Internal: the runner side of a remote run (the plan comes from the client).
    --exec) shift; EXEC_PLAN="${1:?--exec needs a plan file}" ;;
    -h|--help) sed -n '2,53p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "ci.sh: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done

STATE="${HOMEFRAME_CI_STATE:-$HOME/.local/state/homeframe-ci}"
CPU_SHARES="${CI_CPU_SHARES:-512}"
NICE="${CI_NICE:-10}"
TAIL="${TAIL:-40}"
GRADLE_VOLUME="${HOMEFRAME_CI_GRADLE_VOLUME:-homeframe-gradle-merge}"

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
if [ -n "$EXEC_PLAN" ]; then
  MODE=runner
  # shellcheck disable=SC1090
  . "$EXEC_PLAN"      # the plan's assignments + LANE, LOGDIR, KEEP_GOING, RED, ...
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

  # --- the changed files --------------------------------------------------------
  UNCOMMITTED="$( { git diff --name-only HEAD; git ls-files --others --exclude-standard; } | sort -u)"
  DIRTY=0; [ -n "$UNCOMMITTED" ] && DIRTY=1
  CHANGED="$( { git diff --name-only "$BASE" HEAD; printf '%s\n' "$UNCOMMITTED"; } | sed '/^$/d' | sort -u)"

  SELECT_ARGS=(--format sh)
  [ "$FULL" -eq 1 ] && SELECT_ARGS+=(--full)
  PLAN_SH="$(printf '%s\n' "$CHANGED" | python3 scripts/ci_select.py "${SELECT_ARGS[@]}")"
  eval "$PLAN_SH"
  # install.sh for real on Debian 13 amd64 (image mode), only when the
  # installer or what it installs changed (agent/tests/container).
  CI_DEB13=0
  if [ "$FULL" -eq 1 ] || printf '%s\n' "$CHANGED" | grep -qE '^agent/(install\.sh|lib/|systemd/|kiosk/|tests/container/)'; then
    CI_DEB13=1
  fi

  # The crawl also runs whenever what a board draws differs from the last tree
  # the crawl passed on, not only when the diff against the base touches it: a
  # merge whose own diff was TV-only shipped layer code (8e1586e) the crawl had
  # only ever passed on another tree, at another load (2026-11-28, UI sign-off).
  # The tree is the crawl's inputs (ci_select.is_uiqa_trigger: no tests, no docs).
  UIQA_STATE="$STATE/uiqa-crawled-tree"
  UI_TREE="$(git ls-tree -r HEAD -- frontend/src frontend/runtime frontend/crawl tools/uiqa/crawl \
    frontend/vite.crawl.config.mjs scripts/uiqa-crawl.sh scripts/uiqa-harness.sh \
    | grep -Ev '\.test\.m?js$|/__snapshots__/|\.md$' | sha256sum | cut -c1-16)"
  UI_CRAWLED="$(cat "$UIQA_STATE" 2>/dev/null || true)"
  if [ "${CI_UIQA_MODE:-none}" = none ] && [ "$UI_TREE" != "$UI_CRAWLED" ]; then
    CI_UIQA_MODE=fast
    CI_WHY+=("uiqa crawl: fast set (the boards' code is not the tree the crawl last passed: ${UI_CRAWLED:-none} -> $UI_TREE)")
  fi

  # CI_UIQA_SET (fast|full|webkit-phone|none) picks the crawl's set whatever the plan says:
  # `--full` with CI_UIQA_SET=fast is every suite with the fast crawl (the full
  # set is 26 board states, hours even several at once).
  if [ -n "${CI_UIQA_SET:-}" ]; then
    CI_UIQA_MODE="$CI_UIQA_SET"
    CI_WHY+=("uiqa crawl: the $CI_UIQA_SET set, because CI_UIQA_SET=$CI_UIQA_SET")
  fi

  # The admin crawl (tools/admincrawl, ADMIN-UX-PLAN §14.1) runs whenever what the
  # admin is made of differs from the last tree it passed on: the admin's code, the
  # API routes and the verdicts it reads, the crawl itself. Tests and docs do not
  # count, nor the rest of the backend: the crawl is three containers on a shared
  # host, so it runs for what can change an admin page, not for every backend edit.
  ADMIN_STATE="$STATE/admin-crawled-tree"
  ADMIN_TREE="$(git ls-tree -r HEAD -- frontend/admin frontend/runtime/css backend/homeframe/api \
    backend/homeframe/auth backend/homeframe/core/screen_status.py backend/homeframe/panels/registry.py tools/admincrawl \
    tools/uiqa/crawl/a11y.py scripts/admin-crawl.sh frontend/vite.admin.config.js gallery tools/gallery/gallery_index.py \
    | grep -Ev '\.test\.(m?js|tsx?)$|testutil|/__snapshots__/|\.md$' | sha256sum | cut -c1-16)"
  ADMIN_CRAWLED="$(cat "$ADMIN_STATE" 2>/dev/null || true)"
  CI_ADMIN_CRAWL=0
  if [ "$FULL" -eq 1 ] || [ "$ADMIN_TREE" != "$ADMIN_CRAWLED" ]; then
    CI_ADMIN_CRAWL=1
    CI_WHY+=("admin crawl: the admin's tree is not the one the crawl last passed: ${ADMIN_CRAWLED:-none} -> $ADMIN_TREE")
  fi

  # The in-browser demo (docs/DEMO.md, "In-browser demo"): built and booted
  # headless whenever what it is made of differs from the last tree it passed
  # on: the screens and the admin it wraps, its stand-in server and its house.
  DEMO_STATE="$STATE/demo-site-tree"
  DEMO_TREE="$(git ls-tree -r HEAD -- frontend/demo frontend/src frontend/runtime frontend/admin \
    frontend/vite.demo.config.js frontend/package.json frontend/package-lock.json backend/homeframe/pictures/samples backend/homeframe/pages \
    docs/brand tools/demo \
    scripts/demo-site.sh \
    | grep -Ev '\.test\.(m?js|tsx?)$|testutil|/__snapshots__/|\.md$' | sha256sum | cut -c1-16)"
  DEMO_PASSED="$(cat "$DEMO_STATE" 2>/dev/null || true)"
  CI_DEMO_SITE=0
  if [ "$FULL" -eq 1 ] || [ "$DEMO_TREE" != "$DEMO_PASSED" ]; then
    CI_DEMO_SITE=1
    CI_WHY+=("demo site: the demo's tree is not the one it last passed on: ${DEMO_PASSED:-none} -> $DEMO_TREE")
  fi

  dirty_note=""; [ "$DIRTY" -eq 1 ] && dirty_note=" + uncommitted changes"
  echo "ci.sh: $SHORT$dirty_note vs ${BASE:0:7} ($BASE_SOURCE)"
  for line in "${CI_WHY[@]}"; do echo "  $line"; done

  if [ "$PLAN_ONLY" -eq 1 ]; then
    exit 0
  fi

  # --- where it runs ------------------------------------------------------------
  SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
  RUNNER_CONF="${HOMEFRAME_CI_RUNNER_CONF:-$HOME/.config/homeframe-ci/runner}"
  runner_ok() { ssh "${SSH_OPTS[@]}" "$1" 'docker info >/dev/null 2>&1 && command -v rsync >/dev/null && command -v python3 >/dev/null' 2>/dev/null; }
  RUNNER=""
  case "${CI_RUNNER:-}" in
    local) ;;
    "")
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
  if [ "$MODE" = local ]; then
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
  rm -rf "$LOGDIR" 2>/dev/null \
    || docker run --rm -v "$STATE/logs:/p" alpine rm -rf "/p/$SHA"
  mkdir -p "$LOGDIR"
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

step() {
  local name="$1"; shift
  local json
  if [ "$RED" -eq 1 ] && [ "$KEEP_GOING" -eq 0 ]; then
    printf 'STEP %-14s skipped (an earlier step is red)\n' "$name"
    json="{\"name\":\"$name\",\"status\":\"skipped\",\"seconds\":0}"
  else
    local t0 t1 status log="$LOGDIR/$name.log"
    t0="$(date +%s)"
    printf 'STEP %-14s ...\n' "$name"
    if "$@" >"$log" 2>&1; then status=ok; else status=FAIL; RED=1; fi
    t1="$(date +%s)"
    printf 'STEP %-14s %-4s %5ss\n' "$name" "$status" "$((t1 - t0))"
    if [ "$status" = FAIL ]; then
      echo "----- last $TAIL lines of $log"
      tail -n "$TAIL" "$log" | sed 's/^/  | /'
      echo "-----"
    fi
    json="{\"name\":\"$name\",\"status\":\"$( [ "$status" = ok ] && echo ok || echo fail)\",\"seconds\":$((t1 - t0))}"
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
  # Spread over the workers: one process each (pytest-xdist), work-stealing so a
  # slow file does not hold a worker's queue. One worker: in-process, as before.
  [ "$WORKERS" -gt 1 ] && par=(-n "$WORKERS" --dist worksteal)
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
  tar -C "$ROOT" --exclude=./.git --exclude=./frontend/node_modules --exclude=./tv-app/.gradle \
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
node_in() {
  "${DOCKER_RUN[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e CI=1 -e NO_COLOR=1 \
    -e HOMEFRAME_TEST_TZ -e HOMEFRAME_TEST_CLOCK \
    -v "$ROOT:/repo" -w /repo/frontend "$NODE_IMAGE" nice -n "$NICE" "$@"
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
  # vitest's default is one fork per visible core less one: every core of the host.
  # (Vitest 4 replaced --poolOptions.forks.maxForks/minForks with --maxWorkers.)
  local par=(--pool=forks --maxWorkers="$WORKERS")
  if [ "$CI_FE_MODE" = full ]; then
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
  local module="$1"
  local gw="${CI_GRADLE_WORKERS:-$([ "$CI_CPUS" = 0 ] && echo "$WORKERS" || echo 2)}"
  # The demo house the module bundles ("Try a demo house", docs/DEMO.md "In the apps"):
  # made from the web demo's fixtures before the build, as a release makes it.
  env CI_CPU_SHARES="$CPU_SHARES" tv-app/scripts/demo-assets.sh "$([ "$module" = app ] && echo tv || echo tablet)" || return 1
  docker build -q -t homeframe-android -f tv-app/build-env/Dockerfile.android tv-app/build-env >/dev/null
  # On a runner each lane has its own Gradle home: two lanes in one home clashed
  # on its cache locks (2026-12-01). A new lane's home starts as a copy of the
  # shared one (its downloads), so it does not fetch the world again.
  local home="$GRADLE_VOLUME" rc=0
  if [ -n "$VOL_SUFFIX" ]; then
    home="$GRADLE_VOLUME$VOL_SUFFIX"
    if ! docker volume inspect "$home" >/dev/null 2>&1 && docker volume inspect "$GRADLE_VOLUME" >/dev/null 2>&1; then
      echo "a Gradle home for this lane: $home, from $GRADLE_VOLUME"
      docker volume create "$home" >/dev/null
      "${DOCKER_RUN[@]}" -v "$GRADLE_VOLUME:/from:ro" -v "$home:/to" alpine sh -c \
        'cd /from && tar cf - --exclude="*.lock" --exclude="*.lck" --exclude=./daemon . | tar xf - -C /to' \
        || echo "(the copy failed part way: Gradle fetches what is missing)"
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
        [ "$said" -eq 1 ] || echo "waiting for a Gradle slot ($slots at once on this runner, CI_GRADLE_SLOTS)"
        said=1; sleep 3
      fi
    done
  fi
  "${DOCKER_RUN[@]}" -v "$ROOT/tv-app:/src" -v "$home:/home/gradle/.gradle" \
    -e GRADLE_USER_HOME=/home/gradle/.gradle -w /src homeframe-android \
    nice -n "$NICE" gradle --no-daemon -q --max-workers="$gw" \
    ":$module:testDirectDebugUnitTest" ":$module:lintDirectDebug" ":$module:lintPlayDebug" \
    ":$module:bundlePlayRelease" || rc=$?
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

# The screens' start-up bundle against its budget (frontend/scripts/check-bundle-budget.mjs),
# as the deploy's Docker build checks it: a deploy failed on it when nothing else
# ran it (issue 76). The runtime build of this run's admin crawl or demo drift
# (both `npm run build:runtime`, into backend/homeframe/web/runtime) is reused;
# else the runtime is built here.
RUNTIME_BUILT=""
bundle_budget() {
  if [ -n "$RUNTIME_BUILT" ]; then
    echo "the runtime as this run's $RUNTIME_BUILT step built it"
  else
    fe_deps || return 1
    node_in npm run --silent build:runtime || return 1
  fi
  node_in node scripts/check-bundle-budget.mjs
}
# Did the step just run end ok? (Its build output is this tree's, then.)
last_step_ok() { case "${STEPS_JSON[${#STEPS_JSON[@]}-1]:-}" in *'"status":"ok"'*) return 0 ;; esac; return 1; }

# set-owner's list (scripts/set-owner.sh FILES): every file with a publish-time
# placeholder must be in it, or the publish stops on that file (it did three
# times). Needs git, so it runs on this host.
owner_files() { bash scripts/set-owner.sh --check-listed; }

# Every step but check-private, in order: here, or on the runner.
run_steps() {
  case "$CI_RUFF_MODE" in
    full) step ruff ruff_run backend agent ;;
    targeted) step ruff ruff_run "${CI_RUFF_FILES[@]}" ;;
  esac

  if [ "$CI_FE_MODE" != none ] || [ "$CI_FE_LINT_MODE" != none ] || [ -n "$CI_FE_TSC" ]; then
    step npm-deps fe_deps
  fi
  case "$CI_FE_LINT_MODE" in
    full) step eslint node_in npm run --silent lint ;;
    targeted) step eslint node_in npx eslint --no-warn-ignored "${CI_FE_LINT[@]#frontend/}" ;;
  esac

  case "$CI_BACKEND_MODE" in
    full) step pytest-backend pytest_in backend ;;
    targeted) step pytest-backend pytest_in backend "${CI_BACKEND_TESTS[@]#backend/}" ;;
  esac
  [ "$CI_BACKEND_MODE" != none ] && step pytest-public public_backend
  case "$CI_AGENT_MODE" in
    full) step pytest-agent pytest_in agent ;;
    targeted) step pytest-agent pytest_in agent "${CI_AGENT_TESTS[@]#agent/}" ;;
  esac
  [ "$CI_AGENT_MODE" != none ] && step pytest-bookworm bookworm_helper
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
  [ -n "$CI_FE_TSC" ] && step tsc node_in npx tsc --noEmit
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
    step uiqa-crawl env CI_CPU_SHARES="$CPU_SHARES" UIQA_JOBS="$jobs" UIQA_STATE_DIR="${UIQA_STATE_DIR:-$state}" \
      scripts/uiqa-crawl.sh "$CI_UIQA_MODE" "$LOGDIR/uiqa"
  fi

  if [ "$CI_ADMIN_CRAWL" -eq 1 ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && step npm-deps fe_deps
    step admin-crawl admin_crawl
    last_step_ok && RUNTIME_BUILT=admin-crawl
  fi
  if [ "${CI_DEMO_SITE:-0}" -eq 1 ]; then
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && [ "$CI_ADMIN_CRAWL" -ne 1 ] \
      && [ "${CI_UIQA_MODE:-none}" = none ] && step npm-deps fe_deps
    step demo-site env CI_CPU_SHARES="$CPU_SHARES" scripts/demo-site.sh "$LOGDIR/demo-site"
  fi
  if [ "${CI_DEMO_DRIFT:-}" = 1 ]; then
    step demo-drift demo_drift
    [ -z "$RUNTIME_BUILT" ] && last_step_ok && RUNTIME_BUILT=demo-drift
  fi
  # A screen with its server, then Home Assistant, stopped under it (#134).
  [ "${CI_OUTAGE:-}" = 1 ] && step outage env CI_CPU_SHARES="$CPU_SHARES" scripts/uiqa-outage.sh "$LOGDIR/outage"
  [ "${CI_BUNDLE_BUDGET:-}" = 1 ] && step bundle-budget bundle_budget
  [ "$CI_HA_MODE" != none ] && step ha-integration nice -n "$NICE" scripts/test-ha-integration.sh
  [ "${CI_DOCS_MODE:-none}" != none ] && step docs-site docs_build
  # The device images' build files (image/, and the workflows image/tests reads):
  # their checks, no build. In the backend's venv (it has pytest).
  [ "${CI_IMAGE_MODE:-none}" != none ] && step image-tests pytest_in image tests
  [ -n "${CI_ACTIONLINT:-}" ] && step actionlint actionlint_run

  [ "${#CI_TOOLS_SUITES[@]}" -gt 0 ] && step tools tools_run "${CI_TOOLS_SUITES[@]}"
  # THIRD_PARTY_NOTICES.md as GitHub's licences job writes it (npm and pip too,
  # which the licences suite above cannot see): a lockfile bump without the
  # notices regenerated is red here, not after publishing.
  case " ${CI_TOOLS_SUITES[*]:-} " in *" licences "*) step notices notices_check ;; esac

  # Gradle last: the slowest, and one module at a time.
  [ "$CI_TV_MODE" != none ] && step android-tv android app
  if [ "$CI_TABLET_MODE" != none ]; then
    # the tablet bundles the demo board, built with the frontend's node_modules
    [ "$CI_FE_MODE" = none ] && [ "$CI_FE_LINT_MODE" = none ] && [ -z "$CI_FE_TSC" ] && [ "$CI_ADMIN_CRAWL" -ne 1 ] \
      && [ "${CI_UIQA_MODE:-none}" = none ] && [ "${CI_DEMO_SITE:-0}" -ne 1 ] && step npm-deps fe_deps
    step android-tablet android tablet
  fi
  return 0
}

if [ "$MODE" = runner ]; then
  run_steps
  # The client takes a run without this line as the runner failing, not the tests.
  echo "::ci-done:: $RED $WORKERS"
  [ "$RED" -eq 0 ]
  exit
fi

# Cheapest and most likely to fail first; always here: the deny-list never
# leaves this host.
step check-private privacy
step us-spelling spelling
step owner-files owner_files

RUNNER_JSON='null'
if [ "$MODE" = local ]; then
  run_steps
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
  CI_UIQA_MODE="${CI_UIQA_MODE:-none}"
  {
    printf '%s\n' "$PLAN_SH"
    declare -p CI_UIQA_MODE CI_ADMIN_CRAWL CI_DEMO_SITE KEEP_GOING RED CI_DEB13
    # LOGDIR and EXEC_FILES are expanded on the runner, where $HOME is the runner's.
    printf 'LANE=%q\nTAIL=%q\n' "$LANE" "$TAIL"
    printf 'LOGDIR="$HOME/%s/logs"\nEXEC_FILES="$HOME/%s/files.list"\n' "$RDIR" "$RDIR"
    for v in CI_VITEST_ARGS CI_WORKERS CI_GRADLE_WORKERS CI_GRADLE_SLOTS UIQA_BOARDS UIQA_JOBS UIQA_MAX_JOBS \
      UIQA_HOST_SLOTS; do
      [ -n "${!v:-}" ] && printf 'export %s=%q\n' "$v" "${!v}"
    done
  } > "$PLANF"
  sync_rc=0
  # The lane's tree is copied only once no run holds the lane there (lane_claim:
  # a run whose client died is stopped; one whose client is connected waited for).
  ssh "${SSH_OPTS[@]}" "$RUNNER" "mkdir -p $RDIR/repo $RDIR/logs && CI_LANE_WAIT=${CI_LANE_WAIT:-120} bash -s" \
      <<<"$(declare -f lane_claim); lane_claim $LANE" \
    && rsync -a -0 --files-from="$LIST" --ignore-missing-args -e "ssh ${SSH_OPTS[*]}" ./ "$RUNNER:$RDIR/repo/" \
    && rsync -a -e "ssh ${SSH_OPTS[*]}" "$LIST" "$RUNNER:$RDIR/files.list" \
    && rsync -a -e "ssh ${SSH_OPTS[*]}" "$PLANF" "$RUNNER:$RDIR/plan.sh" || sync_rc=$?
  SYNC_SECONDS=$(( $(date +%s) - t0 ))
  if [ "$sync_rc" -ne 0 ]; then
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
  for j in "${STEPS_JSON[@]}"; do [ "$j" = "${j#\{\"name\":\"$1\",\"status\":\"ok\"}" ] || return 0; done
  return 1
}
if [ "$DIRTY" -eq 0 ]; then
  # Only the Chromium crawl's sets pass a tree; the WebKit phone set alone does not.
  case "${CI_UIQA_MODE:-none}" in fast|full) step_ok uiqa-crawl && printf '%s\n' "$UI_TREE" > "$UIQA_STATE" ;; esac
  step_ok admin-crawl && printf '%s\n' "$ADMIN_TREE" > "$ADMIN_STATE"
  step_ok demo-site && printf '%s\n' "$DEMO_TREE" > "$DEMO_STATE"
fi

# --- result -------------------------------------------------------------------
ELAPSED=$(( $(date +%s) - STARTED ))
RESULT=green; [ "$RED" -eq 1 ] && RESULT=red

STEPS_LIST="$(IFS=,; echo "${STEPS_JSON[*]:-}")"
# The prefix assignments are for python3 below; $SHA in OUT is the shell's own, the same value.
# shellcheck disable=SC2097,SC2098
SHA="$SHA" BASE="$BASE" BASE_SOURCE="$BASE_SOURCE" FULL="$FULL" DIRTY="$DIRTY" RESULT="$RESULT" \
STARTED_ISO="$STARTED_ISO" ELAPSED="$ELAPSED" STEPS="[$STEPS_LIST]" PLAN_SH="$PLAN_SH" \
OUT="$STATE/runs/$SHA.json" LAST="$STATE/last.json" LOGDIR="$LOGDIR" CHANGED="$CHANGED" \
RUNNER_JSON="$RUNNER_JSON" WORKERS="$WORKERS" \
python3 - <<'PY'
import json, os, shlex, socket
from datetime import datetime, timezone
sets = {}
for line in os.environ["PLAN_SH"].splitlines():
    key, _, value = line.partition("=")
    if key == "CI_WHY":
        continue
    words = shlex.split(value[1:-1]) if value.startswith("(") else shlex.split(value)
    sets[key[3:].lower()] = words if value.startswith("(") else (words[0] if words else "")
why = shlex.split(next(l for l in os.environ["PLAN_SH"].splitlines() if l.startswith("CI_WHY="))[8:-1])
record = {
    "sha": os.environ["SHA"],
    "base": os.environ["BASE"],
    "base_source": os.environ["BASE_SOURCE"],
    "full": os.environ["FULL"] == "1",
    "dirty": os.environ["DIRTY"] == "1",
    "result": os.environ["RESULT"],
    # What the deploy gate reads: green, on exactly this sha's tree.
    "green_for_sha": os.environ["RESULT"] == "green" and os.environ["DIRTY"] != "1",
    "changed": [c for c in os.environ["CHANGED"].splitlines() if c],
    "sets": sets,
    "why": why,
    "steps": json.loads(os.environ["STEPS"]),
    "started": os.environ["STARTED_ISO"],
    "finished": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    "seconds": int(os.environ["ELAPSED"]),
    "host": socket.gethostname(),
    # Where the steps ran: null here, else {host, lane, sync_seconds}.
    "runner": json.loads(os.environ["RUNNER_JSON"]),
    "workers": int(os.environ["WORKERS"]),
    "logs": os.environ["LOGDIR"],
}
text = json.dumps(record, indent=2) + "\n"
for path in (os.environ["OUT"], os.environ["LAST"]):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)
PY

if [ "$RESULT" = green ]; then
  note=""; [ "$DIRTY" -eq 1 ] && note=" (uncommitted changes: not recorded as green for $SHORT; commit and rerun to deploy)"
  echo "CI-GREEN $SHORT in ${ELAPSED}s$note"
else
  echo "CI-RED $SHORT in ${ELAPSED}s (logs: $LOGDIR)"
  exit 1
fi
