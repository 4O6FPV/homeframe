# shellcheck shell=bash
# Updates from the admin: the root helper and the trust it checks against.
# Sourced by install.sh; tests run it in a throwaway root (HADASH_ROOT) as
# their own user (HADASH_OWNER/HADASH_GROUP), on a Pi it is root:root.
#
# The trust is pinned here, at install time, by root, from what this install
# was given: the server's address and its ed25519 public key (update-key.pem,
# put in the bundle by the server; the bundle itself is pinned by the hash in
# the admin's one line, or carried over the SSH session the admin signed in
# with). Both go in /etc/hadash-agent, root's alone. An over-the-air update
# never changes the key: a new key needs a reinstall from the admin. The
# address may move: the helper follows the server to a new one only when it
# proves the pinned key (hadash-helper `reach`), and keeps update.json there.
#
# Everything here is root writing into root's own directories; a symlink
# where one of them goes (none should be there) is removed, not followed.
_HADASH_SERVER_RE='^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$'

_hadash_root_dir() { # path mode
  [[ -L "$1" ]] && rm -f "$1"
  install -d -m "$2" -o "${HADASH_OWNER:-root}" -g "${HADASH_GROUP:-root}" "$1"
}

_hadash_is_ed25519_pub() { # file
  local lines
  mapfile -t lines < "$1"
  [[ ${#lines[@]} -eq 3 \
     && "${lines[0]}" == "-----BEGIN PUBLIC KEY-----" \
     && "${lines[1]}" =~ ^MCowBQYDK2VwAyEA[A-Za-z0-9+/]{43}=$ \
     && "${lines[2]}" == "-----END PUBLIC KEY-----" ]]
}

hadash_install_updates() { # source-dir server-url
  local src="$1" server="${2%/}" root="${HADASH_ROOT:-}"
  local owner="${HADASH_OWNER:-root}" group="${HADASH_GROUP:-root}"
  local lib="$root/usr/lib/hadash-agent" trust="$root/etc/hadash-agent"

  _hadash_root_dir "$lib" 0755
  install -m 0755 -o "$owner" -g "$group" "$src/systemd/hadash-helper" "$lib/hadash-helper"
  install -m 0644 -o "$owner" -g "$group" "$src/lib/mesa.sh" "$lib/mesa.sh"
  # Sound and the voice satellite (lib/sound.sh, hadash-helper `sound`): the
  # rule, the unit templates and the satellite's lock file, side by side.
  install -m 0644 -o "$owner" -g "$group" "$src/lib/sound.sh" "$lib/sound.sh"
  install -m 0644 -o "$owner" -g "$group" "$src/voice/requirements.txt" "$lib/voice-requirements.txt"
  local sound_unit
  for sound_unit in hadash-audio.service hadash-audio-session.service hadash-audio-pulse.service \
                    hadash-voice.service hadash-voice.path \
                    hadash-screensound.service hadash-screensound.path \
                    hadash-camera.service hadash-camera.path; do
    install -m 0644 -o "$owner" -g "$group" "$src/systemd/$sound_unit" "$lib/$sound_unit"
  done
  # Results and stamps: root writes, the agent reads.
  _hadash_root_dir "$root/var/lib/hadash-update" 0755
  _hadash_root_dir "$trust" 0755

  if [[ -n "$server" ]]; then
    if [[ "$server" =~ $_HADASH_SERVER_RE ]]; then
      local tmp
      tmp="$(mktemp "$trust/.update.json.XXXXXX")"
      python3 -c 'import json, sys; print(json.dumps({"server": sys.argv[1]}))' "$server" > "$tmp"
      chmod 0644 "$tmp"
      chown "$owner:$group" "$tmp"
      mv -f "$tmp" "$trust/update.json"
    else
      echo "    not a server address for updates: $server"
    fi
  fi

  if [[ -f "$src/update-key.pem" ]] && _hadash_is_ed25519_pub "$src/update-key.pem"; then
    install -m 0644 -o "$owner" -g "$group" "$src/update-key.pem" "$trust/update-key.pem"
    echo "    updates from the admin: on (the server's update key is pinned)"
  elif [[ -f "$trust/update-key.pem" ]]; then
    echo "    this install carries no update key: the key pinned before stays"
  else
    echo "    updates from the admin stay off: this install carries no update key."
    echo "    Install from the admin (Screens, Add a screen) to turn them on."
  fi
}
