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
#   - a display manager (lightdm, greetd, gdm, sddm) logging the user in:
#     disabled;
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

  # The display manager (lightdm on Raspberry Pi OS; greetd, gdm and sddm
  # elsewhere). Its own state is the record: only one that was enabled is
  # turned off, and only that one is turned back on.
  local dm
  while read -r dm; do
    [[ -n "$dm" ]] || continue
    echo "dm $dm" >> "$backup/restore.list"
    if [[ -n "$root" ]]; then
      hadash_desktop_systemctl disable "$dm.service"
    else
      systemctl disable "$dm.service" >/dev/null 2>&1 || true
    fi
    echo "    $dm: off at boot"
  done < <(hadash_display_managers)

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
      # "lightdm" alone is the record an older install wrote.
      lightdm) hadash_desktop_systemctl enable lightdm.service ;;
      dm) [[ "$name" =~ ^[a-z0-9]+$ ]] && hadash_desktop_systemctl enable "$name.service" ;;
      getty)
        install -d -m 0755 "$root/etc/systemd/system/getty@tty1.service.d"
        cp -p "$backup/getty/$name" "$root/etc/systemd/system/getty@tty1.service.d/$name" ;;
      login) cp -p "$backup/home/$name" "$home/$name" ;;
    esac
  done < "$backup/restore.list"
  hadash_desktop_systemctl set-default "$(cat "$backup/default.target")"
  hadash_desktop_systemctl disable hadash-kiosk.service
  echo "The desktop starts at the next boot again; Homeframe's kiosk does not."
  # And the boot is as it was: the words install.sh put on the kernel line,
  # its config.txt line and its splash go with the kiosk (lib/quietboot.sh,
  # installed beside this file; #249). Nothing set, nothing done.
  local quiet="${BASH_SOURCE[0]%/*}/quietboot.sh"
  if ! declare -F hadash_quietboot_restore >/dev/null && [[ -f "$quiet" ]]; then
    # shellcheck source=quietboot.sh
    . "$quiet"
  fi
  if declare -F hadash_quietboot_restore >/dev/null; then
    hadash_quietboot_restore || true
  fi
}

# --- what is here already ------------------------------------------------------
#
# Read before install.sh changes anything (#189). The one line pasted on a Pi
# that runs the Raspberry Pi OS desktop used to install Homeframe's own kiosk
# beside the desktop: both start at boot, the desktop's session owns the
# screen and the touch input, and the kiosk runs where nobody can see it. The
# install said it worked and the screen showed a text cursor.
#
# A scratch root (HADASH_ROOT) stands in for the machine in the tests:
#   <root>/<name>.enabled     a display manager enabled at boot
#   <root>/default.target     the boot target
#   <root>/etc/passwd, <root>/home/<user>, <root>/etc/lightdm/..., and so on

HADASH_DISPLAY_MANAGERS="lightdm greetd gdm gdm3 sddm"

# The display managers enabled at boot, one name a line.
hadash_display_managers() {
  local root dm state alias
  root="$(hadash_desktop_root)"
  {
    for dm in $HADASH_DISPLAY_MANAGERS; do
      if [[ -n "$root" ]]; then
        if [[ -f "$root/$dm.enabled" ]]; then echo "$dm"; fi
        continue
      fi
      # Not the exit status: `static` and `masked` units answer 0 or 1 in ways
      # that do not mean "starts at boot".
      state="$(systemctl is-enabled "$dm.service" 2>/dev/null || true)"
      case "$state" in
        enabled|enabled-runtime|indirect|alias) echo "$dm" ;;
      esac
    done
    # Debian names the chosen one with this link, whatever it is called.
    if [[ -z "$root" && -L /etc/systemd/system/display-manager.service ]]; then
      alias="$(basename "$(readlink -f /etc/systemd/system/display-manager.service 2>/dev/null)" .service)"
      for dm in $HADASH_DISPLAY_MANAGERS; do
        if [[ "$alias" == "$dm" ]]; then echo "$dm"; fi
      done
    fi
  } | sort -u
}

# Whether a display manager is running right now (in a scratch root:
# <root>/<name>.active). Turning it off at boot does not stop it: its session
# keeps the display and the touch input until this Pi restarts.
hadash_desktop_running() {
  local root dm
  root="$(hadash_desktop_root)"
  for dm in $HADASH_DISPLAY_MANAGERS; do
    if [[ -n "$root" ]]; then
      [[ -e "$root/$dm.active" ]] && return 0
    elif systemctl is-active --quiet "$dm.service" 2>/dev/null; then
      return 0
    fi
  done
  return 1
}

