"""Reading a `.homeframe` file someone else made (packages/reader.py).

The file is untrusted: everything here is a refusal the reader must make, or
a thing it must strip, before any of it reaches the admin or the house.
"""

from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile
from typing import Any

import pytest
from PIL import Image

from homeframe.packages import reader, schema
from homeframe.packages.reader import PackageRefused, read_package


def board(**over: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "kind": "homeframe-board",
        "version": 1,
        "id": "morning-kitchen",
        "name": "Mornings first",
        "description": "Timers and music first, then the lights.",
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
            "scenes": ["bright", "relax"],
            "settings": {"rest": "photo", "menu_hide": ["chores"]},
            "night_states": [],
        },
        "previews": [],
    }
    doc.update(over)
    return doc


def as_json(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc).encode()


def png(size: tuple[int, int] = (32, 24), mode: str = "RGB", **info: Any) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (200, 120, 40) if mode == "RGB" else 1).save(out, "PNG", **info)
    return out.getvalue()


def zipped(
    files: dict[str, bytes],
    *,
    manifest: dict[str, Any] | None = None,
    extra: list[zipfile.ZipInfo] | None = None,
) -> bytes:
    if manifest is None:
        manifest = {
            "kind": "homeframe-package",
            "version": 1,
            "contains": "homeframe-board",
            "files": [
                {
                    "path": path,
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "size": len(blob),
                    **({"license": "CC0-1.0"} if path.startswith("assets/") else {}),
                }
                for path, blob in files.items()
            ],
        }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for path, blob in files.items():
            # Pictures are stored, as a packer would: they are compressed already.
            zf.writestr(path, blob, zipfile.ZIP_STORED if path.startswith("assets/") else None)
        for info in extra or []:
            zf.writestr(info, b"x")
    return out.getvalue()


def refused(data: bytes) -> str:
    with pytest.raises(PackageRefused) as caught:
        read_package(data)
    return str(caught.value)


# --- the happy paths -----------------------------------------------------------


def test_a_plain_json_board_reads() -> None:
    package = read_package(as_json(board()))
    assert package.doc.name == "Mornings first"
    assert [t.widget for t in package.doc.layout.tiles] == ["timer", "lights"]
    assert package.sha256 == hashlib.sha256(as_json(board())).hexdigest()
    assert package.notes == []


def test_a_zip_with_a_preview_image_reads_and_the_image_is_reencoded() -> None:
    picture = png(exif=b"Exif\x00\x00GPS-secret")
    doc = board(previews=["assets/preview.png"])
    package = read_package(zipped({"board.json": as_json(doc), "assets/preview.png": picture}))
    assert list(package.assets) == ["preview.webp"]
    out = package.assets["preview.webp"]
    assert out[:4] == b"RIFF" and out[8:12] == b"WEBP"
    assert b"GPS-secret" not in out, "metadata never survives the re-encode"
    assert package.doc.previews == ["assets/preview.webp"]


def test_the_json_schema_is_strict_and_published() -> None:
    published = schema.json_schema()
    assert published["additionalProperties"] is False
    assert published["properties"]["kind"]["const"] == "homeframe-board"


# --- size, shape and type --------------------------------------------------------


def test_a_file_over_5_mb_is_refused_before_anything_is_read() -> None:
    assert "5 MB" in refused(b"PK\x03\x04" + b"\0" * (5 * 1024 * 1024))


def test_a_file_that_is_neither_json_nor_zip_is_refused() -> None:
    assert "isn't a Homeframe file" in refused(b"\x89PNG\r\n\x1a\nnot a board")
    assert "isn't a Homeframe file" in refused(b"kind: homeframe-board\nversion: 1\n")


def test_an_extra_key_is_refused() -> None:
    assert "script" in refused(as_json(board(script="alert(1)")))
    doc = board()
    doc["layout"]["settings"]["css"] = "body{}"
    assert "css" in refused(as_json(doc))


def test_types_are_not_coerced() -> None:
    assert "version" in refused(as_json(board(version="1")))
    doc = board()
    doc["roles"]["timer"]["optional"] = "yes"
    assert "optional" in refused(as_json(doc))


def test_duplicate_keys_and_non_finite_numbers_are_refused() -> None:
    text = as_json(board())[:-1] + b', "name": "Again"}'
    assert "twice" in refused(text)
    assert "isn't valid JSON" in refused(
        as_json(board()).replace(b'"version": 1', b'"version": NaN')
    )


def test_deep_nesting_is_refused_not_crashed() -> None:
    assert "isn't valid JSON" in refused(b'{"kind": ' + b"[" * 100_000 + b"]" * 100_000 + b"}")


