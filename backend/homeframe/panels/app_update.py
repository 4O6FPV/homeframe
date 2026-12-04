"""The Homeframe app updating itself from the server (#111, docs/TABLET-APP.md).

A room's tablet is updated over ADB (panels/android.py). A phone or tablet
used as someone's personal app, or any device the server has no ADB to, is
not reachable that way: its app (the direct build only; the Play build
updates through Play) asks here, with its own device key, which build the
store holds, downloads it, checks its signing certificate against its own,
and hands it to Android's package installer.

The newest build is the tablet APK store's (`android.newest()`), offered only
when the APK says it is the tablet app: a TV build uploaded to the wrong store
is never handed to a phone. What the store holds is read from the APK once
per file (its manifest's version, its size, its SHA-256), not on every ask.

The same build is the admin's "Download the app" for a first install:
`GET /app/homeframe.apk`, without a key, on the house's own network (the rule
pairing by code follows: api/pairing.py `start`).
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Any

from homeframe.panels import android
from homeframe.tv import apk_info

#: What the app downloads it as, and the public download's name.
MEDIA_TYPE = "application/vnd.android.package-archive"


@dataclass(frozen=True)
class Build:
    name: str
    path: str
    version_code: int
    version_name: str
    size: int
    sha256: str

    def offer(self) -> dict[str, Any]:
        """What the app is told: never the store's path."""
        return {
            "package": android.PACKAGE,
            "version_code": self.version_code,
            "version_name": self.version_name,
            "size": self.size,
            "sha256": self.sha256,
        }


# (path, mtime, size) -> the build read from it, or None when it is not one.
_read: dict[tuple[str, float, int], Build | None] = {}


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _build(name: str) -> Build | None:
    path = os.path.join(android.apk_dir(), name)
    try:
        stat = os.stat(path)
    except OSError:
        return None
    key = (path, stat.st_mtime, stat.st_size)
    if key in _read:
        return _read[key]
    found = apk_info.info(path)
    build = None
    if (
        found
        and found["package"] == android.PACKAGE
        and isinstance(found["version_code"], int)
    ):
        build = Build(
            name=name,
            path=path,
            version_code=found["version_code"],
            version_name=found["version_name"] or str(found["version_code"]),
            size=stat.st_size,
            sha256=_sha256(path),
        )
    # One entry per file in the store: an old file's entry goes with it.
    for old in [k for k in _read if k[0] == path]:
        del _read[old]
    _read[key] = build
    return build


def newest() -> Build | None:
    """The store's newest tablet build, when it is the tablet app's."""
    name = android.newest()
    return _build(name) if name else None
