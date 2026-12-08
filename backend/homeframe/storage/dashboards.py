"""Dashboard and profile persistence — FR-B-5, FR-B-6, NFR-6, NFR-10.

Three collections, because draft/publish/rollback are three different lifetimes:

- `dashboards`            the working draft the builder edits
- `dashboards_published`  what panels actually load — never written by an edit
- `dashboard_versions`    immutable snapshots, one per publish, for rollback

And a fourth beside them, `dashboard_proposals`: a change an assistant asked
for, waiting for a person (models/board_proposal.py). Nothing here reads it
into a draft or a published board; a person's save and publish do that.

Publishing copies draft → published and appends a snapshot. Rollback copies a
snapshot back. Neither is an undo log, so a rollback cannot half-apply.
"""

from __future__ import annotations

from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.board_proposal import (
    PROPOSAL_COLLECTION,
    PROPOSAL_SCHEMA_VERSION,
    BoardProposal,
)
from homeframe.models.dashboard import (
    DASHBOARD_COLLECTION,
    DASHBOARD_SCHEMA_VERSION,
    PUBLISHED_COLLECTION,
    VERSIONS_COLLECTION,
    Dashboard,
    utcnow_iso,
)
from homeframe.models.profile import (
    PROFILE_COLLECTION,
    PROFILE_SCHEMA_VERSION,
    DeviceProfile,
    default_profiles,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

# Keep a bounded history: enough to undo a bad afternoon, not enough to fill
# the volume on a dashboard someone publishes in a loop.
MAX_VERSIONS_PER_DASHBOARD = 50


class ProfileStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(
            PROFILE_COLLECTION, current_version=PROFILE_SCHEMA_VERSION
        )

    def seed_defaults(self) -> int:
        """Install the FR-B-2 presets on first run, without clobbering edits."""
        created = 0
        for profile in default_profiles():
            if not self._col.exists(profile.id):
                self._col.put(profile.id, profile.to_record())
                created += 1
        if created:
            log.info("profiles_seeded", count=created)
        return created

    def list(self) -> list[DeviceProfile]:
        return [DeviceProfile.model_validate(r) for r in self._col.list_all()]

    def get(self, profile_id: str) -> DeviceProfile | None:
        try:
            return DeviceProfile.model_validate(self._col.get(profile_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, profile: DeviceProfile) -> DeviceProfile:
        self._col.put(profile.id, profile.to_record())
        return profile

    def delete(self, profile_id: str) -> None:
        self._col.delete(profile_id)

    def exists(self, profile_id: str) -> bool:
        return self._col.exists(profile_id)


class ConcurrentEditError(RuntimeError):
    """Two editors changed the same dashboard; the later save was stale.

    Concurrent edits need defined conflict handling and no lost updates.
    Last-write-wins silently discards the other editor's work, and the person
    who lost it has no way to know — so a stale save is refused and the caller
    is told what version it was working from.
    """

    def __init__(self, dashboard_id: str, expected: int, actual: int) -> None:
        super().__init__(
            f"Dashboard {dashboard_id!r} changed since you loaded it "
            f"(you have revision {expected}, current is {actual})"
        )
        self.dashboard_id = dashboard_id
        self.expected = expected
        self.actual = actual


class DashboardStore:
    def __init__(self, store: JsonStore) -> None:
        # A dashboard keeps its own `revision` (save_draft), and the published
        # copy and snapshots carry the draft's, so the store's is off here.
        self._drafts = store.collection(
            DASHBOARD_COLLECTION, current_version=DASHBOARD_SCHEMA_VERSION, revisions=False
        )
        self._published = store.collection(
            PUBLISHED_COLLECTION, current_version=DASHBOARD_SCHEMA_VERSION, revisions=False
        )
        self._versions = store.collection(
            VERSIONS_COLLECTION, current_version=DASHBOARD_SCHEMA_VERSION, revisions=False
        )
        self._proposals = store.collection(
            PROPOSAL_COLLECTION, current_version=PROPOSAL_SCHEMA_VERSION, revisions=False
        )

    # --- drafts ------------------------------------------------------------

    def list_drafts(self) -> list[Dashboard]:
        return [Dashboard.model_validate(r) for r in self._drafts.list_all()]

    def get_draft(self, dashboard_id: str) -> Dashboard | None:
        try:
            return Dashboard.model_validate(self._drafts.get(dashboard_id))
        except (RecordNotFound, StorageError):
            return None

    def save_draft(
        self,
        dashboard: Dashboard,
        *,
        preserve_version: bool = True,
        expected_revision: int | None = None,
    ) -> Dashboard:
        """Persist the working copy.

        `expected_revision` enables optimistic concurrency: pass the `revision`
        the editor loaded, and the save is refused if someone else has written
        since. Omitting it keeps the previous last-write-wins behavior, which
        is what internal callers (publish, rollback) want — they have just read
        the document themselves.

        `version` is *server* state, not a client-supplied field: an admin PUT
        carries whatever version the browser last saw (or the model default),
        and honoring it would reset the counter on every save — which in turn
        makes two different publishes write the same snapshot id and silently
        destroy history. Callers that legitimately advance the version
        (publish, rollback) opt out with `preserve_version=False`.
        """
        existing = self.get_draft(dashboard.id)

        if expected_revision is not None and existing is not None:
            current = existing.revision
            if current != expected_revision:
                raise ConcurrentEditError(dashboard.id, expected_revision, current)

        version = dashboard.version
        if preserve_version and existing is not None:
            version = existing.version

        # `revision` counts *writes*, where `version` counts publishes. A
        # conflict is about writes, so publish must not be able to mask an
        # intervening edit.
        revision = (existing.revision if existing else 0) + 1

        updated = dashboard.model_copy(
            update={"updated_at": utcnow_iso(), "version": version, "revision": revision}
        )
        self._drafts.put(updated.id, updated.to_record())
        return updated

    def delete(self, dashboard_id: str) -> None:
        """Remove the draft, the published copy, and all version snapshots
        (and a proposal still waiting: it is about a board that is gone)."""
        for collection in (self._drafts, self._published, self._proposals):
            try:
                collection.delete(dashboard_id)
            except RecordNotFound:
                pass
        for version_id in self._version_ids(dashboard_id):
            try:
                self._versions.delete(version_id)
            except RecordNotFound:
                pass
        log.info("dashboard_deleted", dashboard_id=dashboard_id)

    def exists(self, dashboard_id: str) -> bool:
        return self._drafts.exists(dashboard_id) or self._published.exists(dashboard_id)

    # --- an assistant's proposal (models/board_proposal.py) -----------------

    def get_proposal(self, dashboard_id: str) -> BoardProposal | None:
        try:
            return BoardProposal.model_validate(self._proposals.get(dashboard_id))
        except (RecordNotFound, StorageError, ValueError):
            return None

    def save_proposal(self, proposal: BoardProposal) -> BoardProposal:
        updated = proposal.model_copy(update={"updated_at": utcnow_iso()})
        self._proposals.put(updated.id, updated.to_record())
        return updated

    def delete_proposal(self, dashboard_id: str) -> bool:
        try:
            self._proposals.delete(dashboard_id)
        except RecordNotFound:
            return False
        return True

    def proposal_ids(self) -> set[str]:
        return set(self._proposals.list_ids())

    # --- published (what panels load) -------------------------------------

    def get_published(self, dashboard_id: str) -> Dashboard | None:
        try:
            return Dashboard.model_validate(self._published.get(dashboard_id))
        except (RecordNotFound, StorageError):
            return None

    def list_published(self) -> list[Dashboard]:
        return [Dashboard.model_validate(r) for r in self._published.list_all()]

    def is_published(self, dashboard_id: str) -> bool:
        return self._published.exists(dashboard_id)

    def publish(self, dashboard_id: str) -> Dashboard:
        """Copy draft → published and snapshot the version (FR-B-6)."""
        draft = self.get_draft(dashboard_id)
        if draft is None:
            raise RecordNotFound(f"No draft for dashboard {dashboard_id!r}")

        published = draft.model_copy(
            update={"version": draft.version, "updated_at": utcnow_iso()}
        )
        self._published.put(dashboard_id, published.to_record())
        self._versions.put(
            self._version_id(dashboard_id, published.version), published.to_record()
        )
        self._prune_versions(dashboard_id)

        # The next edit becomes the next version, so a published version number
        # always refers to one immutable snapshot.
        self.save_draft(
            draft.model_copy(update={"version": draft.version + 1}), preserve_version=False
        )

        log.info("dashboard_published", dashboard_id=dashboard_id, version=published.version)
        return published

    def unpublish(self, dashboard_id: str) -> None:
        try:
            self._published.delete(dashboard_id)
        except RecordNotFound:
            pass

    # --- versions / rollback ----------------------------------------------

    def _version_id(self, dashboard_id: str, version: int) -> str:
        return f"{dashboard_id}--v{version}"

    def _version_ids(self, dashboard_id: str) -> list[str]:
        prefix = f"{dashboard_id}--v"
        return [rid for rid in self._versions.list_ids() if rid.startswith(prefix)]

    def _load_snapshot(self, dashboard_id: str, record: dict[str, Any]) -> Dashboard:
        """Rehydrate a version snapshot under its real dashboard id.

        Snapshots are stored as `<dashboard_id>--v<n>`, and the record store
        deliberately forces `record["id"]` to match the filename so a record
        can never claim to be a different one. That means a snapshot reads back
        claiming `id="kitchen--v3"`, which is its *storage key*, not its
        identity as a dashboard. Restoring the real id here keeps that
        confusion from escaping this method — without it, rolling back writes
        the draft to a phantom `kitchen--v3` dashboard and the real one never
        changes.
        """
        return Dashboard.model_validate({**record, "id": dashboard_id})

    def list_versions(self, dashboard_id: str) -> list[Dashboard]:
        versions = []
        for version_id in self._version_ids(dashboard_id):
            try:
                versions.append(
                    self._load_snapshot(dashboard_id, self._versions.get(version_id))
                )
            except (RecordNotFound, StorageError) as exc:
                log.warning("version_load_failed", version_id=version_id, error=str(exc))
        return sorted(versions, key=lambda d: d.version, reverse=True)

    def get_version(self, dashboard_id: str, version: int) -> Dashboard | None:
        try:
            return self._load_snapshot(
                dashboard_id, self._versions.get(self._version_id(dashboard_id, version))
            )
        except (RecordNotFound, StorageError):
            return None

    def rollback(self, dashboard_id: str, version: int) -> Dashboard:
        """Restore a prior version into the draft and publish it (FR-B-6)."""
        snapshot = self.get_version(dashboard_id, version)
        if snapshot is None:
            raise RecordNotFound(f"No version {version} for dashboard {dashboard_id!r}")

        current = self.get_draft(dashboard_id)
        # Roll forward, never backwards: reusing an old version number would
        # make two different documents share one snapshot id.
        next_version = (current.version if current else snapshot.version) + 1
        restored = snapshot.model_copy(
            update={"version": next_version, "updated_at": utcnow_iso()}
        )
        self.save_draft(restored, preserve_version=False)
        published = self.publish(dashboard_id)
        log.info(
            "dashboard_rolled_back",
            dashboard_id=dashboard_id,
            from_version=version,
            new_version=published.version,
        )
        return published

    def _prune_versions(self, dashboard_id: str) -> None:
        version_ids = self._version_ids(dashboard_id)
        if len(version_ids) <= MAX_VERSIONS_PER_DASHBOARD:
            return

        def version_number(record_id: str) -> int:
            try:
                return int(record_id.rsplit("--v", 1)[1])
            except (IndexError, ValueError):
                return 0

        for record_id in sorted(version_ids, key=version_number)[
            : len(version_ids) - MAX_VERSIONS_PER_DASHBOARD
        ]:
            try:
                self._versions.delete(record_id)
            except RecordNotFound:
                pass

    # --- backup / restore (NFR-10) ----------------------------------------

    def export_all(self) -> dict[str, Any]:
        return {
            "schema_version": DASHBOARD_SCHEMA_VERSION,
            "exported_at": utcnow_iso(),
            "dashboards": [d.to_record() for d in self.list_drafts()],
            "published": [d.to_record() for d in self.list_published()],
        }
