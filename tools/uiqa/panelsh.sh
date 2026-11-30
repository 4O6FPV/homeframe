#!/bin/bash
# panelsh.sh CMD: run CMD on a wall panel as its Wayland user, stdin and stdout passed through.
# The panel is reached through a jump host that holds the panel's key (how the walls are set up):
#   PANEL_JUMP=user@jump PANEL_KEY=~/.ssh/panel_key PANEL=user@panel tools/uiqa/panelsh.sh 'grim -t ppm - | wc -c'
# PANEL_AS (default: the kiosk's user and Wayland display) is how CMD becomes that user.
# CMD travels base64'd, so its quoting survives both hops. Nothing is written on the panel.
set -euo pipefail
: "${PANEL_JUMP:?PANEL_JUMP=user@jump}" "${PANEL_KEY:?PANEL_KEY=path of the key on the jump host}" "${PANEL:?PANEL=user@panel}"
AS=${PANEL_AS:-sudo -n -u hadash env XDG_RUNTIME_DIR=/run/user/999 WAYLAND_DISPLAY=wayland-0}
B=$(printf '%s' "$1" | base64 -w0)
exec ssh -o BatchMode=yes "$PANEL_JUMP" "ssh -i $PANEL_KEY -o BatchMode=yes $PANEL 'cd /; $AS sh -c \"\$(echo $B | base64 -d)\"'"
