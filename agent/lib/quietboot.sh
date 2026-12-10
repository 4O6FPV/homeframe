# shellcheck shell=bash
# A quiet boot with the Homeframe splash on a Raspberry Pi (#249): no kernel
# text, no firmware rainbow, the wordmark until the kiosk has the display, and
# no login prompt on the screen between the two (#255), and the wordmark
# left up while the kiosk takes the display, so no black screen either (#217).
#
# One source for two users. The Pi image's splash stage
# (image/pi/stage-homeframe/02-splash) calls the pieces against the root it
# builds; install.sh on a Raspberry Pi OS that is already running calls
# hadash_quietboot_setup, which can be told no and undone. The theme and the
# kiosk's drop-in are in ../splash; the kernel-line words and the config.txt
# line are below, and nowhere else.
#
# Sourced. The tests run it against a scratch root (HADASH_ROOT): there the
# commands that change a running system (plymouth-set-default-theme,
# update-initramfs, systemctl) are written to <root>/commands.log instead.
#
# Never break a boot:
#   - cmdline.txt is changed only when it is there and is one kernel line
#     (one line of text that names root=); it stays one line, and a word that
#     is already on it is never added again;
#   - the boot files are written whole beside the old ones and moved into
#     place, and their first copies are kept once in /var/backups/hadash-boot;
#   - no Plymouth, or no wordmark: nothing on the boot partition is touched;
#   - undoing takes away only what was added here, word by word, so anything
#     changed on the line since stays;
#   - the login prompt goes from the screen's own console (tty1) only: the
#     other consoles (Ctrl+Alt+F2) and SSH are as they were;
#   - the splash is handed to the kiosk by two drop-ins that cannot stop a
#     start: the kiosk's is written first and taken away last, so the two
#     units never wait for each other, and a kiosk that fails still lets the
#     splash end.

# The kernel line: splash on, boot text and the console cursor off.
HADASH_QUIETBOOT_WORDS="quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0"
# config.txt: no firmware rainbow before the splash.
HADASH_QUIETBOOT_CONFIG_NOTE="# Homeframe: the boot splash replaces the firmware rainbow"
HADASH_QUIETBOOT_CONFIG_LINE="disable_splash=1"
HADASH_QUIETBOOT_DROPIN="05-homeframe-splash.conf"
# The splash's own end (plymouth-quit.service) waits for the kiosk: a drop-in
# of that unit, beside the kiosk's.
HADASH_QUIETBOOT_QUIT_UNIT="plymouth-quit.service"
HADASH_QUIETBOOT_QUIT_DROPIN="10-homeframe-after-kiosk.conf"
HADASH_QUIETBOOT_THEME="homeframe"

_hadash_quietboot_root() { echo "${HADASH_ROOT:-}"; }
_hadash_quietboot_state() { echo "$(_hadash_quietboot_root)/var/backups/hadash-boot"; }
_hadash_quietboot_theme_dir() { echo "$(_hadash_quietboot_root)/usr/share/plymouth/themes/$HADASH_QUIETBOOT_THEME"; }
_hadash_quietboot_choice_file() { echo "$(_hadash_quietboot_root)/etc/hadash-agent/quiet-boot"; }

# Run a command that changes the running system, or record it (scratch root).
_hadash_quietboot_run() {
  local root
  root="$(_hadash_quietboot_root)"
  if [[ -n "$root" ]]; then
    echo "$*" >> "$root/commands.log"
    return 0
  fi
  "$@"
}

# --- the boot files ------------------------------------------------------------

# Where the firmware reads cmdline.txt: /boot/firmware (Raspberry Pi OS
# bookworm and later) or /boot (before). Nothing, and 1, anywhere else: a mini
# PC has neither, and its boot is not this file's to change.
hadash_quietboot_boot_dir() {
  local root dir
  root="$(_hadash_quietboot_root)"
  for dir in "$root/boot/firmware" "$root/boot"; do
    if [[ -f "$dir/cmdline.txt" && ! -L "$dir/cmdline.txt" ]]; then
      echo "$dir"
      return 0
    fi
  done
  return 1
}

