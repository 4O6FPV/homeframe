"""Soft delete (ADMIN-UX-PLAN §9.3, §15.5): what was deleted is kept for a while
and can be put back.

Screens, rooms and rules are kept for 7 days; boards, templates installed
from a shared file (and themes, when they exist) for 30. A deletion
snapshots the object's records, exactly as they were
on disk, before the delete runs; Restore writes them back. Nothing else about
the delete changes: a screen's secrets (a Fully password, an exit PIN) are
still shredded at once and have to be entered again after a restore, which is
the safer way round.

One record per deletion in the `trash` collection. Expired ones are purged
whenever the trash is read.
"""

from __future__ import annotations

import secrets as _secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.models.dashboard import (
    DASHBOARD_COLLECTION,
    PUBLISHED_COLLECTION,
    VERSIONS_COLLECTION,
)
from homeframe.models.panel import PANEL_COLLECTION, ROOM_COLLECTION
from homeframe.models.rules import RULE_COLLECTION
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

TRASH_COLLECTION = "trash"
Kind = Literal["screen", "room", "rule", "board", "template", "theme", "list"]
KEEP_DAYS: dict[str, int] = {
    "screen": 7, "room": 7, "rule": 7, "board": 30, "template": 30, "theme": 30, "list": 30,
}
NOUN: dict[str, str] = {
    "screen": "screen",
    "room": "room",
    "rule": "rule",
    "board": "board",
    "template": "template",
    "theme": "theme",
    "list": "list",
}

_COLLECTIONS: dict[str, tuple[str, ...]] = {
    "screen": (PANEL_COLLECTION,),
    "room": (ROOM_COLLECTION,),
    "rule": (RULE_COLLECTION,),
    "board": (DASHBOARD_COLLECTION, PUBLISHED_COLLECTION),
    # packages/store.py; named here, not imported, as that module imports this one's store.
    "template": ("board_packages",),
    # themes/store.py: a custom theme a shared one replaced.
    "theme": ("themes",),
}
# Collections a restore may open itself: after a restart nothing else may have
# asked for them yet, and a template put back must not silently write nothing.
_OPENED_HERE = ("board_packages",)
#: A list's snapshot (`keep_list`): not a collection, so a plain restore skips it.
LIST_RECORDS = "standalone_list"


class AlreadyThere(StorageError):
    """Restoring would overwrite something made since under the same id."""


def _now() -> datetime:
    return datetime.now(UTC)


