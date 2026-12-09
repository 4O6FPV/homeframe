#!/bin/sh
# Functions for hf-net.sh and hf-finish.sh (busybox sh in the installer;
# also run by image/tests). Secrets travel in the environment (HF_SECRET),
# never on a command line or in a log line.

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

# A Wi-Fi name travels in wpa_supplicant's escaped form (what its scan
# results print, and what its config reads back as ssid=P"..."): printable
# ASCII as it is, \\ and \" for those two, \xNN (also \e \n \r \t) for the
# rest. So a name is always one line of plain text here, whatever its bytes.

# hf_ssid_escape: stdin (a name as typed) -> stdout, the escaped form.
hf_ssid_escape() {
  sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

# _hf_ssid_decode MODE ESCAPED: MODE bytes -> "104;111;109;101;" (a keyfile
# ssid: no escaping to get wrong); MODE text -> the name for a person to
# read (the escaped form itself if it holds control characters).
_hf_ssid_decode() {
  HF_M="$1" HF_S="$2" LC_ALL=C awk 'BEGIN {
    for (i = 1; i < 256; i++) ord[sprintf("%c", i)] = i
    hexd = "0123456789abcdef"
    s = ENVIRON["HF_S"]; n = length(s); k = 0; ctl = 0
    for (i = 1; i <= n; i++) {
      c = substr(s, i, 1)
      if (c == "\\" && i < n) {
        d = substr(s, ++i, 1)
        if (d == "x") {
          v = (index(hexd, tolower(substr(s, i + 1, 1))) - 1) * 16 + index(hexd, tolower(substr(s, i + 2, 1))) - 1
          i += 2
        } else if (d == "e") v = 27
        else if (d == "n") v = 10
        else if (d == "r") v = 13
        else if (d == "t") v = 9
        else v = ord[d]
      } else v = ord[c]
      if (v < 32 || v == 127) ctl = 1
      b[++k] = v
    }
    if (ENVIRON["HF_M"] == "bytes") { for (i = 1; i <= k; i++) printf "%d;", b[i] }
    else if (ctl) printf "%s", s
    else { for (i = 1; i <= k; i++) printf "%c", b[i] }
  }'
}
hf_ssid_bytes() { _hf_ssid_decode bytes "$1"; }
hf_ssid_show() { _hf_ssid_decode text "$1"; }

# hf_wifi_list: stdin, wpa_cli scan_results -> stdout, one network per line,
# strongest first: "SECURITY<TAB>ESCAPED-NAME". SECURITY is open, psk (a
# password: WPA/WPA2, or WPA2/WPA3 mixed) or sae (WPA3 only). Left out:
# hidden names, and what a password alone cannot join (work sign-in, WEP).
hf_wifi_list() {
  LC_ALL=C awk -F '\t' '
    $1 !~ /^..:..:..:..:..:..$/ || $3 !~ /^-?[0-9]+$/ { next }
    {
      name = $5; flags = $4
      if (name == "" || name ~ /^(\\x00)+$/) next
      if (flags ~ /PSK/) sec = "psk"
      else if (flags ~ /SAE/) sec = "sae"
      else if (flags ~ /WPA|RSN|WEP|OWE|EAP|DPP/) next
      else sec = "open"
      if (!(name in best) || $3 + 0 > best[name]) { best[name] = $3 + 0; kind[name] = sec }
    }
    END { for (name in best) printf "%d\t%s\t%s\n", best[name], kind[name], name }' |
    sort -t "$(printf '\t')" -k1,1nr -k3 | cut -f2- | head -n 40
}

# hf_wifi_kind BSSID [KEY-MGMT]: stdin, wpa_cli scan_results -> stdout, psk
# or sae: what a network joined with a password is kept as. The same rule as
# hf_wifi_list, asked of the access point that was joined: one that takes
# WPA2 (alone or beside WPA3) is psk, one that takes only WPA3 is sae. Not
# in the results: by the key management the join ended on (KEY-MGMT, from
# wpa_cli status).
hf_wifi_kind() {
  HF_B="$1" HF_K="${2:-}" LC_ALL=C awk -F '\t' '
    BEGIN { want = tolower(ENVIRON["HF_B"]); kind = "" }
    want != "" && tolower($1) == want {
      if ($4 ~ /PSK/) kind = "psk"; else if ($4 ~ /SAE/) kind = "sae"
    }
    END {
      if (kind == "") kind = (ENVIRON["HF_K"] ~ /SAE/) ? "sae" : "psk"
      print kind
    }'
}

# hf_wpa_conf CTRL-DIR [ESCAPED-NAME SECURITY]: stdout, a wpa_supplicant
# config: only the control socket, or also the one network, with $HF_SECRET
# as its password (64 hex digits: the key itself). SECURITY any: a network
# with a password whose kind is not known yet (a hidden one, which no scan
# lists): WPA2 or WPA3, whichever the access point takes.
hf_wpa_conf() {
  echo "ctrl_interface=$1"
  echo "update_config=0"
  [ -n "${2:-}" ] || return 0
  echo "network={"
  printf '  ssid=P"%s"\n' "$2"
  echo "  scan_ssid=1"
  case "${3:-open}" in
    open) echo "  key_mgmt=NONE" ;;
    sae)
      echo "  key_mgmt=SAE"
      echo "  ieee80211w=2"
      printf '  sae_password="%s"\n' "$HF_SECRET" ;;
    any)
      if printf '%s' "$HF_SECRET" | grep -Eq '^[0-9A-Fa-f]{64}$'; then
        # The key itself only fits WPA2: WPA3 needs the password as typed.
        echo "  key_mgmt=WPA-PSK"
        printf '  psk=%s\n' "$HF_SECRET"
      else
        echo "  key_mgmt=WPA-PSK SAE"
        # Protected frames where the access point has them (WPA3 needs them).
        echo "  ieee80211w=1"
        printf '  psk="%s"\n' "$HF_SECRET"
        printf '  sae_password="%s"\n' "$HF_SECRET"
      fi ;;
    *)
      echo "  key_mgmt=WPA-PSK"
      if printf '%s' "$HF_SECRET" | grep -Eq '^[0-9A-Fa-f]{64}$'; then
        printf '  psk=%s\n' "$HF_SECRET"
      else
        printf '  psk="%s"\n' "$HF_SECRET"
      fi ;;
  esac
  echo "}"
}

# hf_wifi_pass_ok: is $HF_SECRET a possible Wi-Fi password (8 to 63
# characters, or the 64 hex digits of a key)?
hf_wifi_pass_ok() {
  n=$(printf '%s' "$HF_SECRET" | wc -c)
  [ "$n" -ge 8 ] && [ "$n" -le 63 ] && return 0
  printf '%s' "$HF_SECRET" | grep -Eq '^[0-9A-Fa-f]{64}$'
}

# hf_keyfile_escape: stdin -> stdout, a GKeyFile string value (\\ and \s).
hf_keyfile_escape() {
  sed -e 's/\\/\\\\/g' -e 's/ /\\s/g'
}

# hf_nm_wifi FILE ESCAPED-NAME [SECURITY]: a NetworkManager keyfile for the
# network, with $HF_SECRET as its password (none when it is empty: an open
# network). SECURITY sae: WPA3 only. Root's, 0600.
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
    # Found even if the network hides its name.
    echo "hidden=true"
    echo
    if [ -n "${HF_SECRET:-}" ]; then
      echo "[wifi-security]"
      if [ "${3:-psk}" = sae ]; then echo "key-mgmt=sae"; else echo "key-mgmt=wpa-psk"; fi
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
