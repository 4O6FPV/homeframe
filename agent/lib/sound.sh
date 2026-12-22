# shellcheck shell=bash
# Sound on a wall screen (#232): the sound server its microphone, speaker and
# voice satellite share, and the satellite itself. Sourced by install.sh and
# run by hadash-helper (`sound`), so there is one copy of each rule.
#
# The kiosk has no login session, so nothing starts PipeWire for it. These
# units run it for the kiosk's user with a runtime directory of their own
# (/run/hadash-audio): the browser, the agent's tests and the voice satellite
# all reach it by its PulseAudio socket there, so they share one microphone and
# one speaker instead of fighting over the ALSA device.
#
# Debian packages only (PipeWire and WirePlumber: MIT; pulseaudio-utils:
# LGPL-2.1+; v4l-utils: GPL-2+, LGPL-2.1+; alsa-utils: GPL-2+; libmpv:
# GPL-2+/LGPL-2.1+; ffmpeg: LGPL-2.1+/GPL-2+), run as separate programs. They are in the images'
# package lists. alsa-utils is for `arecord`: root's direct read of a
# microphone that is listed and silent (hadash-helper `audio-quirks`).
HADASH_SOUND_PACKAGES=(pipewire pipewire-pulse wireplumber pulseaudio-utils v4l-utils alsa-utils)
HADASH_SOUND_UNITS=(hadash-audio.service hadash-audio-session.service hadash-audio-pulse.service)
# The house camera (hadash_agent/camera.py): ffmpeg (LGPL-2.1+/GPL-2+ as
# Debian builds it) encodes a camera that gives no H.264 of its own. Its
# libraries are already on the screen for libmpv2; this adds the program. A
# separate program, in the images' package lists.
HADASH_CAMERA_PACKAGES=(ffmpeg)
# The satellite: linux-voice-assistant (Apache-2.0), this commit and no other.
HADASH_VOICE_VERSION=2.1.1
HADASH_VOICE_COMMIT=7c793c2e85c59a69108eeb3889f27281228987a5
HADASH_VOICE_SHA256=4decc37617810f4c7d327309f22073411be3f93b182b302834489e4796f1f3e9
HADASH_VOICE_URL="https://github.com/OHF-Voice/linux-voice-assistant/archive/${HADASH_VOICE_COMMIT}.tar.gz"
HADASH_VOICE_ROOT="${HADASH_VOICE_ROOT:-/opt/hadash-voice}"
# The wake words kept (microWakeWord, Apache-2.0; licensing/inventory.toml) and
# the stop word. Every other model in the archive is deleted: the openWakeWord
# ones are CC BY-NC-SA, and three have no stated source.
HADASH_VOICE_WORDS=(okay_nabu hey_jarvis hey_mycroft alexa stop)

_hadash_sound_apt() {
  DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true \
    -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef \
    install -y --no-upgrade --no-install-recommends "$@"
}

_hadash_sound_unit() { # source-dir unit user
  sed -e "s|__AGENT_USER__|$3|g" "$1/$2" > "/etc/systemd/system/$2.new"
  chmod 0644 "/etc/systemd/system/$2.new"
  mv -f "/etc/systemd/system/$2.new" "/etc/systemd/system/$2"
}

# <source-dir> is where the unit templates and the satellite's lock file are,
# side by side: /usr/lib/hadash-agent (lib/updates.sh puts them there, and an
# over-the-air update keeps them current).
#
# hadash_ensure_sound <source-dir> <user> <own-units: 1|0> <live: 1|0>
# The packages, the user's group, and (for a kiosk of our own) the units.
# `live` 0 is an image being built: enable, start nothing.
hadash_ensure_sound() {
  local source="$1" user="$2" own="${3:-1}" live="${4:-1}" unit
  _hadash_sound_apt "${HADASH_SOUND_PACKAGES[@]}" || return 1
  getent group audio >/dev/null && usermod -aG audio "$user"
  if [[ "$own" == 1 ]]; then
    for unit in "${HADASH_SOUND_UNITS[@]}"; do
      _hadash_sound_unit "$source" "$unit" "$user" || return 1
    done
    # Debian turns the per-user PipeWire units on for every login session;
    # the kiosk's user has none, and ours must be the only one it gets.
    if [[ "$live" == 1 ]]; then
      systemctl daemon-reload
      systemctl enable --now "${HADASH_SOUND_UNITS[@]}" || return 1
    else
      systemctl enable "${HADASH_SOUND_UNITS[@]}" || return 1
    fi
  fi
  # Root's marker: sound is set up here (the helper keeps the browser's
  # microphone permission for the server's address only while it is).
  install -d -m 0755 /etc/hadash-agent
  install -m 0644 /dev/null /etc/hadash-agent/sound
  # The house camera's unit comes with the camera tools. Sound does not wait
  # on it: a screen works without.
  hadash_ensure_camera "$source" "$user" "$live" \
    || echo "    the house camera was not set up: the screen works without it" >&2
  # The screen's sound as a stream for the house's speakers: the same.
  hadash_ensure_screensound "$source" "$user" "$live" \
    || echo "    the screen sound stream was not set up: the screen works without it" >&2
}

