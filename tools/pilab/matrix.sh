#!/bin/bash
# The labwc crash-loop matrix (#189): every combination of what was suspected,
# one kiosk start each, then the things the Pi agent and the unit's drop-ins do
# to a running compositor. One RESULT line per start; a start whose compositor
# was killed prints its log and a backtrace. Exit status: how many died.
#
#   BROWSER_IMAGE=... ./matrix.sh        (settings as run-scenario.sh's)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
export HOLD=${HOLD:-4} EXTERNAL_WAIT=${EXTERNAL_WAIT:-22}
died=0
# Dead: the scenario said so (its exit status), or it printed no RESULT at all.
# (grep's status alone counted only the second, so a matrix with a dead
# compositor still exited 0.)
run() {
  env "$@" "$HERE/run-scenario.sh" | grep -A80 '^RESULT'
  local st=("${PIPESTATUS[@]}")
  [ "${st[0]}" -eq 0 ] && [ "${st[1]}" -eq 0 ] || died=$((died + 1))
}

for rc in ours "/pilab/fixtures/v0.2.0-labwc" none; do
  for flags in empty served; do
    for cursor in none default; do
      run COMPOSITOR=labwc RCXML="$rc" FLAGS="$flags" CURSOR="$cursor"
    done
  done
done
# What runs against the compositor on a paired Pi: screen power (wlopm), the
# pointer parked off screen (wlrctl), the outputs listed and turned, the
# config reloaded; and an output that goes away and comes back.
run COMPOSITOR=labwc POKES="randr wlopm-off wlopm-on wlopm-cycle park rotate reconfigure"
run COMPOSITOR=labwc RCXML=/pilab/fixtures/v0.2.0-labwc POKES="randr wlopm-off wlopm-on wlopm-cycle park rotate reconfigure"
run COMPOSITOR=labwc POKES="output-off output-on wlopm-off output-off output-on wlopm-on"
run COMPOSITOR=labwc PRE="wlopm-off" POKES="wlopm-on"
run COMPOSITOR=labwc PRE="output-off" POKES="output-on"
run COMPOSITOR=labwc OUTPUTS=0
run COMPOSITOR=cage FLAGS=served
run COMPOSITOR=cage FLAGS=empty CURSOR=default
echo "== $died of the starts above ended with the compositor dead"
exit "$died"
