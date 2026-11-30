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
hadash_write_kiosk_env() { # env-file owner group url flags
  local env="$1" owner="$2" group="$3" url="$4" flags="$5" kept=""
  if [[ -f "$env" && ! -L "$env" ]]; then
    kept="$(grep -m1 '^HADASH_KIOSK_FLAGS=' "$env" || true)"
  fi
  install -m 0600 -o "$owner" -g "$group" /dev/null "$env"
  {
    echo "HADASH_PANEL_URL=$url"
    if [[ -n "$kept" && "$kept" != "HADASH_KIOSK_FLAGS=" ]]; then
      echo "$kept"
    else
      echo "HADASH_KIOSK_FLAGS=$flags"
    fi
  } > "$env"
}
