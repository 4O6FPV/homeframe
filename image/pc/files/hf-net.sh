#!/bin/sh
# The installer's menu step "homeframe-net" (hf-early.sh adds it), just
# before Debian's network setup (netcfg). Runs in the installer (busybox).
#
# - A network cable with a link: the PC gets its address here (DHCP) and the
#   archive the install downloads from is asked for one small file. Both
#   fine: nothing is asked. No address, or no answer from the internet: a
#   plain message says which, what to check, and "Try again" starts the
#   network step over (the address is given back first). With a Wi-Fi card
#   in the PC the message also offers Wi-Fi; "no address" also offers
#   Debian's own network questions, for a network with fixed addresses
#   (netcfg/disable_autoconfig: straight to them, no second wait for DHCP).
# - No link, a Wi-Fi card: the networks found are listed (with a way to type
#   a hidden one's name), the password is asked (not for an open network),
#   and the PC joins and gets its address here. A wrong password, a network
#   out of reach, no address or no internet each say so and lead back.
# - Either way netcfg is then told the network is done (netcfg/enable=false:
#   it only sets the name), so neither its "Network autoconfiguration
#   failed" nor the mirror step's "Bad archive mirror" is where a home
#   network's trouble ends up.
#   A WPA3-only network is listed and marked; choosing it says that this
#   installer cannot join it and what to do (the installer's wpa_supplicant
#   is built without WPA3). WPA2/WPA3 mixed networks are joined as WPA2.
# - No link and no Wi-Fi card: "Plug in a network cable", and again.
#
# Why not netcfg's own Wi-Fi questions: netcfg finds and sets up Wi-Fi with
# the kernel's old "wireless extensions", which Wi-Fi 7 cards do not answer.
# It then takes the card for a wired one, never asks, and ends at "Network
# autoconfiguration failed" with no Wi-Fi way out (issue 226). This step
# only uses wpa_supplicant (nl80211), through wpa_cli (Debian's, from the
# installer medium's own wpasupplicant package; build.sh puts it in /hf).
#
# netcfg deletes /etc/resolv.conf when it starts, whatever it is told. So
# this file is two menu steps: "homeframe-net" before netcfg (all of the
# above), and "homeframe-resolv" after it (hf-net.sh done), which puts the
# name servers of the Wi-Fi network back.
#
# The password travels in HF_SECRET and stays in the installer's memory
# (the debconf password store and wpa_supplicant); hf-finish.sh writes it
# once, to NetworkManager's root-only keyfile. It is never logged.
# HF_ROOT: a test's fake /sys, /etc and debconf (image/tests); empty here.
R="${HF_ROOT:-}"
RESOLV=$R/tmp/hf-resolv.conf
if [ "${1:-}" = done ]; then
  [ -s "$RESOLV" ] && cp "$RESOLV" "$R/etc/resolv.conf" &&
    logger -t homeframe-net "the network's name servers are back"
  exit 0
fi
. "$R/usr/share/debconf/confmodule"
. "$R/hf/hf-lib.sh"
debconf-loadtemplate homeframe "$R/hf/hf.templates"
db_capb ""
db_settitle debian-installer/homeframe-net/title || true

CTRL=$R/var/run/hf-wpa
CONF=$R/tmp/hf-wpa.conf
PIDF=$R/var/run/hf-wpa.pid
DHCP_PIDF=$R/var/run/hf-udhcpc.pid
LIST=$R/tmp/hf-wifi.list
PROBE=$R/tmp/hf-online
TAB=$(printf '\t')
WIFI=""
WIRED=""

log() { logger -t homeframe-net "$*"; }
# ask QUESTION: shown every time (also the second time round); answer in RET.
ask() {
  log "asking $1"
  db_fset "$1" seen false || true
  db_input critical "$1" || true
  db_go || true
  db_get "$1"
}
# quiet CMD...: a helper that outlives this step must not hold debconf's pipes.
quiet() { "$@" </dev/null >>"$R/tmp/hf-net.log" 2>&1 3>&- 4>&- 5>&- 6>&-; }
wcli() { "$R/hf/wpa_cli" -p "$CTRL" -i "$WIFI" "$@" 2>/dev/null 3>&- 4>&- 5>&- 6>&-; }

