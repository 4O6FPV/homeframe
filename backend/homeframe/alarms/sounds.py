"""The sounds an alarm can ring with, and the sleep sounds.

Three kinds of source, one list:

- `builtin`: made by scripts/make_alarm_sounds.py and shipped in this package
  (`sounds/`), public domain.
- `recorded`: real recordings from free libraries, shipped in `sounds/recorded/`
  with their licences (ATTRIBUTION.md beside them).
- `upload`: the household's own files, added in the admin and kept under the
  data directory. Their ids start `u-`, so they never collide with a shipped one.

Every sound is served at `/api/alarms/sounds/<id>/file` (api/alarms.py) to the
screens, the tablet app's own player and Home Assistant speakers alike; a
screen asks for that path, so nothing but the id travels with an alarm.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from pathlib import Path
from typing import Any, Literal

import structlog

from homeframe.alarms.model import AlarmError

log = structlog.get_logger(__name__)

SHIPPED = Path(__file__).with_name("sounds")
SOUND_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
#: An upload's file: what a browser, the tablet and a speaker can all play.
TYPES = {
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_UPLOADS = 100
#: The two Web Audio patterns the first screens rang with; still valid ids.
LEGACY = ("gentle", "classic")

Kind = Literal["alarm", "sleep"]


def _magic_ok(ext: str, data: bytes) -> bool:
    """The file is what its name says, as far as its first bytes tell."""
    head = data[:12]
    if ext == ".mp3":
        return head.startswith(b"ID3") or (
            len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0
        )
    if ext in (".ogg", ".oga"):
        return head.startswith(b"OggS")
    if ext in (".m4a",):
        return head[4:8] == b"ftyp"
    if ext == ".aac":
        return len(head) > 1 and head[0] == 0xFF and head[1] & 0xF0 == 0xF0
    if ext == ".wav":
        return head.startswith(b"RIFF") and head[8:12] == b"WAVE"
    if ext == ".flac":
        return head.startswith(b"fLaC")
    return False


class SoundLibrary:
    def __init__(self, upload_dir: str | os.PathLike[str], shipped: Path = SHIPPED) -> None:
        self._dir = Path(upload_dir)
        self._shipped = shipped
        self._lock = threading.Lock()
        self._builtin = self._load_shipped()

    # --- shipped --------------------------------------------------------------

    def _load_shipped(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for folder, source in (
            (self._shipped, "builtin"),
            (self._shipped / "recorded", "recorded"),
        ):
            try:
                listed = json.loads((folder / "sounds.json").read_text())
            except (OSError, ValueError):
                continue
            for item in listed:
                sound_id = str(item.get("id", ""))
                path = folder / str(item.get("file", ""))
                if not SOUND_ID.match(sound_id) or not path.is_file():
                    continue
                if sound_id in out:
                    # A recording named like a made sound: the recording wins.
                    log.info("alarm_sound_shadowed", sound_id=sound_id)
                out[sound_id] = {
                    "id": sound_id,
                    "name": str(item.get("name") or sound_id),
                    "description": str(item.get("description") or ""),
                    "kind": "sleep" if item.get("kind") == "sleep" else "alarm",
                    "source": source,
                    "seconds": item.get("seconds"),
                    "credit": item.get("author")
                    and f"{item['author']} ({item.get('licence', '')})",
                    "_path": str(path),
                }
        return out

    # --- uploads --------------------------------------------------------------

    def _index_path(self) -> Path:
        return self._dir / "index.json"

    def _uploads(self) -> dict[str, dict[str, Any]]:
        try:
            listed = json.loads(self._index_path().read_text())
        except (OSError, ValueError):
            return {}
        out = {}
        for item in listed if isinstance(listed, list) else []:
            if isinstance(item, dict) and str(item.get("id", "")).startswith("u-"):
                out[item["id"]] = item
        return out

    def _write_uploads(self, items: dict[str, dict[str, Any]]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = self._index_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(list(items.values()), indent=1))
        os.replace(tmp, self._index_path())

    def add(self, data: bytes, filename: str, name: str, kind: Kind) -> dict[str, Any]:
        ext = os.path.splitext(filename or "")[1].lower()
        if ext not in TYPES:
            raise AlarmError("An MP3, OGG, M4A, AAC, WAV or FLAC file")
        if len(data) > MAX_UPLOAD_BYTES:
            raise AlarmError("Larger than 25 MB", status=413)
        if not _magic_ok(ext, data):
            raise AlarmError(f"That does not look like a {ext[1:].upper()} file")
        name = (name or os.path.splitext(os.path.basename(filename))[0]).strip()[:60] or "Sound"
        with self._lock:
            items = self._uploads()
            if len(items) >= MAX_UPLOADS:
                raise AlarmError(f"{MAX_UPLOADS} sounds is the most the library keeps", status=409)
            sound_id = f"u-{secrets.token_hex(5)}"
            self._dir.mkdir(parents=True, exist_ok=True)
            (self._dir / f"{sound_id}{ext}").write_bytes(data)
            items[sound_id] = {
                "id": sound_id,
                "name": name,
                "kind": kind,
                "file": f"{sound_id}{ext}",
            }
            self._write_uploads(items)
        log.info("alarm_sound_added", sound_id=sound_id, kind=kind, bytes=len(data))
        return self.get(sound_id)

    def change(
        self, sound_id: str, *, name: str | None = None, kind: Kind | None = None
    ) -> dict[str, Any]:
        with self._lock:
            items = self._uploads()
            if sound_id not in items:
                raise AlarmError("Only an uploaded sound can be changed", status=404)
            if name is not None and name.strip():
                items[sound_id]["name"] = name.strip()[:60]
            if kind is not None:
                items[sound_id]["kind"] = kind
            self._write_uploads(items)
        return self.get(sound_id)

    def remove(self, sound_id: str) -> None:
        with self._lock:
            items = self._uploads()
            item = items.pop(sound_id, None)
            if item is None:
                raise AlarmError("Only an uploaded sound can be removed", status=404)
            self._write_uploads(items)
            try:
                (self._dir / item["file"]).unlink()
            except OSError:
                pass
        log.info("alarm_sound_removed", sound_id=sound_id)

    # --- reading --------------------------------------------------------------

    def _all(self) -> dict[str, dict[str, Any]]:
        out = dict(self._builtin)
        for sound_id, item in self._uploads().items():
            out[sound_id] = {
                "id": sound_id,
                "name": item.get("name") or sound_id,
                "description": "",
                "kind": "sleep" if item.get("kind") == "sleep" else "alarm",
                "source": "upload",
                "seconds": None,
                "credit": None,
                "_path": str(self._dir / str(item.get("file", ""))),
            }
        return out

    @staticmethod
    def public(item: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in item.items() if not k.startswith("_")}
        out["url"] = f"/api/alarms/sounds/{item['id']}/file"
        return out

    def list(self) -> list[dict[str, Any]]:
        return [self.public(item) for item in self._all().values()]

    def get(self, sound_id: str) -> dict[str, Any]:
        item = self._all().get(sound_id)
        if item is None:
            raise AlarmError(f"No such sound: {sound_id}", status=404)
        return self.public(item)

    def exists(self, sound_id: str) -> bool:
        return sound_id in LEGACY or sound_id in self._all()

    def file(self, sound_id: str) -> tuple[str, str]:
        """(path, media type) of a sound's file, or AlarmError(404)."""
        item = self._all().get(sound_id)
        path = item and item.get("_path")
        if not path or not os.path.isfile(path):
            raise AlarmError(f"No such sound: {sound_id}", status=404)
        return path, TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
