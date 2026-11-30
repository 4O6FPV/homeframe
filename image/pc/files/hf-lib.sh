#!/bin/sh
# Functions for hf-finish.sh (busybox sh in the installer; also run by
# image/tests). Secrets travel in the environment (HF_SECRET), never on a
# command line or in a log line.

# hf_redact FILE: every literal copy of $HF_SECRET in FILE becomes
# [redacted]. Rewritten in place (same file, same mode).
hf_redact() {
  [ -n "${HF_SECRET:-}" ] && [ -f "$1" ] || return 0
  grep -qF -e "$HF_SECRET" "$1" 2>/dev/null || return 0
  awk 'BEGIN { s = ENVIRON["HF_SECRET"]; n = length(s) }
    { out = ""; line = $0
      while ((i = index(line, s)) > 0) {
        out = out substr(line, 1, i - 1) "[redacted]"; line = substr(line, i + n)
      }
      print out line }' "$1" > "$1.hf-tmp" && cat "$1.hf-tmp" > "$1"
  rm -f "$1.hf-tmp"
}

# hf_blank_question FILE NAME: a cdebconf questions.dat with NAME's value
# emptied (the stanza stays; the value goes).
hf_blank_question() {
  [ -f "$1" ] || return 0
  HF_Q="$2" awk 'BEGIN { q = ENVIRON["HF_Q"] }
    /^Name: / { hit = ($0 == "Name: " q) }
    /^$/ { hit = 0 }
    hit && /^Value:/ { print "Value: "; next }
    { print }' "$1" > "$1.hf-tmp" && cat "$1.hf-tmp" > "$1"
  rm -f "$1.hf-tmp"
}

# hf_ssid_bytes SSID: "104;111;109;101;" (a keyfile ssid as bytes: no escaping).
hf_ssid_bytes() {
  s="$1"
  while [ -n "$s" ]; do
    rest=${s#?}; c=${s%"$rest"}
    printf "%d;" "'$c"
    s=$rest
  done
}

# hf_keyfile_escape: stdin -> stdout, a GKeyFile string value (\\ and \s).
hf_keyfile_escape() {
  sed -e 's/\\/\\\\/g' -e 's/ /\\s/g'
}

# hf_nm_wifi FILE SSID: a NetworkManager keyfile for SSID, WPA-PSK with
# $HF_SECRET (none when it is empty: an open network). Root's, 0600.
hf_nm_wifi() {
  umask 077
  {
    echo "[connection]"
    echo "id=homeframe-wifi"
    echo "type=wifi"
    echo "autoconnect=true"
    echo
    echo "[wifi]"
    echo "mode=infrastructure"
    echo "ssid=$(hf_ssid_bytes "$2")"
    echo
    if [ -n "${HF_SECRET:-}" ]; then
      echo "[wifi-security]"
      echo "key-mgmt=wpa-psk"
      printf 'psk=%s\n' "$(printf '%s' "$HF_SECRET" | hf_keyfile_escape)"
      echo
    fi
    echo "[ipv4]"
    echo "method=auto"
    echo
    echo "[ipv6]"
    echo "method=auto"
  } > "$1.hf-tmp"
  chmod 600 "$1.hf-tmp"
  chown 0:0 "$1.hf-tmp" 2>/dev/null || true
  mv -f "$1.hf-tmp" "$1"
}

# hf_loopback_only FILE: /etc/network/interfaces with only lo (NetworkManager
# then manages every other interface).
hf_loopback_only() {
  cat > "$1" <<'EOF'
# Homeframe: NetworkManager manages the network (nmcli, or the screen's
# Wi-Fi setup). Only the loopback interface is configured here.
auto lo
iface lo inet loopback
EOF
  chmod 644 "$1"
}
