#!/bin/bash
# One kiosk start inside the Pi OS userland container, the way the kiosk unit
# starts it, on wlroots' headless backend. Prints one RESULT line and, when the
# compositor was killed by a signal, a backtrace from its core file.
#
#   COMPOSITOR  labwc (default) | cage
#   RCXML       ours (default: agent/kiosk/labwc/rc.xml) | none | /path/to/dir
#   FLAGS       served (default: what the server sends a paired Pi) | empty
#   CURSOR      none (default: XCURSOR_THEME=hadash-none) | default
#   URL         page to open (default about:blank)
#   POKES       commands the Pi agent or the unit's drop-ins run against the
#               compositor, each run once the window is up, space separated:
#               wlopm-off wlopm-on wlopm-cycle park randr rotate reconfigure
#   PRE         the same commands, run before the browser's window exists;
#               also: output-off (the output disabled, as a panel that did not
#               come up)
#   OUTPUTS     how many outputs the compositor starts with (default 1; 0 is a
#               Pi whose panel was not found at boot)
#   OUTPUT_MODE mode of the headless output (default 800x480); it reports no
#               make or model, as a DSI panel does
#   HOLD        seconds to keep the kiosk up after the pokes (default 8)
#   BROWSER     chromium (default) | none (wait for a client from outside on
#               $XDG_RUNTIME_DIR/wayland-0, e.g. a browser in another container)
#   LABWC_ARGS  extra labwc arguments (-d for its debug log)
#
# AGENT_DIR is the repo's agent/ directory (default /agent, mounted read-only).
set -u
AGENT_DIR=${AGENT_DIR:-/agent}
COMPOSITOR=${COMPOSITOR:-labwc}
RCXML=${RCXML:-ours}
FLAGS=${FLAGS:-served}
CURSOR=${CURSOR:-none}
URL=${URL:-about:blank}
POKES=${POKES:-}
PRE=${PRE:-}
OUTPUTS=${OUTPUTS:-1}
OUTPUT_MODE=${OUTPUT_MODE:-800x480}
HOLD=${HOLD:-8}
BROWSER=${BROWSER:-chromium}
LABWC_ARGS=${LABWC_ARGS:-}
OUT=${OUT:-/tmp/pilab-out}

SERVED_FLAGS="--kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble --hide-crash-restore-bubble --disable-features=Translate,TranslateUI --check-for-update-interval=31536000 --autoplay-policy=no-user-gesture-required --disable-renderer-accessibility --enable-features=VaapiVideoDecoder"

