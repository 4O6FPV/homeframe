"""The community gallery's published index and its page on the docs site.

    python3 gallery_index.py build GALLERY_DIR OUT_DIR

Each entry of the gallery (the repository's gallery/ folder, docs/SUBMIT-TO-GALLERY.md)
is a folder `gallery/<id>/` with exactly three files: `gallery.json` (what the
entry is: format `homeframe-gallery/v1`), the `.homeframe` package it names,
and the preview picture it names. The backend's validator
(`python -m homeframe.packages.gallery check`) is what judges an entry, with
the same strict reader the server uses; it runs in CI before anything merges.
This module only publishes what passed, so it checks no more than it must
not get wrong: the files exist, the JSON reads, and no name leaves its folder.

A custom tile (`"kind": "tile"`) is an `.hftile` file instead, with its
source in `source/` and the maintainers' `signature.json` beside it
(docs/CUSTOM-TILES.md). Its index entry carries `tile`: the version and
fingerprint read from the file here, and the signature as it was committed.
This module does not verify the signature (that needs `cryptography`): the
backend's check does before anything merges, and every Homeframe does again
before it lists or installs the tile. A tile with no signature is not
published at all. `gallery/revoked-tiles.json` (each withdrawal signed,
checked by the backend's check and by every Homeframe) becomes the index's
`revoked_tiles`.

`build` writes OUT_DIR/index.json (format `homeframe-gallery-index/v1`, entries
sorted by id, no timestamps: the same gallery always makes the same bytes) and
copies each entry's package and preview to OUT_DIR/<id>/. Each theme is also
published compiled, as OUT_DIR/<id>/theme.json (what a screen wears: the server's
`/api/themes/<id>` `compiled`), so the in-browser demo (frontend/demo/landing.js,
`?gallery=<id>`) shows that theme itself; compiling needs the backend and its
pydantic, so without them `build` publishes no theme.json. A Homeframe server
reads `<base>/index.json` and then `<base>/<package.path>` and
`<base>/<preview.path>` (backend api/gallery.py); the docs site serves the
same files under gallery/ (tools/mkdocs/hooks.py), beside the page
`render_page` makes.

Standard library only, so the docs build and the admin crawl can run it with
nothing installed; PyYAML (which MkDocs brings) only names the integrations, and
the backend (with pydantic, which docs/requirements.txt brings) compiles the themes.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import shutil
import struct
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlencode

ENTRY_FORMAT = "homeframe-gallery/v1"
INDEX_FORMAT = "homeframe-gallery-index/v1"
ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "backend" / "homeframe" / "features" / "registry.yaml"
CATALOG = ROOT / "backend" / "homeframe" / "themes" / "catalog"

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
_FILE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
PREVIEW_TYPES = {".png": "png", ".webp": "webp", ".jpg": "jpeg", ".jpeg": "jpeg"}
DEVICES = {"wall": "Wall", "tablet": "Tablet", "phone": "Phone", "tv": "TV", "eink": "E-ink"}
KINDS = {"board": "Board", "theme": "Theme", "tile": "Custom tile"}
TILE_FILES = ("manifest.json", "tile.js", "tile.css")
SIGNATURE_FORMAT = "homeframe-tile-signature/v1"
REVOKED_FILE = "revoked-tiles.json"
REVOKED_FORMAT = "homeframe-tile-revocations/v1"
DEMO_KEYS = ("device", "room", "theme", "phase", "solo")


class GalleryError(ValueError):
    """The gallery folder can't be published as it is; the message says why."""


# --- pictures ----------------------------------------------------------------


def image_size(data: bytes, kind: str) -> tuple[int, int]:
    """A PNG's, WebP's or JPEG's width and height, from its header."""
    if kind == "png":
        if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            raise GalleryError("not a PNG picture")
        return struct.unpack(">II", data[16:24])
    if kind == "webp":
        if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            raise GalleryError("not a WebP picture")
        chunk = data[12:16]
        if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and data[20:21] == b"\x2f":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        raise GalleryError("a WebP picture of a kind this can't read")
    if kind == "jpeg":
        if data[:2] != b"\xff\xd8":
            raise GalleryError("not a JPEG picture")
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                raise GalleryError("a damaged JPEG picture")
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return w, h
            i += 2 + length
        raise GalleryError("a JPEG picture with no size")
    raise GalleryError(f"pictures of type {kind} aren't published")


