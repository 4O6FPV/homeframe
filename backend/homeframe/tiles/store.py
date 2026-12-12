"""Installed custom tiles (#42), on disk under the data directory:

    <data>/custom_tiles/<id>/<hash>/manifest.json, tile.js, tile.css
    <data>/custom_tiles/problems.json

Each version is kept under its content hash, so a board that pinned one keeps
running exactly it after a newer version is installed, until an admin moves
the board over. Nothing here fetches anything: a tile only ever arrives as a
file an admin chose (no auto-update in v1).
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.tiles import package as packages
from homeframe.tiles.manifest import ID_PATTERN
from homeframe.tiles.package import PackageRefused, TilePackage

log = get_logger(__name__)

MAX_TILES = 40
MAX_VERSIONS = 5
MAX_PROBLEMS = 50
_ID = re.compile(ID_PATTERN)
_HASH = re.compile(r"^[0-9a-f]{64}$")


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


class TileStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    # --- reading ---------------------------------------------------------------

    def _dir(self, tile_id: str, digest: str | None = None) -> Path | None:
        """A path only for a well-formed id and hash: nothing a request says
        is ever joined to a path as it came."""
        # `fullmatch`: `$` alone also matches before a trailing newline.
        if not _ID.fullmatch(tile_id) or len(tile_id) > 40:
            return None
        if digest is None:
            return self._root / tile_id
        if not _HASH.fullmatch(digest):
            return None
        return self._root / tile_id / digest

    def get(self, tile_id: str, digest: str) -> TilePackage | None:
        folder = self._dir(tile_id, digest)
        if folder is None or not folder.is_dir():
            return None
        try:
            css_path = folder / "tile.css"
            package = packages.build(
                (folder / "manifest.json").read_bytes(),
                (folder / "tile.js").read_bytes(),
                css_path.read_bytes() if css_path.exists() else b"",
            )
        except (OSError, PackageRefused):
            log.warning("custom_tile_unreadable", tile=tile_id, hash=digest)
            return None
        # The folder's name is a promise about its content: kept, or not served.
        if package.hash != digest or package.manifest.id != tile_id:
            log.warning("custom_tile_hash_mismatch", tile=tile_id, hash=digest)
            return None
        return package

    def versions(self, tile_id: str) -> list[TilePackage]:
        """A tile's installed versions, newest version first."""
        folder = self._dir(tile_id)
        if folder is None or not folder.is_dir():
            return []
        found = [
            package
            for child in sorted(folder.iterdir())
            if child.is_dir() and (package := self.get(tile_id, child.name)) is not None
        ]
        found.sort(key=lambda p: _version_key(p.manifest.version), reverse=True)
        return found

    def list(self) -> list[list[TilePackage]]:
        if not self._root.is_dir():
            return []
        out = []
        for child in sorted(self._root.iterdir()):
            if child.is_dir() and (versions := self.versions(child.name)):
                out.append(versions)
        return out

    # --- writing ---------------------------------------------------------------

    def install(self, package: TilePackage) -> bool:
        """Keep the package; False when exactly this content is already here."""
        tile_id = package.manifest.id
        folder = self._dir(tile_id, package.hash)
        assert folder is not None
        if self.get(tile_id, package.hash) is not None:
            return False
        if not (self._root / tile_id).is_dir() and len(self.list()) >= MAX_TILES:
            raise PackageRefused(f"At most {MAX_TILES} custom tiles can be installed.")
        if len(self.versions(tile_id)) >= MAX_VERSIONS:
            raise PackageRefused(
                f"{package.manifest.name} already has {MAX_VERSIONS} versions installed. "
                "Remove one first."
            )
        staging = folder.with_name(f".{folder.name}.new")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        (staging / "manifest.json").write_bytes(package.manifest_bytes)
        (staging / "tile.js").write_bytes(package.js)
        if package.css:
            (staging / "tile.css").write_bytes(package.css)
        shutil.rmtree(folder, ignore_errors=True)
        staging.rename(folder)
        log.info("custom_tile_installed", tile=tile_id, hash=package.hash,
                 version=package.manifest.version)
        return True

    def remove(self, tile_id: str, digest: str | None = None) -> bool:
        folder = self._dir(tile_id, digest)
        if folder is None or not folder.is_dir():
            return False
        shutil.rmtree(folder)
        parent = self._root / tile_id
        if digest is not None and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
        log.info("custom_tile_removed", tile=tile_id, hash=digest)
        return True

    # --- what the screens' watchdogs said --------------------------------------

    def _problems_path(self) -> Path:
        return self._root / "problems.json"

    def problems(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self._problems_path().read_text())
        except (OSError, ValueError):
            return []
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    def report(self, *, tile_id: str, digest: str, reason: str, board: str, screen: str) -> None:
        """A screen stopped a tile (its watchdog, docs/CUSTOM-TILES.md): kept
        for the admin, newest first, one row per tile, reason and screen."""
        row = {
            "tile": tile_id, "hash": digest, "reason": reason, "board": board,
            "screen": screen, "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "count": 1,
        }
        rows = self.problems()
        same = ("tile", "hash", "reason", "board", "screen")
        for old in rows:
            if all(old.get(key) == row[key] for key in same):
                row["count"] = int(old.get("count") or 1) + 1
                rows.remove(old)
                break
        rows.insert(0, row)
        self._root.mkdir(parents=True, exist_ok=True)
        self._problems_path().write_text(json.dumps(rows[:MAX_PROBLEMS], indent=1))

    def clear_problems(self, tile_id: str) -> None:
        rows = [row for row in self.problems() if row.get("tile") != tile_id]
        if self._problems_path().exists():
            self._problems_path().write_text(json.dumps(rows, indent=1))


def tiles_of(ctx: Any) -> TileStore:
    store = getattr(ctx, "_custom_tiles", None)
    if store is None:
        store = TileStore(Path(ctx.settings.data_dir) / "custom_tiles")
        ctx._custom_tiles = store  # noqa: SLF001
    return store