# --- strings --------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        "javascript:alert(1)",
        "see https://example.invalid/x",
        "www.example.invalid",
        "background: url(x)",
        "@import 'x'",
        "expression(alert(1))",
        "data:text/html;base64,AAAA",
        "bell\x07",
        "right\u202eto left",
        "",
        "x" * 61,
    ],
)
def test_a_string_with_markup_a_url_or_control_characters_is_refused(name: str) -> None:
    assert "name" in refused(as_json(board(name=name)))


def test_strings_are_normalised_and_trimmed() -> None:
    package = read_package(as_json(board(name="  Cafe\u0301 board  ")))
    assert package.doc.name == "Café board"


def test_a_role_name_and_widget_are_words_only() -> None:
    doc = board()
    doc["roles"]["__proto__"] = {"describe": "x", "optional": True}
    assert "roles" in refused(as_json(doc))
    doc = board()
    doc["layout"]["tiles"][0]["widget"] = "../../etc"
    assert "widget" in refused(as_json(doc))


def test_a_tile_bound_to_no_role_is_refused() -> None:
    doc = board()
    doc["layout"]["tiles"][0]["bind"] = "nothing"
    assert "nothing" in refused(as_json(doc))


def test_settings_are_enums_only() -> None:
    doc = board()
    doc["layout"]["settings"]["rest"] = "video"
    assert "rest" in refused(as_json(doc))
    doc = board()
    doc["layout"]["settings"]["menu_hide"] = ["settings"]
    assert "menu_hide" in refused(as_json(doc))


# --- versions --------------------------------------------------------------------


def test_a_future_format_version_is_refused_in_words() -> None:
    assert "newer Homeframe" in refused(as_json(board(version=2)))


def test_a_board_needing_a_newer_homeframe_is_refused_in_words() -> None:
    message = refused(as_json(board(min_homeframe="99.0.0")))
    assert "Homeframe 99.0.0" in message


def test_an_older_format_is_migrated(monkeypatch: pytest.MonkeyPatch) -> None:
    def from_0(doc: dict[str, Any]) -> dict[str, Any]:
        doc = dict(doc)
        doc["release"] = doc.pop("edition")
        doc["version"] = 1
        return doc

    monkeypatch.setitem(reader.MIGRATIONS, 0, from_0)
    old = board(version=0, edition="2.0.0")
    del old["release"]
    assert read_package(as_json(old)).doc.release == "2.0.0"


def test_an_unknown_widget_keeps_its_slot_with_a_note() -> None:
    doc = board()
    doc["layout"]["tiles"][0]["widget"] = "hologram"
    package = read_package(as_json(doc))
    assert [t.widget for t in package.doc.layout.tiles] == ["hologram", "lights"]
    assert package.notes == ["1 tile needs a newer Homeframe (hologram), so it stays empty."]


def test_an_unknown_kind_is_refused() -> None:
    assert "board" in refused(as_json(board(kind="homeframe-recipe")))
    # A board's body under the theme's kind is read as a theme, and refused as one.
    assert "This theme can't be used" in refused(as_json(board(kind="homeframe-theme")))


# --- zip guards --------------------------------------------------------------------


def _zip_with_name(name: str) -> bytes:
    # zipfile cuts a written name at a NUL, so the NUL is patched in afterwards.
    placeholder = name.replace("\x00", "\x7f")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("board.json", as_json(board()))
        zf.writestr(placeholder, b"payload")
    data = out.getvalue()
    return data.replace(placeholder.encode(), name.encode()) if placeholder != name else data


@pytest.mark.parametrize(
    "name",
    [
        "../evil.json",
        "assets/../../evil.png",
        "/etc/passwd",
        "C:/x.png",
        "assets\\x.png",
        "assets/x.png\x00.json",
        "assets/sub/x.png",
        "notes.txt",
        ".hidden",
    ],
)
def test_zip_slip_and_unexpected_names_are_refused(name: str) -> None:
    assert "isn't allowed" in refused(_zip_with_name(name))


def test_a_symlink_entry_is_refused() -> None:
    link = zipfile.ZipInfo("assets/preview.png")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    data = zipped({"board.json": as_json(board())}, extra=[link])
    assert "isn't allowed" in refused(data)


def test_a_zip_bomb_is_refused_by_its_ratio_before_decompressing() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr("board.json", b" " * (200 * 1024))
    assert "compressed" in refused(out.getvalue())


def test_too_many_files_are_refused() -> None:
    files = {"board.json": as_json(board())}
    files.update({f"assets/p{i}.png": png() for i in range(25)})
    assert "25 files" in refused(zipped(files))


