#!/bin/sh
# The server runs as the unprivileged `homeframe` user. Started as root — the
# Home Assistant add-on, whose /data the Supervisor creates owned by root —
# hand /data to that user first, then drop to it before anything else runs.
# Started as that user already (compose, or `docker run --user`), just run.
set -eu

# One adb identity in the container, kept with the data (tv/adb.py `_env`).
# An adb server keeps the key of whoever started it, and an `adb` run from a
# shell in the container (`docker exec screens adb ...`) starts it with the
# default home, /home/homeframe/.android, which a redeploy throws away: the
# tablets' wireless-debugging pairing (a TLS trust of that key) was lost with
# every new container, and both tablets refused `adb connect` (2026-11-27).
# The default home is now the persistent one the server itself uses, so a key
# made, a pairing recorded or a host remembered survives the container.
# Never fatal: a data dir it cannot write leaves adb as it was, the server starts.
adb_home() {
    keep="${HOMEFRAME_DATA_DIR:-/data}/tv/adbhome/.android"
    mkdir -p "$keep" 2>/dev/null || return 0
    if [ ! -L /home/homeframe/.android ]; then
        rm -rf /home/homeframe/.android 2>/dev/null || return 0
        ln -s "$keep" /home/homeframe/.android 2>/dev/null || return 0
    fi
}

if [ "$(id -u)" = 0 ]; then
    if [ "$(stat -c %U /data)" != homeframe ]; then
        chown -R homeframe:homeframe /data
    fi
    adb_home
    chown homeframe:homeframe "${HOMEFRAME_DATA_DIR:-/data}/tv" "${HOMEFRAME_DATA_DIR:-/data}/tv/adbhome" \
        "${HOMEFRAME_DATA_DIR:-/data}/tv/adbhome/.android" 2>/dev/null || true
    chown -h homeframe:homeframe /home/homeframe/.android 2>/dev/null || true
    export HOME=/home/homeframe USER=homeframe
    exec setpriv --reuid=homeframe --regid=homeframe --init-groups "$@"
fi
adb_home
exec "$@"