class Trash:
    def __init__(self, store: JsonStore) -> None:
        self._store = store
        self._col = store.collection(TRASH_COLLECTION)

    def _records(self, kind: str, object_id: str) -> dict[str, list[tuple[str, dict[str, Any]]]]:
        out: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        names = list(_COLLECTIONS.get(kind, ()))
        if kind == "board":
            names.append(VERSIONS_COLLECTION)
        for name in names:
            col = self._collection(name)
            if col is None:
                continue
            ids = (
                [rid for rid in col.list_ids() if rid.startswith(f"{object_id}--v")]
                if name == VERSIONS_COLLECTION
                else [object_id]
            )
            for rid in ids:
                try:
                    out.setdefault(name, []).append((rid, col.get(rid)))
                except (RecordNotFound, StorageError):
                    continue
        return out

    def keep(
        self, kind: Kind, object_id: str, name: str, *, by: str | None = None
    ) -> dict[str, Any] | None:
        """Snapshot `object_id` before it is deleted. None when there was nothing."""
        records = self._records(kind, object_id)
        if not records:
            return None
        now = _now()
        entry = {
            "id": f"{kind}-{_secrets.token_hex(6)}",
            "kind": kind,
            "object_id": object_id,
            "name": name or object_id,
            "by": by,
            "deleted_at": now.isoformat(timespec="seconds"),
            "expires_at": (now + timedelta(days=KEEP_DAYS[kind])).isoformat(timespec="seconds"),
            "records": {col: [[rid, rec] for rid, rec in recs] for col, recs in records.items()},
        }
        self._col.put(entry["id"], entry)
        log.info("trash_kept", kind=kind, object_id=object_id, entry=entry["id"])
        return entry

    def keep_list(
        self, local_list: Any, *, by: str | None = None
    ) -> dict[str, Any]:
        """Snapshot a Homeframe list (items and all) before it is removed. A list
        is not a record of its own: it lives inside the calendars-and-lists
        record, so its snapshot is its own JSON (`put_back_list` restores it)."""
        now = _now()
        entry = {
            "id": f"list-{_secrets.token_hex(6)}",
            "kind": "list",
            "object_id": local_list.id,
            "name": local_list.name or local_list.id,
            "by": by,
            "deleted_at": now.isoformat(timespec="seconds"),
            "expires_at": (now + timedelta(days=KEEP_DAYS["list"])).isoformat(timespec="seconds"),
            "records": {LIST_RECORDS: [[local_list.id, local_list.model_dump(mode="json")]]},
        }
        self._col.put(entry["id"], entry)
        log.info("trash_kept", kind="list", object_id=local_list.id, entry=entry["id"])
        return entry

    def put_back_list(self, ctx: Any, entry_id: str) -> dict[str, Any]:
        """Put a removed list back on the calendars-and-lists record. Raises
        AlreadyThere when a list now has its id, RecordNotFound when it is no
        longer kept."""
        from homeframe.standalone.model import LocalList

        entry = self.get(entry_id)
        if entry is None or entry.get("kind") != "list":
            raise RecordNotFound(f"trash/{entry_id} not found")
        _rid, record = entry["records"][LIST_RECORDS][0]
        restored = LocalList.model_validate(record)

        def apply(config: Any) -> None:
            if config.list_(restored.id) is not None:
                raise AlreadyThere(f"list/{restored.id} exists")
            config.lists.append(restored)

        ctx.local.store.update(apply)
        self._drop(entry_id)
        log.info("trash_restored", kind="list", object_id=restored.id)
        return entry

    def list(self) -> list[dict[str, Any]]:
        """What can still be put back, newest first. Expired entries go."""
        now = _now().isoformat(timespec="seconds")
        out = []
        for entry in self._col.list_all():
            if str(entry.get("expires_at") or "") <= now:
                self._drop(entry["id"])
                continue
            out.append(entry)
        out.sort(key=lambda e: e.get("deleted_at") or "", reverse=True)
        return out

    def mark(self) -> list[str]:
        """Moves when something is kept or put back, without reading the entries."""
        return sorted(self._col.list_ids())

    def public(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            k: entry.get(k)
            for k in ("id", "kind", "object_id", "name", "by", "deleted_at", "expires_at")
        }

    def get(self, entry_id: str) -> dict[str, Any] | None:
        try:
            entry = self._col.get(entry_id)
        except (RecordNotFound, StorageError):
            return None
        if str(entry.get("expires_at") or "") <= _now().isoformat(timespec="seconds"):
            self._drop(entry_id)
            return None
        return entry

    def restore(self, entry_id: str) -> dict[str, Any]:
        """Write the records back. Raises AlreadyThere when the id is taken."""
        entry = self.get(entry_id)
        if entry is None:
            raise RecordNotFound(f"trash/{entry_id} not found")
        main = _COLLECTIONS.get(entry["kind"], ())
        for name in main:
            col = self._collection(name)
            if col is not None and col.exists(entry["object_id"]):
                raise AlreadyThere(f"{entry['kind']}/{entry['object_id']} exists")
        for name, recs in (entry.get("records") or {}).items():
            col = self._collection(name)
            if col is None:
                continue
            for rid, record in recs:
                col.put(rid, record)
        self._drop(entry_id)
        log.info("trash_restored", kind=entry["kind"], object_id=entry["object_id"])
        return entry

    def _collection(self, name: str):  # noqa: ANN202 - JsonCollection | None
        col = self._store.registered(name)
        if col is None and name in _OPENED_HERE:
            col = self._store.collection(name)
        return col

    def _drop(self, entry_id: str) -> None:
        try:
            self._col.delete(entry_id)
        except (RecordNotFound, StorageError):
            pass


def trash_of(ctx: Any) -> Trash:
    trash = getattr(ctx, "_trash", None)
    if trash is None:
        trash = Trash(ctx.store)
        ctx._trash = trash  # noqa: SLF001
    return trash
