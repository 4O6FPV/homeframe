#!/usr/bin/env bash
# The doc's discover / deploy / make-default / rollback, run by the hub (which owns adb):
#   scripts/hub.sh discover office [ip]   read-only inventory + backup file
#   scripts/hub.sh deploy office          install + provision (stock home stays default)
#   scripts/hub.sh open office            open Homeframe side by side
#   scripts/hub.sh make-default office    Method A (+ screensaver)
#   scripts/hub.sh rollback office        restore what the first discovery recorded
set -euo pipefail
ACTION="$1"; TV="$2"; IP="${3:-}"
BODY="{}"; [ -n "$IP" ] && BODY="{\"ip\":\"$IP\"}"
curl -s -X POST -H 'Content-Type: application/json' -d "$BODY" "http://127.0.0.1:8521/api/admin/tvs/$TV/adb/$ACTION"
echo