# hadash_ensure_screensound <source-dir> <user> <live: 1|0>
# This screen's sound served to the house's speakers
# (hadash_agent/soundstream.py) as a unit of its own, off until the agent
# switches it on. It needs ffmpeg (the camera's package) and pactl (the sound
# server's); the unit runs the agent's own Python, as the agent's user.
hadash_ensure_screensound() {
  local source="$1" user="$2" live="${3:-1}" python unit
  # A bundle from before it has no unit to install.
  [[ -f "$source/hadash-screensound.service" && -f "$source/hadash-screensound.path" ]] || return 0
  python="${HADASH_AGENT_PYTHON:-}"
  if [[ -z "$python" ]]; then
    python="$(sed -n 's|^ExecStart=\(/[^ ]*/bin/python\) -m hadash_agent .*|\1|p' \
      /etc/systemd/system/hadash-agent.service 2>/dev/null | head -n 1)"
  fi
  [[ "$python" =~ ^/[A-Za-z0-9._/-]+/bin/python$ ]] || return 1
  for unit in hadash-screensound.service hadash-screensound.path; do
    sed -e "s|__AGENT_USER__|$user|g" -e "s|__AGENT_PYTHON__|$python|g" \
        "$source/$unit" > "/etc/systemd/system/$unit.new" || return 1
    chmod 0644 "/etc/systemd/system/$unit.new"
    mv -f "/etc/systemd/system/$unit.new" "/etc/systemd/system/$unit"
  done
  if [[ "$live" == 1 ]]; then
    systemctl daemon-reload
    systemctl enable --now hadash-screensound.path || return 1
  else
    systemctl enable hadash-screensound.path || return 1
  fi
}

# hadash_ensure_camera <source-dir> <user> <live: 1|0>
# The house camera's stream (hadash_agent/camstream.py) as a unit of its own,
# off until the agent switches it on, and ffmpeg for a camera that needs an
# encoder. The unit runs the agent's own Python, as the agent's user.
hadash_ensure_camera() {
  local source="$1" user="$2" live="${3:-1}" python groups="" group unit
  # A bundle from before the house camera has no unit to install.
  [[ -f "$source/hadash-camera.service" && -f "$source/hadash-camera.path" ]] || return 0
  python="${HADASH_AGENT_PYTHON:-}"
  if [[ -z "$python" ]]; then
    python="$(sed -n 's|^ExecStart=\(/[^ ]*/bin/python\) -m hadash_agent .*|\1|p' \
      /etc/systemd/system/hadash-agent.service 2>/dev/null | head -n 1)"
  fi
  [[ "$python" =~ ^/[A-Za-z0-9._/-]+/bin/python$ ]] || return 1
  # A camera that gives H.264 itself streams without it, so a failed
  # download is said and not fatal.
  _hadash_sound_apt "${HADASH_CAMERA_PACKAGES[@]}" \
    || echo "    ffmpeg was not installed: only a camera that gives H.264 itself can stream" >&2
  # video: the camera. render: the graphics chip's encoder. Only the groups
  # this system has: a unit naming a missing one does not start.
  for group in video render; do
    if getent group "$group" >/dev/null; then
      usermod -aG "$group" "$user"
      groups="$groups $group"
    fi
  done
  for unit in hadash-camera.service hadash-camera.path; do
    sed -e "s|__AGENT_USER__|$user|g" -e "s|__AGENT_PYTHON__|$python|g" \
        -e "s|^SupplementaryGroups=.*|SupplementaryGroups=${groups# }|" \
        "$source/$unit" > "/etc/systemd/system/$unit.new" || return 1
    chmod 0644 "/etc/systemd/system/$unit.new"
    mv -f "/etc/systemd/system/$unit.new" "/etc/systemd/system/$unit"
  done
  if [[ "$live" == 1 ]]; then
    systemctl daemon-reload
    systemctl enable --now hadash-camera.path || return 1
  else
    systemctl enable hadash-camera.path || return 1
  fi
}

