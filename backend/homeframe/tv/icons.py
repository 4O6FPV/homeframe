"""Custom app icons for the TV home screen (a TV concept, not a picture album)."""

from __future__ import annotations

import os
import time

from PIL import Image

from homeframe.core.safepath import PathEscape, inside
from homeframe.pictures.library import open_picture
from homeframe.tv import store as db


def icon_dir() -> str:
    return db.path("icons")


def icon_path(package: str) -> str | None:
    """Where an app's custom icon lives, or None for a name that is not a package's."""
    try:
        return inside(icon_dir(), f"{os.path.basename(package)}.png")
    except PathEscape:
        return None


def save_icon(package: str, data: bytes) -> None:
    os.makedirs(icon_dir(), exist_ok=True)
    im = open_picture(data).convert("RGBA")
    im.thumbnail((512, 512), Image.LANCZOS)
    path = icon_path(package)
    if path is None:
        raise ValueError("not an app's package name")
    im.save(path, "PNG")
    db.x(
        "insert or replace into icons (package, filename, created) values (?,?,?)",
        package,
        f"{package}.png",
        time.time(),
    )