def test_an_oversized_image_is_refused() -> None:
    noisy = Image.effect_noise((1100, 1100), 100).convert("RGB")
    out = io.BytesIO()
    noisy.save(out, "PNG")
    assert len(out.getvalue()) > 2 * 1024 * 1024 or pytest.skip("noise compressed too well")
    files = {
        "board.json": as_json(board(previews=["assets/big.png"])),
        "assets/big.png": out.getvalue(),
    }
    assert "2 MB" in refused(zipped(files))


def test_a_huge_image_by_pixels_is_refused() -> None:
    files = {
        "board.json": as_json(board(previews=["assets/wide.png"])),
        "assets/wide.png": png((9000, 9000), mode="1"),
    }
    assert "too large" in refused(zipped(files))


def test_a_magic_bytes_mismatch_is_refused() -> None:
    files = {
        "board.json": as_json(board(previews=["assets/preview.png"])),
        "assets/preview.png": b"\xff\xd8\xff\xe0" + b"\0" * 64,
    }
    assert "isn't a PNG" in refused(zipped(files))
    files = {
        "board.json": as_json(board(previews=["assets/preview.webp"])),
        "assets/preview.webp": b"<svg onload=alert(1)>",
    }
    assert "isn't a WebP" in refused(zipped(files))


def test_a_font_in_a_board_package_is_refused() -> None:
    files = {"board.json": as_json(board()), "assets/face.woff2": b"wOF2" + b"\0" * 64}
    assert "isn't allowed" in refused(zipped(files))


def test_a_sha256_mismatch_is_refused() -> None:
    files = {"board.json": as_json(board())}
    manifest = {
        "kind": "homeframe-package",
        "version": 1,
        "contains": "homeframe-board",
        "files": [{"path": "board.json", "sha256": "0" * 64, "size": len(files["board.json"])}],
    }
    assert "doesn't match" in refused(zipped(files, manifest=manifest))


def test_a_file_the_manifest_does_not_list_is_refused() -> None:
    files = {"board.json": as_json(board()), "assets/p.png": png()}
    manifest = {
        "kind": "homeframe-package",
        "version": 1,
        "contains": "homeframe-board",
        "files": [
            {
                "path": "board.json",
                "sha256": hashlib.sha256(files["board.json"]).hexdigest(),
                "size": len(files["board.json"]),
            }
        ],
    }
    assert "manifest" in refused(zipped(files, manifest=manifest))


def test_a_preview_naming_a_missing_asset_is_refused() -> None:
    files = {"board.json": as_json(board(previews=["assets/none.png"]))}
    assert "none.png" in refused(zipped(files))


def test_an_encrypted_entry_is_refused() -> None:
    data = bytearray(zipped({"board.json": as_json(board())}))
    # Set the "encrypted" flag on every local and central header.
    for sig, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = data.find(sig)
        while at != -1:
            data[at + offset] |= 0x01
            at = data.find(sig, at + 4)
    assert "encrypted" in refused(bytes(data))


def test_the_committed_schema_file_is_the_one_the_code_makes() -> None:
    from pathlib import Path

    committed = Path(__file__).parents[3] / "docs" / "schema" / "homeframe-board-v1.json"
    assert json.loads(committed.read_text()) == schema.json_schema(), (
        "regenerate docs/schema/homeframe-board-v1.json from packages/schema.py"
    )


# --- from the security review -------------------------------------------------------


def test_a_lone_surrogate_in_a_key_is_a_refusal_that_can_be_sent() -> None:
    text = b'{"kind": "homeframe-board", "\\ud800": 1, "\\ud800": 2}'
    message = refused(text)
    message.encode("utf-8")  # a JSON response must be able to carry it


def test_a_refusal_never_echoes_a_huge_key() -> None:
    assert len(refused(as_json(board(**{"k" * 100_000: 1})))) < 400


@pytest.mark.parametrize("name", ["‍", "ㅤㅤ", "⠀", "a b", "a" + "́" * 59])
def test_an_invisible_or_line_breaking_name_is_refused(name: str) -> None:
    assert "name" in refused(as_json(board(name=name)))


def test_two_pictures_with_one_name_are_refused() -> None:
    doc = board(previews=["assets/a.png", "assets/a.jpg"])
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "JPEG")
    files = {"board.json": as_json(doc), "assets/a.png": png(), "assets/a.jpg": out.getvalue()}
    assert "twice" in refused(zipped(files))