# hadash_voice_dirs <user> [root]
# The satellite's tree is root's and read-only to the user it runs as, except
# where it keeps what Home Assistant sends it: wakewords/downloaded (it stops
# at every start when it cannot write there) and wakewords/custom. Those two
# belong to that user. Run at every setup and after an update, so an install
# from before (0.7.0 to 0.7.2 left them root's) puts itself right.
#
# Only a directory that is still root's is handed over, with what root put in
# it: once it is the user's, what is in it is the user's to arrange and root
# does not walk it again.
hadash_voice_dirs() {
  local user="$1" root="${2:-$HADASH_VOICE_ROOT}" dir owner
  [[ -d "$root/lva/wakewords" ]] || return 0
  for dir in "$root/lva/wakewords/downloaded" "$root/lva/wakewords/custom"; do
    [[ -L "$dir" ]] && return 1
    if [[ ! -e "$dir" ]]; then install -d -m 0755 "$dir" || return 1; fi
    [[ -d "$dir" ]] || return 1
    owner="$(stat -c %U "$dir")" || return 1
    [[ "$owner" == "$user" ]] && continue
    [[ "$owner" == root ]] || return 1
    install -d -m 0755 "$dir/microwakeword" "$dir/openwakeword" || return 1
    chown -hR "$user:" "$dir" || return 1
  done
}

# hadash_voice_no_actions [root] [live: 1|0]
# The satellite asks Home Assistant for nothing (#258). linux-voice-assistant
# 2.1.1 sends one Home Assistant action, `timer_list.get_timers`, each time
# Home Assistant connects (satellite.py, where it answers
# SubscribeHomeassistantServicesRequest), and has no argument to leave it out.
# Home Assistant refuses a device's actions until the owner allows them on the
# device's ESPHome entry, and shows a repair each time it refuses. That one
# call is taken out of the pinned source here: timers still come as the timer
# events Home Assistant sends by itself, and the satellite keeps its own list.
#
# Run at every setup and after an update, so a satellite installed before
# gets it too; `live` 1 starts a running satellite again when its source
# changed. Nothing to do where no satellite is; an error where the source is
# not the one this knows (a new pin must look at this again).
hadash_voice_no_actions() {
  local root="${1:-$HADASH_VOICE_ROOT}" live="${2:-0}" file new
  local ask='            self._request_timer_list()'
  local quiet='            pass  # Homeframe: no Home Assistant action here (#258)'
  [[ -e "$root/lva" ]] || return 0
  file="$root/lva/linux_voice_assistant/satellite.py"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  if grep -qxF -- "$ask" "$file"; then
    new="$(mktemp "$file.XXXXXX")" || return 1
    if ! ASK="$ask" QUIET="$quiet" awk '$0 == ENVIRON["ASK"] { print ENVIRON["QUIET"]; next } { print }' \
        "$file" > "$new" || ! chmod 0644 "$new" || ! mv -f "$new" "$file"; then
      rm -f "$new"; return 1
    fi
    echo "    the voice satellite no longer asks Home Assistant for its timer list"
    [[ "$live" == 1 ]] && systemctl try-restart hadash-voice.service
  fi
  grep -qxF -- "$quiet" "$file" || return 1
  # The other change to the pinned source, run wherever this one is.
  hadash_voice_realtime_handoff "$root" "$live"
}

# hadash_voice_realtime_handoff [root] [live: 1|0]
# Realtime voice (#241, docs/REALTIME-VOICE.md): while the agent keeps
# /run/hadash/voice-realtime (the server turned realtime voice on for this
# screen), a wake word starts no Home Assistant pipeline: the satellite says
# it heard it and goes back to listening for it, and the page holds the
# conversation with the server. linux-voice-assistant has no argument or
# command for that, so three lines go into its `wakeup`, after it tells the
# peripherals. Without the file it is the satellite as it was. The agent
# keeps the file only where these lines are (voice.py `hands_over`).
# Run with hadash_voice_no_actions, at every setup and after an update.
hadash_voice_realtime_handoff() {
  local root="${1:-$HADASH_VOICE_ROOT}" live="${2:-0}" file new
  local heard='        self._emit(LVAEvent.WAKE_WORD_DETECTED, self._detection_event_data(detection))'
  local mark='        if __import__("os").path.exists("/run/hadash/voice-realtime"):  # Homeframe: realtime voice (#241)'
  [[ -e "$root/lva" ]] || return 0
  file="$root/lva/linux_voice_assistant/satellite.py"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  grep -qxF -- "$mark" "$file" && return 0
  grep -qxF -- "$heard" "$file" || return 1
  new="$(mktemp "$file.XXXXXX")" || return 1
  if ! HEARD="$heard" MARK="$mark" awk '
      { print }
      $0 == ENVIRON["HEARD"] {
        print ENVIRON["MARK"]
        print "            self._pipeline_active = False"
        print "            self._emit(LVAEvent.IDLE)"
        print "            return"
      }' "$file" > "$new" || ! chmod 0644 "$new" || ! mv -f "$new" "$file"; then
    rm -f "$new"; return 1
  fi
  echo "    the voice satellite can hand its wake word to realtime voice"
  [[ "$live" == 1 ]] && systemctl try-restart hadash-voice.service
  grep -qxF -- "$mark" "$file"
}