is_wifi() { [ -d "$R/sys/class/net/$1/phy80211" ] || [ -d "$R/sys/class/net/$1/wireless" ]; }
ifaces() {  # ifaces wifi|wired: the Ethernet-type interfaces of that kind
  for d in "$R"/sys/class/net/*; do
    i=${d##*/}
    [ "$(cat "$d/type" 2>/dev/null)" = 1 ] || continue
    if is_wifi "$i"; then [ "$1" = wifi ] && echo "$i"; else [ "$1" = wired ] && echo "$i"; fi
  done
}

# wired_link: is a cable plugged in (a link within 8 seconds)? WIRED is
# the card it is in.
wired_link() {
  WIRED=""
  w=$(ifaces wired)
  [ -n "$w" ] || return 1
  for i in $w; do ip link set "$i" up 2>/dev/null; done
  n=0
  while [ "$n" -lt 8 ]; do
    for i in $w; do
      [ "$(cat "$R/sys/class/net/$i/carrier" 2>/dev/null)" = 1 ] && { WIRED=$i; log "link on $i"; return 0; }
    done
    sleep 1; n=$((n + 1))
  done
  return 1
}

# net_release [CARD]: the address goes back: no DHCP client, no address, no
# route and no name servers left from a try that did not work out.
net_release() {
  [ -f "$DHCP_PIDF" ] && kill "$(cat "$DHCP_PIDF")" 2>/dev/null
  rm -f "$DHCP_PIDF"
  [ -n "${1:-}" ] && ip -4 addr flush dev "$1" 2>/dev/null
  return 0
}

# net_address CARD TITLE: an address and a route from the network (DHCP),
# as netcfg asks for them, and its name servers; the client stays to renew
# it. TITLE is the progress bar's line.
net_address() {
  net_release "$1"
  db_progress START 0 2 "$2"
  db_progress STEP 1
  quiet udhcpc -i "$1" -V d-i -T 1 -t 25 -n -p "$DHCP_PIDF"
  r=$?
  db_progress STOP
  [ "$r" = 0 ] && ip -4 route | grep -q '^default ' && [ -s "$R/etc/resolv.conf" ]
}

# net_fetch URL: is the file there within 15 seconds? wget as Debian's own
# mirror check calls it (the installer's wget may have no time limit of its
# own, so the wait is counted here).
net_fetch() {
  rm -f "$PROBE"
  wget -q -O "$PROBE" "$1" </dev/null >>"$R/tmp/hf-net.log" 2>&1 3>&- 4>&- 5>&- 6>&- &
  fetch=$!
  waited=0
  while kill -0 "$fetch" 2>/dev/null; do
    [ "$waited" -ge 15 ] && { kill "$fetch" 2>/dev/null; break; }
    sleep 1; waited=$((waited + 1))
  done
  wait "$fetch" 2>/dev/null
}

# net_online: does the archive the install downloads from answer? Its
# signature file for this release: small, and a sign-in page that answers
# for every address (a hotel's, a guest network's) is not taken for it.
# Three tries: a router that has just given an address may need a moment.
net_online() {
  db_get mirror/http/hostname || RET=""; host=${RET:-deb.debian.org}
  db_get mirror/http/directory || RET=""; dir=${RET:-/debian}
  db_progress START 0 3 homeframe/net_check
  try=0; online=1
  while [ "$try" -lt 3 ]; do
    try=$((try + 1)); db_progress STEP 1
    if net_fetch "http://$host$dir/dists/trixie/Release.gpg" &&
       head -n 1 "$PROBE" 2>/dev/null | grep -q 'BEGIN PGP SIGNATURE'; then
      online=0; break
    fi
    [ "$try" -lt 3 ] && sleep 3
  done
  db_progress STOP
  rm -f "$PROBE"
  if [ "$online" = 0 ]; then log "the archive answers ($host)"; else log "no answer from the archive ($host)"; fi
  return "$online"
}

