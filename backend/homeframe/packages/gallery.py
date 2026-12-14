"""The community gallery: its entries, the index the docs site publishes, and
the check every entry passes before it is published.

An entry is a folder in the repository's `gallery/` with three files:

    gallery/<id>/gallery.json      what the entry is (ENTRY_FORMAT, `Entry`)
    gallery/<id>/<id>.homeframe    the board or theme, as anyone would share it
    gallery/<id>/preview.png       its picture (.png, .webp or .jpg)

A custom tile (`"kind": "tile"`, docs/CUSTOM-TILES.md) is code, so its folder
holds more: the file is `<id>.hftile`, its unpacked source sits beside it in
`source/` (manifest.json and tile.js, byte for byte what the file holds, so a
reviewer reads a diff and not a zip), and `signature.json` is the maintainers'
signature, added after review (tiles/signing.py). A tile without a signature
that verifies is not published. The gallery's withdrawn tiles are listed in
`gallery/revoked-tiles.json` (REVOKED_FORMAT).

The docs site's build (tools/gallery/gallery_index.py) turns the folder into
`<site>/gallery/index.json` (INDEX_FORMAT, `Index`) beside the files, and a
Homeframe's Gallery tab reads that one file (api/gallery.py).

`check` is what CI runs over every entry, and what a contributor runs before
a pull request:

    python -m homeframe.packages.gallery check [gallery/<id> ...]
    python -m homeframe.packages.gallery preview SCREENSHOT gallery/<id>/preview.png

It refuses, with a sentence per problem: a package the server's own reader
(packages/reader.py, with every protection it has against a hostile file)
would refuse; anything that looks like personal data (an email, a phone
number, an address, coordinates, an IP or MAC address, a Home Assistant entity
id, a web address, a sign-in key, someone's room); a picture of the wrong
type, size or weight, or one that carries metadata; a license other than CC0
or CC BY, or one the package does not say too; a requirement the feature
registry does not know; and any file in the folder that is not one of the three.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import struct
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from homeframe.packages import schema
from homeframe.packages.reader import ZIP_MAGIC, Package, PackageRefused, ThemePackage, read_package

ENTRY_FORMAT = "homeframe-gallery/v1"
INDEX_FORMAT = "homeframe-gallery-index/v1"
REVOKED_FORMAT = "homeframe-tile-revocations/v1"
REVOKED_FILE = "revoked-tiles.json"
MAX_REVOKED = 2000

LICENSES = ("CC0-1.0", "CC-BY-4.0")
#: A tile is code: an open-source license for code, or CC0.
TILE_LICENSES = ("MIT", "Apache-2.0", "CC0-1.0")
License = Literal["CC0-1.0", "CC-BY-4.0", "MIT", "Apache-2.0"]
DEVICES = ("wall", "tablet", "phone", "tv", "eink")
#: What the in-browser demo can show (frontend/demo/landing.js).
DEMO_DEVICES = ("wall", "tablet", "phone", "tv")
DEMO_ROOMS = ("living_room", "kitchen", "hall", "bedroom", "office")
DEMO_PHASES = ("day", "evening", "night")

PREVIEWS = {"png": "PNG", "webp": "WEBP", "jpg": "JPEG"}
PREVIEW_MAX_BYTES = 400 * 1024
PREVIEW_LONG = (800, 1600)
PREVIEW_SHORT_MIN = 400
MAX_ENTRIES = 500

ID = r"^[a-z0-9][a-z0-9-]{1,39}$"
#: A GitHub handle: letters, digits and single hyphens, at most 39.
HANDLE = r"^[A-Za-z0-9-]{1,39}$"
_THEME_ID = r"^[a-z0-9][a-z0-9-]{0,47}$"
_REQUIRE = r"^[a-z][a-z0-9_]{1,39}$"
_SHA256 = r"^[0-9a-f]{64}$"
_PACKAGE_PATH = r"^[a-z0-9][a-z0-9-]{1,39}/[a-z0-9][a-z0-9-]{1,39}\.(homeframe|hftile)$"
_VERSION = r"^\d{1,4}\.\d{1,4}\.\d{1,4}$"
_KEY_ID = r"^[0-9a-f]{16}$"
_SIGNATURE = r"^[A-Za-z0-9+/]{86}==$"
_PREVIEW_PATH = r"^[a-z0-9][a-z0-9-]{1,39}/preview\.(png|webp|jpg)$"


def _handle(value: str) -> str:
    # GitHub's rule the pattern can't say (Rust's regex has no look-ahead):
    # no hyphen first, last or twice in a row.
    if value.startswith("-") or value.endswith("-") or "--" in value:
        raise ValueError("is not a GitHub handle")
    return value


Handle = Annotated[str, Field(pattern=HANDLE), AfterValidator(_handle)]
Title = schema._text(60, 1)  # noqa: SLF001 - the board's own plain-text rule
Description = schema._text(300, 1)  # noqa: SLF001
Alt = schema._text(200, 1)  # noqa: SLF001


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Demo(_Closed):
    """Where "Try in the demo" opens: the demo's own switches (landing.js)."""

    device: Literal["wall", "tablet", "phone", "tv"]
    room: Literal["living_room", "kitchen", "hall", "bedroom", "office"] | None = None
    theme: Annotated[str, Field(pattern=_THEME_ID)] | None = None
    phase: Literal["day", "evening", "night"] | None = None
    solo: Literal[True] | None = None

    def query(self, entry_id: str) -> dict[str, str]:
        out = {"device": self.device}
        for key in ("room", "theme", "phase"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        if self.solo:
            out["solo"] = "1"
        out["gallery"] = entry_id
        return out


Devices = Annotated[
    list[Literal["wall", "tablet", "phone", "tv", "eink"]], Field(min_length=1, max_length=5)
]
Requires = Annotated[list[Annotated[str, Field(pattern=_REQUIRE)]], Field(max_length=12)]


class Entry(_Closed):
    """gallery/<id>/gallery.json."""

    format: Literal["homeframe-gallery/v1"]
    id: Annotated[str, Field(pattern=ID)]
    kind: Literal["board", "theme", "tile"]
    title: Title  # type: ignore[valid-type]
    author: Handle
    description: Description  # type: ignore[valid-type]
    devices: Devices
    requires: Requires
    license: License
    package: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}\.(homeframe|hftile)$")]
    preview: Annotated[str, Field(pattern=r"^preview\.(png|webp|jpg)$")]
    preview_alt: Alt  # type: ignore[valid-type]
    demo: Demo | None = None
    based_on: Annotated[str, Field(pattern=_THEME_ID)] | None = None


