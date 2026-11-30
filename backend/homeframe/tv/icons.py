"""Custom app icons for the TV home screen (a TV concept, not a picture album)."""

from __future__ import annotations

import os
import time

from PIL import Image

from homeframe.pictures.library import open_picture
from homeframe.tv import store as db


def icon_dir() -> str:
    return db.path("icons")


def save_icon(package: str, data: bytes) -> None:
    os.makedirs(icon_dir(), exist_ok=True)
    im = open_picture(data).convert("RGBA")
    im.thumbnail((512, 512), Image.LANCZOS)
    im.save(os.path.join(icon_dir(), f"{os.path.basename(package)}.png"), "PNG")
    db.x(
        "insert or replace into icons (package, filename, created) values (?,?,?)",
        package,
        f"{package}.png",
        time.time(),
    )