# --- entries -----------------------------------------------------------------


def _file_in(folder: Path, name: object, what: str) -> Path:
    if not isinstance(name, str) or not _FILE.fullmatch(name) or ".." in name:
        raise GalleryError(f"{folder.name}: its {what} must be a plain file name in its folder")
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise GalleryError(f"{folder.name}: its {what} {name} is not there")
    return path


def _entry(folder: Path) -> dict:
    try:
        meta = json.loads((folder / "gallery.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise GalleryError(f"{folder.name}: has no gallery.json") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GalleryError(f"{folder.name}: gallery.json isn't valid JSON ({error})") from None
    if not isinstance(meta, dict) or meta.get("format") != ENTRY_FORMAT:
        raise GalleryError(f"{folder.name}: gallery.json isn't {ENTRY_FORMAT}")
    if meta.get("id") != folder.name or not _ID.fullmatch(folder.name):
        raise GalleryError(f"{folder.name}: the folder and the id in gallery.json must be the same")
    if meta.get("kind") not in KINDS:
        raise GalleryError(f"{folder.name}: kind must be board, theme or tile")
    package = _file_in(folder, meta.get("package"), "package")
    suffix = ".hftile" if meta["kind"] == "tile" else ".homeframe"
    if package.suffix != suffix:
        raise GalleryError(f"{folder.name}: the package must be a {suffix} file")
    preview = _file_in(folder, meta.get("preview"), "preview")
    kind = PREVIEW_TYPES.get(preview.suffix.lower())
    if kind is None:
        raise GalleryError(f"{folder.name}: the preview must be a PNG, WebP or JPEG picture")
    picture = preview.read_bytes()
    try:
        width, height = image_size(picture, kind)
    except (GalleryError, struct.error) as error:
        raise GalleryError(f"{folder.name}: {preview.name} is {error}") from None
    blob = package.read_bytes()
    demo = meta.get("demo")
    if demo is not None and not isinstance(demo, dict):
        raise GalleryError(f"{folder.name}: demo must be an object or null")
    tile = _tile(folder, blob) if meta["kind"] == "tile" else None
    out = {
        "id": meta["id"],
        "kind": meta["kind"],
        "title": str(meta.get("title", "")),
        "author": str(meta.get("author", "")),
        "description": str(meta.get("description", "")),
        "devices": [str(d) for d in meta.get("devices") or []],
        "requires": [str(r) for r in meta.get("requires") or []],
        "license": str(meta.get("license", "")),
        "package": {
            "path": f"{meta['id']}/{package.name}",
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size": len(blob),
        },
        "preview": {
            "path": f"{meta['id']}/{preview.name}",
            "width": width,
            "height": height,
            "alt": str(meta.get("preview_alt", "")),
        },
        "demo": {k: demo[k] for k in DEMO_KEYS if k in demo} if demo else None,
        "based_on": meta.get("based_on"),
    }
    if tile is not None:
        out["demo"] = None
        out["based_on"] = None
        out["tile"] = tile
    return out


def tile_fingerprint(parts: dict[str, bytes]) -> str:
    """A tile's fingerprint (backend tiles/package.py `content_hash`)."""
    digest = hashlib.sha256()
    for name in TILE_FILES:
        data = parts.get(name, b"")
        digest.update(f"{name}:{len(data)}\n".encode())
        digest.update(data)
    return digest.hexdigest()


def _tile(folder: Path, blob: bytes) -> dict:
    """A tile entry's claim (version, fingerprint) and its signature."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            parts = {
                name: archive.read(name)
                for name in TILE_FILES
                if name in archive.namelist() and archive.getinfo(name).file_size <= 256 * 1024
            }
        manifest = json.loads(parts["manifest.json"])
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError, OSError) as error:
        raise GalleryError(f"{folder.name}: its .hftile can't be read ({error})") from None
    if manifest.get("id") != folder.name:
        raise GalleryError(f"{folder.name}: the tile's id must be the folder's name")
    try:
        signature = json.loads((folder / "signature.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise GalleryError(f"{folder.name}: the tile isn't signed; it can't be published") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GalleryError(f"{folder.name}: signature.json isn't valid JSON ({error})") from None
    if not isinstance(signature, dict) or signature.get("format") != SIGNATURE_FORMAT:
        raise GalleryError(f"{folder.name}: signature.json isn't {SIGNATURE_FORMAT}")
    return {
        "version": str(manifest.get("version", "")),
        "fingerprint": tile_fingerprint(parts),
        "key": str(signature.get("key", "")),
        "signature": str(signature.get("signature", "")),
    }


def revoked_tiles(gallery: Path) -> list[dict]:
    """gallery/revoked-tiles.json's list, as the index carries it."""
    path = gallery / REVOKED_FILE
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GalleryError(f"{REVOKED_FILE} isn't valid JSON ({error})") from None
    if not isinstance(raw, dict) or raw.get("format") != REVOKED_FORMAT:
        raise GalleryError(f"{REVOKED_FILE} isn't {REVOKED_FORMAT}")
    return [
        {k: str(item.get(k, "")) for k in ("fingerprint", "reason", "key", "signature")}
        for item in raw.get("revoked") or []
        if isinstance(item, dict)
    ]


def folders(gallery: Path) -> list[Path]:
    if not gallery.is_dir():
        raise GalleryError(f"{gallery} is not a folder")
    return sorted(p for p in gallery.iterdir() if p.is_dir() and not p.name.startswith("."))


def build_index(gallery: Path) -> dict:
    entries = [_entry(folder) for folder in folders(gallery)]
    index = {"format": INDEX_FORMAT, "entries": sorted(entries, key=lambda e: e["id"])}
    revoked = revoked_tiles(gallery)
    if revoked:
        index["revoked_tiles"] = sorted(revoked, key=lambda r: r["fingerprint"])
    return index


def index_bytes(index: dict) -> bytes:
    return (json.dumps(index, indent=2, ensure_ascii=False, sort_keys=False) + "\n").encode("utf-8")


def files_of(gallery: Path, index: dict) -> list[tuple[str, Path]]:
    """Every file the site publishes beside index.json: (path under gallery/, source)."""
    out = []
    for entry in index["entries"]:
        for part in ("package", "preview"):
            rel = entry[part]["path"]
            out.append((rel, gallery / rel))
    return out


# --- compiled themes (for the demo) --------------------------------------------


#: Where an entry's compiled theme is published, beside its package and preview.
COMPILED_THEME = "theme.json"


def _theme_compiler():
    """The backend's own reader and compiler, or None where it can't be imported
    (no pydantic): a theme is read as strictly as an import reads it, then compiled
    as the server compiles it, so the demo wears what Homeframe would."""
    backend = str(ROOT / "backend")
    if backend not in sys.path:
        sys.path.append(backend)
    try:
        from homeframe.packages.reader import theme_document  # noqa: PLC0415 - optional
        from homeframe.themes.derive import compile_theme  # noqa: PLC0415 - optional
    except ImportError:
        return None
    return lambda raw: compile_theme(theme_document(raw))


def compiled_themes(gallery: Path, index: dict, *, required: bool = False) -> list[tuple[str, bytes]]:
    """Each theme entry's compiled theme: (path under gallery/, JSON bytes).

    Empty where the backend can't be imported, unless `required` (the docs site,
    which publishes the demo beside the gallery): then that is a GalleryError."""
    themes = [e for e in index["entries"] if e["kind"] == "theme"]
    if not themes:
        return []
    compile_ = _theme_compiler()
    if compile_ is None:
        if required:
            raise GalleryError("compiling the themes needs the backend's pydantic "
                               "(pip install -r docs/requirements.txt)")
        return []
    out = []
    for entry in themes:
        raw = json.loads((gallery / entry["package"]["path"]).read_text(encoding="utf-8"))
        try:
            compiled = compile_(raw)
        except Exception as error:  # noqa: BLE001 - the reader's refusal says why
            raise GalleryError(f"{entry['id']}: its theme can't be compiled ({error})") from None
        body = json.dumps(compiled, ensure_ascii=False, separators=(",", ":"))
        out.append((f"{entry['id']}/{COMPILED_THEME}", body.encode("utf-8")))
    return out


def write_site(gallery: Path, out: Path) -> dict:
    index = build_index(gallery)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.json").write_bytes(index_bytes(index))
    for rel, source in files_of(gallery, index):
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for rel, body in compiled_themes(gallery, index):
        (out / rel).write_bytes(body)
    return index


# --- the docs page -----------------------------------------------------------


def dependency_names(registry: Path = REGISTRY) -> dict[str, str]:
    """Dependency id -> its name, from the feature registry (PyYAML if present)."""
    try:
        import yaml  # noqa: PLC0415 - optional
    except ImportError:
        return {}
    try:
        data = yaml.safe_load(registry.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return {d["id"]: d["name"] for d in data.get("dependencies") or [] if "id" in d and "name" in d}


def theme_names(catalog: Path = CATALOG) -> dict[str, str]:
    out = {}
    for path in sorted(catalog.glob("*.json")):
        try:
            theme = json.loads(path.read_text(encoding="utf-8"))
            out[theme["id"]] = theme["name"]
        except (OSError, ValueError, KeyError):
            continue
    return out


def demo_link(entry: dict) -> str:
    """The demo, showing this entry: what its `demo` names, and `gallery=<id>`, from
    which the demo finds the rest (a board's closest room and screen, a theme itself)."""
    demo = entry.get("demo") or {}
    query = {k: demo[k] for k in ("device", "room", "theme", "phase") if demo.get(k)}
    if entry["kind"] == "theme":
        # The demo wears the theme itself (its compiled theme.json), not the one it starts from.
        query.pop("theme", None)
    if demo.get("solo"):
        query["solo"] = "1"
    query["gallery"] = entry["id"]
    return f"../demo/?{urlencode(query)}"


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def _card(entry: dict, deps: dict[str, str], themes: dict[str, str]) -> str:
    needs = [deps.get(r, r) for r in entry["requires"]]
    devices = [DEVICES.get(d, d) for d in entry["devices"]]
    preview = entry["preview"]
    link = demo_link(entry)
    package = entry["package"]
    file_name = package["path"].rsplit("/", 1)[-1]
    lines = [
        f'<li class="hf-card" id="{_e(entry["id"])}" data-kind="{_e(entry["kind"])}" '
        f'data-devices="{_e(" ".join(entry["devices"]))}" data-requires="{_e(" ".join(entry["requires"]))}">',
        f'<img class="hf-card__preview" src="{_e(preview["path"])}" alt="{_e(preview["alt"])}" '
        f'width="{preview["width"]}" height="{preview["height"]}" loading="lazy" decoding="async">',
        '<div class="hf-card__body">',
        f'<p class="hf-card__kind">{_e(KINDS[entry["kind"]])}</p>',
        f'<h2 class="hf-card__title">{_e(entry["title"])}</h2>',
        f'<p class="hf-card__by">By <a href="https://github.com/{_e(entry["author"])}" rel="noopener">'
        f'@{_e(entry["author"])}</a> · {_e(entry["license"])}</p>',
        f'<p class="hf-card__about">{_e(entry["description"])}</p>',
        '<dl class="hf-card__facts">',
        f'<dt>Screens</dt><dd>{_e(", ".join(devices))}</dd>',
        f'<dt>Needs</dt><dd>{_e(", ".join(needs)) if needs else "Nothing beyond Homeframe"}</dd>',
    ]
    if entry["kind"] == "tile":
        lines.append(f'<dt>Version</dt><dd>{_e(entry["tile"]["version"])}</dd>')
    if entry["kind"] == "theme" and entry.get("based_on"):
        lines.append(f'<dt>Starts from</dt><dd>{_e(themes.get(entry["based_on"], entry["based_on"]))}</dd>')
    lines.append("</dl>")
    lines.append('<div class="hf-card__actions">')
    if entry["kind"] != "tile":
        lines.append(f'<a class="md-button md-button--primary" href="{_e(link)}">Try in the demo</a>')
    lines.append(
        f'<a class="md-button" href="{_e(package["path"])}" download="{_e(file_name)}">Download</a>'
    )
    lines.append("</div>")
    if entry["kind"] == "tile":
        lines.append(
            '<details class="hf-card__install"><summary>Install</summary>'
            "<p>In Homeframe, switch on <strong>Custom tiles</strong>, open <strong>Design → Gallery</strong>, "
            f"find <strong>{_e(entry['title'])}</strong> and choose <strong>Install</strong>. "
            "Homeframe checks the maintainers' signature, then shows everything the tile asks for "
            "before anything is installed.</p>"
            f'<p class="hf-card__sum">Fingerprint: <code>{_e(entry["tile"]["fingerprint"])}</code></p>'
            "</details>"
        )
        lines.append("</div></li>")
        return "\n".join(lines)
    lines.append(
        '<details class="hf-card__install"><summary>Install</summary>'
        "<p>In Homeframe, open <strong>Design → Gallery</strong>, find "
        f"<strong>{_e(entry['title'])}</strong> and choose <strong>Install</strong>. "
        "You see what it holds and what it will change before anything is installed.</p>"
        f"<p>Or download <code>{_e(file_name)}</code> and import it under "
        "<strong>Design → Templates → Import a file…</strong></p>"
        f'<p class="hf-card__sum">Checksum (SHA-256): <code>{_e(package["sha256"])}</code></p>'
        "</details>"
    )
    lines.append("</div></li>")
    return "\n".join(lines)


def render_page(index: dict, deps: dict[str, str] | None = None,
                themes: dict[str, str] | None = None) -> str:
    """The Gallery page's Markdown: an intro, the filters and a card per entry."""
    deps = dependency_names() if deps is None else deps
    themes = theme_names() if themes is None else themes
    entries = index["entries"]
    used_devices = [d for d in DEVICES if any(d in e["devices"] for e in entries)]
    used_needs = sorted({r for e in entries for r in e["requires"]}, key=lambda r: deps.get(r, r).lower())
    count = len(entries)
    out = [
        "# Gallery",
        "",
        "Boards, themes and custom tiles made by Homeframe people, ready to install. Every entry is "
        "checked before it is published: the same strict reader your server uses, no personal data, "
        "and a free license. Custom tiles are code, so each one is also read by a maintainer "
        "and signed; Homeframe checks the signature before it shows one. Want to add yours? "
        "See [Submit to the gallery](../SUBMIT-TO-GALLERY.md).",
        "",
        "To install from inside Homeframe, switch on **Community gallery** under Features; "
        "it adds **Design → Gallery** ([how it works](../help/community-gallery.md)). "
        "Homeframe then reads this page's list when you open that tab, and sends nothing about you or your home.",
        "",
        '<form class="hf-gallery-filters" data-gallery-filters hidden aria-label="Filter the gallery">',
        '<fieldset><legend>Show</legend>',
        '<label><input type="radio" name="hf-kind" value="" checked> Everything</label>',
        '<label><input type="radio" name="hf-kind" value="board"> Boards</label>',
        '<label><input type="radio" name="hf-kind" value="theme"> Themes</label>',
        *(['<label><input type="radio" name="hf-kind" value="tile"> Custom tiles</label>']
          if any(e["kind"] == "tile" for e in entries) else []),
        "</fieldset>",
        '<label class="hf-gallery-filters__pick">Screen <select name="hf-device">',
        '<option value="">Any screen</option>',
        *[f'<option value="{_e(d)}">{_e(DEVICES[d])}</option>' for d in used_devices],
        "</select></label>",
        '<label class="hf-gallery-filters__pick">Works with <select name="hf-needs">',
        '<option value="">Anything</option>',
        '<option value="-">Nothing beyond Homeframe</option>',
        *[f'<option value="{_e(r)}">{_e(deps.get(r, r))}</option>' for r in used_needs],
        "</select></label>",
        "</form>",
        f'<p class="hf-gallery-count" data-gallery-count aria-live="polite">'
        f'{count} {"entry" if count == 1 else "entries"}</p>',
        '<ul class="hf-gallery" data-gallery>',
        *[_card(e, deps, themes) for e in entries],
        "</ul>",
        '<p class="hf-gallery-empty" data-gallery-empty hidden>Nothing matches those filters.</p>',
        "",
    ]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] != "build":
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        index = write_site(Path(argv[2]), Path(argv[3]))
    except GalleryError as error:
        print(f"gallery: {error}", file=sys.stderr)
        return 1
    count = len(index["entries"])
    print(f"gallery: {count} {'entry' if count == 1 else 'entries'} -> {argv[3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
