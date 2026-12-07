"""Where chores live: three records in the config collection.

The config collection is the one the backup exports whole (api/backup.py's
`config` section), so the setup, the days and the ledger travel with every
backup and come back with every restore without a section of their own —
and a restore of last week's file gives last week's points, which is what a
family arguing about points would expect.

- `chores` — what the admin wrote (`ChoreSetup`).
- `chores_days` — the last fortnight: what was done when and by whom, which
  routine steps are ticked, what was missed, what was unlocked, when each pet
  was fed, and the last day rolled over; beside the days, the chores a sensor
  has open and whose turn each rotation is at.
- `chores_ledger` — every movement of points. Capped: past `LEDGER_KEEP`
  entries the oldest are folded into a carried balance per person, so the
  totals never change and the record never grows without bound.
"""

from __future__ import annotations

from typing import Any

from homeframe.chores.model import ChoreSetup, LedgerEntry
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

SETUP_ID = "chores"
DAYS_ID = "chores_days"
LEDGER_ID = "chores_ledger"

LEDGER_KEEP = 3000
DAYS_KEEP = 14


class ChoreStore:
    def __init__(self, collection: JsonCollection) -> None:
        self._col = collection

    def _read(self, record_id: str) -> dict[str, Any]:
        try:
            return self._col.get(record_id)
        except RecordNotFound:
            return {}
        except StorageError as exc:
            # A damaged record reads as empty rather than taking every wall's
            # chores sheet down; the log names it.
            log.error("chores_record_unreadable", record=record_id, error=str(exc))
            return {}

    # --- the setup -------------------------------------------------------

    def setup(self) -> ChoreSetup:
        record = self._read(SETUP_ID)
        try:
            return ChoreSetup.model_validate({
                **{key: record.get(key, [])
                   for key in ("chores", "routines", "rewards", "unlocks", "pets")},
                "offer_away": record.get("offer_away", True),
            })
        except ValueError as exc:
            log.error("chores_setup_invalid", error=str(exc))
            return ChoreSetup()

    def save_setup(self, setup: ChoreSetup) -> ChoreSetup:
        self._col.put(SETUP_ID, setup.model_dump(mode="json"))
        return setup

    # --- the days --------------------------------------------------------

    def days(self) -> dict[str, Any]:
        record = self._read(DAYS_ID)
        return {
            "rolled": record.get("rolled"),
            "days": dict(record.get("days") or {}),
            "closed": dict(record.get("closed") or {}),
            # #145. `open`: the chores a sensor made and nobody has done yet.
            # `turns`: how far round its rotation each chore is. `armed`:
            # whether each sensor chore's entity was last seen in its state,
            # so only a change into it makes a chore, restarts included.
            "open": dict(record.get("open") or {}),
            "turns": dict(record.get("turns") or {}),
            "armed": dict(record.get("armed") or {}),
        }

    def save_days(self, days: dict[str, Any]) -> None:
        kept = sorted(days["days"])[-DAYS_KEEP:]
        self._col.put(DAYS_ID, {
            "rolled": days["rolled"],
            "days": {day: days["days"][day] for day in kept},
            "closed": days["closed"],
            "open": days.get("open") or {},
            "turns": days.get("turns") or {},
            "armed": days.get("armed") or {},
        })

    # --- the ledger ------------------------------------------------------

    def ledger(self) -> tuple[list[LedgerEntry], dict[str, int]]:
        record = self._read(LEDGER_ID)
        entries = []
        for raw in record.get("entries") or []:
            try:
                entries.append(LedgerEntry.model_validate(raw))
            except ValueError:
                log.warning("chores_ledger_entry_skipped", entry=str(raw)[:120])
        carried = {str(k): int(v) for k, v in (record.get("carried") or {}).items()}
        return entries, carried

    def save_ledger(self, entries: list[LedgerEntry], carried: dict[str, int]) -> None:
        if len(entries) > LEDGER_KEEP:
            folded, entries = entries[: len(entries) - LEDGER_KEEP], entries[-LEDGER_KEEP:]
            carried = dict(carried)
            for entry in folded:
                carried[entry.person] = carried.get(entry.person, 0) + entry.points
        self._col.put(LEDGER_ID, {
            "entries": [entry.model_dump(mode="json") for entry in entries],
            "carried": carried,
        })
