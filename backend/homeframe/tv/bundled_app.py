"""The TV app that ships inside the server image.

Release images carry the signed Homeframe for TV APK (`/app/tv-apk`, put there
by the release workflow), so a new server can set up TVs straight away — no app
store, no upload. On start, any bundled APK the TV app store does not have yet
is copied in, keeping its build time, so an APK uploaded by hand later (newer)
still wins, and a newer release image brings its own APK in.
"""

from __future__ import annotations

import os
import shutil

from homeframe.core.env import getenv
from homeframe.core.logging import get_logger
from homeframe.tv import deploy

log = get_logger(__name__)

DEFAULT_DIR = "/app/tv-apk"


def seed(bundled_dir: str | None = None) -> list[str]:
    """Copy bundled APKs the store lacks; the names copied."""
    source = bundled_dir or getenv("TV_APK_DIR") or DEFAULT_DIR
    if not os.path.isdir(source):
        return []
    target = deploy.apk_dir()
    os.makedirs(target, exist_ok=True)
    copied = []
    for name in sorted(os.listdir(source)):
        if not name.endswith(".apk") or os.path.exists(os.path.join(target, name)):
            continue
        shutil.copy2(os.path.join(source, name), os.path.join(target, name))
        copied.append(name)
    if copied:
        log.info("tv_app_bundled", apks=copied)
    return copied
