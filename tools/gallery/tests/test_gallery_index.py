"""The gallery's published index and page (tools/gallery/gallery_index.py)."""

import json
import re
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from tools.gallery import gallery_index as G

ROOT = Path(__file__).resolve().parents[3]


def png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\0" + b"\0" * width * 3 for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def webp_lossy(width: int, height: int) -> bytes:
    frame = b"\0\0\0" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height) + b"\0" * 10
    body = b"WEBP" + b"VP8 " + struct.pack("<I", len(frame)) + frame
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp_lossless(width: int, height: int) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    frame = b"\x2f" + bits.to_bytes(4, "little") + b"\0" * 8
    body = b"WEBP" + b"VP8L" + struct.pack("<I", len(frame)) + frame
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp_extended(width: int, height: int) -> bytes:
    frame = b"\0" * 4 + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", len(frame)) + frame
    return b"RIFF" + struct.pack("<I", len(body)) + body


def jpeg(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\0"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


BOARD = {"kind": "homeframe-board", "version": 1, "id": "demo-board", "name": "Demo board",
         "license": "CC0-1.0", "roles": {"lights": {"describe": "The room's lights"}},
         "layout": {"tiles": [{"widget": "lights", "bind": "lights"}]}}


def entry(folder: Path, eid: str, **over) -> Path:
    path = folder / eid
    path.mkdir(parents=True)
    meta = {"format": "homeframe-gallery/v1", "id": eid, "kind": "board", "title": f"Title {eid}",
            "author": "someone", "description": "A board.", "devices": ["wall"],
            "requires": ["home_assistant"], "license": "CC0-1.0", "package": f"{eid}.homeframe",
            "preview": "preview.png", "preview_alt": "A wall screen.",
            "demo": {"device": "wall", "room": "kitchen"}, "based_on": None}
    meta.update(over)
    (path / "gallery.json").write_text(json.dumps(meta), encoding="utf-8")
    (path / f"{eid}.homeframe").write_text(json.dumps(BOARD), encoding="utf-8")
    (path / "preview.png").write_bytes(png(16, 10))
    return path


class ImageSizeTest(unittest.TestCase):
    def test_png_webp_and_jpeg_headers(self):
        self.assertEqual(G.image_size(png(800, 480), "png"), (800, 480))
        self.assertEqual(G.image_size(webp_lossy(1600, 900), "webp"), (1600, 900))
        self.assertEqual(G.image_size(webp_lossless(1280, 800), "webp"), (1280, 800))
        self.assertEqual(G.image_size(webp_extended(1200, 1600), "webp"), (1200, 1600))
        self.assertEqual(G.image_size(jpeg(1024, 640), "jpeg"), (1024, 640))

    def test_a_picture_that_is_not_what_it_says_is_refused(self):
        with self.assertRaises(G.GalleryError):
            G.image_size(jpeg(10, 10), "png")
        with self.assertRaises(G.GalleryError):
            G.image_size(png(10, 10), "webp")
        with self.assertRaises(G.GalleryError):
            G.image_size(b"GIF89a....", "gif")


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gallery = Path(self.tmp.name) / "gallery"
        self.gallery.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_an_index_from_a_gallery(self):
        entry(self.gallery, "zeta")
        entry(self.gallery, "alpha", kind="theme", based_on="linen", demo=None, requires=[])
        (self.gallery / "README.md").write_text("not an entry")
        index = G.build_index(self.gallery)
        self.assertEqual(index["format"], "homeframe-gallery-index/v1")
        self.assertEqual([e["id"] for e in index["entries"]], ["alpha", "zeta"])
        zeta = index["entries"][1]
        blob = (self.gallery / "zeta" / "zeta.homeframe").read_bytes()
        self.assertEqual(zeta["package"]["path"], "zeta/zeta.homeframe")
        self.assertEqual(zeta["package"]["size"], len(blob))
        self.assertRegex(zeta["package"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(zeta["preview"], {"path": "zeta/preview.png", "width": 16, "height": 10,
                                           "alt": "A wall screen."})
        self.assertEqual(zeta["demo"], {"device": "wall", "room": "kitchen"})
        self.assertIsNone(index["entries"][0]["demo"])

    def test_the_same_gallery_makes_the_same_bytes(self):
        entry(self.gallery, "one")
        entry(self.gallery, "two")
        first = G.index_bytes(G.build_index(self.gallery))
        self.assertEqual(first, G.index_bytes(G.build_index(self.gallery)))
        self.assertNotIn(b"generated", first)

    def test_write_site_copies_each_entry(self):
        entry(self.gallery, "one")
        out = Path(self.tmp.name) / "site"
        G.write_site(self.gallery, out)
        self.assertTrue((out / "index.json").is_file())
        self.assertEqual((out / "one" / "one.homeframe").read_bytes(),
                         (self.gallery / "one" / "one.homeframe").read_bytes())
        self.assertTrue((out / "one" / "preview.png").is_file())
        self.assertEqual(G.main(["x", "build", str(self.gallery), str(out)]), 0)

    def test_a_board_has_no_compiled_theme(self):
        entry(self.gallery, "one")
        self.assertEqual(G.compiled_themes(self.gallery, G.build_index(self.gallery), required=True), [])

    def test_a_theme_that_cannot_be_compiled_here_is_said_when_required(self):
        # This kit's tests run with the standard library alone: no pydantic, no compiler.
        entry(self.gallery, "one", kind="theme")
        index = G.build_index(self.gallery)
        if G._theme_compiler() is not None:
            self.skipTest("the backend is importable here (tested in backend/tests/unit/test_gallery.py)")
        self.assertEqual(G.compiled_themes(self.gallery, index), [])
        with self.assertRaisesRegex(G.GalleryError, "pydantic"):
            G.compiled_themes(self.gallery, index, required=True)

    def assertRefused(self, pattern):  # noqa: N802 - unittest style
        with self.assertRaisesRegex(G.GalleryError, pattern):
            G.build_index(self.gallery)

    def test_a_missing_package_is_refused(self):
        (entry(self.gallery, "one") / "one.homeframe").unlink()
        self.assertRefused("package one.homeframe is not there")

    def test_a_missing_preview_is_refused(self):
        (entry(self.gallery, "one") / "preview.png").unlink()
        self.assertRefused("preview preview.png is not there")

    def test_a_name_that_leaves_its_folder_is_refused(self):
        entry(self.gallery, "one", package="../two/two.homeframe")
        self.assertRefused("plain file name")
        self.tearDown(); self.setUp()
        entry(self.gallery, "one", preview="/etc/passwd")
        self.assertRefused("plain file name")

    def test_a_link_is_refused(self):
        folder = entry(self.gallery, "one")
        (folder / "one.homeframe").unlink()
        (folder / "one.homeframe").symlink_to(folder / "gallery.json")
        self.assertRefused("is not there")

    def test_bad_json_is_refused(self):
        (entry(self.gallery, "one") / "gallery.json").write_text("{not json")
        self.assertRefused("isn't valid JSON")

    def test_an_id_that_is_not_its_folder_is_refused(self):
        entry(self.gallery, "one", id="other")
        self.assertRefused("folder and the id")

    def test_a_preview_of_another_type_is_refused(self):
        folder = entry(self.gallery, "one", preview="preview.gif")
        (folder / "preview.gif").write_bytes(b"GIF89a")
        self.assertRefused("PNG, WebP or JPEG")

    def test_a_preview_that_lies_about_its_type_is_refused(self):
        (entry(self.gallery, "one") / "preview.png").write_bytes(jpeg(10, 10))
        self.assertRefused("not a PNG")

    def test_a_folder_with_no_manifest_is_refused(self):
        (self.gallery / "stray").mkdir()
        self.assertRefused("no gallery.json")

    def test_the_cli_says_what_is_wrong(self):
        (self.gallery / "stray").mkdir()
        self.assertEqual(G.main(["x", "build", str(self.gallery), str(Path(self.tmp.name) / "o")]), 1)
        self.assertEqual(G.main(["x"]), 2)


class PageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gallery = Path(self.tmp.name)
        entry(self.gallery, "board-one", devices=["wall", "tablet"], requires=["home_assistant", "covers"])
        entry(self.gallery, "theme-one", kind="theme", requires=[], based_on="linen",
              demo={"device": "tablet", "theme": "linen", "solo": True}, title="<b>Odd & title</b>")
        entry(self.gallery, "eink-one", devices=["eink"], demo=None)
        self.page = G.render_page(G.build_index(self.gallery),
                                  deps={"home_assistant": "Home Assistant", "covers": "Blinds"},
                                  themes={"linen": "Linen"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_card_carries_what_the_filters_read(self):
        self.assertIn('data-kind="board" data-devices="wall tablet" data-requires="home_assistant covers"',
                      self.page)
        self.assertIn('data-kind="theme" data-devices="wall" data-requires=""', self.page)
        self.assertEqual(self.page.count('<li class="hf-card"'), 3)

    def test_the_filters_offer_what_the_entries_use(self):
        self.assertIn("data-gallery-filters hidden", self.page)
        for value in ('value="board"', 'value="theme"', 'value="wall"', 'value="tablet"', 'value="eink"',
                      '<option value="covers">Blinds</option>', 'value="-"'):
            self.assertIn(value, self.page)
        self.assertNotIn('value="tv"', self.page)
        self.assertIn('aria-live="polite"', self.page)
        self.assertIn("3 entries", self.page)

    def test_demo_links_and_the_theme_it_starts_from(self):
        self.assertIn('href="../demo/?device=wall&amp;room=kitchen&amp;gallery=board-one"', self.page)
        # A theme is worn itself in the demo (its compiled theme.json), not the one it starts from.
        self.assertIn('href="../demo/?device=tablet&amp;solo=1&amp;gallery=theme-one"', self.page)
        self.assertIn("<dt>Starts from</dt><dd>Linen</dd>", self.page)
        self.assertNotIn("The demo shows", self.page)
        # An entry that names no view still has one: the demo finds its closest room and screen.
        eink = self.page.split('id="eink-one"')[1].split("</li>")[0]
        self.assertIn('href="../demo/?gallery=eink-one"', eink)
        self.assertIn('download="eink-one.homeframe"', eink)

    def test_text_is_escaped(self):
        self.assertNotIn("<b>Odd", self.page)
        self.assertIn("&lt;b&gt;Odd &amp; title&lt;/b&gt;", self.page)

    def test_previews_are_lazy_with_their_alt(self):
        self.assertIn('src="board-one/preview.png" alt="A wall screen." width="16" height="10" loading="lazy"',
                      self.page)


class RealGalleryTest(unittest.TestCase):
    """The repository's own gallery/ publishes."""

    def test_the_seed_gallery_builds(self):
        index = G.build_index(ROOT / "gallery")
        ids = [e["id"] for e in index["entries"]]
        self.assertGreaterEqual(len(ids), 6)
        self.assertEqual(ids, sorted(ids))
        kinds = {e["kind"] for e in index["entries"]}
        self.assertEqual(kinds, {"board", "theme"})
        for e in index["entries"]:
            self.assertLessEqual(max(e["preview"]["width"], e["preview"]["height"]), 1600, e["id"])
            self.assertGreaterEqual(max(e["preview"]["width"], e["preview"]["height"]), 800, e["id"])
            self.assertTrue(e["preview"]["alt"], e["id"])
            self.assertIn(e["license"], ("CC0-1.0", "CC-BY-4.0"), e["id"])
            package = json.loads((ROOT / "gallery" / e["package"]["path"]).read_text(encoding="utf-8"))
            self.assertEqual(package["license"], e["license"], e["id"])
            self.assertEqual(package["min_homeframe"], "0.1.0", e["id"])

    def test_the_seed_page_names_every_entry(self):
        index = G.build_index(ROOT / "gallery")
        page = G.render_page(index, deps={}, themes=G.theme_names())
        for e in index["entries"]:
            self.assertIn(f'id="{e["id"]}"', page)
        self.assertTrue(re.search(r"<dt>Starts from</dt><dd>\w", page))
        self.assertEqual(page.count("Try in the demo"), len(index["entries"]))


if __name__ == "__main__":
    unittest.main()


def tile_entry(folder: Path, eid: str, signed: bool = True) -> Path:
    path = folder / eid
    path.mkdir(parents=True)
    meta = {"format": "homeframe-gallery/v1", "id": eid, "kind": "tile", "title": "A tile",
            "author": "someone", "description": "A tile.", "devices": ["wall"], "requires": [],
            "license": "MIT", "package": f"{eid}.hftile", "preview": "preview.png",
            "preview_alt": "A tile.", "demo": None, "based_on": None}
    (path / "gallery.json").write_text(json.dumps(meta), encoding="utf-8")
    manifest = json.dumps({"id": eid, "version": "1.0.0"}).encode()
    with zipfile.ZipFile(path / f"{eid}.hftile", "w") as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("tile.js", b"homeframe.render({});")
    (path / "preview.png").write_bytes(png(16, 10))
    if signed:
        (path / "signature.json").write_text(json.dumps(
            {"format": "homeframe-tile-signature/v1", "key": "0" * 16, "signature": "A" * 86 + "=="}))
    return path


class TileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gallery = Path(self.tmp.name) / "gallery"
        self.gallery.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_tile_entry_carries_its_claim_and_signature(self):
        tile_entry(self.gallery, "glow")
        (one,) = G.build_index(self.gallery)["entries"]
        self.assertEqual(one["kind"], "tile")
        self.assertEqual(one["package"]["path"], "glow/glow.hftile")
        self.assertEqual(one["tile"]["version"], "1.0.0")
        self.assertEqual(one["tile"]["fingerprint"], G.tile_fingerprint({
            "manifest.json": json.dumps({"id": "glow", "version": "1.0.0"}).encode(),
            "tile.js": b"homeframe.render({});",
        }))
        self.assertEqual(one["tile"]["key"], "0" * 16)
        self.assertIsNone(one["demo"])
        page = G.render_page(G.build_index(self.gallery), deps={}, themes={})
        self.assertIn("Fingerprint", page)
        self.assertNotIn("Try in the demo", page)

    def test_an_unsigned_tile_is_not_published(self):
        tile_entry(self.gallery, "glow", signed=False)
        with self.assertRaisesRegex(G.GalleryError, "isn't signed"):
            G.build_index(self.gallery)

    def test_withdrawn_tiles_go_into_the_index(self):
        entry(self.gallery, "one")
        (self.gallery / "revoked-tiles.json").write_text(json.dumps({
            "format": "homeframe-tile-revocations/v1",
            "revoked": [{"fingerprint": "b" * 64, "reason": "security", "key": "0" * 16,
                         "signature": "A" * 86 + "=="}],
        }))
        index = G.build_index(self.gallery)
        self.assertEqual(index["revoked_tiles"], [{"fingerprint": "b" * 64, "reason": "security",
                                                   "key": "0" * 16, "signature": "A" * 86 + "=="}])