hadash_default_target() {
  local root
  root="$(hadash_desktop_root)"
  if [[ -n "$root" ]]; then
    cat "$root/default.target" 2>/dev/null || echo multi-user.target
  else
    systemctl get-default 2>/dev/null || echo multi-user.target
  fi
}

# Whether a desktop starts at boot: a display manager is enabled and the boot
# target is the graphical one. Either alone starts nothing: Raspberry Pi OS
# set to boot to the console (raspi-config) keeps lightdm enabled under
# multi-user.target, and a Debian with no desktop still names graphical.target.
hadash_desktop_at_boot() {
  [[ "$(hadash_default_target)" == "graphical.target" ]] || return 1
  [[ -n "$(hadash_display_managers)" ]]
}

hadash_desktop_passwd() {
  local root
  root="$(hadash_desktop_root)"
  if [[ -n "$root" ]]; then
    cat "$root/etc/passwd" 2>/dev/null || true
  else
    getent passwd 2>/dev/null || cat /etc/passwd
  fi
}

# People's accounts (not system ones), one name a line.
hadash_desktop_people() {
  local name uid shell
  while IFS=: read -r name _ uid _ _ _ shell; do
    [[ "$uid" =~ ^[0-9]+$ ]] || continue
    if (( uid >= 1000 && uid < 65534 )) && [[ "$shell" != */nologin && "$shell" != */false ]]; then
      echo "$name"
    fi
  done < <(hadash_desktop_passwd)
}

