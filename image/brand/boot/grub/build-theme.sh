#!/bin/sh
# Builds the GRUB theme into a directory, ready to copy to boot/grub/themes/.
#
#   image/brand/boot/grub/build-theme.sh OUT_DIR [SCALE]
#
# SCALE is 1 (the default: right from 800x480 to 1920x1080) or 2 (a menu drawn
# at 3840x2160 itself). Writes theme.txt, the pictures at that scale, and the
# fonts, made here from the Plus Jakarta Sans files the repository already
# ships (SIL OFL 1.1) so no font binary is committed twice. Needs grub-mkfont
# (Debian: grub-common).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../../.." && pwd)"
OUT="${1:?build-theme: OUT_DIR}"
K="${2:-1}"
case "$K" in 1|2) ;; *) echo "build-theme: SCALE is 1 or 2" >&2; exit 2 ;; esac
FONTS="${HOMEFRAME_FONT_DIR:-$REPO/tv-app/app/src/main/res/font}"
command -v grub-mkfont >/dev/null || { echo "build-theme: grub-mkfont not found (install grub-common)" >&2; exit 2; }

mkdir -p "$OUT"
cp "$HERE/logo-${K}x.png" "$OUT/logo.png"
cp "$HERE/select-${K}x"/select_*.png "$OUT/"

ITEM=$((22 * K))
SMALL=$((14 * K))
# The names the theme asks for: "Homeframe Sans Regular 22", "... Regular 14".
grub-mkfont -n "Homeframe Sans" -s "$ITEM" -o "$OUT/homeframe-$ITEM.pf2" "$FONTS/plus_jakarta_500.ttf"
grub-mkfont -n "Homeframe Sans" -s "$SMALL" -o "$OUT/homeframe-$SMALL.pf2" "$FONTS/plus_jakarta_500.ttf"

cat > "$OUT/theme.txt" <<THEME
# Homeframe's start menu: the dark paper, the lockup, one calm list.
# Made by image/brand/boot/grub/build-theme.sh (scale $K); edit that.
title-text: ""
desktop-color: "#0b0e13"
terminal-font: "Homeframe Sans Regular $SMALL"
terminal-left: "10%"
terminal-top: "10%"
terminal-width: "80%"
terminal-height: "80%"
terminal-border: "0"
message-font: "Homeframe Sans Regular $SMALL"
message-color: "#8e9aa8"
message-bg-color: "#0b0e13"

+ image {
  left = 50%-$((158 * K))
  top = 22%
  width = $((316 * K))
  height = $((64 * K))
  file = "logo.png"
}

+ boot_menu {
  left = 50%-$((320 * K))
  top = 46%
  width = $((640 * K))
  height = 44%
  item_font = "Homeframe Sans Regular $ITEM"
  selected_item_font = "Homeframe Sans Regular $ITEM"
  item_color = "#8e9aa8"
  selected_item_color = "#eaeef4"
  item_height = $((48 * K))
  item_padding = $((20 * K))
  item_spacing = $((24 * K))
  icon_width = 0
  icon_height = 0
  item_icon_space = 0
  selected_item_pixmap_style = "select_*.png"
  scrollbar = false
}

# The seconds left before the first entry starts, as a thin line. No words.
+ progress_bar {
  id = "__timeout__"
  left = 50%-$((100 * K))
  top = 92%
  width = $((200 * K))
  height = $((4 * K))
  fg_color = "#eda63f"
  bg_color = "#1a212a"
  border_color = "#1a212a"
  show_text = false
  text = ""
}
THEME
echo "build-theme: wrote $OUT (scale $K)"
