"""A custom tile package (#42): a zip of `manifest.json` and `tile.js`, and
the hash that names exactly that content. (`tile.css` was part of a package
under tile API 1; its place in the hash stays, always empty, and a file that
has one is refused.)

The hash is what a board pins (models/dashboard.py `CustomTilePlacement`):
a placement approved for one hash never runs other code. It is taken over the
three files' bytes, not over the zip, so the same tile zipped twice, or
exported by another Homeframe, has the same hash.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass

from homeframe.tiles.manifest import MAX_MANIFEST_BYTES, Manifest, ManifestError, parse

#: The load budget (docs/CUSTOM-TILES.md): a tile is one small script. A wall
#: on a Raspberry Pi parses this in a few milliseconds; ten times it, not.
MAX_JS_BYTES = 128 * 1024
MAX_CSS_BYTES = 32 * 1024
MAX_ZIP_BYTES = 256 * 1024
FILES = ("manifest.json", "tile.js", "tile.css")
EXTENSION = ".hftile"


_HASH = re.compile(r"^[0-9a-f]{64}$")


def re_hash(text: str) -> bool:
    """Whether this is a content hash as `content_hash` writes it."""
    return bool(_HASH.fullmatch(text))


class PackageRefused(ValueError):
    """The file is refused; the message is for the admin."""


@dataclass(frozen=True)
class TilePackage:
    manifest: Manifest
    manifest_bytes: bytes
    js: bytes
    css: bytes

    @property
    def hash(self) -> str:
        return content_hash(self.manifest_bytes, self.js, self.css)

    def to_zip(self) -> bytes:
        """The package as a file to share: the same three files, stored with a
        fixed date so the same tile is the same file."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in zip(FILES, (self.manifest_bytes, self.js, self.css), strict=True):
                if name == "tile.css" and not data:
                    continue
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
        return out.getvalue()


def content_hash(manifest: bytes, js: bytes, css: bytes) -> str:
    """sha256 over the three files, each led by its name and length, so no
    two different packages can run together into the same bytes."""
    digest = hashlib.sha256()
    for name, data in zip(FILES, (manifest, js, css), strict=True):
        digest.update(f"{name}:{len(data)}\n".encode())
        digest.update(data)
    return digest.hexdigest()


def build(manifest_bytes: bytes, js: bytes, css: bytes = b"") -> TilePackage:
    """A package from its three files, checked."""
    try:
        manifest = parse(manifest_bytes)
    except ManifestError as exc:
        raise PackageRefused(str(exc)) from exc
    if not js.strip():
        raise PackageRefused("tile.js is empty.")
    if len(js) > MAX_JS_BYTES:
        raise PackageRefused(
            f"tile.js is {len(js) // 1024} KB; a tile's script can be at most "
            f"{MAX_JS_BYTES // 1024} KB."
        )
    if css.strip():
        # Tile API 2: a tile has no page to style. The file's place in the
        # fingerprint stays, always empty, so a fingerprint means what it did.
        raise PackageRefused(
            "This file has a tile.css. A tile no longer brings styles: it describes its "
            "card and Homeframe draws it. Ask its author for a newer version."
        )
    try:
        js.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PackageRefused("tile.js is not UTF-8 text.") from exc
    return TilePackage(manifest=manifest, manifest_bytes=manifest_bytes, js=js, css=b"")


def read(data: bytes) -> TilePackage:
    """A package from an uploaded file. Only the three known names are read,
    by exact name: a path, a link or a fourth file is refused, and sizes are
    checked from the zip's directory before anything is inflated."""
    if len(data) > MAX_ZIP_BYTES:
        raise PackageRefused(
            f"This file is bigger than {MAX_ZIP_BYTES // 1024} KB, the most a tile can be."
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError) as exc:
        raise PackageRefused("This is not a tile file (a zip with manifest.json and tile.js).") \
            from exc
    try:
        with archive:
            infos = {info.filename: info for info in archive.infolist()}
            if len(infos) != len(archive.infolist()):
                raise PackageRefused("This file has the same name twice.")
            unknown = sorted(set(infos) - set(FILES))
            if unknown:
                raise PackageRefused(
                    f"A tile is manifest.json, tile.js and tile.css only; this file also has "
                    f"{unknown[0]!r}."
                )
            for required in ("manifest.json", "tile.js"):
                if required not in infos:
                    raise PackageRefused(f"This file has no {required}.")
            limits = {"manifest.json": MAX_MANIFEST_BYTES, "tile.js": MAX_JS_BYTES,
                      "tile.css": MAX_CSS_BYTES}
            parts: dict[str, bytes] = {}
            for name, info in infos.items():
                if info.file_size > limits[name]:
                    raise PackageRefused(
                        f"{name} is bigger than {limits[name] // 1024} KB, the most it can be."
                    )
                with archive.open(info) as handle:
                    # Never trust the directory's size: read one byte past the cap.
                    blob = handle.read(limits[name] + 1)
                if len(blob) > limits[name]:
                    raise PackageRefused(
                        f"{name} is bigger than {limits[name] // 1024} KB, the most it can be."
                    )
                parts[name] = blob
    except PackageRefused:
        raise
    except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, OSError) as exc:
        # A member that is encrypted, packed with a method this reader does not
        # have, cut short or failing its checksum: refused with a sentence, like
        # any other file that is not a tile (RuntimeError covers the first two).
        raise PackageRefused(
            "This tile file cannot be opened: it is damaged, protected with a password, "
            "or packed in a way Homeframe does not read."
        ) from exc
    return build(parts["manifest.json"], parts["tile.js"], parts.get("tile.css", b""))


def canonical_manifest(manifest: dict) -> bytes:
    """A manifest as bytes, for a package built from parts (the examples, tests)."""
    return json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n"
