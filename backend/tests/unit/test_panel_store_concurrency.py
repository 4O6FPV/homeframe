"""The panel record is written from two threads, and both must survive.

Admin PATCHes run on the threadpool; heartbeats used to run on the loop and
now run on the threadpool too. Each is a read-modify-write of the same JSON
record, and without a lock the interleaving `A reads, B reads, B saves, A
saves` silently reverts B — an admin's screen-policy edit undone by the next
heartbeat, with nothing in any log.
"""

from __future__ import annotations

import threading
import time

import pytest

from homeframe.storage.json_store import JsonStore, RecordNotFound
from homeframe.storage.panels import PanelStore


def test_heartbeats_and_admin_edits_do_not_lose_each_other(tmp_path) -> None:
    store = PanelStore(JsonStore(tmp_path / "store"))
    store.create("kitchen", "Kitchen")

    # Widen the read-modify-write window a little, so the race is a certainty
    # rather than a matter of scheduler luck.
    collection = store._panels  # noqa: SLF001
    original_put = collection.put

    def slow_put(record_id, record, **kwargs):
        time.sleep(0.0005)
        return original_put(record_id, record, **kwargs)

    collection.put = slow_put  # type: ignore[method-assign]

    errors: list[BaseException] = []
    newest: dict[str, str | None] = {"agent_last_seen": None}

    def heartbeats() -> None:
        try:
            for _ in range(400):
                saved = store.record_heartbeat("kitchen", source="agent", fps=59.0)
                newest["agent_last_seen"] = saved.agent_last_seen
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def edits() -> None:
        try:
            for _ in range(50):
                store.update("kitchen", {"screen": {"idle_seconds": 123}})
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    a = threading.Thread(target=heartbeats, name="heartbeats")
    b = threading.Thread(target=edits, name="edits")
    a.start()
    b.start()
    a.join(timeout=60)
    b.join(timeout=60)

    assert not errors, errors
    final = store.get("kitchen")
    assert final is not None
    assert final.screen.idle_seconds == 123
    assert final.agent_last_seen == newest["agent_last_seen"]
    assert final.health.fps == 59.0


def test_update_raises_for_an_unknown_panel(tmp_path) -> None:
    store = PanelStore(JsonStore(tmp_path / "store"))
    with pytest.raises(RecordNotFound):
        store.update("nobody", {"name": "Nobody"})


def test_update_returns_a_validated_record(tmp_path) -> None:
    store = PanelStore(JsonStore(tmp_path / "store"))
    store.create("kitchen", "Kitchen")
    updated = store.update("kitchen", {"screen": {"idle_seconds": 45, "idle_mode": "clock"}})
    # A real ScreenPolicy, not the dict the patch carried.
    assert updated.screen.idle_seconds == 45
    assert updated.screen.idle_mode == "clock"
    assert store.get("kitchen").screen.idle_mode == "clock"