# --- the published index (read by every Homeframe) --------------------------------


class _Remote(BaseModel):
    """What another Homeframe publishes: values as strict as an entry's, but a
    key a newer index adds is ignored rather than refusing the whole list."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


class IndexFile(_Remote):
    path: Annotated[str, Field(pattern=_PACKAGE_PATH)]
    sha256: Annotated[str, Field(pattern=_SHA256)]
    size: Annotated[int, Field(ge=1, le=5 * 1024 * 1024)]


class IndexPreview(_Remote):
    path: Annotated[str, Field(pattern=_PREVIEW_PATH)]
    width: Annotated[int, Field(ge=1, le=4096)]
    height: Annotated[int, Field(ge=1, le=4096)]
    alt: Alt  # type: ignore[valid-type]


class IndexDemo(_Remote):
    device: Literal["wall", "tablet", "phone", "tv"]
    room: Literal["living_room", "kitchen", "hall", "bedroom", "office"] | None = None
    theme: Annotated[str, Field(pattern=_THEME_ID)] | None = None
    phase: Literal["day", "evening", "night"] | None = None
    solo: Literal[True] | None = None


class IndexTile(_Remote):
    """What a tile entry claims, and the maintainers' signature on that claim.
    A server checks the signature before it lists the entry, and checks the
    file it downloads against `fingerprint` before anyone sees it."""

    version: Annotated[str, Field(pattern=_VERSION)]
    fingerprint: Annotated[str, Field(pattern=_SHA256)]
    key: Annotated[str, Field(pattern=_KEY_ID)]
    signature: Annotated[str, Field(pattern=_SIGNATURE)]


class IndexEntry(_Remote):
    id: Annotated[str, Field(pattern=ID)]
    kind: Literal["board", "theme", "tile"]
    title: Title  # type: ignore[valid-type]
    author: Handle
    description: Description  # type: ignore[valid-type]
    devices: Devices
    requires: Requires
    license: License
    package: IndexFile
    preview: IndexPreview
    demo: IndexDemo | None = None
    based_on: Annotated[str, Field(pattern=_THEME_ID)] | None = None
    tile: IndexTile | None = None

    def sound(self) -> bool:
        """The parts agree: a tile is an .hftile with its claim, anything
        else a .homeframe without one."""
        if self.kind == "tile":
            return (
                self.tile is not None
                and self.package.path == f"{self.id}/{self.id}.hftile"
                and self.license in TILE_LICENSES
                and self.demo is None
                and self.based_on is None
            )
        return (
            self.tile is None
            and self.package.path.endswith(".homeframe")
            and self.license in LICENSES
        )

    def demo_query(self) -> dict[str, str] | None:
        if self.demo is None:
            return None
        return Demo(**self.demo.model_dump(exclude_none=True)).query(self.id)


def parse_index(raw: Any) -> tuple[list[IndexEntry], int]:
    """The entries of a published index that are sound, and how many were not.

    One broken entry (a newer kind, a typo) never hides the others; a file that
    is not an index at all is a ValueError."""
    if not isinstance(raw, dict) or raw.get("format") != INDEX_FORMAT:
        raise ValueError("not a Homeframe gallery index")
    entries = raw.get("entries")
    if not isinstance(entries, list):
        raise ValueError("the index has no entries")
    good: list[IndexEntry] = []
    seen: set[str] = set()
    skipped = 0
    for item in entries[:MAX_ENTRIES]:
        try:
            entry = IndexEntry.model_validate(item)
        except ValidationError:
            skipped += 1
            continue
        if (
            entry.id in seen
            or not entry.sound()
            or not entry.package.path.startswith(f"{entry.id}/")
            or not (entry.preview.path.startswith(f"{entry.id}/"))
        ):
            skipped += 1
            continue
        seen.add(entry.id)
        good.append(entry)
    return good, skipped + max(0, len(entries) - MAX_ENTRIES)


def parse_revoked(raw: Any) -> dict[str, str]:
    """The index's withdrawn tiles: fingerprint -> why (tiles/signing.py
    REVOKE_REASONS). Only a withdrawal with the project's signature on it
    counts: a house keeps a withdrawal for good, so one that anyone who could
    change the list could write would let them switch a house's tiles off.
    One malformed or unsigned item never hides the rest."""
    from homeframe.tiles import signing  # noqa: PLC0415 - one way only

    items = raw.get("revoked_tiles") if isinstance(raw, dict) else None
    out: dict[str, str] = {}
    if not isinstance(items, list):
        return out
    for item in items[:MAX_REVOKED]:
        if not isinstance(item, dict):
            continue
        digest, why = item.get("fingerprint"), item.get("reason")
        if signing.verify_revocation(digest, why, item.get("key"), item.get("signature")):
            out[digest] = why
    return out


# --- personal data ------------------------------------------------------------------

_ENTITY_DOMAINS = (
    "light|switch|sensor|binary_sensor|media_player|camera|climate|cover|person|device_tracker|"
    "zone|calendar|todo|input_boolean|input_select|input_number|input_text|input_datetime|"
    "script|automation|scene|fan|lock|alarm_control_panel|vacuum|weather|timer|button|number|"
    "select|remote|siren|update|image|event|notify|tts|stt|water_heater|humidifier|lawn_mower|valve"
)
PII: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    (
        "a web address",
        re.compile(
            r"[a-z][a-z0-9+.-]*://|\bwww\.|\b[a-z0-9-]+\.(?:com|net|org|io|local|lan|home|dev|app|co|uk|de|fr|nl|ca|au|us|ts\.net)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "an IP address",
        re.compile(
            r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){4,7}\b", re.IGNORECASE
        ),
    ),
    ("a MAC address", re.compile(r"\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}\b", re.IGNORECASE)),
    ("a phone number", re.compile(r"(?:\+|\b)\d(?:[\s().-]*\d){9,14}\b")),
    ("a Home Assistant entity id", re.compile(rf"\b(?:{_ENTITY_DOMAINS})\.[a-z0-9_]+\b")),
    (
        "a street address",
        re.compile(
            # A capitalized name before the kind of street: "14 Larkspur Lane", not
            # "2 tiles all the way across".
            r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|"
            r"Court|Ct|Boulevard|Blvd|Way|Place|Pl|Terrace|Circle|Cir|Parkway|Pkwy|Highway|Hwy)\b"
        ),
    ),
    ("coordinates", re.compile(r"-?\b\d{1,3}\.\d{4,}\b")),
    (
        "a sign-in key",
        re.compile(
            r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat|glpat|xox[abpr])_[A-Za-z0-9_]{10,}"
            r"|\bsk-[A-Za-z0-9_-]{16,}|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
            r"|\b[A-Za-z0-9+/_-]{40,}={0,2}"
        ),
    ),
    (
        "someone's own room or device",
        re.compile(
            r"\b[A-Z][a-z]+['’]s\s+(?i:room|bedroom|office|nursery|lamp|light|lights|desk|bed|tv|"
            r"speaker|board|screen|tablet|phone|car|corner|study)\b"
        ),
    ),
)


def personal_data(text: str) -> list[str]:
    """What in `text` looks like personal data, by kind ("an email address")."""
    return [what for what, pattern in PII if pattern.search(text)]


def _words(read: Package | ThemePackage) -> list[tuple[str, str]]:
    """The words someone typed into a package, by where they are. Colors and
    closed choices are values, not words, and never hold anything personal."""
    if isinstance(read, ThemePackage):
        theme = read.theme
        out = [("name", theme.name), ("description", theme.description), ("author", theme.author)]
        out += [(f"notes.{k}", v) for k, v in theme.notes.model_dump().items()]
        if theme.tokens.seasons is not None:
            out += [
                (f"seasons.{k}.name", getattr(theme.tokens.seasons, k).name)
                for k in ("winter", "spring", "summer", "autumn")
            ]
        return [(k, v) for k, v in out if v]
    doc = read.doc
    out = [("name", doc.name), ("description", doc.description), ("author", doc.author)]
    out += [(f"roles.{k}.describe", role.describe) for k, role in doc.roles.items()]
    # A role's key is a word someone chose too ("emma_lamp").
    out += [(f"roles.{k}", k.replace("_", " ")) for k in doc.roles]
    out += [(f"credits.{k}", v.get("credit", "")) for k, v in read.credits.items()]
    return [(k, v) for k, v in out if v]


# --- the picture ------------------------------------------------------------------


def _png_chunks(blob: bytes) -> list[bytes]:
    out, at = [], 8
    while at + 8 <= len(blob):
        (length,) = struct.unpack(">I", blob[at : at + 4])
        out.append(blob[at + 4 : at + 8])
        at += 12 + length
    return out


def _webp_chunks(blob: bytes) -> list[bytes]:
    out, at = [], 12
    while at + 8 <= len(blob):
        kind = blob[at : at + 4]
        (length,) = struct.unpack("<I", blob[at + 4 : at + 8])
        out.append(kind)
        at += 8 + length + (length & 1)
    return out


def _jpeg_markers(blob: bytes) -> list[int]:
    out, at = [], 2
    while at + 4 <= len(blob) and blob[at] == 0xFF:
        marker = blob[at + 1]
        if marker == 0xDA:  # the picture itself starts: no more headers
            break
        out.append(marker)
        (length,) = struct.unpack(">H", blob[at + 2 : at + 4])
        at += 2 + length
    return out


def preview_problems(blob: bytes, name: str) -> list[str]:
    """What is wrong with a preview picture, if anything."""
    from PIL import Image

    ext = name.rsplit(".", 1)[-1].lower()
    problems: list[str] = []
    if len(blob) > PREVIEW_MAX_BYTES:
        problems.append(f"{name} is {len(blob) // 1024} KB; a preview can be at most 400 KB")
    magic = {
        "png": blob.startswith(b"\x89PNG\r\n\x1a\n"),
        "webp": len(blob) >= 12 and blob[:4] == b"RIFF" and blob[8:12] == b"WEBP",
        "jpg": blob.startswith(b"\xff\xd8\xff"),
    }
    if not magic.get(ext):
        return [
            *problems,
            f"{name} isn't a {PREVIEWS.get(ext, ext)} picture, whatever its name says",
        ]
    try:
        with Image.open(io.BytesIO(blob)) as image:
            fmt, (width, height) = image.format, image.size
            image.verify()
    except Exception:  # noqa: BLE001 - any decoder failure is the same problem
        return [*problems, f"{name} is damaged and can't be read as a picture"]
    if fmt != PREVIEWS[ext]:
        problems.append(f"{name} isn't a {PREVIEWS[ext]} picture, whatever its name says")
    long, short = max(width, height), min(width, height)
    if not PREVIEW_LONG[0] <= long <= PREVIEW_LONG[1] or short < PREVIEW_SHORT_MIN:
        problems.append(
            f"{name} is {width} × {height}; its longest side must be 800 to 1600 pixels "
            "and its shortest at least 400"
        )
    meta: list[str] = []
    if ext == "png":
        meta = [
            c.decode("latin-1")
            for c in _png_chunks(blob)
            if c in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME")
        ]
    elif ext == "webp":
        meta = [c.decode("latin-1").strip() for c in _webp_chunks(blob) if c in (b"EXIF", b"XMP ")]
    else:
        meta = [f"marker {m:#x}" for m in _jpeg_markers(blob) if m in (0xE1, 0xED, 0xFE)]
    if meta:
        problems.append(
            f"{name} carries metadata ({', '.join(sorted(set(meta)))}), "
            "which can say where and when "
            "it was taken; `python -m homeframe.packages.gallery preview` writes a clean copy"
        )
    return problems


def write_preview(source: Path, target: Path) -> tuple[int, int]:
    """A screenshot as a gallery preview: at most 1600 on its longest side, no
    metadata, in the format the target's name says. Returns its size."""
    from PIL import Image

    ext = target.suffix.lstrip(".").lower()
    if ext not in PREVIEWS:
        raise ValueError("the preview's name ends in .png, .webp or .jpg")
    with Image.open(source) as opened:
        opened.load()
        image = opened.convert("RGBA" if ext != "jpg" and "A" in opened.getbands() else "RGB")
    image.thumbnail((PREVIEW_LONG[1], PREVIEW_LONG[1]))
    if max(image.size) < PREVIEW_LONG[0] or min(image.size) < PREVIEW_SHORT_MIN:
        raise ValueError(
            f"the screenshot is {image.size[0]} × {image.size[1]}; "
            "take it at least 800 pixels wide (or tall) and 400 the other way"
        )
    out = io.BytesIO()
    if ext == "png":
        image.save(out, "PNG", optimize=True)
        if out.tell() > PREVIEW_MAX_BYTES:  # a photo-like board: fewer colors, same look
            out = io.BytesIO()
            image.quantize(colors=256, method=Image.Quantize.FASTOCTREE).save(
                out, "PNG", optimize=True
            )
    elif ext == "webp":
        image.save(out, "WEBP", quality=85, method=6)
    else:
        image.save(out, "JPEG", quality=85, optimize=True, progressive=True)
    target.write_bytes(out.getvalue())
    return image.size


