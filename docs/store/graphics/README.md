# Store graphics

All from the demo house (`homeframe-demo`: a made-up family, no real house's
data), rendered by `make.py` (its docstring has the two commands).

| File | Play asset | Size |
| --- | --- | --- |
| `icon-512.png` | Hi-res icon (both apps) | 512×512 |
| `feature-graphic-1024x500.png` | Feature graphic (both apps) | 1024×500 |
| `tv-banner-1280x720.png` | Android TV banner (TV app) | 1280×720 |
| `screenshots/phone-*.png` | Phone screenshots (tablet app) | 1080×1920 |
| `screenshots/tablet7-*.png` | 7-inch tablet screenshots | 1920×1200 |
| `screenshots/tablet10-*.png` | 10-inch tablet screenshots | 2560×1600 |
| `screenshots/tv-*.png` | TV screenshots (TV app): home, a film's preview, the weather, music mode, the playlists, the morning brief | 1920×1080 |

`amazon/` holds what the Amazon Appstore asks for in another size or format
([../AMAZON.md](../AMAZON.md) maps every asset), made from the files above
with ffmpeg, no new art:

```bash
ffmpeg -i icon-512.png -vf scale=114:114:flags=lanczos amazon/icon-114.png
# the TV screenshots without their alpha channel (Amazon refuses transparency), as JPG
for f in screenshots/tv-*.png; do
  ffmpeg -i "$f" -f lavfi -i color=c=0x12171d:s=1920x1080 \
    -filter_complex '[1][0]overlay=shortest=1,format=yuvj444p' -frames:v 1 -q:v 2 \
    "amazon/$(basename "$f" .png)-1920x1080.jpg"
done
```

Pass a time zone where it is daytime as the second argument, and start the
demo with the same `-e TZ=`, so the boards show their day look. The demo's
calendar events are made in UTC, so a zone far from UTC moves them to odd
hours ("Dentist at 1:30 AM"); for the final set, render between 08:00 and
17:00 UTC with `UTC`.

**TV screenshots** are the TV app itself in its built-in demo house (docs/DEMO.md,
"In the apps"), never a TV in a real house. They were taken on an Android TV
emulator (API 34, `tv_1080p`, headless with KVM, no audio) on the CI runner:

```bash
adb install app-direct-debug.apk          # or any build of the app
adb shell am start -n app.homeframe.tv/.HomeActivity
# the demo without its label and Leave demo button (ADB only; Leave demo / --ez demo false ends it)
adb shell am start -n app.homeframe.tv/.ProvisionActivity --ez demo true --ez demo_clean true
adb exec-out screencap -p > tv-home.png
```

Then, for the others: OK on the weather card (`tv-weather`); Down to the New in
Plex row and Right to a poster, wait 2 s (`tv-plex-preview`);
`am start -a android.intent.action.MAIN -c android.intent.category.HOME -n app.homeframe.tv/.HomeActivity --es screen music`
(`tv-music-playlists`, the Playlists tab), its "Start music mode" →
Everywhere (`tv-music-mode`); `--es screen morning`, after its minute-long
fade-in (`tv-morning-brief`). Take them in the day of the emulator's time zone
(`emulator -timezone ...`): the demo's calendar and sun follow the viewer's own
clock, so any zone gives normal hours. The set of 12-12 is in en-US (°F) at the
demo's moment, Tuesday December 1, 9:04 AM in New York (`-timezone
America/New_York`; the clock with `adb shell cmd alarm set-time 1796133840000`,
milliseconds, which needs no root, once `settings put global auto_time 0`).
