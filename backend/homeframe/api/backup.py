"""Backup and restore — NFR-10.

"Full export restores on a fresh instance."

What is *not* in the export matters as much as what is. Secrets are excluded:
the HA token, Frigate credentials, and panel device tokens stay behind. That
makes the export safe to keep in git or a cloud backup — the design says
dashboards-as-JSON gives "export/import and git backup for free", and an export
carrying credentials would quietly make that advice dangerous.

The cost is that a restore needs the HA token re-entered and panels
re-provisioned. That is a few minutes of work once, against a backup file that
can be stored anywhere without thought.

Two things the first version got wrong, both fixed in format 2:

- It exported six of the store's collections and called itself "everything".
  Alerts, groups, the household, the album, the image library, the appearance
  record and every integration URL were left behind, so a restore came back
  with the boards and none of what the boards referred to. Every non-secret
  collection is exported now, and the media directories are listed — listed,
  not carried: an album is tens of megabytes of bytes that belong in the
  host's volume backup (`deploy/homeframe-backup.timer`), not in a JSON document.
  A restore says which files it expected and could not find.
- It merged. A record present here and absent from the export survived a
  "restore", so restoring last week's export onto a box that had since grown
  a stray dashboard did not give you last week. A section that is present in
  the export is now authoritative for its collection: what the export does
  not list is deleted. A section that is *absent* (an older export) is left
  alone, which is what makes a format-1 file still restorable.

Format 3 (2026-10-30) adds what the merge brought in: the screensaver profiles
and the TV hub's records — each TV's room, name and settings, the picture
library's albums and which photos are in them. TV tokens stay behind like panel
tokens, but a restore onto the same box keeps the tokens its screens already
hold rather than signing every wall and TV out. The old photo-frame album and
background library are gone; their sections in an older file are ignored.

Format 4 (2026-11-29) carries the rest of the store: every collection the
named sections do not (sleep, alarms, e-ink displays, cook mode, music mode,
chores and whatever comes next) under `collections`, and the TVs' notes and
app icons (api/backup_more.py). Only accounts, API tokens and invites stay
behind, beside the secret store.

The household records (house_records/, 2026-12) are one of those
collections; their uploaded manuals are listed beside the people's photos and
the pictures, and named after a restore when the volume copy has not brought
them.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path
from typing import Any

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api import backup_more
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.core.screensavers import apply_to_walls
from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION
from homeframe.house_records.store import COLLECTION as RECORDS
from homeframe.house_records.store import records_of
from homeframe.models.alert import AlertRule
from homeframe.models.dashboard import Dashboard, utcnow_iso
from homeframe.models.group import Group
from homeframe.models.image import ALLOWED_IMAGE_TYPES
from homeframe.models.panel import Panel, Room
from homeframe.models.person import Person
from homeframe.models.profile import DeviceProfile
from homeframe.models.rules import ContextRule
from homeframe.models.screensaver import Screensaver
from homeframe.pictures import library
from homeframe.storage.json_store import Edit
from homeframe.tv import store as tv_db
from homeframe.tv.tv_api import token_hash

log = get_logger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])

# 2: every non-secret collection plus the media manifest, and a present
# section replaces its collection. A format-1 file restores the six sections
# it has and leaves the rest untouched.
BACKUP_FORMAT_VERSION = 4

# Where the bytes beside the records live — the same three directories
# `AppContext.build` hands the people, image and album stores. Listed in the
# export so an operator restoring from JSON alone can see what the volume
# backup has to bring, and checked after a restore so a record promising a
# picture that is not there is named rather than painted as a broken frame.
MEDIA_DIRS = {"people": "people", "pictures": None, "manuals": "manuals"}

# Keys that would make a config record a credential if one ever grew them.
# The config stores keep those in the secret store by design (FR-SEC-3); this
# is the export refusing to trust that design silently.
_SECRET_LIKE = ("token", "password", "secret", "api_key", "apikey")


class RestoreRequest(BaseModel):
    format_version: int = Field(default=BACKUP_FORMAT_VERSION)
    # `None` means "this export does not speak about that collection" — an
    # older file, or a hand-trimmed one — and the collection is left alone.
    # A list, even an empty one, is authoritative.
    dashboards: list[dict[str, Any]] | None = None
    published: list[dict[str, Any]] | None = None
    profiles: list[dict[str, Any]] | None = None
    rules: list[dict[str, Any]] | None = None
    panels: list[dict[str, Any]] | None = None
    rooms: list[dict[str, Any]] | None = None
    alerts: list[dict[str, Any]] | None = None
    groups: list[dict[str, Any]] | None = None
    people: list[dict[str, Any]] | None = None
    config: list[dict[str, Any]] | None = None
    screensavers: list[dict[str, Any]] | None = None
    tvs: list[dict[str, Any]] | None = None
    albums: list[dict[str, Any]] | None = None
    album_photos: list[dict[str, Any]] | None = None
    # Format 2's photo-frame album and background library: both retired.
    # Accepted so an older file still parses, and ignored.
    photos: list[dict[str, Any]] | None = None
    images: list[dict[str, Any]] | None = None
    # Format 4: every other collection by name, and the TVs' notes and icons.
    collections: dict[str, list[dict[str, Any]]] | None = None
    notes: list[dict[str, Any]] | None = None
    tv_icons: list[dict[str, Any]] | None = None
    # Refuse to overwrite an instance that already has content unless asked.
    replace: bool = False


def _media_dir(ctx: AppContext, kind: str) -> Path:
    # The picture library keeps its files with the TV hub's data, not under
    # the store's data dir.
    if MEDIA_DIRS[kind] is None:
        return Path(library.img_dir())
    return ctx.settings.data_dir / MEDIA_DIRS[kind]


def _media_manifest(ctx: AppContext) -> dict[str, list[dict[str, Any]]]:
    manifest: dict[str, list[dict[str, Any]]] = {}
    for kind in MEDIA_DIRS:
        directory = _media_dir(ctx, kind)
        files = sorted(p for p in directory.iterdir() if p.is_file()) if directory.is_dir() else []
        manifest[kind] = [{"file": p.name, "size_bytes": p.stat().st_size} for p in files]
    return manifest


def _config_records(ctx: AppContext) -> list[dict[str, Any]]:
    """The integration URLs and the one-document settings, with no credential.

    The stores that write here put tokens and passwords in the secret store
    and only the URL in the record; a record that nevertheless carries a
    secret-looking key is skipped and named, so a future store that gets that
    wrong cannot leak through the backup.
    """
    collection = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)
    records = []
    for record in collection.list_all():
        leaky = [key for key in record if any(word in key.lower() for word in _SECRET_LIKE)]
        if leaky:
            log.warning("backup_config_record_skipped", record_id=record.get("id"), keys=leaky)
            continue
        records.append(record)
    return records


@router.get("")
def export_all(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Every non-secret collection, and a list of the media files beside them."""
    export = {
        "format_version": BACKUP_FORMAT_VERSION,
        "exported_at": utcnow_iso(),
        "dashboards": [d.to_record() for d in ctx.dashboards.list_drafts()],
        "published": [d.to_record() for d in ctx.dashboards.list_published()],
        "profiles": [p.model_dump(mode="json") for p in ctx.profiles.list()],
        "rules": [r.to_record() for r in ctx.rules.list()],
        # Panels export *without* their token hashes: a restored panel is
        # re-provisioned rather than resurrected with a credential from a file.
        "panels": [
            {
                key: value
                for key, value in panel.to_record().items()
                if key not in _HELD
            }
            for panel in ctx.panels.list()
        ],
        "rooms": [room.to_record() for room in ctx.panels.list_rooms()],
        "alerts": [rule.model_dump() for rule in ctx.alerts.list()],
        "groups": [group.model_dump(mode="json") for group in ctx.groups.list()],
        "people": [person.model_dump(mode="json") for person in ctx.people.everyone()],
        "config": _config_records(ctx),
        "screensavers": [saver.model_dump(mode="json") for saver in ctx.screensavers.list()],
        # TVs export *without* their token hashes, like panels.
        "tvs": [
            {
                **{key: row[key] for key in ("id", "room", "name", "adb_port")},
                "config": json.loads(row["config"]),
            }
            for row in tv_db.q("select * from tvs order by created")
        ],
        "albums": tv_db.q(
            "select id, name, kind, immich_album_id, created from albums order by created"
        ),
        "album_photos": tv_db.q(
            "select id, album_id, filename, width, height, created from images order by created"
        ),
        # Everything else in the store (api/backup_more.py), and the TVs' tables.
        "collections": backup_more.export_collections(ctx),
        "notes": backup_more.export_notes(),
        "tv_icons": backup_more.export_icons(),
        "media": _media_manifest(ctx),
        "note": (
            "Credentials are deliberately excluded. After restoring, re-enter the "
            "Home Assistant token (and any Frigate, MQTT, Music Assistant, Mealie "
            "or Overseerr credential) in the admin and re-provision panel tokens. "
            "Picture bytes are not carried: copy the people/ directory and the TV "
            "hub's images/ directory from the volume backup (docs/BACKUP-AND-RESTORE.md)."
        ),
    }
    ctx.audit.record(actor=admin.id, action="backup.export", request=request)
    return export