# One kernel line: exactly one line with text on it, the first, naming root=.
# (A last line with no newline at its end is still one line.)
hadash_quietboot_cmdline_ok() { # file
  [[ -f "$1" && ! -L "$1" && -s "$1" ]] || return 1
  awk 'NF { n++; if (NR != 1) bad = 1 }
       NR == 1 && $0 !~ /(^|[ \t])root=/ { bad = 1 }
       END { exit (n == 1 && !bad) ? 0 : 1 }' "$1"
}

_hadash_quietboot_line() { # file: the kernel line, no line end
  local line=""
  IFS= read -r line < "$1" || true
  printf '%s' "${line%$'\r'}"
}

# A file's new content, written beside it and moved into place.
_hadash_quietboot_replace() { # file (content on stdin)
  local file="$1" new="$1.hadash-new"
  cat > "$new" || { rm -f "$new"; return 1; }
  if [[ ! -s "$new" ]]; then rm -f "$new"; return 1; fi
  sync "$new" 2>/dev/null || true
  mv -f "$new" "$file" || { rm -f "$new"; return 1; }
}

# Add the words that are missing to the kernel line. Prints the ones it added
# (nothing when all were there). 1, and nothing changed, when the file is not
# one kernel line.
hadash_quietboot_cmdline_add() { # file
  local file="$1" line word have added=() fields
  hadash_quietboot_cmdline_ok "$file" || return 1
  line="$(_hadash_quietboot_line "$file")"
  read -ra fields <<<"$line"
  for word in $HADASH_QUIETBOOT_WORDS; do
    for have in "${fields[@]}"; do
      [[ "$have" == "$word" ]] && continue 2
    done
    line="$line $word"
    added+=("$word")
  done
  [[ ${#added[@]} -gt 0 ]] || return 0
  printf '%s\n' "$line" | _hadash_quietboot_replace "$file" || return 1
  echo "${added[*]}"
}

# Take the given words off the kernel line again (each once, as a whole word).
hadash_quietboot_cmdline_remove() { # file word...
  local file="$1" line word have fields kept=() gone
  shift
  hadash_quietboot_cmdline_ok "$file" || return 1
  line="$(_hadash_quietboot_line "$file")"
  read -ra fields <<<"$line"
  for have in "${fields[@]}"; do
    gone=0
    for word in "$@"; do
      [[ "$have" == "$word" ]] && gone=1
    done
    [[ "$gone" -eq 1 ]] || kept+=("$have")
  done
  [[ ${#kept[@]} -lt ${#fields[@]} ]] || return 0
  # Never a line without its root= (it had one: cmdline_ok).
  [[ " ${kept[*]}" == *" root="* ]] || return 1
  printf '%s\n' "${kept[*]}" | _hadash_quietboot_replace "$file"
}

# config.txt: the firmware's rainbow off. 0 when the lines were added, 1 when
# they were there already (or there is no such file).
hadash_quietboot_config_add() { # file
  local file="$1"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  if grep -q "^${HADASH_QUIETBOOT_CONFIG_LINE}\$" "$file"; then return 1; fi
  {
    cat "$file"
    printf '\n[all]\n%s\n%s\n' "$HADASH_QUIETBOOT_CONFIG_NOTE" "$HADASH_QUIETBOOT_CONFIG_LINE"
  } | _hadash_quietboot_replace "$file"
}

# ...and the same lines taken out again: the note and the setting under it,
# and the "[all]" and the empty line they were added with when the two are
# still the end of the file (a line added under them since relies on that
# "[all]", so then it stays). Anything else in the file stays as it is.
hadash_quietboot_config_remove() { # file
  local file="$1"
  [[ -f "$file" && ! -L "$file" ]] || return 1
  grep -qxF -- "$HADASH_QUIETBOOT_CONFIG_NOTE" "$file" || return 0
  awk -v note="$HADASH_QUIETBOOT_CONFIG_NOTE" -v line="$HADASH_QUIETBOOT_CONFIG_LINE" '
    { text[NR] = $0 }
    END {
      for (i = 1; i <= NR; i++) {
        if (text[i] == note && text[i + 1] == line) {
          skip[i] = skip[i + 1] = 1
          if (i + 1 == NR && i > 1 && text[i - 1] == "[all]") {
            skip[i - 1] = 1
            if (i > 2 && text[i - 2] == "") skip[i - 2] = 1
          }
        }
      }
      for (i = 1; i <= NR; i++) if (!(i in skip)) print text[i]
    }' "$file" | _hadash_quietboot_replace "$file"
}

# --- the splash ----------------------------------------------------------------

# Plymouth with its "script" module, which the theme is written for.
hadash_quietboot_has_plymouth() {
  local root
  root="$(_hadash_quietboot_root)"
  [[ -x "$root/usr/sbin/plymouth-set-default-theme" ]] || return 1
  compgen -G "$root/usr/lib/*/plymouth/script.so" >/dev/null
}

# The theme's two text files, from the agent's source (../splash).
hadash_quietboot_install_theme() { # source-dir
  local theme
  theme="$(_hadash_quietboot_theme_dir)"
  install -d -m 0755 "$theme" || return 1
  install -m 0644 "$1/splash/homeframe.plymouth" "$1/splash/homeframe.script" "$theme/"
}

# The wordmark, drawn on the machine itself (Pillow and a font from the
# package archive; no outside artwork). Where those are not installed they are
# installed for the drawing and removed again, with whatever came with them.
# Runs against the system it is called on: the image build calls it inside
# its chroot.
hadash_quietboot_render_wordmark() { # render-wordmark.py out.png
  local script="$1" out="$2" new="${2%.png}.new.png" before="" added="" rc=0
  if ! python3 "$script" --check >/dev/null 2>&1; then
    before="$(dpkg-query -W -f '${Package}\n' 2>/dev/null | sort)"
    apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends \
      python3-pil fonts-dejavu-core >/dev/null || rc=1
  fi
  if [[ "$rc" -eq 0 ]]; then
    python3 "$script" "$new" && [[ -s "$new" ]] && mv -f "$new" "$out" || rc=1
  fi
  rm -f "$new"
  if [[ -n "$before" ]]; then
    added="$(comm -13 <(echo "$before") <(dpkg-query -W -f '${Package}\n' 2>/dev/null | sort))"
    # shellcheck disable=SC2086  # one package a word
    [[ -z "$added" ]] || apt-get purge -y $added >/dev/null || true
  fi
  return "$rc"
}

# The theme Plymouth is set to (plymouthd.conf), or nothing.
hadash_quietboot_current_theme() {
  local conf
  conf="$(_hadash_quietboot_root)/etc/plymouth/plymouthd.conf"
  [[ -f "$conf" ]] || return 0
  sed -n -E 's/^[[:space:]]*Theme[[:space:]]*=[[:space:]]*([A-Za-z0-9._-]+)[[:space:]]*$/\1/p' "$conf" | tail -n 1
}

# The splash is also in the initramfs only where that was asked for
# (FRAMEBUFFER=y); only then is it built again, so the early splash is the
# same one. Raspberry Pi OS does not ask by default.
_hadash_quietboot_initramfs() {
  local root
  root="$(_hadash_quietboot_root)"
  grep -qsE '^[[:space:]]*FRAMEBUFFER=y' "$root/etc/initramfs-tools/initramfs.conf" \
    "$root"/etc/initramfs-tools/conf.d/* 2>/dev/null || return 0
  [[ -n "$root" ]] || command -v update-initramfs >/dev/null 2>&1 || return 0
  _hadash_quietboot_run update-initramfs -u >/dev/null 2>&1 \
    || echo "    boot: the early splash was not rebuilt (update-initramfs failed); the later one is right"
}

_hadash_quietboot_set_theme() { # name, or "" for the system's own default
  if [[ -n "$1" ]]; then
    _hadash_quietboot_run /usr/sbin/plymouth-set-default-theme "$1" >/dev/null 2>&1
  else
    _hadash_quietboot_run /usr/sbin/plymouth-set-default-theme -r >/dev/null 2>&1
  fi
}

# --- the console ---------------------------------------------------------------

# The screen's own console (tty1) asks nobody to log in (#255). When the
# splash quits, the kiosk's compositor has not drawn yet; the console shows
# for a moment, and with a getty on it that moment is a login prompt. Masked,
# not disabled: systemd's presets (a first boot) and a package's postinst
# enable units again, and neither touches a mask. Without a getty the console
# is black: the kernel line above took its text and its cursor.
#
# A way in stays: logind starts a getty on any other console the moment it is
# switched to (Ctrl+Alt+F2, with the kiosk running or not), and SSH is not
# touched. A broken kiosk shows a black screen, not a prompt.
#
# 0 when the mask was made here; 1 when something is already at that name (a
# mask or a unit of the owner's): it is theirs, and is left.
_hadash_quietboot_getty() { echo "$(_hadash_quietboot_root)/etc/systemd/system/getty@tty1.service"; }

hadash_quietboot_console_off() {
  local unit
  unit="$(_hadash_quietboot_getty)"
  if [[ -e "$unit" || -L "$unit" ]]; then return 1; fi
  install -d -m 0755 "${unit%/*}" && ln -s /dev/null "$unit"
}

# ...and the prompt back: only a mask is taken away, never a unit file.
hadash_quietboot_console_on() {
  local unit
  unit="$(_hadash_quietboot_getty)"
  [[ -L "$unit" && "$(readlink "$unit")" == /dev/null ]] || return 0
  rm -f "$unit"
}

# masked, or shown.
hadash_quietboot_console_state() {
  local unit
  unit="$(_hadash_quietboot_getty)"
  if [[ -L "$unit" && "$(readlink "$unit")" == /dev/null ]]; then echo masked; else echo shown; fi
}

# --- the splash handed to the kiosk --------------------------------------------

# The wordmark stays on the screen until the kiosk's compositor draws over it
# (#217). Before, the splash ended first and the kiosk started after it: the
# screen was black from one to the other (the kiosk's guard listens to the
# touchscreen for a second or more before the compositor starts). Now the
# kiosk's drop-in tells the splash to let go of the display with its picture
# left up, and ends it once the compositor has it; the splash's own unit is
# ordered after the kiosk so it cannot end it sooner. A mini PC's image does
# the same (image/pc/live/files).
#
# The order of the two writes matters: the kiosk's old drop-in started the
# kiosk after the splash's end, and the new drop-in of that unit starts the
# end after the kiosk. Both at once would be two units waiting for each
# other, and systemd would drop one of them from the boot. So the kiosk's is
# replaced first, and on the way back the other is taken away first.
_hadash_quietboot_units() { echo "$(_hadash_quietboot_root)/etc/systemd/system"; }
_hadash_quietboot_quit_dropin() {
  echo "$(_hadash_quietboot_units)/$HADASH_QUIETBOOT_QUIT_UNIT.d/$HADASH_QUIETBOOT_QUIT_DROPIN"
}

# Both drop-ins, from the agent's source (../splash). 0 when the second one
# was not there before (it is this run's to note), 1 when it was, 2 when
# either could not be written (then the second is not there: the kiosk's
# alone is a whole, working set).
hadash_quietboot_handoff_on() { # source-dir
  local src="$1" kiosk quit new=1
  kiosk="$(_hadash_quietboot_units)/hadash-kiosk.service.d"
  quit="$(_hadash_quietboot_quit_dropin)"
  install -d -m 0755 "$kiosk" || return 2
  install -m 0644 "$src/splash/$HADASH_QUIETBOOT_DROPIN" "$kiosk/$HADASH_QUIETBOOT_DROPIN" || return 2
  [[ -e "$quit" || -L "$quit" ]] || new=0
  if ! install -d -m 0755 "${quit%/*}" \
     || ! install -m 0644 "$src/splash/$HADASH_QUIETBOOT_QUIT_DROPIN" "$quit"; then
    rm -f "$quit"
    return 2
  fi
  return "$new"
}

# ...and the splash's end no longer waits for the kiosk (the directory goes
# with it when nothing else is in it).
hadash_quietboot_handoff_off() {
  local quit
  quit="$(_hadash_quietboot_quit_dropin)"
  rm -f "$quit"
  rmdir "${quit%/*}" 2>/dev/null || true
}

# held (the wordmark stays until the kiosk has the display) or ended-first.
hadash_quietboot_handoff_state() {
  if [[ -f "$(_hadash_quietboot_quit_dropin)" ]]; then echo held; else echo ended-first; fi
}

# --- the choice ----------------------------------------------------------------

# on or off: what this run was told (--quiet-boot / --no-quiet-boot), else
# HADASH_QUIET_BOOT, else what an earlier run was told, else on. Over-the-air
# updates never look: what is on the Pi stays as it was chosen.
hadash_quietboot_choice() { # flag: on, off or ""
  local flag="${1:-}" kept
  case "$flag" in on|off) echo "$flag"; return 0 ;; esac
  case "${HADASH_QUIET_BOOT:-}" in
    0|no|off|false) echo off; return 0 ;;
    1|yes|on|true) echo on; return 0 ;;
  esac
  kept="$(cat "$(_hadash_quietboot_choice_file)" 2>/dev/null || true)"
  if [[ "$kept" == off ]]; then echo off; else echo on; fi
}

_hadash_quietboot_remember() { # on|off
  local file
  file="$(_hadash_quietboot_choice_file)"
  install -d -m 0755 "$(dirname "$file")" && echo "$1" > "$file"
}

# --- on a running Pi: install.sh -----------------------------------------------

# What the last hadash_quietboot_setup did, for install.sh's closing words:
#   applied   quiet boot and splash are set, from the next restart
#   off       told no: nothing set, and anything set before is undone
#   not-a-pi  no cmdline.txt here: nothing to do
#   skipped   could not be done safely; said why; nothing on the boot
#             partition was changed
HADASH_QUIETBOOT_RESULT=""

hadash_quietboot_setup() { # source-dir choice
  local src="$1" choice="$2" root state boot cmdline config theme added previous dropins rc
  root="$(_hadash_quietboot_root)"
  state="$(_hadash_quietboot_state)"
  HADASH_QUIETBOOT_RESULT=skipped

  if [[ "$choice" == off ]]; then
    _hadash_quietboot_remember off
    hadash_quietboot_restore
    HADASH_QUIETBOOT_RESULT=off
    echo "    boot: left as it is, with its text (told no; remembered for the next install)"
    return 0
  fi

  if ! boot="$(hadash_quietboot_boot_dir)"; then
    HADASH_QUIETBOOT_RESULT=not-a-pi
    return 0
  fi
  cmdline="$boot/cmdline.txt"
  config="$boot/config.txt"
  if ! hadash_quietboot_cmdline_ok "$cmdline"; then
    echo "    boot: $cmdline is not one kernel line, so it is left alone: boot text stays"
    return 0
  fi

  # The splash first: nothing on the boot partition changes without one.
  if ! hadash_quietboot_has_plymouth && [[ -z "$root" ]]; then
    apt-get -o Acquire::ForceIPv4=true install -y --no-upgrade --no-install-recommends plymouth \
      >/dev/null 2>&1 || true
  fi
  if ! hadash_quietboot_has_plymouth; then
    echo "    boot: no splash: Plymouth is not installed and could not be (no network?)."
    echo "          Boot text stays as it is. Run the install again to try once more."
    return 0
  fi
  theme="$(_hadash_quietboot_theme_dir)"
  if [[ ! -d "$theme" ]]; then
    install -d -m 0700 "$state" && : > "$state/added-theme"
  fi
  if ! hadash_quietboot_install_theme "$src"; then
    echo "    boot: no splash: its theme could not be written. Boot text stays as it is."
    return 0
  fi
  if [[ ! -s "$theme/wordmark.png" ]] \
     && ! hadash_quietboot_render_wordmark "$src/splash/render-wordmark.py" "$theme/wordmark.png"; then
    echo "    boot: no splash: its picture could not be drawn (python3-pil and fonts-dejavu-core"
    echo "          are needed, from the network). Boot text stays as it is. Run the install"
    echo "          again to try once more."
    return 0
  fi

  install -d -m 0700 "$state" || return 0
  previous="$(hadash_quietboot_current_theme)"
  if [[ "$previous" != "$HADASH_QUIETBOOT_THEME" ]]; then
    [[ -f "$state/theme" ]] || echo "$previous" > "$state/theme"
    if ! _hadash_quietboot_set_theme "$HADASH_QUIETBOOT_THEME"; then
      echo "    boot: no splash: Plymouth did not take the theme. Boot text stays as it is."
      return 0
    fi
    _hadash_quietboot_initramfs
  fi

  # The boot files: first copies kept once, then the words and the line.
  [[ -f "$state/cmdline.txt" ]] || cp -p "$cmdline" "$state/cmdline.txt" || return 0
  if [[ -f "$config" && ! -f "$state/config.txt" ]]; then
    cp -p "$config" "$state/config.txt" || return 0
  fi
  if ! added="$(hadash_quietboot_cmdline_add "$cmdline")"; then
    echo "    boot: $cmdline could not be written: boot text stays"
    return 0
  fi
  if [[ -n "$added" ]]; then
    # shellcheck disable=SC2086  # one word a line
    printf '%s\n' $added >> "$state/added-words"
  fi
  if hadash_quietboot_config_add "$config"; then
    : > "$state/added-config"
  fi

  # The kiosk takes the display from the splash with the wordmark still up.
  dropins="$root/etc/systemd/system/hadash-kiosk.service.d"
  if [[ ! -f "$dropins/$HADASH_QUIETBOOT_DROPIN" ]]; then
    : > "$state/added-dropin"
  fi
  rc=0
  hadash_quietboot_handoff_on "$src" || rc=$?
  case "$rc" in
    0) : > "$state/added-quit-order" ;;
    2) echo "    boot: the splash's hand-over to the kiosk could not be written whole; the screen"
       echo "          may be black for a moment between the two" ;;
  esac
  # ...and in between, the console asks nobody to log in.
  if hadash_quietboot_console_off; then
    : > "$state/added-getty-mask"
  fi
  _hadash_quietboot_run systemctl daemon-reload >/dev/null 2>&1 || true

  _hadash_quietboot_remember on
  HADASH_QUIETBOOT_RESULT=applied
  echo "    boot: the Homeframe splash and no boot text, from the next restart"
  echo "          (first copies of cmdline.txt and config.txt: ${state#"$root"})"
  return 0
}

# Put back what hadash_quietboot_setup changed, and only that: the words it
# added, its config.txt lines, its drop-ins (the kiosk's, and the one that
# makes the splash's end wait for the kiosk), its mask of the console's login
# prompt, its theme. The first copies stay
# where they are. Nothing to undo is not an error. The choice is not touched.
hadash_quietboot_restore() {
  local root state boot words=() word previous did=0
  root="$(_hadash_quietboot_root)"
  state="$(_hadash_quietboot_state)"
  [[ -d "$state" ]] || return 0
  boot="$(hadash_quietboot_boot_dir)" || boot=""

  if [[ -s "$state/added-words" ]]; then
    while read -r word; do
      [[ -n "$word" ]] && words+=("$word")
    done < "$state/added-words"
    if [[ -n "$boot" ]] && hadash_quietboot_cmdline_remove "$boot/cmdline.txt" "${words[@]}"; then
      rm -f "$state/added-words"
      did=1
    else
      echo "    boot: cmdline.txt was not changed back (it is not one kernel line now);" >&2
      echo "          its first copy is ${state#"$root"}/cmdline.txt" >&2
    fi
  fi
  if [[ -f "$state/added-config" ]]; then
    if [[ -n "$boot" ]] && hadash_quietboot_config_remove "$boot/config.txt"; then
      rm -f "$state/added-config"
      did=1
    fi
  fi
  # The splash's end stops waiting for the kiosk before the kiosk's drop-in
  # goes (the order: "the splash handed to the kiosk", above).
  if [[ -f "$state/added-quit-order" ]]; then
    hadash_quietboot_handoff_off
    rm -f "$state/added-quit-order"
    _hadash_quietboot_run systemctl daemon-reload >/dev/null 2>&1 || true
    did=1
  fi
  if [[ -f "$state/added-dropin" ]]; then
    rm -f "$root/etc/systemd/system/hadash-kiosk.service.d/$HADASH_QUIETBOOT_DROPIN" "$state/added-dropin"
    _hadash_quietboot_run systemctl daemon-reload >/dev/null 2>&1 || true
    did=1
  fi
  if [[ -f "$state/added-getty-mask" ]]; then
    hadash_quietboot_console_on
    rm -f "$state/added-getty-mask"
    _hadash_quietboot_run systemctl daemon-reload >/dev/null 2>&1 || true
    did=1
  fi
  if [[ -f "$state/theme" ]]; then
    previous="$(cat "$state/theme")"
    [[ "$previous" =~ ^[A-Za-z0-9._-]+$ && -d "$root/usr/share/plymouth/themes/$previous" ]] || previous=""
    _hadash_quietboot_set_theme "$previous" || true
    rm -f "$state/theme"
    _hadash_quietboot_initramfs
    did=1
  fi
  if [[ -f "$state/added-theme" ]]; then
    rm -rf "$(_hadash_quietboot_theme_dir)" "$state/added-theme"
    did=1
  fi
  if [[ "$did" -eq 1 ]]; then
    echo "    boot: as it was before Homeframe, from the next restart"
  fi
  return 0
}

# `sudo hadash-quiet-boot on|off|status` on the Pi (install.sh writes the
# command; the splash's files are kept beside this one for "on").
hadash_quietboot_command() { # lib-dir on|off|status
  local lib="$1"
  case "${2:-status}" in
    on)
      hadash_quietboot_setup "$lib" on
      [[ "$HADASH_QUIETBOOT_RESULT" == applied ]] || return 1
      echo "Restart to see it: sudo reboot" ;;
    off)
      hadash_quietboot_setup "$lib" off
      echo "Restart to see it: sudo reboot" ;;
    status)
      local boot
      echo "choice: $(hadash_quietboot_choice "")"
      if boot="$(hadash_quietboot_boot_dir)"; then
        echo "kernel line: $(_hadash_quietboot_line "$boot/cmdline.txt")"
      fi
      echo "splash theme: $(hadash_quietboot_current_theme)"
      case "$(hadash_quietboot_handoff_state)" in
        held) echo "splash: stays on the screen until the kiosk has the display" ;;
        *) echo "splash: ends before the kiosk starts" ;;
      esac
      case "$(hadash_quietboot_console_state)" in
        masked) echo "login prompt on the screen: off (other consoles: Ctrl+Alt+F2)" ;;
        *) echo "login prompt on the screen: on" ;;
      esac ;;
    *)
      echo "usage: hadash-quiet-boot on|off|status" >&2
      return 2 ;;
  esac
}