mkdir -p "$OUT" && cd "$OUT" || exit 2
rm -f ./*.core core* compositor.log browser.log pokes.log

# What install.sh puts on a Pi (the parts the compositor reads).
if [ "$(id -u)" = 0 ]; then
  install -d /etc/hadash-kiosk/labwc /usr/lib/hadash-kiosk /usr/share/icons/hadash-none/cursors
  install -m 0644 "$AGENT_DIR/kiosk/labwc/rc.xml" /etc/hadash-kiosk/labwc/rc.xml
  install -m 0644 "$AGENT_DIR/kiosk/cursor/blank.xcur" /usr/share/icons/hadash-none/cursors/default
  for n in left_ptr pointer text wait progress crosshair grab grabbing; do
    ln -sf default /usr/share/icons/hadash-none/cursors/$n
  done
  printf '[Icon Theme]\nName=hadash-none\n' > /usr/share/icons/hadash-none/index.theme
  # The browser start line as shipped, plus what a container needs and a Pi
  # does not: no sandbox (no user namespaces under emulation), software GL.
  sed 's|^exec /usr/bin/chromium |exec /usr/bin/chromium --no-sandbox --disable-gpu --remote-debugging-address=0.0.0.0 |' \
    "$AGENT_DIR/kiosk/hadash-browser" > /usr/lib/hadash-kiosk/hadash-browser
  chmod 0755 /usr/lib/hadash-kiosk/hadash-browser
  chown -R hadash: "$OUT" /var/lib/hadash-kiosk
  rm -rf /var/lib/hadash-kiosk/Singleton*
  exec runuser -u hadash --preserve-environment -- "$0" "$@"
fi

export XDG_RUNTIME_DIR=/run/user/$(id -u)
export HOME=/home/hadash
export WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=${WLR_RENDERER:-pixman}
export WLR_HEADLESS_OUTPUTS=$OUTPUTS
rm -f "$XDG_RUNTIME_DIR"/wayland-*
case "$CURSOR" in
  none) export XCURSOR_THEME=hadash-none XCURSOR_SIZE=24 ;;
  *) unset XCURSOR_THEME XCURSOR_SIZE ;;
esac
case "$FLAGS" in
  served) export HADASH_KIOSK_FLAGS="$SERVED_FLAGS" ;;
  empty) export HADASH_KIOSK_FLAGS="" ;;
  *) export HADASH_KIOSK_FLAGS="$FLAGS" ;;
esac
export HADASH_PANEL_URL="$URL"

client=/usr/lib/hadash-kiosk/hadash-browser
[ "$BROWSER" = none ] && client="sleep 100000"

ulimit -c unlimited
case "$COMPOSITOR" in
  labwc)
    case "$RCXML" in
      ours) conf="-C /etc/hadash-kiosk/labwc" ;;
      none) mkdir -p "$OUT/empty-conf"; conf="-C $OUT/empty-conf" ;;
      *) conf="-C $RCXML" ;;
    esac
    # shellcheck disable=SC2086
    labwc $LABWC_ARGS $conf -S "$client" > compositor.log 2>&1 &
    ;;
  cage)
    # shellcheck disable=SC2086
    cage -d -- $client > compositor.log 2>&1 &
    ;;
esac
pid=$!
export WAYLAND_DISPLAY=wayland-0

alive() { kill -0 "$pid" 2>/dev/null; }
for _ in $(seq 60); do [ -S "$XDG_RUNTIME_DIR/wayland-0" ] && break; alive || break; sleep 0.5; done
[ "$OUTPUTS" -gt 0 ] && alive && wlr-randr --output HEADLESS-1 --custom-mode "$OUTPUT_MODE" >> pokes.log 2>&1

poke() {
  alive || return
  echo "== $1" >> pokes.log
  case "$1" in
    wlopm-off) wlopm --off '*' ;;
    wlopm-on) wlopm --on '*' ;;
    wlopm-cycle) for _ in 1 2 3 4 5; do wlopm --off '*'; sleep 0.3; wlopm --on '*'; sleep 0.3; done ;;
    park) wlrctl pointer move 20000 20000 ;;
    randr) wlr-randr ;;
    rotate) wlr-randr --output HEADLESS-1 --transform 90; sleep 1; wlr-randr --output HEADLESS-1 --transform normal ;;
    reconfigure) kill -HUP "$pid" ;;
    *) echo "unknown poke $1" ;;
  esac >> pokes.log 2>&1
  sleep 1
}
for p in $PRE; do poke "$p"; done

# The window is up when the browser answers on its debugging port (or, with a
# browser from outside, after a fixed wait).
up=no
if [ "$BROWSER" = none ]; then
  sleep "${EXTERNAL_WAIT:-25}"; alive && up=external
else
  for _ in $(seq 240); do
    alive || break
    if python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:9222/json/version', timeout=2)" 2>/dev/null; then up=yes; break; fi
    sleep 1
  done
fi

for p in $POKES; do poke "$p"; done
[ "$up" != no ] && sleep "$HOLD"

if alive; then
  state=alive
  [ -n "${SHOT:-}" ] && grim "$OUT/$SHOT" 2>/dev/null
  kill -TERM "$pid" 2>/dev/null; sleep 2; kill -KILL "$pid" 2>/dev/null
  pkill -KILL -u "$(id -u)" chromium 2>/dev/null
  wait "$pid" 2>/dev/null
else
  wait "$pid"; rc=$?
  if [ "$rc" -gt 128 ]; then state="killed:SIG$(kill -l $((rc - 128)))"; else state="exited:$rc"; fi
  pkill -KILL -u "$(id -u)" chromium 2>/dev/null
fi
echo "RESULT compositor=$COMPOSITOR rcxml=$(basename "$RCXML") flags=$FLAGS cursor=$CURSOR outputs=$OUTPUTS pre='${PRE}' pokes='${POKES}' browser_up=$up -> $state"
if [ "$state" != alive ]; then
  echo "--- compositor log (tail)"; tail -n 15 compositor.log
  core=$(ls -t ./*core* 2>/dev/null | head -1)
  if [ -n "$core" ]; then
    echo "--- backtrace ($core)"
    gdb -q -batch -ex "bt" -ex "info registers pc" "$(command -v "$COMPOSITOR")" "$core" 2>&1 | grep -v '^\[New LWP' | head -n 60
  fi
  exit 1
fi