# How a problem names its record: "dashboard 'broken'", "person 'ghost'".
_SINGULAR = {"people": "person", "config": "config", "published": "published"}


def _replace(
    section: list[dict[str, Any]],
    *,
    name: str,
    existing_ids: set[str],
    put,
    delete,
    counts: dict[str, int],
    problems: list[str],
) -> None:
    """Make one collection match one section of the export.

    Every record in the section is written (a bad one is reported and
    skipped, not fatal); every record the collection held that the section
    does not name is deleted. The deletion runs only over `existing_ids`, so
    the seeded defaults an empty instance grows on first read are reconciled
    the same way as anything else — the export said what was there.
    """
    kept: set[str] = set()
    for record in section:
        record_id = record.get("id") if isinstance(record, dict) else None
        try:
            put(record)
            counts[name] += 1
            if record_id:
                kept.add(str(record_id))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{_SINGULAR.get(name, name.rstrip('s'))} {record_id!r}: {exc}")
    for stale in sorted(existing_ids - kept):
        try:
            delete(stale)
            counts["deleted"] += 1
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{name} delete {stale!r}: {exc}")


def _media_file(ctx: AppContext, kind: str, record_id: str, content_type: str) -> Path:
    return _media_dir(ctx, kind) / f"{record_id}{ALLOWED_IMAGE_TYPES[content_type]}"