# net_done: netcfg is told the network is up, so it only sets the PC's
# name. It deletes the name servers on its way: the step after it puts
# them back.
net_done() {
  cp "$R/etc/resolv.conf" "$RESOLV"
  db_set netcfg/enable false || log "netcfg/enable could not be set"
}

# wired_trouble QUESTION [debian]: a cable is in and the network is not
# usable; the message and its ways on. Returns 1 start the network step
# again, 2 use Wi-Fi, 3 Debian's own network questions.
wired_trouble() {
  net_release "$WIRED"
  keys="again"; choices="Try again"
  if [ -n "$(ifaces wifi)" ]; then keys="$keys, wifi"; choices="$choices, Use Wi-Fi instead"; fi
  if [ "${2:-}" = debian ]; then keys="$keys, debian"; choices="$choices, Type the network settings by hand"; fi
  db_subst "$1" KEYS "$keys, off"
  db_subst "$1" CHOICES "$choices, Switch the PC off"
  db_set "$1" again
  ask "$1"
  case "$RET" in
    wifi) return 2 ;;
    debian) return 3 ;;
    off) poweroff -f; exit 1 ;;
  esac
  return 1
}

# wired_setup: 0 the network is up on the cable; else as wired_trouble.
wired_setup() {
  if ! net_address "$WIRED" homeframe/net_address; then
    log "no address from the network on $WIRED"
    wired_trouble homeframe/net_noaddress debian
    return $?
  fi
  if ! net_online; then
    db_subst homeframe/net_offline HOST "$host"
    wired_trouble homeframe/net_offline
    return $?
  fi
  return 0
}

wifi_stop() {
  net_release
  if [ -f "$PIDF" ]; then
    kill "$(cat "$PIDF")" 2>/dev/null
    n=0; while [ -f "$PIDF" ] && [ "$n" -lt 5 ]; do sleep 1; n=$((n + 1)); done
  fi
  rm -f "$PIDF" "$CONF"
  [ -n "$WIFI" ] && ip -4 addr flush dev "$WIFI" 2>/dev/null
}

