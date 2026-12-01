#!/bin/sh
# TEST ONLY: the fake release's start (release.Dockerfile). The server alone
# (not announce) marks the data as this version's, then starts as usual; a
# broken release marks it and never answers its healthcheck.
set -eu
if [ "$*" = "python -m homeframe" ]; then
    echo "$E2E_VERSION" > "${HOMEFRAME_DATA_DIR:-/data}/e2e-written-by-$E2E_VERSION"
    if [ "$E2E_MODE" = broken ]; then
        echo "e2e: broken release $E2E_VERSION, never healthy" >&2
        exec sleep 100000
    fi
fi
exec /usr/local/bin/homeframe-entrypoint "$@"
