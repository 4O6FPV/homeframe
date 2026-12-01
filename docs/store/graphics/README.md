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
| `screenshots/tv-*.png` | TV screenshots (TV app) | 1920×1080, **not yet taken** |

Pass a time zone where it is daytime as the second argument, and start the
demo with the same `-e TZ=`, so the boards show their day look. The demo's
calendar events are made in UTC, so a zone far from UTC moves them to odd
hours ("Dentist at 1:30 AM"); for the final set, render between 08:00 and
17:00 UTC with `UTC`.

**TV screenshots** need the TV app showing the demo house: once the app has
its built-in demo, `adb exec-out screencap -p > tv-home.png` on a TV in demo
mode (home, music mode, a camera full screen, the morning brief). Until then,
a spare TV set up against a `homeframe-demo` server works the same way. Never
from a TV in a real house.
