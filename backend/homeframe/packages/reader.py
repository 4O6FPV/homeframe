"""Reading a `.homeframe` file (ADMIN-UX-PLAN §8.5). The file is untrusted.

A package is either plain JSON (a board, nothing else) or a zip holding
`manifest.json`, `board.json` and up to a few preview pictures under
`assets/`. Nothing is ever extracted to disk and nothing in it is run: the
reader checks, in this order, and refuses with a sentence at the first thing
wrong —

1. size: 5 MB for the whole file, before anything is parsed;
2. for a zip, every entry before a byte is decompressed: at most 25, names
   from a fixed pattern (no `..`, no absolute or Windows paths, no folders
   but `assets/`, no links), not encrypted, stored or deflated only, the
   declared size within its type's limit and the total within 5 MB, and a
   compression ratio a real file has (a zip bomb's is in the thousands);
   then each read is bounded by its declared size anyway, since a header
   can lie;
3. the manifest lists exactly the files there are, each with its sha256;
4. the JSON itself: UTF-8, no duplicate keys, no NaN or Infinity, nesting
   that cannot blow the stack;
5. kind and format version: newer is refused ("needs a newer Homeframe"),
   older is migrated (MIGRATIONS), then `min_homeframe`;
6. the schema (packages/schema.py): closed objects, no coercion, enums, text
   with no markup, URLs or control characters;
7. pictures: the magic bytes must say what the name says, the pixel count is
   capped before decoding, and each is re-encoded to WebP, which drops every
   bit of metadata (a phone photo's location among it).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import warnings
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from homeframe import __version__
from homeframe.packages import schema

MB = 1024 * 1024
MAX_PACKAGE = 5 * MB
MAX_JSON = 256 * 1024
MAX_IMAGE = 2 * MB
MAX_ENTRIES = 25
MAX_RATIO = 100
MAX_PIXELS = 4096 * 4096
PREVIEW_EDGE = 1600

ZIP_MAGIC = b"PK\x03\x04"
_ENTRY = re.compile(
    r"^(manifest\.json|board\.json|assets/[a-z0-9][a-z0-9_-]{0,40}\.(png|jpg|jpeg|webp))$"
)
_MAGIC: dict[str, tuple[str, Callable[[bytes], bool]]] = {
    "png": ("PNG", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "jpg": ("JPEG", lambda b: b.startswith(b"\xff\xd8\xff")),
    "jpeg": ("JPEG", lambda b: b.startswith(b"\xff\xd8\xff")),
    "webp": ("WebP", lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}

#: Format migrations: version → a function from that version's dict to the
#: next one's. Run before the schema, so the schema only ever knows the newest.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}


class PackageRefused(ValueError):
    """The file is not something Homeframe will install; the message says why."""


@dataclass
class Package:
    doc: schema.BoardDoc
    #: Re-encoded pictures by name ("preview.webp"), WebP bytes.
    assets: dict[str, bytes] = field(default_factory=dict)
    sha256: str = ""
    #: Things the importer should know that do not stop the install.
    notes: list[str] = field(default_factory=list)
    #: Licences and credits of the pictures, from the manifest.
    credits: dict[str, dict[str, str]] = field(default_factory=dict)


def read_package(data: bytes) -> Package:
    if len(data) > MAX_PACKAGE:
        raise PackageRefused("This file is bigger than 5 MB, the most a .homeframe file can be.")
    digest = hashlib.sha256(data).hexdigest()
    if data.startswith(ZIP_MAGIC):
        package = _read_zip(data)
    elif data.lstrip()[:1] == b"{":
        if len(data) > MAX_JSON:
            raise PackageRefused("This board is bigger than 256 KB, the most a board can be.")
        package = Package(doc=_board(_json(data, "This file")))
    else:
        raise PackageRefused(
            "This isn't a Homeframe file. Choose a .homeframe file someone shared."
        )
    package.sha256 = digest
    unknown = package.doc.unknown_widgets()
    if unknown:
        count = len(unknown)
        package.notes.append(
            f"{count} tile{'s' if count > 1 else ''} need{'' if count > 1 else 's'} "
            "a newer Homeframe "
            f"({', '.join(unknown)}), so {'they stay' if count > 1 else 'it stays'} empty."
        )
    return package


# --- JSON ----------------------------------------------------------------------


def said(text: object, limit: int = 60) -> str:
    """Attacker text, safe to put in a refusal: capped, and any lone surrogate
    escaped so the JSON response can carry it."""
    value = str(text)
    if len(value) > limit:
        value = value[: limit - 1] + "…"
    return value.encode("utf-8", "backslashreplace").decode("utf-8")


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise PackageRefused(
                f"This board names “{said(key, 40)}” twice, so it isn't clear which one counts."
            )
        out[key] = value
    return out


def _no_constant(name: str) -> Any:
    raise ValueError(name)


def _json(data: bytes, what: str) -> Any:
    try:
        text = data.decode("utf-8")
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except PackageRefused:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise PackageRefused(f"{what} isn't valid JSON, so it can't be read.") from error


def _where(error: dict[str, Any]) -> str:
    where = said(".".join(str(part) for part in error.get("loc", ())))
    return f"{where} " if where else ""


def _refusal(error: ValidationError, what: str) -> PackageRefused:
    first = error.errors()[0]
    message = str(first.get("msg", "is not allowed")).removeprefix("Value error, ")
    if first.get("type") == "extra_forbidden":
        message = "isn't part of the format"
    return PackageRefused(f"{what} can't be used: {_where(first)}{said(message, 160)}.")


def _board(raw: Any) -> schema.BoardDoc:
    if not isinstance(raw, dict) or raw.get("kind") != schema.KIND:
        raise PackageRefused("This file isn't a Homeframe board.")
    version = raw.get("version")
    if type(version) is not int:
        raise PackageRefused("This board can't be used: version is not a whole number.")
    if version > schema.CURRENT_VERSION:
        raise PackageRefused(
            f"This board was made for a newer Homeframe (format {version}). "
            "Update Homeframe, then import it again."
        )
    while version < schema.CURRENT_VERSION:
        migrate = MIGRATIONS.get(version)
        if migrate is None:
            raise PackageRefused(f"This board's format ({version}) is too old to read.")
        raw = migrate(raw)
        version = raw.get("version") if isinstance(raw, dict) else None
        if type(version) is not int:
            raise PackageRefused("This board can't be used: version is not a whole number.")
    needs = raw.get("min_homeframe")
    if isinstance(needs, str) and re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", needs):
        if _semver(needs) > _semver(__version__):
            raise PackageRefused(
                f"This board needs Homeframe {needs} or newer; this is {__version__}. "
                "Update Homeframe, then import it again."
            )
    try:
        return schema.BoardDoc.model_validate(raw)
    except ValidationError as error:
        raise _refusal(error, "This board") from error


def _semver(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"[0-9]+", text)[:3])


# --- zip -----------------------------------------------------------------------


def _limit(name: str) -> int:
    return MAX_JSON if name.endswith(".json") else MAX_IMAGE


def _check_entries(infos: list[zipfile.ZipInfo]) -> list[zipfile.ZipInfo]:
    if len(infos) > MAX_ENTRIES:
        raise PackageRefused(f"This package has {len(infos)} files; it can have at most 25 files.")
    files: list[zipfile.ZipInfo] = []
    seen: set[str] = set()
    total = 0
    for info in infos:
        # The name as stored: zipfile cuts `filename` at a NUL ("x.png\0.json").
        name = info.orig_filename
        mode = info.external_attr >> 16
        if name == "assets/" and info.file_size == 0:
            continue
        if not _ENTRY.fullmatch(name) or stat.S_ISLNK(mode) or (mode and stat.S_ISDIR(mode)):
            raise PackageRefused(
                f"The package holds “{said(name)}”, which isn't allowed in a .homeframe file."
            )
        if name in seen:
            raise PackageRefused(f"The package holds “{name}” twice.")
        seen.add(name)
        if info.flag_bits & 0x1:
            raise PackageRefused("The package is encrypted, so it can't be checked.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise PackageRefused("The package is compressed in a way Homeframe doesn't read.")
        limit = _limit(name)
        if info.file_size > limit:
            what = "2 MB" if limit == MAX_IMAGE else "256 KB"
            raise PackageRefused(f"“{name}” is bigger than {what}, the most it can be.")
        # Pictures are compressed already, and a flat one deflated again can pass
        # 100:1 honestly; their size caps and the bounded reads still hold.
        if (
            not name.startswith("assets/")
            and info.file_size > 1024
            and info.file_size > MAX_RATIO * max(info.compress_size, 1)
        ):
            raise PackageRefused(
                f"“{name}” is compressed far more than a real file is, so it isn't opened."
            )
        total += info.file_size
        files.append(info)
    if total > MAX_PACKAGE:
        raise PackageRefused("This package unpacks to more than 5 MB, the most it can be.")
    return files


def _read_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    limit = min(info.file_size, _limit(info.filename))
    try:
        with zf.open(info) as handle:
            blob = handle.read(limit + 1)
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError, ValueError) as error:
        raise PackageRefused(f"“{info.filename}” in the package is damaged.") from error
    if len(blob) > limit:
        raise PackageRefused(f"“{info.filename}” is bigger than the package says it is.")
    return blob


def _read_zip(data: bytes) -> Package:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError, ValueError) as error:
        raise PackageRefused("This package is damaged, so it can't be read.") from error
    with zf:
        files = _check_entries(infos)
        names = {info.filename: info for info in files}
        if "manifest.json" not in names or "board.json" not in names:
            raise PackageRefused("This package has no manifest.json or no board.json.")
        blobs = {name: _read_entry(zf, info) for name, info in names.items()}
    try:
        manifest = schema.Manifest.model_validate(_json(blobs["manifest.json"], "manifest.json"))
    except ValidationError as error:
        raise _refusal(error, "manifest.json") from error
    listed = {entry.path: entry for entry in manifest.files}
    present = set(blobs) - {"manifest.json"}
    if set(listed) != present:
        missing = sorted(present ^ set(listed))
        raise PackageRefused(
            "The manifest doesn't list the package's files as they are "
            f"({', '.join(missing)[:120]})."
        )
    for path, entry in listed.items():
        blob = blobs[path]
        if entry.size != len(blob) or hashlib.sha256(blob).hexdigest() != entry.sha256:
            raise PackageRefused(
                f"“{path}” doesn't match the manifest's checksum, so it may have been changed."
            )
    doc = _board(_json(blobs["board.json"], "board.json"))
    assets: dict[str, bytes] = {}
    credits: dict[str, dict[str, str]] = {}
    previews: list[str] = []
    for path in doc.previews:
        if path not in blobs:
            raise PackageRefused(f"The board shows “{path}”, which isn't in the package.")
        stem = path.removeprefix("assets/").rsplit(".", 1)[0]
        name = f"{stem}.webp"
        if name in assets:
            raise PackageRefused(f"The package names the picture “{stem}” twice.")
        assets[name] = reencode(blobs[path], path)
        previews.append(f"assets/{name}")
        entry = listed[path]
        credits[name] = {"license": entry.license or doc.license, "credit": entry.credit or ""}
    if previews:
        doc = doc.model_copy(update={"previews": previews})
    return Package(doc=doc, assets=assets, credits=credits)


# --- pictures --------------------------------------------------------------------


def reencode(blob: bytes, path: str) -> bytes:
    """A picture from a package as fresh WebP, or a refusal."""
    from PIL import Image

    ext = path.rsplit(".", 1)[-1].lower()
    label, is_it = _MAGIC[ext]
    if not is_it(blob):
        raise PackageRefused(f"“{path}” isn't a {label} picture, whatever its name says.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(blob))
            if image.format != {"PNG": "PNG", "JPEG": "JPEG", "WebP": "WEBP"}[label]:
                raise PackageRefused(f"“{path}” isn't a {label} picture, whatever its name says.")
            width, height = image.size
            if width * height > MAX_PIXELS or width > 8192 or height > 8192:
                raise PackageRefused(f"“{path}” is too large a picture ({width} × {height}).")
            image.seek(0)
            if image.format == "JPEG":
                # Decode at about the size kept: far less work for a large photo.
                image.draft("RGB", (PREVIEW_EDGE, PREVIEW_EDGE))
            image.load()
            has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            image = image.convert("RGBA" if has_alpha else "RGB")
            image.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE))
            out = io.BytesIO()
            image.save(out, "WEBP", quality=82, method=4)
    except PackageRefused:
        raise
    except Exception as error:  # noqa: BLE001 - any decoder failure is the same refusal
        raise PackageRefused(f"“{path}” is too large or damaged to read as a picture.") from error
    return out.getvalue()