def test_a_flat_picture_deflated_by_a_real_packer_is_not_a_bomb() -> None:
    picture = png((2048, 2048))
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as zf:
        doc = as_json(board(previews=["assets/flat.png"]))
        manifest = {
            "kind": "homeframe-package",
            "version": 1,
            "contains": "homeframe-board",
            "files": [
                {"path": "board.json", "sha256": hashlib.sha256(doc).hexdigest(), "size": len(doc)},
                {
                    "path": "assets/flat.png",
                    "sha256": hashlib.sha256(picture).hexdigest(),
                    "size": len(picture),
                },
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("board.json", doc)
        zf.writestr("assets/flat.png", picture)
    assert list(read_package(data.getvalue()).assets) == ["flat.webp"]


# --- themes --------------------------------------------------------------------------

CATALOG = reader.__file__.rsplit("/packages/", 1)[0] + "/themes/catalog"


def theme(**over: Any) -> dict[str, Any]:
    """A shared theme: the shipped Clear, under a name of its own."""
    with open(f"{CATALOG}/clear.json", encoding="utf-8") as handle:
        doc: dict[str, Any] = json.load(handle)
    doc.update(
        {
            "id": "harbor-light",
            "name": "Harbor light",
            "author": "a-neighbor",
            "min_homeframe": "0.1.0",
        }
    )
    doc.update(over)
    return doc


def theme_zip(doc: dict[str, Any], *, extra: dict[str, bytes] | None = None) -> bytes:
    files = {"theme.json": as_json(doc), **(extra or {})}
    manifest = {
        "kind": "homeframe-package",
        "version": 1,
        "contains": "homeframe-theme",
        "files": [
            {"path": path, "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob)}
            for path, blob in files.items()
        ],
    }
    return zipped(files, manifest=manifest)


def test_a_plain_json_theme_reads() -> None:
    package = read_package(as_json(theme()))
    assert isinstance(package, reader.ThemePackage)
    assert package.theme.id == "harbor-light"
    assert package.theme.name == "Harbor light"
    assert package.sha256 == hashlib.sha256(as_json(theme())).hexdigest()


def test_a_zipped_theme_reads() -> None:
    package = read_package(theme_zip(theme()))
    assert isinstance(package, reader.ThemePackage)
    assert package.theme.tokens.stages.day.paper == theme()["tokens"]["stages"]["day"]["paper"]


def test_every_shipped_theme_reads_as_a_shared_file() -> None:
    import glob

    for path in sorted(glob.glob(f"{CATALOG}/*.json")):
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
        doc["min_homeframe"] = "0.1.0"
        assert isinstance(read_package(as_json(doc)), reader.ThemePackage), path


def test_a_theme_for_a_newer_homeframe_is_refused() -> None:
    assert "newer Homeframe" in refused(as_json(theme(version=2)))
    assert "needs Homeframe 9.0.0" in refused(as_json(theme(min_homeframe="9.0.0")))


def test_a_themes_words_follow_the_boards_plain_text_rule() -> None:
    assert "markup" in refused(as_json(theme(name="<b>Harbor</b>")))
    assert "web address" in refused(as_json(theme(description="See www.example.test for more")))
    assert "notes.line" in refused(as_json(theme(notes={"line": "Calm \u202eevening"})))
    assert "control" in refused(as_json(theme(author="a\u200bneighbor")))


def test_a_theme_is_read_without_coercion_or_extra_keys() -> None:
    doc = theme()
    doc["tokens"]["type"]["display_weight"] = "700"
    assert "This theme can't be used" in refused(as_json(doc))
    assert "isn't part of the format" in refused(as_json(theme(css="body{}")))
    bad = theme()
    bad["tokens"]["stages"]["day"]["paper"] = "url(x)"
    assert "This theme can't be used" in refused(as_json(bad))


def test_a_theme_package_carries_no_pictures_and_one_document() -> None:
    assert "can't carry pictures" in refused(theme_zip(theme(), extra={"assets/p.png": png()}))
    both = zipped({"board.json": as_json(board()), "theme.json": as_json(theme())})
    assert "one board.json or theme.json" in refused(both)
    # The manifest says theme; the package holds a board.
    mismatched = zipped(
        {"board.json": as_json(board())},
        manifest={
            "kind": "homeframe-package",
            "version": 1,
            "contains": "homeframe-theme",
            "files": [
                {
                    "path": "board.json",
                    "sha256": hashlib.sha256(as_json(board())).hexdigest(),
                    "size": len(as_json(board())),
                }
            ],
        },
    )
    assert "has none" in refused(mismatched)


def test_a_zipped_theme_json_that_is_a_board_is_refused() -> None:
    assert "isn't a Homeframe theme" in refused(theme_zip(board()))