def _put_published(ctx: AppContext, record: dict[str, Any]) -> None:
    dashboard = Dashboard.model_validate(record)
    ctx.dashboards._published.put(dashboard.id, dashboard.to_record())  # noqa: SLF001


#: A panel's credentials: its key, and its Home Screen icon's (panels/home_link.py).
_HELD = (
    "token_hash", "token_created_at",
    "home_key_hash", "home_key_created_at", "home_last_seen", "home_pass_n",
)


def _held_token(ctx: AppContext, record: dict[str, Any]) -> dict[str, Any]:
    """The keys a panel this box already knows holds — never one from a file."""
    current = ctx.panels.get(str(record.get("id"))) if record.get("id") else None
    if current is None:
        return {key: (0 if key == "home_pass_n" else None) for key in _HELD}
    return {key: getattr(current, key) for key in _HELD}


def _put_tv(record: dict[str, Any]) -> None:
    """A TV as the file describes it, keeping the token this box gave it.

    A TV the box has never seen gets a token nobody holds: it is re-provisioned
    (Screens → the TV → Set it up again), as a restored panel is."""
    held = tv_db.q(
        "select token_hash, pending_token_hash, created from tvs where id = ?", record["id"]
    )
    token = held[0]["token_hash"] if held else token_hash(secrets.token_urlsafe(32))
    # A token being handed over is kept too (tv/handover.py): the TV may hold it already.
    pending = held[0]["pending_token_hash"] if held else None
    tv_db.x(
        "insert or replace into tvs (id, room, name, token_hash, pending_token_hash, config,"
        " adb_port, created) values (?,?,?,?,?,?,?,?)",
        record["id"],
        record["room"],
        record["name"],
        token,
        pending,
        json.dumps(record.get("config") or {}),
        record.get("adb_port", 5555),
        held[0]["created"] if held else time.time(),
    )


def _delete_tv(tv_id: str) -> None:
    tv_db.x("delete from tvs where id = ?", tv_id)
    tv_db.x("delete from events where tv = ?", tv_id)