# Whose desktop it is: the account the display manager logs in by itself, or
# the only person's account on the machine. Nothing (and 1) when it cannot be
# told: several accounts and no automatic login.
hadash_desktop_user() {
  local root f user="" people
  root="$(hadash_desktop_root)"
  for f in "$root"/etc/lightdm/lightdm.conf "$root"/etc/lightdm/lightdm.conf.d/*.conf; do
    [[ -f "$f" ]] || continue
    user="$(sed -n -E 's/^[[:space:]]*autologin-user[[:space:]]*=[[:space:]]*([^[:space:]#]+).*/\1/p' "$f" | tail -n 1)"
    [[ -n "$user" ]] && break
  done
  if [[ -z "$user" && -f "$root/etc/greetd/config.toml" ]]; then
    user="$(awk '
      /^[[:space:]]*\[/ { inside = ($0 ~ /^[[:space:]]*\[initial_session\]/) }
      inside && /^[[:space:]]*user[[:space:]]*=/ {
        sub(/^[^=]*=[[:space:]]*/, ""); gsub(/["\047[:space:]]/, ""); print; exit
      }' "$root/etc/greetd/config.toml")"
  fi
  if [[ -z "$user" ]]; then
    for f in "$root"/etc/gdm3/daemon.conf "$root"/etc/gdm/custom.conf; do
      [[ -f "$f" ]] || continue
      user="$(sed -n -E 's/^[[:space:]]*AutomaticLogin[[:space:]]*=[[:space:]]*([^[:space:]#]+).*/\1/p' "$f" | tail -n 1)"
      [[ -n "$user" ]] && break
    done
  fi
  if [[ -z "$user" ]]; then
    for f in "$root"/etc/sddm.conf "$root"/etc/sddm.conf.d/*.conf; do
      [[ -f "$f" ]] || continue
      user="$(awk '
        /^[[:space:]]*\[/ { inside = ($0 ~ /^[[:space:]]*\[Autologin\]/) }
        inside && /^[[:space:]]*User[[:space:]]*=/ {
          sub(/^[^=]*=[[:space:]]*/, ""); gsub(/[[:space:]]/, ""); print; exit
        }' "$f")"
      [[ -n "$user" ]] && break
    done
  fi
  people="$(hadash_desktop_people)"
  if [[ -n "$user" ]]; then
    # Only a name that is an account here: a config can name one long gone.
    if grep -qxF -- "$user" <<<"$people"; then echo "$user"; return 0; fi
    user=""
  fi
  if [[ -n "$people" && "$(wc -l <<<"$people")" -eq 1 ]]; then
    echo "$people"
    return 0
  fi
  return 1
}

# Somebody's own kiosk: a browser started from a person's session (a user
# unit, an autostart entry, `startx` in a login script). Each is printed;
# 0 when there is one. Never changed by the installer: a working panel is its
# owner's, and they are told which files to turn off. More homes may be named.
hadash_kiosk_signs() {
  local root found=0 f h name uid home homes=()
  root="$(hadash_desktop_root)"
  while IFS=: read -r name _ uid _ _ home _; do
    [[ "$uid" =~ ^[0-9]+$ ]] || continue
    if (( uid >= 1000 && uid < 65534 )); then
      [[ -n "$root" ]] && home="$root/home/$name"
      if [[ -d "$home" ]]; then homes+=("$home"); fi
    fi
  done < <(hadash_desktop_passwd)
  for h in "$@"; do
    if [[ -n "$h" && -d "$h" ]]; then homes+=("$h"); fi
  done

  for h in "${homes[@]}"; do
    for f in "$h"/.config/systemd/user/*.service; do
      [[ -f "$f" ]] || continue
      if grep -qiE 'chrom|firefox|epiphany|kiosk' "$f"; then
        echo "    competing: $f — user unit"
        found=1
      fi
    done
    for f in "$h"/.config/autostart/*.desktop; do
      [[ -f "$f" ]] || continue
      if grep -qiE '^Exec=.*(chrom|firefox|epiphany|kiosk)' "$f"; then
        echo "    competing: $f — autostart entry"
        found=1
      fi
    done
    for f in "$h"/.xinitrc "$h"/.xsession "$h"/.bash_profile "$h"/.profile; do
      [[ -f "$f" ]] || continue
      if grep -qiE 'chrom|firefox|epiphany|startx' "$f"; then
        echo "    competing: $f — session script"
        found=1
      fi
    done
  done
  for f in "$root"/etc/xdg/autostart/*.desktop; do
    [[ -f "$f" ]] || continue
    if grep -qiE '^Exec=.*(chrom|firefox|epiphany|kiosk)' "$f"; then
      echo "    competing: $f — system-wide autostart entry"
      found=1
    fi
  done
  [[ "$found" -eq 1 ]]
}

# The account an agent already installed here runs as, when that is a
# person's (install.sh --desktop-user): the Pi was set up beside its desktop.
hadash_agent_beside_desktop() {
  local root user
  root="$(hadash_desktop_root)"
  user="$(sed -n 's/^User=//p' "$root/etc/systemd/system/hadash-agent.service" 2>/dev/null | head -n 1)"
  [[ -n "$user" && "$user" != "hadash" ]] || return 1
  echo "$user"
}

# What install.sh does about a desktop that starts at boot, as one line:
#
#   proceed           nothing to decide: no desktop at boot, a flag already
#                     says what to do, or the kiosk is not being turned on
#   replace USER      the pairing line on a stock desktop: take the reversible
#                     --replace-desktop route for USER, and say so
#   stop-beside USER  this Pi was set up beside its desktop; keep that or say
#   stop-kiosk        somebody's own kiosk runs in that desktop: theirs to keep
#   stop-user         a desktop, and no telling whose
#   stop-flags        not pairing: the person picks one of the two flags
#   warn              not pairing, and the kiosk was on before this run: a
#                     reinstall of a set-up screen changes nothing, and says so
#
# pair: 1 for --pair. mode: own or desktop. replace: the --replace-desktop
# user or "". enabling: 1 when this run turns the kiosk on. enabled: 1 when
# the kiosk was on at boot before this run.
hadash_desktop_decide() { # pair mode replace enabling enabled
  local pair="$1" mode="$2" replace="$3" enabling="$4" enabled="$5" user
  if [[ "$mode" == "desktop" || -n "$replace" || "$enabling" -ne 1 ]]; then
    echo proceed
    return 0
  fi
  if ! hadash_desktop_at_boot; then
    echo proceed
    return 0
  fi
  if user="$(hadash_agent_beside_desktop)"; then
    echo "stop-beside $user"
    return 0
  fi
  if [[ "$pair" -ne 1 && "$enabled" -eq 1 ]]; then
    echo warn
    return 0
  fi
  if hadash_kiosk_signs "" >/dev/null; then
    echo stop-kiosk
    return 0
  fi
  if [[ "$pair" -ne 1 ]]; then
    echo stop-flags
    return 0
  fi
  if user="$(hadash_desktop_user)"; then
    echo "replace $user"
  else
    echo stop-user
  fi
}
