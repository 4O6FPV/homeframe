"""Checks on the setup and boot branding kit (image/brand): files, no build.

    python3 -m pytest image/tests
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "image" / "brand"
UI = BRAND / "setup-ui"
BOOT = BRAND / "boot"

#: Words a person setting up a screen should never have to know.
JARGON = ("partition", "dhcp", "essid", "ssid", "bootloader", "kernel", "firmware")


def _strings() -> dict:
    return json.loads((UI / "strings.en.json").read_text(encoding="utf-8"))


def test_setup_ui_is_self_contained() -> None:
    """No build step and nothing fetched from anywhere but the page's own folder."""
    page = (UI / "index.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:src|href)="([^"]+)"', page):
        assert not re.match(r"[a-z]+:|//", ref), ref
        assert (UI / ref).is_file(), ref
    for path in [*UI.glob("*.css"), *UI.glob("*.js"), *UI.glob("js/*.js"), UI / "index.html"]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)", text), f"{path.name} names a network address"
        assert not re.search(r"^\s*(import|export)\s", text, re.M), f"{path.name}: a module needs a build or a server's say-so"
    css = (UI / "setup.css").read_text(encoding="utf-8")
    for ref in re.findall(r'url\("([^"]+)"\)', css):
        assert (UI / ref).is_file(), ref
    assert (UI / "fonts" / "OFL.txt").is_file()


def test_no_words_are_written_into_the_screens() -> None:
    """Every word a person reads comes from strings.en.json through t()."""
    page = (UI / "index.html").read_text(encoding="utf-8")
    body = re.sub(r"<(script|svg)\b.*?</\1>", "", page.split("<body>")[1], flags=re.S)
    assert re.sub(r"<[^>]+>", "", body).strip() == ""
    app = (UI / "js" / "app.js").read_text(encoding="utf-8")
    # text: and aria-label values are t(...) calls, data, or the product's name.
    for literal in re.findall(r"(?:text|'aria-label'|alt): '([^']*)'", app):
        assert literal == "Homeframe", literal


def test_strings_are_plain_words() -> None:
    strings = _strings()
    for key, value in strings.items():
        texts = list(value.values()) if isinstance(value, dict) else [value]
        for text in texts:
            assert text.strip() == text and text, key
            for word in JARGON:
                assert word not in text.lower(), f"{key}: says {word!r}"
            assert "!" not in text, f"{key}: no exclamation marks"
    # The erase confirmation says what is lost and that it cannot be undone.
    assert "erase" in strings["confirm.body"].lower() and "cannot be undone" in strings["confirm.body"]
    assert "{name}" in strings["confirm.title"] and "{name}" in strings["confirm.agree"]
    assert "USB stick" in strings["done.usb"]


def test_every_language_is_a_whole_catalog() -> None:
    """Another language says everything English says, with the same slots, and
    names itself (the first screen's list shows that name)."""
    english = _strings()
    assert english["_name"] == "English"
    catalogs = sorted(UI.glob("strings.*.json"))
    assert [p.name for p in catalogs] == ["strings.ar.json", "strings.en.json"]
    for path in catalogs:
        catalog = json.loads(path.read_text(encoding="utf-8"))
        assert catalog.get("_name"), path.name
        assert set(catalog) - {"_dir"} == set(english), path.name
        for key, value in english.items():
            mine = catalog[key]
            pairs = [(value["other"], text) for text in mine.values()] if isinstance(value, dict) else [(value, mine)]
            assert not isinstance(value, dict) or "other" in mine, key
            for source, text in pairs:
                assert isinstance(text, str) and text.strip() == text and text, f"{path.name}: {key}"
                assert set(re.findall(r"\{\w+\}", text)) <= set(re.findall(r"\{\w+\}", source)), f"{path.name}: {key}"
                assert "!" not in text, f"{path.name}: {key}"
    # The face that draws Arabic rides along: the stick has no system font for it.
    css = (UI / "setup.css").read_text(encoding="utf-8")
    assert "noto-sans-arabic-arabic.woff2" in css and "unicode-range" in css


def test_the_page_follows_the_design_language() -> None:
    css = (UI / "setup.css").read_text(encoding="utf-8")
    # The dark palette, verbatim (DESIGN-LANGUAGE.md, "Palette").
    for token in ("--paper: #0b0e13", "--card: #131920", "--ink: #eaeef4", "--dim: #8e9aa8", "--accent: #eda63f", "--alert: #e58272", "--ok: #58c295"):
        assert token in css, token
    # No drop shadows: an inset ring is the only box-shadow.
    for shadow in re.findall(r"box-shadow:\s*([^;]+);", css):
        assert shadow.strip().startswith("inset"), shadow
    assert "prefers-reduced-motion: reduce" in css
    assert ":focus-visible" in css
    assert ":hover" not in css, "nothing may depend on a pointer hovering"
    # Mirrors by itself: no physical sides outside the left-to-right keyboard and field.
    physical = re.findall(r"(?:margin|padding|border)-(?:left|right)\b|[^-]\b(?:left|right):", css)
    assert physical == [], physical
    assert "--touch: 3rem" in css and "font-size: clamp(16px" in css


def test_api_doc_names_every_call_the_page_makes() -> None:
    doc = (UI / "API.md").read_text(encoding="utf-8")
    backend = (UI / "js" / "backend.js").read_text(encoding="utf-8")
    calls = re.findall(r"call\('(GET|POST)', '([^']+)'", backend)
    assert len(calls) == 8
    for method, path in calls:
        assert f"{method} /api{path}" in doc, f"{method} /api{path}"
    for name in re.findall(r"^      (\w+): function", backend, re.M):
        assert f"`{name}(" in doc, name
    mock = (UI / "mock.js").read_text(encoding="utf-8")
    for name in re.findall(r"^    '([a-z0-9-]+)': function", mock, re.M):
        assert f"`{name}`" in doc, f"API.md does not list the mock state {name}"


def test_boot_pictures_and_themes_are_whole() -> None:
    grub = BOOT / "grub"
    for scale in ("1x", "2x"):
        assert (grub / f"logo-{scale}.png").is_file()
        pieces = sorted(p.name for p in (grub / f"select-{scale}").glob("select_*.png"))
        assert pieces == sorted(f"select_{n}.png" for n in ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se"))
        # Each piece is its square cell and nothing else: an extra see-through
        # row is stretched by GRUB into a dark strip inside the chosen entry.
        cell = 12 * int(scale[0])
        for piece in (grub / f"select-{scale}").glob("select_*.png"):
            head = piece.read_bytes()[:24]
            assert head[12:16] == b"IHDR", piece.name
            size = (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"))
            assert size == (cell, cell), f"{piece.name} is {size}"
    theme = BOOT / "plymouth" / "homeframe"
    script = (theme / "homeframe.script").read_text(encoding="utf-8")
    for name in re.findall(r'"([a-z0-9-]+\.png)"', script):
        assert (theme / name).is_file(), name
    conf = (theme / "homeframe.plymouth").read_text(encoding="utf-8")
    assert "ModuleName=script" in conf and "homeframe.script" in conf
    # Dark paper, and no words: nothing in the script draws text.
    assert "Image.Text" not in script
    assert "SetBackgroundTopColor(0.043, 0.055, 0.075)" in script
    readme = (BOOT / "README.md").read_text(encoding="utf-8")
    for needed in ("quiet", "splash", "loglevel=3", "vt.global_cursor_default=0", "grub-mkfont", "getty@tty1.service", "gfxpayload=keep"):
        assert needed in readme, needed


def test_shell_scripts_parse() -> None:
    for script in (BOOT / "grub" / "build-theme.sh", BRAND / "tools" / "shoot.sh"):
        subprocess.run(["sh" if script.name == "build-theme.sh" else "bash", "-n", str(script)], check=True)


@pytest.mark.skipif(not shutil.which("grub-mkfont"), reason="needs grub-mkfont")
@pytest.mark.parametrize("scale", [1, 2])
def test_grub_theme_builds(tmp_path: Path, scale: int) -> None:
    subprocess.run(["sh", str(BOOT / "grub" / "build-theme.sh"), str(tmp_path), str(scale)], check=True, capture_output=True)
    theme = (tmp_path / "theme.txt").read_text(encoding="utf-8")
    for name in re.findall(r'file = "([^"]+)"', theme):
        assert (tmp_path / name).is_file(), name
    assert (tmp_path / "select_c.png").is_file()
    fonts = {p.name for p in tmp_path.glob("*.pf2")}
    assert fonts == {f"homeframe-{22 * scale}.pf2", f"homeframe-{14 * scale}.pf2"}
    for size in re.findall(r'"Homeframe Sans Regular (\d+)"', theme):
        assert f"homeframe-{size}.pf2" in fonts
    assert 'desktop-color: "#0b0e13"' in theme
