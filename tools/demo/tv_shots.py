"""The TV app's own screens for the in-browser demo (docs/DEMO.md, "The TV").

    python3 tools/demo/tv_shots.py        (needs Pillow)

The web demo cannot run the Android TV app, so its TV shows the app's real
screens instead: the store screenshots (docs/store/graphics/screenshots/tv-*.png,
the app in its built-in demo house, docs/store/graphics/README.md), made
smaller for a phone's first load as WebP in frontend/demo/media/, with a
manifest of the source pictures' hashes. tools/demo/tests/test_tv_shots.py
fails when a screenshot changed and this was not run again.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/store/graphics/screenshots"
OUT = ROOT / "frontend/demo/media"
MANIFEST = OUT / "tv-shots.json"
#: The order the demo's TV shows them in, and the width it shows them at.
# The screens taken in US English and Fahrenheit first: the demo and the tour video open on them.
ORDER = ["tv-music-mode", "tv-weather", "tv-music-playlists", "tv-home", "tv-plex-preview", "tv-morning-brief"]
WIDTH = 1280


def sources() -> list[Path]:
    found = {p.stem: p for p in SOURCE.glob("tv-*.png")}
    return [found[name] for name in ORDER if name in found] + sorted(
        p for name, p in found.items() if name not in ORDER)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    from PIL import Image

    OUT.mkdir(parents=True, exist_ok=True)
    shots = []
    for path in sources():
        with Image.open(path) as image:
            image = image.convert("RGB")
            height = round(image.height * WIDTH / image.width)
            image.resize((WIDTH, height), Image.LANCZOS).save(OUT / f"{path.stem}.webp", "WEBP", quality=82, method=6)
        shots.append({"id": path.stem, "file": f"{path.stem}.webp", "width": WIDTH, "height": height,
                      "source": str(path.relative_to(ROOT)), "sha256": digest(path)})
    MANIFEST.write_text(json.dumps({"shots": shots}, indent=1) + "\n")
    print(f"tv_shots: {len(shots)} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
