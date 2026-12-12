#!/bin/sh
# The alarm sounds that come with Homeframe, as files iOS can play.
#
# The server's own copies are Ogg Vorbis (backend/homeframe/alarms/sounds/),
# which iOS's audio player does not read. This writes each alarm sound (not
# the sleep sounds, which the iOS app does not play) as AAC in an .m4a, named
# alarm-<id>.m4a, into ios-app/Homeframe/Alarms/Sounds/, which the app
# bundles. A recording named like a made sound wins, as on the server
# (alarms/sounds.py).
#
# Run it from the repository's root after the server's sounds change:
#
#     sh ios-app/tools/make-alarm-sounds.sh
#
# Needs ffmpeg and python3. Every sound is CC0 1.0: see ALARM-SOUNDS-LICENSE.md
# beside the output.
set -eu
src=backend/homeframe/alarms/sounds
out=ios-app/Homeframe/Alarms/Sounds
[ -f "$src/sounds.json" ] || { echo "run from the repository's root" >&2; exit 1; }
mkdir -p "$out"
rm -f "$out"/alarm-*.m4a
python3 - "$src" <<'PY' | while IFS="$(printf '\t')" read -r id file; do
import json, os, sys
src = sys.argv[1]
picked = {}
for folder in ("", "recorded"):
    for item in json.load(open(os.path.join(src, folder, "sounds.json"))):
        if item.get("kind") == "sleep":
            continue
        picked[item["id"]] = os.path.join(src, folder, item["file"])
for sound_id in sorted(picked):
    print(f"{sound_id}\t{picked[sound_id]}")
PY
  ffmpeg -nostdin -v error -y -i "$file" -vn -map_metadata -1 -ac 1 -ar 44100 \
    -c:a aac -b:a 48k -movflags +faststart -fflags +bitexact -flags:a +bitexact "$out/alarm-$id.m4a"
  echo "alarm-$id.m4a"
done
