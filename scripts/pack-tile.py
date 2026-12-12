#!/usr/bin/env python3
"""Pack a custom tile's folder into a .hftile file (docs/CUSTOM-TILES.md).

    python3 scripts/pack-tile.py examples/custom-tiles/big-number [out-dir]

The folder holds manifest.json and tile.js (a tile has no stylesheet: Homeframe
refuses a file with a tile.css). The file is a zip of exactly those, and the fingerprint printed is the one the admin
shows when the file is added: sha256 over the three files (each led by its
name and length), so the same tile always has the same fingerprint. Standard
library only; Homeframe checks the file again when it is added.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

FILES = ("manifest.json", "tile.js", "tile.css")


def fingerprint(parts: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in FILES:
        data = parts.get(name, b"")
        digest.update(f"{name}:{len(data)}\n".encode())
        digest.update(data)
    return digest.hexdigest()


def pack(folder: Path, out_dir: Path) -> tuple[Path, str]:
    parts = {name: (folder / name).read_bytes() for name in FILES if (folder / name).exists()}
    for required in ("manifest.json", "tile.js"):
        if required not in parts:
            raise SystemExit(f"{folder} has no {required}")
    manifest = json.loads(parts["manifest.json"])
    out = out_dir / f"{manifest['id']}-{manifest['version']}.hftile"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            if parts.get(name):
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, parts[name])
    return out, fingerprint(parts)


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    folder = Path(argv[1])
    out_dir = Path(argv[2]) if len(argv) == 3 else Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    out, digest = pack(folder, out_dir)
    print(f"{out}\nfingerprint {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
