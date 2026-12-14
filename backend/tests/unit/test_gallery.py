"""The community gallery's check (packages/gallery.py): what CI runs over every
entry in the repository's gallery/ before the docs site publishes it, and the
index every Homeframe reads.

Each entry is gallery/<id>/gallery.json, its package and its preview.
"""

from __future__ import annotations

import io
import json
import shutil
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from homeframe.packages import gallery
from homeframe.packages.gallery import check_entry, parse_index, personal_data, preview_problems

ROOT = Path(__file__).resolve().parents[3]
GALLERY = ROOT / "gallery"
CATALOG = ROOT / "backend" / "homeframe" / "themes" / "catalog"


def board_doc(**over: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "kind": "homeframe-board",
        "version": 1,
        "id": "counter-mornings",
        "name": "Counter mornings",
        "description": "Timers first, then the lights and music.",
        "author": "",
        "license": "CC0-1.0",
        "release": "1.0.0",
        "min_homeframe": "0.1.0",
        "device_classes": ["wall", "tablet"],
        "roles": {
            "timer": {"describe": "A timer in the room", "optional": True},
            "lights": {"describe": "The room's lights", "optional": False},
        },
        "layout": {
            "tiles": [{"widget": "timer", "bind": "timer"}, {"widget": "lights", "bind": "lights"}],
            "scenes": ["cooking", "relax"],
            "settings": {"rest": "photo"},
            "night_states": [],
        },
        "previews": [],
    }
    doc.update(over)
    return doc


def theme_doc(**over: Any) -> dict[str, Any]:
    doc = json.loads((CATALOG / "linen.json").read_text())
    doc.update(
        {"id": "linen-dusk", "name": "Linen dusk", "license": "CC0-1.0", "min_homeframe": "0.1.0"}
    )
    doc.update(over)
    return doc


def manifest(entry_id: str = "counter-mornings", **over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "format": "homeframe-gallery/v1",
        "id": entry_id,
        "kind": "board",
        "title": "Counter mornings",
        "author": "a-neighbor",
        "description": "Timers first, then the lights and music, for a kitchen tablet.",
        "devices": ["tablet"],
        "requires": ["home_assistant", "ha_helpers"],
        "license": "CC0-1.0",
        "package": f"{entry_id}.homeframe",
        "preview": "preview.png",
        "preview_alt": "A kitchen tablet showing two timers and the lights.",
        "demo": {"device": "tablet", "room": "kitchen"},
        "based_on": None,
    }
    out.update(over)
    return out


def picture(size: tuple[int, int] = (1200, 750), fmt: str = "PNG", **info: Any) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (240, 236, 228)).save(out, fmt, **info)
    return out.getvalue()


def entry(
    tmp_path: Path,
    *,
    doc: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
    preview: bytes | None = None,
) -> Path:
    meta = meta or manifest()
    folder = tmp_path / meta["id"]
    folder.mkdir()
    (folder / "gallery.json").write_text(json.dumps(meta, indent=2))
    (folder / meta["package"]).write_text(json.dumps(doc or board_doc(), indent=2))
    (folder / meta["preview"]).write_bytes(preview if preview is not None else picture())
    return folder


# --- the repository's own entries ----------------------------------------------------


def test_every_entry_in_the_gallery_can_be_published() -> None:
    folders = sorted(p for p in GALLERY.iterdir() if p.is_dir())
    assert len(folders) >= 6, "the gallery ships with its seed entries"
    results = gallery.check_gallery(GALLERY)
    assert {name: problems for name, problems in results.items() if problems} == {}


def test_the_seed_entries_are_boards_and_themes() -> None:
    kinds = {
        json.loads((p / "gallery.json").read_text())["kind"]
        for p in GALLERY.iterdir()
        if p.is_dir()
    }
    assert kinds == {"board", "theme"}


