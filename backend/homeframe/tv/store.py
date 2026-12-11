"""SQLite storage for the TVs: TVs, albums, images, custom icons, family notes.

The hub's schema, unchanged, so its hub.db moves across as a file. Small and
single-writer (one process), so plain sqlite3 with JSON columns.

Paths resolve at call time from HOMEFRAME_TV_DATA, else <HOMEFRAME_DATA_DIR>/tv:
the hub read them at import, which inside Homeframe would pin every test that
merely imports the app to /data.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any

from homeframe.core.env import getenv

_lock = threading.Lock()

SCHEMA = """
create table if not exists tvs (
  id text primary key,            -- device id chosen at provisioning (e.g. office)
  room text not null,
  name text not null,
  token_hash text not null,
  pending_token_hash text,        -- a token handed over and not yet used (tv/handover.py)
  config text not null,           -- JSON, see config.default_config()
  last_seen real default 0,
  last_ip text default '',
  adb_port integer default 5555,
  app_version text default '',
  state text default '{}',        -- JSON heartbeat: home_visible, screensaver_active, ...
  apps text default '[]',         -- JSON [{package, label, banner}] reported by the TV
  created real not null
);
create table if not exists albums (
  id text primary key,
  name text not null,
  kind text not null,             -- upload | immich | bundled | icloud | links
  immich_album_id text default '',
  created real not null
);
create table if not exists images (
  id text primary key,
  album_id text not null references albums(id) on delete cascade,
  filename text not null,
  width integer, height integer,
  created real not null
);
create table if not exists icons (
  package text primary key,       -- custom icon per app package
  filename text not null,
  created real not null
);
create table if not exists notes (
  id text primary key,
  text text not null,
  rooms text not null default '["all"]',
  created real not null,
  expires real default 0
);
create table if not exists events (
  tv text not null,
  ts real not null,
  kind text not null,             -- connect | disconnect | crash | screen_on | screen_off | ...
  detail text default ''
);
create index if not exists events_tv_ts on events (tv, ts);
create table if not exists checkins (
  day text primary key,           -- YYYY-MM-DD
  report text not null            -- JSON from health.checkin()
);
"""


_configured: str | None = None


def configure(directory: str | os.PathLike[str]) -> None:
    """Pin the TV data dir (the server passes <settings.data_dir>/tv)."""
    global _configured
    _configured = os.fspath(directory)


def data_dir() -> str:
    explicit = getenv("TV_DATA")
    if explicit:
        return explicit
    if _configured:
        return _configured
    return os.path.join(getenv("DATA_DIR", "/data"), "tv")


def path(*parts: str) -> str:
    return os.path.join(data_dir(), *parts)


_conn: sqlite3.Connection | None = None
_conn_path: str | None = None


def db() -> sqlite3.Connection:
    """The connection for the current data dir (reopened if it moved — tests)."""
    global _conn, _conn_path
    wanted = path("hub.db")
    if _conn is None or _conn_path != wanted:
        os.makedirs(data_dir(), exist_ok=True)
        conn = sqlite3.connect(wanted, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("pragma foreign_keys = on")
        conn.executescript(SCHEMA)
        _add_columns(conn)
        _conn, _conn_path = conn, wanted
    return _conn


# Columns added after the hub's schema: `create table if not exists` leaves an
# older hub.db without them, so each is added in place when missing.
_ADDED = {
    "tvs": (("pending_token_hash", "text"),),
    # An album read from a link (pictures/remote.py): an iCloud shared album's
    # link, or a list of picture links, one per line.
    # `drawings_by`: the child whose drawings this album holds (#240,
    # pictures/drawings.py); empty for an album of photos.
    "albums": (("source", "text default ''"), ("drawings_by", "text default ''")),
}


def _add_columns(conn: sqlite3.Connection) -> None:
    for table, columns in _ADDED.items():
        have = {row[1] for row in conn.execute(f"pragma table_info({table})")}
        for name, kind in columns:
            if name not in have:
                conn.execute(f"alter table {table} add column {name} {kind}")
    conn.commit()


SNAPSHOT_KEEP = 7


def snapshot(keep: int = SNAPSHOT_KEEP) -> str:
    """A consistent copy of hub.db under snapshots/, newest `keep` kept.

    The house's nightly restic run copies this directory as plain files, and a
    live SQLite file copied mid-write restores torn; it takes safe dumps only of
    databases in other folders. So the TV side makes its own copy with SQLite's
    backup API (under the same lock as every write), before that run.
    """
    folder = path("snapshots")
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, time.strftime("hub-%Y-%m-%d.db"))
    partial = final + ".part"
    with _lock:
        target = sqlite3.connect(partial)
        try:
            db().backup(target)
        finally:
            target.close()
    os.replace(partial, final)
    snapshots = sorted(f for f in os.listdir(folder) if f.startswith("hub-") and f.endswith(".db"))
    for old in snapshots[:-keep]:
        os.remove(os.path.join(folder, old))
    return final


def q(sql: str, *args: Any) -> list[dict[str, Any]]:
    with _lock:
        rows = db().execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def x(sql: str, *args: Any) -> None:
    with _lock:
        db().execute(sql, args)
        db().commit()


def tv_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for k in ("config", "state", "apps"):
        out[k] = json.loads(out.get(k) or ("[]" if k == "apps" else "{}"))
    out.pop("token_hash", None)
    out.pop("pending_token_hash", None)
    out["online"] = time.time() - (out.get("last_seen") or 0) < 90
    # Whether its default keyboard draws on the screen (keyboards.py), for the admin.
    from homeframe.tv import keyboards

    out["keyboard"] = keyboards.describe(out["state"] if isinstance(out["state"], dict) else {})
    return out
