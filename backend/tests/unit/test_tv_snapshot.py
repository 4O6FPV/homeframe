"""The TV database's nightly consistent copy (tv/store.py: snapshot)."""

import os
import sqlite3

from homeframe.tv import store


def test_snapshot_is_a_readable_copy_and_keeps_the_newest(tmp_path, monkeypatch):
    store.configure(tmp_path)
    store.x("insert into notes (id, text, created) values (?, ?, ?)", "n1", "Milk", 1.0)
    out = store.snapshot()
    rows = sqlite3.connect(out).execute("select text from notes").fetchall()
    assert rows == [("Milk",)]
    assert not os.path.exists(out + ".part")
    folder = os.path.dirname(out)
    for day in range(1, 10):                       # older copies from earlier nights
        open(os.path.join(folder, f"hub-2026-01-0{day}.db"), "w").close()
    store.snapshot(keep=3)
    assert len([f for f in os.listdir(folder) if f.endswith(".db")]) == 3
    assert os.path.basename(out) in os.listdir(folder)   # today's copy is the newest kept