def test_each_seed_theme_is_published_compiled_for_the_demo() -> None:
    """tools/gallery/gallery_index.py publishes `<id>/theme.json` beside the index: the
    theme read as an import reads it and compiled as /api/themes/<id> compiles it."""
    import importlib.util

    from homeframe.packages.reader import theme_document
    from homeframe.themes.derive import compile_theme

    spec = importlib.util.spec_from_file_location(
        "gallery_index", ROOT / "tools" / "gallery" / "gallery_index.py"
    )
    assert spec and spec.loader
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    index = tool.build_index(GALLERY)
    published = dict(tool.compiled_themes(GALLERY, index, required=True))
    themes = [e for e in index["entries"] if e["kind"] == "theme"]
    assert themes and sorted(published) == sorted(f"{e['id']}/theme.json" for e in themes)
    for entry in themes:
        raw = json.loads((GALLERY / entry["package"]["path"]).read_text())
        compiled = json.loads(published[f"{entry['id']}/theme.json"])
        assert compiled == json.loads(json.dumps(compile_theme(theme_document(raw))))
        # Worn as itself: its own world, not the theme it starts from.
        assert compiled["id"] == compiled["attrs"]["world"] == entry["id"]


# --- one entry ------------------------------------------------------------------------


def test_a_sound_entry_passes(tmp_path: Path) -> None:
    assert check_entry(entry(tmp_path)) == []


def test_a_theme_entry_passes_and_its_contrast_is_checked(tmp_path: Path) -> None:
    meta = manifest(
        "linen-dusk",
        kind="theme",
        title="Linen dusk",
        devices=["wall", "phone"],
        requires=[],
        demo={"device": "wall", "theme": "linen"},
        based_on="linen",
    )
    assert check_entry(entry(tmp_path, doc=theme_doc(), meta=meta)) == []
    unreadable = theme_doc()
    unreadable["tokens"]["stages"]["day"]["ink"] = unreadable["tokens"]["stages"]["day"]["paper"]
    other = tmp_path / "other"
    other.mkdir()
    problems = check_entry(entry(other, doc=unreadable, meta=meta))
    assert any("too hard to read" in p for p in problems), problems


def test_the_package_goes_through_the_servers_own_reader(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, doc=board_doc(name="<script>Counter</script>")))
    assert any("Homeframe refuses it" in p for p in problems), problems


def test_a_shipped_themes_id_is_refused(tmp_path: Path) -> None:
    meta = manifest("linen-dusk", kind="theme", requires=[], based_on="linen", devices=["wall"])
    problems = check_entry(entry(tmp_path, doc=theme_doc(id="linen"), meta=meta))
    assert any("shipped theme's id" in p for p in problems), problems


def test_the_license_must_be_free_and_match_the_package(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, meta=manifest(license="CC-BY-NC-4.0")))
    assert any("license" in p for p in problems), problems
    other = tmp_path / "b"
    other.mkdir()
    problems = check_entry(entry(other, meta=manifest(license="CC-BY-4.0")))
    assert any("licensed CC0-1.0, and gallery.json says CC-BY-4.0" in p for p in problems), problems


def test_the_kind_must_match_the_package(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, doc=theme_doc(id="counter-mornings")))
    assert any("is a theme, and gallery.json says board" in p for p in problems), problems


def test_requirements_come_from_the_feature_registry(tmp_path: Path) -> None:
    problems = check_entry(
        entry(tmp_path, meta=manifest(requires=["home_assistant", "flux_capacitor"]))
    )
    assert problems == [
        "counter-mornings/gallery.json: requires 'flux_capacitor', "
        "which the feature registry doesn't know"
    ]


def test_the_folder_holds_three_files_and_nothing_else(tmp_path: Path) -> None:
    folder = entry(tmp_path)
    (folder / "notes.txt").write_text("hi")
    assert any("notes.txt" in p for p in check_entry(folder))


def test_the_folder_name_is_the_id(tmp_path: Path) -> None:
    folder = entry(tmp_path)
    moved = folder.rename(tmp_path / "something-else")
    assert any("the folder is 'something-else'" in p for p in check_entry(moved))


def test_an_unknown_key_or_a_bad_handle_is_refused(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, meta=manifest(email="x")))
    assert any("email" in p for p in problems)
    other = tmp_path / "b"
    other.mkdir()
    problems = check_entry(entry(other, meta=manifest(author="not a handle")))
    assert any("author" in p for p in problems)
    third = tmp_path / "c"
    third.mkdir()
    problems = check_entry(entry(third, meta=manifest(author="a--b")))
    assert any("author" in p for p in problems)


