# shellcheck shell=bash
# The kiosk's environment file (/etc/hadash-kiosk.env): the address the browser
# opens and the tier's flags. Sourced by install.sh; tests run it as their own
# user.
#
# The flags line is kept across a reinstall. The admin always passes
# --kiosk-url, and the env used to be rewritten to the address alone: every
# reinstall then started the kiosk without its tier's flags (the Pi 3B without
# --disable-gpu) until the agent wrote them back and asked for a reboot
# (found rolling 0.4 onto the house's walls, 2026-11-29). The line the agent
# keeps is the served one; --kiosk-flags fills it on a Pi that has none.
#
# The browser never starts on about:blank (white glass until the agent gets
# to it, at every boot): where that would be the address, it is the dark
# "Starting" page install.sh puts beside the launcher (kiosk/starting.html,
# #252, #254). HADASH_STARTING_PAGE moves it for the tests.
hadash_starting_page() {
  echo "${HADASH_STARTING_PAGE:-/usr/lib/hadash-kiosk/starting.html}"
}

hadash_write_kiosk_env() { # env-file owner group url flags
  local env="$1" owner="$2" group="$3" url="$4" flags="$5" kept="" sound=""
  if [[ "$url" == "about:blank" && -s "$(hadash_starting_page)" ]]; then
    url="file://$(hadash_starting_page)"
  fi
  if [[ -f "$env" && ! -L "$env" ]]; then
    kept="$(grep -m1 '^HADASH_KIOSK_FLAGS=' "$env" || true)"
    # The kiosk's sound server (lib/sound.sh; the agent adds the line once
    # the server runs, hadash_agent/flags.py `ensure_line`): kept.
    sound="$(grep -m1 '^PULSE_SERVER=' "$env" || true)"
  fi
  install -m 0600 -o "$owner" -g "$group" /dev/null "$env"
  {
    echo "HADASH_PANEL_URL=$url"
    if [[ -n "$kept" && "$kept" != "HADASH_KIOSK_FLAGS=" ]]; then
      echo "$kept"
    else
      echo "HADASH_KIOSK_FLAGS=$flags"
    fi
    if [[ -n "$sound" ]]; then echo "$sound"; fi
  } > "$env"
}

# An env file that is kept as it is (a reinstall with no --kiosk-url) and
# starts the browser on about:blank: that one line, exactly, becomes the
# starting page. Any other address is somebody's and is not touched. Written
# in place, so the file stays the agent user's with its mode.
hadash_dark_start() { # env-file
  local env="$1" page lines
  page="$(hadash_starting_page)"
  [[ -f "$env" && ! -L "$env" && -s "$page" ]] || return 0
  grep -qx 'HADASH_PANEL_URL=about:blank' "$env" || return 0
  lines="$(awk -v url="file://$page" \
    '$0 == "HADASH_PANEL_URL=about:blank" {print "HADASH_PANEL_URL=" url; next} {print}' "$env")"
  printf '%s\n' "$lines" > "$env"
}
