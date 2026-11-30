#!/bin/sh
# Power-cycle the USB port the agent named in /run/hadash/screen-cycle.
#
# The request file is the agent's, so its contents are checked again here:
# only a sysfs USB device path ("1-1.2": hub 1-1, port 2) is acted on, and at
# most once a minute — a monitor needs a few seconds off to reset, not a loop.
set -eu
REQUEST=/run/hadash/screen-cycle
STAMP=/run/hadash-screen-cycle.last

port=$(head -c 64 "$REQUEST" 2>/dev/null | tr -d '[:space:]')
case "$port" in
  *[!0-9.-]*|"") echo "refused: not a USB port: $port" >&2; exit 1 ;;
esac
echo "$port" | grep -Eq '^[0-9]+-[0-9]+(\.[0-9]+)+$' || { echo "refused: $port has no hub port" >&2; exit 1; }

now=$(date +%s)
last=$(cat "$STAMP" 2>/dev/null || echo 0)
if [ $((now - last)) -lt 60 ]; then echo "refused: cycled $((now - last))s ago" >&2; exit 1; fi
echo "$now" > "$STAMP"

hub=${port%.*}
number=${port##*.}
command -v uhubctl >/dev/null || { echo "uhubctl is not installed" >&2; exit 1; }
echo "cycling hub $hub port $number"
# Three seconds off: long enough for a monitor's controller to lose power.
exec uhubctl -l "$hub" -p "$number" -a cycle -d 3