@router.post("/restore")
async def restore(
    body: RestoreRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Restore an export onto this instance.

    Refuses by default if the instance already holds dashboards, because the
    common mistake is restoring onto the wrong box — and an accidental restore
    over a working install is the kind of thing that is very hard to undo.
    """
    if body.format_version > BACKUP_FORMAT_VERSION:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Backup format {body.format_version} is newer than this build "
                f"supports ({BACKUP_FORMAT_VERSION})"
            ),
        )

    existing = ctx.dashboards.list_drafts()
    if existing and not body.replace:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This instance already has {len(existing)} dashboard(s). "
                "Pass replace=true to overwrite."
            ),
        )

    counts = {
        name: 0
        for name in (
            "profiles", "dashboards", "published", "rooms", "panels", "rules",
            "alerts", "groups", "people", "config", "screensavers", "tvs", "albums",
            "album_photos", "collections", "notes", "tv_icons", "deleted",
        )
    }
    restored_collections: list[str] = []
    problems: list[str] = []
    config = ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION)

    # A restore is an edit: an admin tab opened before it must not save its
    # older copy straight back over what was restored (api/revision.py).
    restored = Edit()

    # Hundreds of fsync'd writes: on a worker thread, not the event loop.
    def apply() -> list[str]:
        def section(name: str, existing_ids, put, delete) -> None:
            records = getattr(body, name)
            if records is None:
                return
            _replace(
                records,
                name=name,
                existing_ids={str(i) for i in existing_ids},
                put=put,
                delete=delete,
                counts=counts,
                problems=problems,
            )

        # Profiles first: a dashboard references one, so restoring in the other
        # order would reject every dashboard. Then the boards, the rooms the
        # panels sit in, the panels, and everything the boards refer to.
        section(
            "profiles",
            (p.id for p in ctx.profiles.list()),
            lambda r: ctx.profiles.save(DeviceProfile.model_validate(r)),
            ctx.profiles.delete,
        )
        section(
            "dashboards",
            (d.id for d in ctx.dashboards.list_drafts()),
            lambda r: ctx.dashboards.save_draft(Dashboard.model_validate(r)),
            # Removes the published copy and the version snapshots with it.
            ctx.dashboards.delete,
        )
        section(
            "published",
            (d.id for d in ctx.dashboards.list_published()),
            lambda r: _put_published(ctx, r),
            ctx.dashboards._published.delete,  # noqa: SLF001
        )
        section(
            "rooms",
            (room.id for room in ctx.panels.list_rooms()),
            lambda r: ctx.panels.save_room(Room.model_validate(r), edit=restored),
            ctx.panels.delete_room,
        )
        section(
            "panels",
            (p.id for p in ctx.panels.list()),
            # Tokens are never restored from the file. A panel this box already
            # knows keeps the token it holds; a new one comes back unprovisioned.
            lambda r: ctx.panels.save(
                Panel.model_validate({**r, **_held_token(ctx, r)}), edit=restored
            ),
            ctx.panels.delete,
        )
        section(
            "rules",
            (r.id for r in ctx.rules.list()),
            lambda r: ctx.rules.save(ContextRule.model_validate(r)),
            ctx.rules.delete,
        )
        section(
            "alerts",
            (a.id for a in ctx.alerts.list()),
            lambda r: ctx.alerts.save(AlertRule.model_validate(r)),
            ctx.alerts.delete,
        )
        section(
            "groups",
            (g.id for g in ctx.groups.list()),
            lambda r: ctx.groups.save(Group.model_validate(r)),
            ctx.groups.delete,
        )
        section(
            "people",
            (p.id for p in ctx.people.everyone()),
            lambda r: ctx.people.save(Person.model_validate(r), edit=restored),
            ctx.people.delete,
        )
        section(
            "config",
            config.list_ids(),
            lambda r: config.put(str(r["id"]), r, edit=restored),
            config.delete,
        )

        section(
            "screensavers",
            (saver.id for saver in ctx.screensavers.list()),
            lambda r: ctx.screensavers.put(Screensaver.model_validate(r)),
            lambda saver_id: ctx.screensavers.delete(saver_id, used_by=[]),
        )
        # The picture library's albums before the TVs whose settings name them.
        section(
            "albums",
            (row["id"] for row in tv_db.q("select id from albums")),
            lambda r: tv_db.x(
                "insert or replace into albums (id, name, kind, immich_album_id, created)"
                " values (?,?,?,?,?)",
                r["id"],
                r["name"],
                r["kind"],
                r.get("immich_album_id", ""),
                r["created"],
            ),
            lambda album_id: tv_db.x("delete from albums where id = ?", album_id),
        )
        section(
            "album_photos",
            (row["id"] for row in tv_db.q("select id from images")),
            lambda r: tv_db.x(
                "insert or replace into images (id, album_id, filename, width, height, created)"
                " values (?,?,?,?,?,?)",
                r["id"],
                r["album_id"],
                r["filename"],
                r.get("width"),
                r.get("height"),
                r["created"],
            ),
            library.delete_image,
        )
        section(
            "tvs",
            (row["id"] for row in tv_db.q("select id from tvs")),
            lambda r: _put_tv(r),
            _delete_tv,
        )
        if body.collections is not None:
            restored_collections.extend(
                backup_more.restore_collections(ctx, body.collections, counts, problems))
        if body.notes is not None:
            backup_more.restore_notes(body.notes, counts, problems)
        if body.tv_icons is not None:
            backup_more.restore_icons(body.tv_icons, counts, problems)

        # Records that promise bytes the volume backup has not brought yet: named,
        # so the operator copies the directories rather than finding out from a
        # broken frame on a wall.
        promised = [
            *(
                ("people", _media_file(ctx, "people", p.id, p.photo.content_type))
                for p in ctx.people.everyone()
                if p.photo is not None
            ),
            *(
                ("pictures", _media_dir(ctx, "pictures") / f"{row['id']}-hd.webp")
                for row in tv_db.q("select id from images")
            ),
            *(
                ("manuals", _media_dir(ctx, "manuals") / f"{item.id}.pdf")
                # Asked only of a house that has records: asking makes the collection.
                for item in (records_of(ctx).all()
                             if (Path(ctx.settings.store_dir) / RECORDS).is_dir() else [])
                if item.manual_file
            ),
        ]
        media_missing = sorted(
            f"{kind}/{path.name}" for kind, path in promised if not path.exists()
        )
        return media_missing

    media_missing = await to_thread.run_sync(apply)

    # The subscriptions that were derived from the old fleet: the rules engine
    # and alert watcher (reload_rules), the screen scheduler's wake entities
    # for the restored panels, and the person entities presence consults for
    # the restored boards. Without these a restored panel's presence-wake
    # never fires until the next server restart.
    await ctx.reload_rules()
    await ctx.screens.refresh_watched()
    await ctx.presence.refresh()
    await ctx.presence_switch.refresh()
    # The walls take their idle settings from their screensaver, and every
    # connected TV is sent its restored settings now rather than at its next
    # reconnect.
    apply_to_walls(ctx)
    from homeframe.tv.admin import push_config  # the TV admin imports this app's context

    for row in tv_db.q("select id from tvs"):
        await push_config(row["id"])

    ctx.audit.record(
        actor=admin.id,
        action="backup.restore",
        detail=counts,
        outcome="ok" if not problems else "partial",
        request=request,
    )
    log.info(
        "backup_restored",
        **counts,
        problems=len(problems),
        media_missing=len(media_missing),
        format_version=body.format_version,
    )

    # A partial restore reports what failed rather than claiming success: the
    # operator needs to know which dashboard did not come back.
    return {
        "ok": not problems,
        "restored": counts,
        "problems": problems,
        "media_missing": media_missing,
        # Only the walls this box did not already know: the rest kept their tokens.
        "panels_need_reprovisioning": any(panel.token_hash is None for panel in ctx.panels.list()),
        # Features that keep their records in memory once started (alarms, sleep,
        # cook mode) read the restored ones at the next start.
        "restart_needed": bool(restored_collections),
    }


@router.get("/audit")
def audit_trail(
    limit: int = 100,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """FR-SEC-7: the audit trail, newest first."""
    return {"entries": ctx.audit.tail(min(max(limit, 1), 500))}