def test_the_demo_link_uses_only_what_the_demo_has(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, meta=manifest(demo={"device": "eink"})))
    assert any("demo.device" in p for p in problems), problems
    other = tmp_path / "b"
    other.mkdir()
    problems = check_entry(
        entry(other, meta=manifest(demo={"device": "wall", "theme": "vaporwave"}))
    )
    assert any("no theme 'vaporwave'" in p for p in problems), problems


def test_devices_must_be_what_the_board_says(tmp_path: Path) -> None:
    problems = check_entry(entry(tmp_path, meta=manifest(devices=["tv"])))
    assert any("the board says tablet, wall" in p for p in problems), problems


# --- personal data -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Write to sam@example.test", "an email address"),
        ("Call 555-201-4477 for help", "a phone number"),
        ("Hub at 192.168.4.20", "an IP address"),
        ("Tag 3c:22:fb:01:9a:7e", "a MAC address"),
        ("Bound to light.emma_lamp", "a Home Assistant entity id"),
        ("Made at 14 Larkspur Lane", "a street address"),
        ("Pinned to 51.50721, -0.12755", "coordinates"),
        ("Key ghp_abcdefghijklmnop0123456789", "a sign-in key"),
        ("For Emma's room", "someone's own room or device"),
        ("Emma's Bedroom lamp", "someone's own room or device"),
        ("See homeframe-fan.com", "a web address"),
    ],
)
def test_personal_data_is_found(text: str, kind: str) -> None:
    assert kind in personal_data(text)


@pytest.mark.parametrize(
    "text",
    [
        "Timers first, then the lights and music.",
        "Fits 2 tiles all the way across, the same way every day.",
        "Designed in 2024 for a quiet place.",
        "The bedside clock: dark at rest, deep red at night, from 06:30 to 09:00.",
        "A kitchen tablet showing two timers and the lights.",
        "Warm paper by day, a low amber at night.",
    ],
)
def test_plain_words_are_not_personal_data(text: str) -> None:
    assert personal_data(text) == []


def test_personal_data_in_the_entry_or_the_package_is_refused(tmp_path: Path) -> None:
    problems = check_entry(
        entry(tmp_path, meta=manifest(description="For Emma's room, by the stairs."))
    )
    assert any("description looks like it holds someone's own room" in p for p in problems), (
        problems
    )
    other = tmp_path / "b"
    other.mkdir()
    problems = check_entry(
        entry(other, doc=board_doc(description="Call 555-201-4477 to borrow it."))
    )
    assert any("a phone number" in p for p in problems), problems


# --- the picture --------------------------------------------------------------------


def _png_with(chunk: bytes, data: bytes) -> bytes:
    blob = picture()
    body = chunk + data
    extra = struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    return blob[:-12] + extra + blob[-12:]


def test_a_clean_preview_passes() -> None:
    assert preview_problems(picture(), "preview.png") == []
    assert preview_problems(picture(fmt="WEBP"), "preview.webp") == []
    assert preview_problems(picture(fmt="JPEG"), "preview.jpg") == []


def test_a_preview_with_metadata_is_refused() -> None:
    problems = preview_problems(_png_with(b"tEXt", b"Comment\x00taken at home"), "preview.png")
    assert any("metadata (tEXt)" in p for p in problems), problems
    problems = preview_problems(picture(fmt="JPEG", exif=b"Exif\x00\x00GPS"), "preview.jpg")
    assert any("metadata" in p for p in problems), problems
    problems = preview_problems(picture(fmt="WEBP", exif=b"Exif\x00\x00GPS"), "preview.webp")
    assert any("metadata (EXIF)" in p for p in problems), problems


def test_a_preview_of_the_wrong_size_or_type_is_refused() -> None:
    assert any(
        "its longest side" in p for p in preview_problems(picture((640, 400)), "preview.png")
    )
    assert any(
        "its longest side" in p for p in preview_problems(picture((2400, 1500)), "preview.png")
    )
    assert any("isn't a PNG" in p for p in preview_problems(picture(fmt="JPEG"), "preview.png"))
    noisy = Image.effect_noise((1600, 1000), 120).convert("RGB")
    out = io.BytesIO()
    noisy.save(out, "PNG")
    assert any("at most 400 KB" in p for p in preview_problems(out.getvalue(), "preview.png"))