# --- one entry ----------------------------------------------------------------------


def _requirement_ids() -> set[str]:
    from homeframe.features import registry

    return set(registry.load().dependencies)


def _shipped_themes() -> set[str]:
    from homeframe.themes.store import shipped

    return set(shipped())


def check_entry(folder: Path) -> list[str]:
    """Every problem with one entry's folder; an empty list when it can be published."""
    where = folder.name
    manifest_path = folder / "gallery.json"
    if not manifest_path.is_file():
        return [f"{where}: there is no gallery.json"]
    try:
        raw = json.loads(manifest_path.read_text("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        return [f"{where}/gallery.json isn't valid JSON ({error})"]
    try:
        entry = Entry.model_validate(raw)
    except ValidationError as error:
        return [
            f"{where}/gallery.json: {'.'.join(str(p) for p in e.get('loc', ())) or 'the file'} "
            f"{str(e.get('msg', 'is not allowed')).removeprefix('Value error, ')}"
            for e in error.errors()
        ]
    problems: list[str] = []
    if entry.id != folder.name:
        problems.append(
            f"{where}/gallery.json: id is {entry.id!r}, but the folder is {folder.name!r}"
        )
    if entry.kind != "tile" and entry.license not in LICENSES:
        problems.append(f"{where}/gallery.json: a board or theme is licensed CC0-1.0 or CC-BY-4.0")
    suffix = "hftile" if entry.kind == "tile" else "homeframe"
    if entry.package != f"{entry.id}.{suffix}":
        problems.append(f"{where}/gallery.json: the package is named {entry.id}.{suffix}")
    allowed = {"gallery.json", entry.package, entry.preview}
    if entry.kind == "tile":
        allowed |= {"signature.json", TILE_SOURCE}
    extra = sorted(p.name for p in folder.iterdir() if p.name not in allowed)
    if extra:
        problems.append(
            f"{where} holds {', '.join(extra)}; "
            + (
                "a tile has gallery.json, its .hftile, its preview, source/ and signature.json only"
                if entry.kind == "tile"
                else "an entry has gallery.json, its package and its preview only"
            )
        )
    for p in folder.iterdir():
        if entry.kind == "tile" and p.name == TILE_SOURCE and not p.is_symlink() and p.is_dir():
            continue
        if p.is_symlink() or not p.is_file():
            problems.append(f"{where}/{p.name} isn't a plain file")
    texts = [
        ("title", entry.title),
        ("description", entry.description),
        ("preview_alt", entry.preview_alt),
    ]
    for field, text in texts:
        for what in personal_data(text):
            problems.append(f"{where}/gallery.json: {field} looks like it holds {what}")
    known = _requirement_ids()
    for need in entry.requires:
        if need not in known:
            problems.append(
                f"{where}/gallery.json: requires {need!r}, which the feature registry doesn't know"
            )
    if len(set(entry.devices)) != len(entry.devices) or len(set(entry.requires)) != len(
        entry.requires
    ):
        problems.append(f"{where}/gallery.json: devices and requires list each thing once")
    shipped = _shipped_themes()
    if entry.demo and entry.demo.theme and entry.demo.theme not in shipped:
        problems.append(f"{where}/gallery.json: the demo has no theme {entry.demo.theme!r}")
    if entry.based_on is not None:
        if entry.kind != "theme":
            problems.append(f"{where}/gallery.json: based_on is for themes")
        elif entry.based_on not in shipped:
            problems.append(
                f"{where}/gallery.json: based_on names {entry.based_on!r}, "
                "which isn't a shipped theme"
            )
    if entry.kind == "tile":
        problems += _check_tile(folder, entry)
    else:
        problems += _check_package(folder, entry, shipped)
    preview = folder / entry.preview
    if not preview.is_file():
        problems.append(f"{where}: the preview {entry.preview} is missing")
    else:
        problems += [f"{where}/{p}" for p in preview_problems(preview.read_bytes(), entry.preview)]
    return problems


def _check_package(folder: Path, entry: Entry, shipped: set[str]) -> list[str]:
    where = f"{folder.name}/{entry.package}"
    path = folder / entry.package
    if not path.is_file():
        return [f"{where} is missing"]
    try:
        data = path.read_bytes()
        read = read_package(data)
    except PackageRefused as refusal:
        return [f"{where}: Homeframe refuses it: {refusal}"]
    problems: list[str] = []
    if data.startswith(ZIP_MAGIC):
        # The site publishes the file as it is; a picture inside would go out
        # with whatever metadata it carries before any server re-encodes it.
        # The entry's picture is its preview: the package is plain JSON.
        problems.append(
            f"{where} is a zip; a gallery package is plain JSON, its picture the preview"
        )
    if isinstance(read, ThemePackage):
        if entry.kind != "theme":
            problems.append(f"{where} is a theme, and gallery.json says {entry.kind}")
        license_ = read.theme.license
        if read.theme.id in shipped:
            problems.append(f"{where}: {read.theme.id!r} is a shipped theme's id; give it its own")
        from homeframe.themes.contrast import check

        report = check(read.theme)
        if not report.ok:
            failing = ", ".join(f"{p.stage} {p.name.lower()}" for p in report.failures[:4])
            problems.append(f"{where}: some colors are too hard to read ({failing})")
    else:
        if entry.kind != "board":
            problems.append(f"{where} is a board, and gallery.json says {entry.kind}")
        license_ = read.doc.license
        classes = set(read.doc.device_classes)
        if classes and not set(entry.devices) <= classes:
            problems.append(
                f"{where}: gallery.json offers it for {', '.join(entry.devices)}, "
                f"and the board says {', '.join(sorted(classes))}"
            )
        if read.notes:
            problems += [f"{where}: {note}" for note in read.notes]
    if license_ != entry.license:
        problems.append(f"{where} is licensed {license_}, and gallery.json says {entry.license}")
    for field, text in _words(read):
        for what in personal_data(text):
            problems.append(f"{where}: {field} looks like it holds {what}")
    return problems


#: A tile entry's unpacked source, beside its file.
TILE_SOURCE = "source"


def _check_tile(folder: Path, entry: Entry) -> list[str]:
    """A tile entry: the importer's own reader, its source beside it byte for
    byte, a code license, no personal data, and the maintainers' signature."""
    from homeframe.tiles import package as tiles  # noqa: PLC0415
    from homeframe.tiles import signing  # noqa: PLC0415

    where = f"{folder.name}/{entry.package}"
    problems: list[str] = []
    if entry.demo is not None or entry.based_on is not None:
        problems.append(f"{folder.name}/gallery.json: a tile has no demo and no based_on (null)")
    if entry.license not in TILE_LICENSES:
        problems.append(
            f"{folder.name}/gallery.json: a tile is licensed {', '.join(TILE_LICENSES)}"
        )
    path = folder / entry.package
    if not path.is_file():
        return [*problems, f"{where} is missing"]
    try:
        tile = tiles.read(path.read_bytes())
    except tiles.PackageRefused as refusal:
        return [*problems, f"{where}: Homeframe refuses it: {refusal}"]
    manifest = tile.manifest
    if manifest.id != entry.id:
        problems.append(f"{where}: the tile's id is {manifest.id!r}, and the entry's {entry.id!r}")
    if manifest.license != entry.license:
        problems.append(
            f"{where} is licensed {manifest.license or 'nothing'}, "
            f"and gallery.json says {entry.license}"
        )
    source = folder / TILE_SOURCE
    if not source.is_dir() or source.is_symlink():
        problems.append(
            f"{folder.name}: the tile's source is missing (source/manifest.json, tile.js)"
        )
    else:
        names = sorted(p.name for p in source.iterdir())
        if names != ["manifest.json", "tile.js"]:
            problems.append(f"{folder.name}/source holds {', '.join(names) or 'nothing'}; "
                            "it holds manifest.json and tile.js only")
        for name, data in (("manifest.json", tile.manifest_bytes), ("tile.js", tile.js)):
            file = source / name
            if file.is_symlink() or not file.is_file() or file.read_bytes() != data:
                problems.append(
                    f"{folder.name}/source/{name} isn't what {entry.package} holds; "
                    "pack the source again (scripts/pack-tile.py)"
                )
    words = [("name", manifest.name), ("description", manifest.description),
             ("author", manifest.author)]
    words += [(f"entities.{slot.slot}.label", slot.label) for slot in manifest.entities]
    for field, text in words:
        for what in personal_data(text or ""):
            problems.append(f"{where}: {field} looks like it holds {what}")
    sig_path = folder / signing.SIGNATURE_FILE
    if not sig_path.is_file():
        problems.append(
            f"{folder.name}: not signed yet. A maintainer signs a tile after reviewing it "
            "(python -m homeframe.tiles.signing sign)"
        )
    else:
        try:
            record = signing.read_record(json.loads(sig_path.read_text("utf-8")))
        except (UnicodeDecodeError, ValueError):
            record = None
        if record is None or not signing.verify(
            manifest.id, manifest.version, tile.hash, record["key"], record["signature"]
        ):
            problems.append(
                f"{folder.name}/signature.json doesn't verify for {manifest.id} "
                f"{manifest.version} with this release's keys; the file changed after it was "
                "signed, or it was signed with another key"
            )
    return problems


def check_revoked(path: Path) -> list[str]:
    """gallery/revoked-tiles.json, if there is one: every withdrawal signed."""
    from homeframe.tiles import signing  # noqa: PLC0415
    from homeframe.tiles.signing import REVOKE_REASONS  # noqa: PLC0415

    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        return [f"{path.name} isn't valid JSON ({error})"]
    if not isinstance(raw, dict) or raw.get("format") != REVOKED_FORMAT:
        return [f"{path.name} isn't {REVOKED_FORMAT}"]
    items = raw.get("revoked")
    if not isinstance(items, list):
        return [f"{path.name} has no revoked list"]
    problems = []
    for at, item in enumerate(items):
        if (
            not isinstance(item, dict)
            or set(item) != {"fingerprint", "reason", "key", "signature"}
            or not isinstance(item.get("fingerprint"), str)
            or not re.fullmatch(_SHA256, item["fingerprint"])
            or item.get("reason") not in REVOKE_REASONS
        ):
            problems.append(
                f"{path.name}: item {at} is a fingerprint, a reason "
                f"({', '.join(REVOKE_REASONS)}), a key and a signature"
            )
        elif not signing.verify_revocation(
            item["fingerprint"], item["reason"], item["key"], item["signature"]
        ):
            problems.append(
                f"{path.name}: item {at}'s signature doesn't verify with this release's keys "
                "(python -m homeframe.tiles.signing revoke)"
            )
    return problems


def check_gallery(root: Path, only: list[Path] | None = None) -> dict[str, list[str]]:
    """Problems by entry, for every entry folder under `root` (or `only`)."""
    folders = only or sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    out: dict[str, list[str]] = {}
    for folder in folders:
        out[folder.name] = check_entry(folder)
    if only is None:
        strays = sorted(
            p.name
            for p in root.iterdir()
            if p.is_file() and p.name not in ("README.md", REVOKED_FILE)
        )
        if strays:
            out["(gallery)"] = [f"gallery/ holds {', '.join(strays)}; entries are folders"]
        if revoked := check_revoked(root / REVOKED_FILE):
            out.setdefault("(gallery)", []).extend(revoked)
        if len(folders) > MAX_ENTRIES:
            out.setdefault("(gallery)", []).append(f"more than {MAX_ENTRIES} entries")
    return out


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homeframe.packages.gallery")
    sub = parser.add_subparsers(dest="command", required=True)
    check_p = sub.add_parser("check", help="check gallery entries (default: every one)")
    check_p.add_argument("paths", nargs="*", type=Path)
    check_p.add_argument(
        "--root", type=Path, default=None, help="the gallery folder (default: ../gallery)"
    )
    preview_p = sub.add_parser("preview", help="make a clean preview from a screenshot")
    preview_p.add_argument("source", type=Path)
    preview_p.add_argument("target", type=Path)
    args = parser.parse_args(argv)
    if args.command == "preview":
        try:
            width, height = write_preview(args.source, args.target)
        except (OSError, ValueError) as error:
            print(f"preview: {error}", file=sys.stderr)
            return 1
        size = args.target.stat().st_size
        print(f"preview: wrote {args.target} ({width} × {height}, {size // 1024} KB)")
        if problems := preview_problems(args.target.read_bytes(), args.target.name):
            print("\n".join(f"  {p}" for p in problems), file=sys.stderr)
            return 1
        return 0
    root = args.root or _default_root()
    results = check_gallery(root, [p.resolve() for p in args.paths] or None)
    bad = {k: v for k, v in results.items() if v}
    for name, problems in sorted(results.items()):
        print(f"{'ok  ' if not problems else 'FAIL'} {name}")
        for problem in problems:
            print(f"     - {problem}")
    print(f"gallery: {len(results) - len(bad)} of {len(results)} entries can be published")
    return 1 if bad or not results else 0


def _default_root() -> Path:
    here = Path.cwd()
    for candidate in (here / "gallery", here.parent / "gallery"):
        if candidate.is_dir():
            return candidate
    return here / "gallery"


if __name__ == "__main__":
    raise SystemExit(_main())
