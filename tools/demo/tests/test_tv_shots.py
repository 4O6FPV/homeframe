"""The web demo's TV shows the TV app's own screens (tools/demo/tv_shots.py):
every store screenshot of the TV has its smaller copy, made from that very
picture."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MEDIA = ROOT / "frontend/demo/media"


class TvShotsTest(unittest.TestCase):
    def test_every_tv_screenshot_has_its_demo_copy_made_from_it(self) -> None:
        manifest = json.loads((MEDIA / "tv-shots.json").read_text())["shots"]
        by_source = {shot["source"]: shot for shot in manifest}
        for png in sorted((ROOT / "docs/store/graphics/screenshots").glob("tv-*.png")):
            shot = by_source.get(str(png.relative_to(ROOT)))
            assert shot, f"{png.name} has no demo copy: run python3 tools/demo/tv_shots.py"
            assert shot["sha256"] == hashlib.sha256(png.read_bytes()).hexdigest(), (
                f"{png.name} changed since its demo copy was made: run python3 tools/demo/tv_shots.py")
            assert (MEDIA / shot["file"]).stat().st_size > 1000


    def test_the_copies_are_small_enough_for_a_phone(self) -> None:
        total = sum(p.stat().st_size for p in MEDIA.glob("tv-*.webp"))
        assert total < 600_000, total