def test_the_preview_command_writes_a_clean_copy(tmp_path: Path) -> None:
    shot = tmp_path / "shot.png"
    shot.write_bytes(_png_with(b"tEXt", b"Comment\x00at home"))
    Image.open(io.BytesIO(shot.read_bytes())).resize((2560, 1600)).save(shot, "PNG", pnginfo=None)
    target = tmp_path / "preview.png"
    assert gallery._main(["preview", str(shot), str(target)]) == 0
    assert preview_problems(target.read_bytes(), "preview.png") == []
    assert Image.open(target).size == (1600, 1000)


def test_the_check_command_says_which_entries_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry(tmp_path)
    bad = entry(tmp_path, meta=manifest("broken-one", license="CC-BY-4.0"))
    assert gallery._main(["check", "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "ok   counter-mornings" in out and "FAIL broken-one" in out
    shutil.rmtree(bad)
    assert gallery._main(["check", "--root", str(tmp_path)]) == 0


# --- the published index --------------------------------------------------------------


def index_entry(**over: Any) -> dict[str, Any]:
    out = {
        "id": "counter-mornings",
        "kind": "board",
        "title": "Counter mornings",
        "author": "a-neighbor",
        "description": "Timers first.",
        "devices": ["tablet"],
        "requires": ["home_assistant"],
        "license": "CC0-1.0",
        "package": {
            "path": "counter-mornings/counter-mornings.homeframe",
            "sha256": "a" * 64,
            "size": 900,
        },
        "preview": {
            "path": "counter-mornings/preview.png",
            "width": 1200,
            "height": 750,
            "alt": "A tablet.",
        },
        "demo": {"device": "tablet", "room": "kitchen"},
        "based_on": None,
    }
    out.update(over)
    return out


def test_the_index_keeps_its_sound_entries_and_skips_the_rest() -> None:
    raw = {
        "format": gallery.INDEX_FORMAT,
        "entries": [
            index_entry(),
            index_entry(
                id="evil", package={"path": "../../etc/passwd", "sha256": "a" * 64, "size": 1}
            ),
            index_entry(id="elsewhere"),  # its files are another entry's folder
            index_entry(id="shouty", title="<b>Hi</b>"),
            index_entry(id="newer", future_field=True),  # a key a newer index adds is ignored
        ],
    }
    entries, skipped = parse_index(raw)
    assert [e.id for e in entries] == ["counter-mornings"]
    assert skipped == 4


def test_a_newer_index_field_is_ignored_not_fatal() -> None:
    newer = index_entry(id="newer", stars=12)
    newer["package"] = {**newer["package"], "path": "newer/newer.homeframe"}
    newer["preview"] = {**newer["preview"], "path": "newer/preview.png"}
    entries, skipped = parse_index({"format": gallery.INDEX_FORMAT, "entries": [newer]})
    assert [e.id for e in entries] == ["newer"] and skipped == 0


def test_something_that_is_not_an_index_is_refused() -> None:
    with pytest.raises(ValueError):
        parse_index({"format": "something-else", "entries": []})
    with pytest.raises(ValueError):
        parse_index([1, 2, 3])


def test_the_demo_link_carries_the_entry() -> None:
    entries, _ = parse_index({"format": gallery.INDEX_FORMAT, "entries": [index_entry()]})
    assert entries[0].demo_query() == {
        "device": "tablet",
        "room": "kitchen",
        "gallery": "counter-mornings",
    }


def test_the_index_the_project_publishes_is_one_every_homeframe_reads() -> None:
    """The docs site's index (tools/gallery/gallery_index.py, built from gallery/)
    read by the server's own reader: every entry, none skipped."""
    import importlib.util  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location(
        "gallery_index", ROOT / "tools" / "gallery" / "gallery_index.py"
    )
    assert spec and spec.loader
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    index = json.loads(builder.index_bytes(builder.build_index(GALLERY)))
    entries, skipped = parse_index(index)
    assert skipped == 0
    assert [e.id for e in entries] == sorted(p.name for p in GALLERY.iterdir() if p.is_dir())
    assert gallery.parse_revoked(index) == {
        item["fingerprint"]: item["reason"] for item in index.get("revoked_tiles", [])
    }
