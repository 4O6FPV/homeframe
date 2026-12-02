# shellcheck shell=bash
# A Pi that already starts a desktop at boot, made a Homeframe screen only
# (install.sh --replace-desktop USER): the desktop is turned off at boot, never
# removed, and everything changed is copied first so it can be put back
# (install.sh --restore-desktop).
#
# Why not run beside it (--desktop-user)? That keeps somebody's own kiosk: a
# browser Homeframe did not start, at an address Homeframe did not choose, with
# no DevTools port unless its launcher is edited. Fine for a desktop somebody
# uses. A Pi that is only a screen (a photo frame that once ran another
# project's page, say) is better as every other Homeframe screen: Homeframe's
# own kiosk, its own compositor, its own screen power. Sourced by install.sh;
# the tests run it against a scratch root (HADASH_ROOT).
#
# What turns a Pi OS desktop on at boot, each handled:
#   - a display manager (lightdm) logging the user in: disabled;
#   - the console autologin (a getty@tty1 drop-in) and `startx` in the user's
#     login script (~/.bash_profile, ~/.profile): the drop-in moved aside and
#     the startx line commented out;
#   - the boot target (graphical.target): set to multi-user.target, which is
#     where Homeframe's own kiosk belongs.

hadash_desktop_root() { echo "${HADASH_ROOT:-}"; }

# Run systemctl for real, or record it in a scratch root.
hadash_desktop_systemctl() {
  local root
  root="$(hadash_desktop_root)"
  if [[ -n "$root" ]]; then
    echo "systemctl $*" >> "$root/systemctl.log"
    return 0
  fi
  systemctl "$@"
}

hadash_replace_desktop() { # user [stamp]
  local user="$1" stamp="${2:-$(date +%Y%m%dT%H%M%S)}" root home backup f
  root="$(hadash_desktop_root)"
  home="$(getent passwd "$user" 2>/dev/null | cut -d: -f6)"
  [[ -n "$root" ]] && home="$root/home/$user"
  backup="$root/var/backups/hadash-desktop/$stamp"
  install -d -m 0700 "$backup"
  : > "$backup/restore.list"

  # The display manager. Its own state is the record: `is-enabled` answers
  # "enabled" only when it was.
  if [[ -n "$root" ]]; then
    if [[ -f "$root/lightdm.enabled" ]]; then
      echo "lightdm" >> "$backup/restore.list"
      hadash_desktop_systemctl disable lightdm.service
    fi
  elif systemctl is-enabled lightdm.service >/dev/null 2>&1; then
    echo "lightdm" >> "$backup/restore.list"
    systemctl disable lightdm.service >/dev/null 2>&1 || true
    echo "    lightdm: off at boot"
  fi

  # The console autologin drop-ins.
  for f in "$root"/etc/systemd/system/getty@tty1.service.d/*.conf; do
    [[ -f "$f" ]] || continue
    if grep -q -- '--autologin' "$f"; then
      install -d -m 0700 "$backup/getty"
      mv "$f" "$backup/getty/"
      echo "getty $(basename "$f")" >> "$backup/restore.list"
      echo "    console autologin: moved aside"
    fi
  done

  # `startx` in the user's login scripts: copied, then commented out.
  for f in "$home/.bash_profile" "$home/.profile"; do
    [[ -f "$f" ]] || continue
    if grep -qE '^[^#]*startx' "$f"; then
      install -d -m 0700 "$backup/home"
      cp -p "$f" "$backup/home/"
      sed -i -E 's/^([^#]*startx.*)$/# hadash (restore: install.sh --restore-desktop): \1/' "$f"
      echo "login $(basename "$f")" >> "$backup/restore.list"
      echo "    $(basename "$f"): startx commented out"
    fi
  done

  # The boot target, so nothing waits on a graphical session that never comes.
  local target
  if [[ -n "$root" ]]; then
    target="$(cat "$root/default.target" 2>/dev/null || echo graphical.target)"
  else
    target="$(systemctl get-default 2>/dev/null || echo graphical.target)"
  fi
  echo "$target" > "$backup/default.target"
  [[ "$target" == "multi-user.target" ]] || hadash_desktop_systemctl set-default multi-user.target >/dev/null 2>&1
  echo "$user" > "$backup/user"
  ln -sfn "$backup" "$root/var/backups/hadash-desktop/latest"
  echo "    the desktop is kept; the copies are in $backup"
}

hadash_restore_desktop() {
  local root backup user home kind name
  root="$(hadash_desktop_root)"
  backup="$root/var/backups/hadash-desktop/latest"
  if [[ ! -f "$backup/restore.list" ]]; then
    echo "No desktop was turned off by Homeframe on this Pi." >&2
    return 1
  fi
  user="$(cat "$backup/user")"
  home="$(getent passwd "$user" 2>/dev/null | cut -d: -f6)"
  [[ -n "$root" ]] && home="$root/home/$user"
  while read -r kind name; do
    case "$kind" in
      lightdm) hadash_desktop_systemctl enable lightdm.service ;;
      getty)
        install -d -m 0755 "$root/etc/systemd/system/getty@tty1.service.d"
        cp -p "$backup/getty/$name" "$root/etc/systemd/system/getty@tty1.service.d/$name" ;;
      login) cp -p "$backup/home/$name" "$home/$name" ;;
    esac
  done < "$backup/restore.list"
  hadash_desktop_systemctl set-default "$(cat "$backup/default.target")"
  hadash_desktop_systemctl disable hadash-kiosk.service
  echo "The desktop starts at the next boot again; Homeframe's kiosk does not."
}