# wifi_start: wpa_supplicant on the first Wi-Fi card that takes it.
wifi_start() {
  wifi_stop
  # A card left "off" by its software switch.
  for r in "$R"/sys/class/rfkill/*; do
    [ "$(cat "$r/type" 2>/dev/null)" = wlan ] && echo 0 > "$r/soft" 2>/dev/null
  done
  mkdir -p "$CTRL"
  for WIFI in $(ifaces wifi); do
    (umask 077; hf_wpa_conf "$CTRL" > "$CONF")
    ip link set "$WIFI" up 2>/dev/null
    quiet wpa_supplicant -B -i "$WIFI" -c "$CONF" -P "$PIDF"
    n=0
    while [ "$n" -lt 5 ]; do
      [ "$(wcli ping)" = PONG ] && { log "Wi-Fi on $WIFI"; return 0; }
      sleep 1; n=$((n + 1))
    done
    log "wpa_supplicant did not start on $WIFI"
    wifi_stop
  done
  WIFI=""
  return 1
}

# wifi_scan: $LIST gets "SECURITY<TAB>NAME" lines, strongest first.
wifi_scan() {
  db_progress START 0 12 homeframe/wifi_search
  wcli scan >/dev/null
  n=0
  while [ "$n" -lt 12 ]; do
    sleep 1; n=$((n + 1)); db_progress STEP 1
    wcli scan_results | hf_wifi_list > "$LIST.new"
    [ "$n" -ge 4 ] && [ -s "$LIST.new" ] && break
  done
  db_progress STOP
  mv -f "$LIST.new" "$LIST"
  log "Wi-Fi networks found: $(wc -l < "$LIST")"
}

# wifi_pick: the list; sets ssid (escaped), sec, hidden. Returns 1 for
# "search again", 2 for "a cable instead". A WPA3-only network is never
# returned: it is explained (homeframe/wifi_wpa3), then 1 or 2.
wifi_pick() {
  keys=""; choices=""; n=0
  while IFS="$TAB" read -r s name; do
    n=$((n + 1))
    # ", " separates the choices: a comma in a name is written "\,".
    label=$(hf_ssid_show "$name" | sed 's/,/\\,/g')
    [ "$s" = open ] && label="$label (no password)"
    [ "$s" = sae ] && label="$label (WPA3 only: cannot be joined here)"
    keys="${keys}n$n, "; choices="${choices}$label, "
  done < "$LIST"
  db_subst homeframe/wifi_pick KEYS "${keys}rescan, hidden, cable"
  db_subst homeframe/wifi_pick CHOICES \
    "${choices}Search again, Type the name of a hidden network, I plugged in a network cable"
  if [ "$n" -gt 0 ]; then db_set homeframe/wifi_pick n1; else db_set homeframe/wifi_pick rescan; fi
  ask homeframe/wifi_pick
  hidden=0
  case "$RET" in
    cable) return 2 ;;
    hidden)
      db_set homeframe/wifi_name ""
      ask homeframe/wifi_name
      [ -n "$RET" ] || return 1
      ssid=$(printf '%s' "$RET" | hf_ssid_escape); sec=psk; hidden=1 ;;
    n[0-9]*)
      line=$(sed -n "${RET#n}p" "$LIST")
      [ -n "$line" ] || return 1
      sec=${line%%"$TAB"*}; ssid=${line#*"$TAB"}
      if [ "$sec" = sae ]; then
        log "a WPA3-only network was chosen: not joined"
        db_subst homeframe/wifi_wpa3 SSID "$(hf_ssid_show "$ssid")"
        db_set homeframe/wifi_wpa3 pick
        ask homeframe/wifi_wpa3
        [ "$RET" = cable ] && return 2
        return 1
      fi ;;
    *) return 1 ;;
  esac
  return 0
}

# wifi_password: HF_SECRET for $ssid (none for an open network). Returns 1
# for "back to the list".
wifi_password() {
  HF_SECRET=""; export HF_SECRET
  [ "$sec" = open ] && return 0
  q=homeframe/wifi_pass
  [ "$hidden" = 1 ] && q=homeframe/wifi_pass_hidden
  while :; do
    db_subst "$q" SSID "$(hf_ssid_show "$ssid")"
    db_set "$q" ""
    ask "$q"
    HF_SECRET=$RET
    db_set "$q" ""
    if [ -z "$HF_SECRET" ]; then
      [ "$hidden" = 1 ] || return 1
      sec=open; return 0
    fi
    hf_wifi_pass_ok && { [ "$hidden" = 1 ] && sec=psk; return 0; }
    ask homeframe/wifi_badpass
  done
}

# wifi_join: 0 joined; 1 not (out of reach, wrong name); 2 password refused.
wifi_join() {
  net_release "$WIFI"
  (umask 077; hf_wpa_conf "$CTRL" "$ssid" "$sec" > "$CONF")
  wcli reconfigure >/dev/null
  # wpa_supplicant has read it: the password is in no file.
  (umask 077; hf_wpa_conf "$CTRL" > "$CONF")
  db_progress START 0 30 homeframe/wifi_join
  n=0; r=1
  while [ "$n" -lt 30 ]; do
    sleep 1; n=$((n + 1)); db_progress STEP 1
    [ "$(wcli status | sed -n 's/^wpa_state=//p')" = COMPLETED ] && { r=0; break; }
    [ "$sec" != open ] && wcli list_networks | grep -q 'TEMP-DISABLED' && { r=2; break; }
  done
  db_progress STOP
  return "$r"
}

wifi_address() { net_address "$WIFI" homeframe/wifi_join; }

# wifi_setup: 0 connected; 1 the person plugged in a cable instead.
wifi_setup() {
  step=scan
  while :; do
    case "$step" in
      scan) wifi_scan; step=pick ;;
      pick)
        wifi_pick
        case $? in 0) step=pass ;; 1) step=scan ;; *) return 1 ;; esac ;;
      pass)
        if wifi_password; then step=join; else step=pick; fi ;;
      join)
        wifi_join
        case $? in
          0) log "joined the Wi-Fi network"; step=address ;;
          2) log "the Wi-Fi password was refused"
             db_subst homeframe/wifi_wrongpass SSID "$(hf_ssid_show "$ssid")"
             db_set homeframe/wifi_wrongpass pass
             ask homeframe/wifi_wrongpass
             if [ "$RET" = pass ]; then step=pass; else step=scan; fi ;;
          *) log "could not join the Wi-Fi network"
             db_subst homeframe/wifi_noconnect SSID "$(hf_ssid_show "$ssid")"
             db_set homeframe/wifi_noconnect again
             ask homeframe/wifi_noconnect
             case "$RET" in
               again) step=join ;;
               pass) if [ "$sec" = open ] && [ "$hidden" != 1 ]; then step=join; else step=pass; fi ;;
               *) step=scan ;;
             esac ;;
        esac ;;
      address)
        if wifi_address; then step=online; continue; fi
        log "no address from the Wi-Fi network"
        db_subst homeframe/wifi_noaddress SSID "$(hf_ssid_show "$ssid")"
        db_set homeframe/wifi_noaddress again
        ask homeframe/wifi_noaddress
        if [ "$RET" = again ]; then step=address; else step=scan; fi ;;
      online)
        if net_online; then return 0; fi
        db_subst homeframe/wifi_offline SSID "$(hf_ssid_show "$ssid")"
        db_subst homeframe/wifi_offline HOST "$host"
        db_set homeframe/wifi_offline again
        ask homeframe/wifi_offline
        case "$RET" in
          again) step=online ;;
          cable) return 1 ;;
          *) step=scan ;;
        esac ;;
    esac
  done
}

USE_WIFI=0  # 1: the person chose Wi-Fi although a cable is in
while :; do
  if [ "$USE_WIFI" = 0 ] && wired_link; then
    wifi_stop
    wired_setup
    case $? in
      0) net_done
         log "the network is up on $WIRED (cable)"
         exit 0 ;;
      2) USE_WIFI=1 ;;
      3) log "the person sets the network up by hand: Debian's network setup takes over"
         # Straight to its address questions: no second wait for DHCP that
         # ends at "Network autoconfiguration failed".
         db_set netcfg/disable_autoconfig true || log "netcfg/disable_autoconfig could not be set"
         exit 0 ;;
    esac
    continue
  fi
  if wifi_start; then
    if wifi_setup; then
      # hf-finish.sh makes NetworkManager's keyfile from these.
      db_set homeframe/wifi_ssid "$ssid"
      db_set homeframe/wifi_sec "$sec"
      db_set homeframe/wifi_pass "$HF_SECRET"
      unset HF_SECRET
      net_done
      log "Wi-Fi is up on $WIFI"
      exit 0
    fi
    unset HF_SECRET
    wifi_stop
    USE_WIFI=0
    continue
  fi
  # Wi-Fi was chosen over the cable and the card did not start: the cable again.
  if [ "$USE_WIFI" = 1 ]; then USE_WIFI=0; continue; fi
  log "no cable and no usable Wi-Fi card"
  db_set homeframe/net_none retry
  ask homeframe/net_none
  [ "$RET" = off ] && { poweroff -f; exit 1; }
done
