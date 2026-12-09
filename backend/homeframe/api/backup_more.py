"""The rest of the store, for backup format 4 (api/backup.py).

Format 3 exported its sections by name, so every feature that grew its own
collection afterwards (sleep, alarms, e-ink displays, cook mode, music mode,
chores...) was silently left out, and so was the TV side's notes table. Now
every collection directory in the store is exported unless it is one the
named sections already carry or one listed in EXCLUDED with its reason, so a
collection added tomorrow is in the backup without anyone remembering to add
it (tests/integration/test_backup_everything.py walks the store to hold that).

These records go out and come back as their files hold them: the feature that
owns each one migrates it on its next read, as it does after an upgrade. A
record with a secret-looking key is skipped and named, like a config record.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import validate_id
from homeframe.tv import store as tv_db

log = get_logger(__name__)

#: Carried by api/backup.py's own sections (each with its model and its order).
NAMED = frozenset({
    "dashboards", "dashboards_published", "profiles", "rules", "panels", "rooms",
    "alerts", "groups", "people", "config", "screensavers",
})

#: Never exported, and why.
EXCLUDED = {
    "users": "accounts and their password hashes: a restore signs in with the box's own admin",
    "api_tokens": "credentials for Home Assistant's integration and scripts",
    "invites": "one-time sign-in links",
    "oauth_grants": "the connected assistants' sign-ins: an assistant connects again",
}

_SECRET_LIKE = ("token", "password", "secret", "api_key", "apikey")


def _root(ctx: Any) -> Path:
    return Path(ctx.settings.store_dir)


def collection_names(ctx: Any) -> list[str]:
    """Every collection directory the store has on disk."""
    root = _root(ctx)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def _leaky(record: dict[str, Any]) -> list[str]:
    return [key for key in record if any(word in key.lower() for word in _SECRET_LIKE)]


def export_collections(ctx: Any) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for name in collection_names(ctx):
        if name in NAMED or name in EXCLUDED:
            continue
        records = []
        for path in sorted((_root(ctx) / name).glob("*.json")):
            try:
                record = json.loads(path.read_text())
            except (OSError, ValueError) as exc:
                log.warning("backup_record_unreadable", collection=name, file=path.name,
                            error=str(exc))
                continue
            if not isinstance(record, dict):
                continue
            leaky = _leaky(record)
            if leaky:
                log.warning("backup_record_skipped", collection=name, record_id=path.stem,
                            keys=leaky)
                continue
            records.append({**record, "id": record.get("id") or path.stem})
        out[name] = records
    return out


def _write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False).encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def restore_collections(
    ctx: Any, sections: dict[str, list[dict[str, Any]]], counts: dict[str, int],
    problems: list[str],
) -> list[str]:
    """Each section replaces its collection (what it does not list is deleted), as
    the named sections do. The names restored, for the caller to reload."""
    restored: list[str] = []
    for name, records in sections.items():
        if name in NAMED or name in EXCLUDED:
            problems.append(f"collection {name!r}: not restorable here")
            continue
        try:
            validate_id(name)
        except Exception:  # noqa: BLE001
            problems.append(f"collection {name!r}: not a collection name")
            continue
        directory = _root(ctx) / name
        kept: set[str] = set()
        for record in records:
            record_id = record.get("id") if isinstance(record, dict) else None
            try:
                if _leaky(record):
                    raise ValueError("carries a secret-looking key")
                _write(directory / f"{validate_id(str(record_id))}.json", record)
                kept.add(str(record_id))
                counts["collections"] = counts.get("collections", 0) + 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{name} {record_id!r}: {exc}")
        for stale in sorted(p.stem for p in directory.glob("*.json")):
            if stale not in kept:
                (directory / f"{stale}.json").unlink(missing_ok=True)
                counts["deleted"] = counts.get("deleted", 0) + 1
        restored.append(name)
    return restored


# --- the TV side's tables ----------------------------------------------------------

def export_notes() -> list[dict[str, Any]]:
    return tv_db.q("select id, text, rooms, created, expires from notes order by created")


def export_icons() -> list[dict[str, Any]]:
    return tv_db.q("select package, filename, created from icons order by created")


def restore_notes(rows: list[dict[str, Any]], counts: dict[str, int], problems: list[str]) -> None:
    tv_db.x("delete from notes")
    for row in rows:
        try:
            tv_db.x("insert or replace into notes (id, text, rooms, created, expires)"
                    " values (?,?,?,?,?)", row["id"], row["text"], row.get("rooms", '["all"]'),
                    row["created"], row.get("expires", 0))
            counts["notes"] = counts.get("notes", 0) + 1
        except Exception as exc:  # noqa: BLE001
            problems.append(f"note {row.get('id')!r}: {exc}")


def restore_icons(rows: list[dict[str, Any]], counts: dict[str, int], problems: list[str]) -> None:
    tv_db.x("delete from icons")
    for row in rows:
        try:
            tv_db.x("insert or replace into icons (package, filename, created) values (?,?,?)",
                    row["package"], row["filename"], row["created"])
            counts["tv_icons"] = counts.get("tv_icons", 0) + 1
        except Exception as exc:  # noqa: BLE001
            problems.append(f"icon {row.get('package')!r}: {exc}")
