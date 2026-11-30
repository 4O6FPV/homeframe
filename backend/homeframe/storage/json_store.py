"""Versioned JSON record store — FR-B-5, NFR-6.

Persistence is plain JSON files on a mounted volume, one file per record, so
dashboards stay diffable, git-committable, and trivially exportable (§9). A
per-collection index is not maintained on disk: at our scale (tens of
dashboards, a handful of profiles/panels) a directory listing is cheaper than
keeping an index consistent, and it cannot drift from reality.

Two invariants this module exists to guarantee:

1. **Atomic writes.** Write to a temp file in the same directory, fsync, then
   `os.replace`. A power cut during a publish leaves either the old record or
   the new one, never a half-written file ("partial writes, power
   loss → no corruption").
2. **Every record carries `schema_version`,** and migrations run on *load*, not
   on a batch upgrade. An interrupted migration therefore cannot corrupt
   anything — the file on disk stays at its old version until something
   successfully rewrites it (NFR-6, "migration interruption").

And one the admin relies on: **a stale edit is refused, not applied.** Every
record carries a `revision` the store owns. A person's edit (`Edit`) moves it
on and, given the revision the editor loaded, is refused with `StaleRevision`
when someone else has saved since — two tabs saving the same room used to mean
the later one silently undid the earlier. Writes that are not a person's edit
(a heartbeat, a migration, a restore) keep the revision as it is, so they never
make an open editor's next save look stale.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

# Record ids become filenames, so they are constrained rather than escaped:
# an id that cannot express a path separator or a dotfile cannot traverse.
_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")

Migration = Callable[[dict[str, Any]], dict[str, Any]]


class StorageError(RuntimeError):
    """Raised on malformed ids, unreadable records, or failed migrations."""


class RecordNotFound(StorageError):
    pass


class InvalidRecordId(StorageError):
    """An id no record could ever have. To a caller, the same as not found."""


class StaleRevision(StorageError):
    """An edit made from a copy someone else has since saved over."""

    def __init__(self, collection: str, record_id: str, expected: int, actual: int) -> None:
        super().__init__(
            f"{collection}/{record_id} changed since it was loaded "
            f"(revision {expected}, now {actual})"
        )
        self.expected = expected
        self.actual = actual


@dataclass(frozen=True)
class Edit:
    """Marks a write as a person's edit, which moves the record's revision on.

    `expected` is the revision the editor loaded; when given, the write is
    refused with `StaleRevision` if the stored record has moved past it. None
    is an edit from a caller that did not say (an older admin, a script): it
    still counts as a change, so an editor that did load a revision notices.
    """

    expected: int | None = None


def validate_id(record_id: str) -> str:
    if not isinstance(record_id, str) or not _ID_RE.match(record_id):
        raise InvalidRecordId(
            f"Invalid record id {record_id!r}: must be 1-64 chars of "
            "[a-zA-Z0-9_-] and start alphanumeric"
        )
    return record_id


class JsonCollection:
    """One directory of JSON records of a single kind (dashboards, panels, …).

    `migrations` maps a *source* schema_version to a function producing the next
    version's shape. They are applied in sequence on load until the record
    reaches `current_version`.
    """

    def __init__(
        self,
        root: Path,
        name: str,
        current_version: int = 1,
        migrations: dict[int, Migration] | None = None,
        revisions: bool = True,
    ) -> None:
        self._dir = root / name
        # Off only for a kind that keeps its own `revision` (dashboards).
        self._revisions = revisions
        self._name = name
        self._current_version = current_version
        self._migrations = migrations or {}
        self._lock = threading.Lock()
        self._dir.mkdir(parents=True, exist_ok=True)

    @property
    def current_version(self) -> int:
        return self._current_version

    @property
    def revisions(self) -> bool:
        return self._revisions

    def _path(self, record_id: str) -> Path:
        return self._dir / f"{validate_id(record_id)}.json"

    # --- migration ---------------------------------------------------------

    def _migrate(self, record: dict[str, Any], record_id: str) -> tuple[dict[str, Any], bool]:
        """Bring a record up to `current_version`. Returns (record, changed)."""
        version = record.get("schema_version")
        if version is None:
            # Pre-versioning records are treated as v1 rather than rejected —
            # forward compatibility is the point of NFR-6.
            version = 1
            record = {**record, "schema_version": 1}

        if not isinstance(version, int) or version < 1:
            raise StorageError(
                f"{self._name}/{record_id}: invalid schema_version {version!r}"
            )
        if version > self._current_version:
            # Wrote with a newer build, now running an older one. Refuse rather
            # than guess — silently downgrading loses fields.
            raise StorageError(
                f"{self._name}/{record_id}: schema_version {version} is newer than "
                f"this build supports ({self._current_version}). Upgrade Homeframe."
            )

        changed = False
        while version < self._current_version:
            migration = self._migrations.get(version)
            if migration is None:
                raise StorageError(
                    f"{self._name}/{record_id}: no migration from schema_version "
                    f"{version} to {version + 1}"
                )
            record = migration(record)
            version += 1
            record["schema_version"] = version
            changed = True
            log.info(
                "record_migrated",
                collection=self._name,
                record_id=record_id,
                to_version=version,
            )
        return record, changed

    # --- read --------------------------------------------------------------

    def get(self, record_id: str) -> dict[str, Any]:
        path = self._path(record_id)
        if not path.exists():
            raise RecordNotFound(f"{self._name}/{record_id} not found")
        try:
            record = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise StorageError(f"{self._name}/{record_id}: malformed JSON: {exc}") from exc
        if not isinstance(record, dict):
            raise StorageError(f"{self._name}/{record_id}: expected a JSON object")

        record, changed = self._migrate(record, record_id)
        if changed:
            # Persist the migrated shape so the cost is paid once. If this write
            # fails we still return the migrated record — the read succeeds and
            # we retry the rewrite next load.
            try:
                self.put(record_id, record, _skip_migration=True)
            except OSError as exc:
                log.warning(
                    "migration_writeback_failed",
                    collection=self._name,
                    record_id=record_id,
                    error=str(exc),
                )
        return record

    def list_ids(self) -> list[str]:
        return sorted(p.stem for p in self._dir.glob("*.json"))

    def list_all(self) -> list[dict[str, Any]]:
        """Load every record, skipping (and logging) any that fail to load.

        A single corrupt dashboard must not make the admin list page 500 — the
        broken one is surfaced by "validate dashboard" (FR-HA-9 / §11.2).
        """
        out = []
        for record_id in self.list_ids():
            try:
                out.append(self.get(record_id))
            except StorageError as exc:
                log.error(
                    "record_load_failed",
                    collection=self._name,
                    record_id=record_id,
                    error=str(exc),
                )
        return out

    def exists(self, record_id: str) -> bool:
        return self._path(record_id).exists()

    # --- write -------------------------------------------------------------

    def put(
        self,
        record_id: str,
        record: dict[str, Any],
        *,
        edit: Edit | None = None,
        _skip_migration: bool = False,
    ) -> dict[str, Any]:
        """Write a record. `edit` makes it a person's edit (see `Edit`)."""
        if not isinstance(record, dict):
            raise StorageError(f"{self._name}/{record_id}: record must be a dict")

        record = {**record, "id": validate_id(record_id)}
        if not _skip_migration:
            record.setdefault("schema_version", self._current_version)
            record, _ = self._migrate(record, record_id)

        path = self._path(record_id)

        with self._lock:
            # Read and written under one lock, so two edits from the same
            # revision cannot both pass the check.
            if self._revisions:
                record["revision"] = self._next_revision(record_id, path, edit)
            payload = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False)
            tmp = path.with_suffix(".json.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, payload.encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
            # fsync the directory too, so the rename itself is durable.
            dir_fd = os.open(self._dir, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        return record

    def _next_revision(self, record_id: str, path: Path, edit: Edit | None) -> int:
        """The stored revision, moved on by one for an edit.

        The record being written is not trusted for it: a model built from a
        request body carries whatever the browser had, and a write that is not
        an edit must leave it where the last edit put it.
        """
        current = 0
        try:
            stored = json.loads(path.read_text())
            if isinstance(stored, dict) and isinstance(stored.get("revision"), int):
                current = stored["revision"]
        except (OSError, json.JSONDecodeError):
            pass  # a new record, or one get() will report as malformed
        if edit is None:
            return current
        if edit.expected is not None and path.exists() and edit.expected != current:
            raise StaleRevision(self._name, record_id, edit.expected, current)
        return current + 1

    def delete(self, record_id: str) -> None:
        path = self._path(record_id)
        if not path.exists():
            raise RecordNotFound(f"{self._name}/{record_id} not found")
        with self._lock:
            path.unlink()
        log.info("record_deleted", collection=self._name, record_id=record_id)


class JsonStore:
    """Root of the on-disk store; hands out one `JsonCollection` per kind."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._collections: dict[str, JsonCollection] = {}
        self._lock = threading.Lock()
        root.mkdir(parents=True, exist_ok=True)

    def registered(self, name: str) -> JsonCollection | None:
        """The collection already handed out under `name`, at its own version
        (the trash snapshots and restores records of kinds it does not own)."""
        with self._lock:
            return self._collections.get(name)

    def collection(
        self,
        name: str,
        current_version: int = 1,
        migrations: dict[int, Migration] | None = None,
        *,
        revisions: bool = True,
    ) -> JsonCollection:
        with self._lock:
            existing = self._collections.get(name)
            if existing is None:
                existing = JsonCollection(
                    self._root, name, current_version, migrations, revisions=revisions
                )
                self._collections[name] = existing
            elif existing.revisions != revisions:
                raise StorageError(
                    f"Collection {name!r} already registered with revisions="
                    f"{existing.revisions}, re-requested with {revisions}"
                )
            elif existing.current_version != current_version:
                # Two call sites disagreeing on a collection's version would
                # silently hand back whichever registered first, and records
                # would migrate (or not) depending on import order.
                raise StorageError(
                    f"Collection {name!r} already registered at version "
                    f"{existing.current_version}, re-requested at {current_version}"
                )
            return existing
