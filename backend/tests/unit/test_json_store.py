"""Versioned JSON store — FR-B-5, NFR-6, and malformed-data cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from homeframe.storage.json_store import (
    Edit,
    JsonStore,
    RecordNotFound,
    StaleRevision,
    StorageError,
    validate_id,
)


@pytest.fixture
def store(tmp_path: Path) -> JsonStore:
    return JsonStore(tmp_path / "store")


def test_put_get_roundtrip(store: JsonStore) -> None:
    col = store.collection("dashboards")
    col.put("kitchen", {"name": "Kitchen", "pages": []})
    record = col.get("kitchen")
    assert record["name"] == "Kitchen"
    assert record["id"] == "kitchen"
    assert record["schema_version"] == 1


def test_id_is_forced_to_match_filename(store: JsonStore) -> None:
    """A record whose body claims a different id must not shadow another file."""
    col = store.collection("dashboards")
    col.put("kitchen", {"id": "bedroom", "name": "Kitchen"})
    assert col.get("kitchen")["id"] == "kitchen"
    assert not col.exists("bedroom")


def test_list_ids_and_all(store: JsonStore) -> None:
    col = store.collection("dashboards")
    col.put("kitchen", {"name": "Kitchen"})
    col.put("bedroom", {"name": "Bedroom"})
    assert col.list_ids() == ["bedroom", "kitchen"]
    assert [r["name"] for r in col.list_all()] == ["Bedroom", "Kitchen"]


def test_delete(store: JsonStore) -> None:
    col = store.collection("dashboards")
    col.put("kitchen", {"name": "Kitchen"})
    col.delete("kitchen")
    assert not col.exists("kitchen")
    with pytest.raises(RecordNotFound):
        col.get("kitchen")
    with pytest.raises(RecordNotFound):
        col.delete("kitchen")


def test_written_file_is_readable_json(store: JsonStore, tmp_path: Path) -> None:
    """§9: dashboards stay diffable and git-committable."""
    store.collection("dashboards").put("kitchen", {"name": "Kitchen"})
    raw = (tmp_path / "store" / "dashboards" / "kitchen.json").read_text()
    assert json.loads(raw)["name"] == "Kitchen"
    assert "\n" in raw  # indented, not minified


def test_no_temp_files_left_behind(store: JsonStore, tmp_path: Path) -> None:
    store.collection("dashboards").put("kitchen", {"name": "Kitchen"})
    assert list((tmp_path / "store" / "dashboards").glob("*.tmp")) == []


# --- migrations (NFR-6) ----------------------------------------------------


def write_raw(tmp_path: Path, collection: str, record_id: str, body: dict) -> None:
    """Drop a record on disk bypassing the store — simulates a file written
    by a prior version of the software."""
    path = tmp_path / "store" / collection
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{record_id}.json").write_text(json.dumps(body))


def test_migration_upgrades_prior_version_on_load(store: JsonStore, tmp_path: Path) -> None:
    """A v(n-1) file loads via migration without manual edits (FR-B-5)."""
    write_raw(tmp_path, "dashboards", "kitchen", {"schema_version": 1, "theme": "dark"})

    def v1_to_v2(record: dict) -> dict:
        migrated = dict(record)
        migrated["background"] = {"kind": "solid", "value": migrated.pop("theme")}
        return migrated

    col = store.collection("dashboards", current_version=2, migrations={1: v1_to_v2})
    record = col.get("kitchen")
    assert record["schema_version"] == 2
    assert record["background"] == {"kind": "solid", "value": "dark"}
    assert "theme" not in record


def test_migration_chains_multiple_steps(store: JsonStore, tmp_path: Path) -> None:
    """v1 → v3 applies each step in order."""
    write_raw(tmp_path, "d", "x", {"schema_version": 1, "steps": []})

    def step(n: int):
        def run(record: dict) -> dict:
            return {**record, "steps": [*record["steps"], n]}

        return run

    col = store.collection("d", current_version=3, migrations={1: step(1), 2: step(2)})
    record = col.get("x")
    assert record["steps"] == [1, 2]
    assert record["schema_version"] == 3


def test_migration_is_written_back(store: JsonStore, tmp_path: Path) -> None:
    """Migrate-on-load persists, so the cost is paid once."""
    write_raw(tmp_path, "d", "x", {"schema_version": 1, "n": 1})

    col = store.collection(
        "d", current_version=2, migrations={1: lambda r: {**r, "migrated": True}}
    )
    col.get("x")
    on_disk = json.loads((tmp_path / "store" / "d" / "x.json").read_text())
    assert on_disk["schema_version"] == 2
    assert on_disk["migrated"] is True


def test_missing_schema_version_is_treated_as_v1(store: JsonStore, tmp_path: Path) -> None:
    """Forward compatibility: pre-versioning records load, not reject."""
    path = tmp_path / "store" / "legacy"
    path.mkdir(parents=True)
    (path / "old.json").write_text('{"name": "Old"}')
    assert store.collection("legacy").get("old")["schema_version"] == 1


@pytest.mark.adversarial
def test_newer_schema_version_is_refused(store: JsonStore, tmp_path: Path) -> None:
    """Downgrading a build must refuse, not silently drop unknown fields."""
    path = tmp_path / "store" / "d"
    path.mkdir(parents=True)
    (path / "future.json").write_text('{"schema_version": 99, "name": "Future"}')
    with pytest.raises(StorageError, match="newer than"):
        store.collection("d").get("future")


@pytest.mark.adversarial
def test_missing_migration_step_is_an_error(store: JsonStore, tmp_path: Path) -> None:
    path = tmp_path / "store" / "d"
    path.mkdir(parents=True)
    (path / "x.json").write_text('{"schema_version": 1}')
    col = store.collection("d", current_version=3, migrations={})
    with pytest.raises(StorageError, match="no migration"):
        col.get("x")


# --- malformed / malicious data -------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "bad_id",
    [
        "../escape",
        "../../etc/passwd",
        "foo/bar",
        "foo\\bar",
        ".hidden",
        "",
        "a" * 65,
        "with space",
        "sem;colon",
        "null\x00byte",
    ],
)
def test_path_traversal_and_bad_ids_rejected(store: JsonStore, bad_id: str) -> None:
    col = store.collection("dashboards")
    with pytest.raises(StorageError):
        validate_id(bad_id)
    with pytest.raises(StorageError):
        col.get(bad_id)
    with pytest.raises(StorageError):
        col.put(bad_id, {"name": "evil"})


@pytest.mark.adversarial
def test_malformed_json_raises_not_crashes(store: JsonStore, tmp_path: Path) -> None:
    path = tmp_path / "store" / "d"
    path.mkdir(parents=True)
    (path / "broken.json").write_text("{not json at all")
    with pytest.raises(StorageError, match="malformed JSON"):
        store.collection("d").get("broken")


@pytest.mark.adversarial
def test_non_object_json_rejected(store: JsonStore, tmp_path: Path) -> None:
    path = tmp_path / "store" / "d"
    path.mkdir(parents=True)
    (path / "arr.json").write_text("[1, 2, 3]")
    with pytest.raises(StorageError, match="JSON object"):
        store.collection("d").get("arr")


@pytest.mark.adversarial
def test_one_corrupt_record_does_not_break_the_list(store: JsonStore, tmp_path: Path) -> None:
    """A broken dashboard must not 500 the admin list page (FR-HA-9)."""
    col = store.collection("d")
    col.put("good", {"name": "Good"})
    (tmp_path / "store" / "d" / "bad.json").write_text("{{{")
    records = col.list_all()
    assert [r["name"] for r in records] == ["Good"]


@pytest.mark.adversarial
def test_deeply_nested_record_roundtrips(store: JsonStore) -> None:
    """Deep nesting must not blow up on write or read."""
    nested: dict = {"leaf": True}
    for _ in range(80):
        nested = {"child": nested}
    col = store.collection("d")
    col.put("deep", nested)
    assert col.get("deep")["child"]["child"]["child"] is not None


# --- revisions (optimistic concurrency) ------------------------------------


def test_an_edit_moves_the_revision_on(store: JsonStore) -> None:
    col = store.collection("rooms")
    assert col.put("kitchen", {"name": "Kitchen"}, edit=Edit())["revision"] == 1
    assert col.put("kitchen", {"name": "Cook room"}, edit=Edit(expected=1))["revision"] == 2
    assert col.get("kitchen")["revision"] == 2


def test_an_edit_from_an_old_revision_is_refused(store: JsonStore) -> None:
    col = store.collection("rooms")
    col.put("kitchen", {"name": "Kitchen"}, edit=Edit())
    col.put("kitchen", {"name": "Cook room"}, edit=Edit(expected=1))
    with pytest.raises(StaleRevision) as refused:
        col.put("kitchen", {"name": "Galley"}, edit=Edit(expected=1))
    assert (refused.value.expected, refused.value.actual) == (1, 2)
    assert col.get("kitchen")["name"] == "Cook room"


def test_a_write_that_is_not_an_edit_keeps_the_revision(store: JsonStore) -> None:
    """A heartbeat, a restore: the record changes, the revision does not, and
    whatever revision the written record claims is not believed."""
    col = store.collection("panels")
    col.put("hall", {"name": "Hall"}, edit=Edit())
    assert col.put("hall", {"name": "Hall", "last_seen": "now", "revision": 0})["revision"] == 1
    assert col.put("hall", {"name": "Hall", "revision": 99})["revision"] == 1


def test_a_migration_write_back_keeps_the_revision(store: JsonStore, tmp_path: Path) -> None:
    folder = tmp_path / "store" / "d"
    folder.mkdir(parents=True)
    (folder / "x.json").write_text(json.dumps({"id": "x", "schema_version": 1, "revision": 4}))
    col = store.collection("d", current_version=2, migrations={1: lambda r: r})
    assert col.get("x")["revision"] == 4
    assert json.loads((folder / "x.json").read_text())["revision"] == 4


def test_a_collection_that_keeps_its_own_revision_is_left_alone(store: JsonStore) -> None:
    col = store.collection("drafts", revisions=False)
    assert col.put("x", {"revision": 7})["revision"] == 7
    assert "revision" not in col.put("y", {})
    with pytest.raises(StorageError):
        store.collection("drafts")
