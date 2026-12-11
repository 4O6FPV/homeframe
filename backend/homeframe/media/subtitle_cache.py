"""Subtitle tracks read out of films, kept on disk (#242, media/wallwatch.py).

Reading a text track out of a large film means reading the film from end to
end: 30 seconds to two minutes. The answer is a few hundred kilobytes of
WebVTT that does not change while the file does not, so it is kept here, one
small file per film file and track, and the second time is at once: after a
restart of the server too, which the copies kept in memory did not survive.

- **What names a copy:** Plex's address of the film's file (it changes when
  the file does), the track's number, its format, and `MADE_BY`, which is
  raised when the way a track becomes WebVTT changes (media/subtitle_ass.py),
  so copies made the old way are not served.
- **What is kept:** the newest `KEEP` by last use; the rest are removed when a
  new one is written. Nothing here is a secret and nothing is lost with it:
  a missing copy is read out of the film again.
- **Never in the way:** a folder that cannot be written, a copy that cannot be
  read or is not WebVTT is the same as no copy.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
from pathlib import Path

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: Raised when a track is turned into WebVTT differently than before.
MADE_BY = "1"
#: Copies kept, by last use. A film's track is 50 to 500 kB.
KEEP = 300
_SUFFIX = ".vtt"


class SubtitleCache:
    """The folder of copies. `folder=None` keeps nothing (tests, a server
    with no data folder)."""

    def __init__(self, folder: Path | None, *, keep: int = KEEP) -> None:
        self._folder = folder
        self._keep = max(1, keep)

    def _path(self, key: tuple[str, ...]) -> Path | None:
        if self._folder is None:
            return None
        digest = hashlib.sha256("\x1f".join((MADE_BY, *key)).encode()).hexdigest()
        return self._folder / f"{digest}{_SUFFIX}"

    def has(self, key: tuple[str, ...]) -> bool:
        path = self._path(key)
        try:
            return path is not None and path.is_file()
        except OSError:
            return False

    def get(self, key: tuple[str, ...]) -> str | None:
        """The copy, and it counts as used now."""
        path = self._path(key)
        if path is None:
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if not text.lstrip("﻿").lstrip().startswith("WEBVTT"):
            return None
        with contextlib.suppress(OSError):
            os.utime(path)
        return text

    def put(self, key: tuple[str, ...], text: str) -> None:
        path = self._path(key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Whole or not at all: a reader never finds half a track.
            partial = path.with_name(f"{path.name}.{os.getpid()}.part")
            partial.write_text(text, encoding="utf-8")
            os.replace(partial, path)
            self._prune(path.parent)
        except OSError as exc:
            log.info("subtitle_cache_not_written", error=type(exc).__name__)

    def _prune(self, folder: Path) -> None:
        kept = []
        for entry in folder.iterdir():
            if entry.name.endswith(_SUFFIX):
                with contextlib.suppress(OSError):
                    kept.append((entry.stat().st_mtime, entry))
        kept.sort(reverse=True)
        for _, entry in kept[self._keep:]:
            with contextlib.suppress(OSError):
                entry.unlink()