# hadash_ensure_voice <source-dir> <user> <live: 1|0>
# The satellite, pinned: its Python packages by hash from the lock file, its
# source by the archive's hash. Root's, read-only to the user that runs it.
hadash_ensure_voice() {
  local source="$1" user="$2" live="${3:-1}" root="$HADASH_VOICE_ROOT" work word keep unit
  case "$(uname -m)" in
    x86_64|aarch64) ;;
    *) echo "    the voice satellite needs a 64-bit system (this is $(uname -m))" >&2; return 3 ;;
  esac
  _hadash_sound_apt python3-venv libmpv2 ca-certificates curl || return 1
  install -d -m 0755 "$root"
  if [[ "$(cat "$root/VERSION" 2>/dev/null)" != "$HADASH_VOICE_COMMIT" ]]; then
    work="$(mktemp -d)" || return 1
    echo "    linux-voice-assistant $HADASH_VOICE_VERSION"
    if ! curl -fsSL --max-time 600 -o "$work/lva.tar.gz" "$HADASH_VOICE_URL"; then
      echo "    could not download the voice satellite" >&2; rm -rf "$work"; return 4
    fi
    if ! echo "$HADASH_VOICE_SHA256  $work/lva.tar.gz" | sha256sum -c --status; then
      echo "    the voice satellite's download is not the pinned one; not installed" >&2
      rm -rf "$work"; return 5
    fi
    rm -rf "$root/venv.new" "$root/lva.new"
    python3 -m venv "$root/venv.new" || { rm -rf "$work"; return 1; }
    if ! "$root/venv.new/bin/pip" install --quiet --disable-pip-version-check --no-cache-dir \
        --require-hashes --only-binary :all: -r "$source/voice-requirements.txt"; then
      echo "    could not install the voice satellite's packages" >&2
      rm -rf "$work" "$root/venv.new"; return 6
    fi
    install -d -m 0755 "$root/lva.new"
    tar -xzf "$work/lva.tar.gz" -C "$root/lva.new" --strip-components=1 --no-same-owner \
      --wildcards '*/linux_voice_assistant/*' '*/wakewords/*' '*/sounds/*' '*/LICENSE.md' \
      || { rm -rf "$work" "$root/venv.new" "$root/lva.new"; return 1; }
    rm -rf "$work"
    # Only the models whose licence is known and allows it.
    find "$root/lva.new/wakewords" -type f \( -name '*.tflite' -o -name '*.json' \) | while read -r word; do
      keep=0
      for unit in "${HADASH_VOICE_WORDS[@]}"; do
        [[ "$word" == */internal/microwakeword/"$unit".tflite || "$word" == */internal/microwakeword/"$unit".json ]] && keep=1
      done
      [[ "$keep" == 1 ]] || rm -f "$word"
    done
    chmod -R go+rX,go-w "$root/lva.new" "$root/venv.new"
    rm -rf "$root/venv" "$root/lva"
    mv "$root/venv.new" "$root/venv" && mv "$root/lva.new" "$root/lva" || return 1
    # The venv was made under another name: its scripts' first lines still
    # say so, and only `python -m` is used, which does not read them.
    echo "$HADASH_VOICE_COMMIT" > "$root/VERSION"
  fi
  hadash_voice_dirs "$user" "$root" || return 1
  hadash_voice_no_actions "$root" "$live" || return 1
  for unit in hadash-voice.service hadash-voice.path; do
    _hadash_sound_unit "$source" "$unit" "$user" || return 1
  done
  if [[ "$live" == 1 ]]; then
    systemctl daemon-reload
    systemctl enable --now hadash-voice.path || return 1
  else
    systemctl enable hadash-voice.path || return 1
  fi
}
