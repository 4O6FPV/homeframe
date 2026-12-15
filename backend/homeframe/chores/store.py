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
  has open, whose turn each rotation is at, each person's streak and the days
  off a parent granted.
- `chores_ledger` — every movement of points. Capped: past `LEDGER_KEEP`
  entries the oldest are folded into a carried balance per person, so the
  totals never change and the record never grows without bound.
- `chores_wallets` — allowance wallets (#136): every movement of money owed,
  capped and carried the same way, with what each wallet's next allowance has
  counted so far (`tally`) and the last pay day each was settled for (`paid`).
- `chores_history` — who did which chore when (#136): one line a tick, kept
  long after the fortnight of days, so the chore and the person pages can say
  "Sam, Tuesday 5:12 PM" for any chore, points or none. A tick taken back
  takes its line with it. Capped at `HISTORY_KEEP` lines, oldest first.
"""

from __future__ import annotations

from typing import Any

from homeframe.chores.model import ChoreSetup, LedgerEntry, WalletEntry
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

SETUP_ID = "chores"
DAYS_ID = "chores_days"
LEDGER_ID = "chores_ledger"
WALLETS_ID = "chores_wallets"
HISTORY_ID = "chores_history"

LEDGER_KEEP = 3000
WALLET_KEEP = 2000
DAYS_KEEP = 14
HISTORY_KEEP = 3000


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
            # Only what the record holds: a record written before a field
            # existed reads with that field's default, so nothing migrates.
            return ChoreSetup.model_validate(
                {key: record[key] for key in ChoreSetup.model_fields if key in record}
            )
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
            # #136. `streaks`: per person, the days in a row so far (None in a
            # record written before streaks: the service counts the stored
            # days once). `skips`: the days off a parent granted, per person.
            "streaks": (dict(record["streaks"])
                        if isinstance(record.get("streaks"), dict) else None),
            "skips": dict(record.get("skips") or {}),
            # `swaps`: per chore, the turns a parent gave to somebody else,
            # by the place in the rotation: {"0": "person_sam"}.
            "swaps": dict(record.get("swaps") or {}),
            # `away`: per person, the days a parent marked them away (a trip,
            # a weekend at the other parent's), past and planned: their turns
            # pass to the next person on those days.
            "away": dict(record.get("away") or {}),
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
            **({"streaks": days["streaks"]} if days.get("streaks") is not None else {}),
            "skips": days.get("skips") or {},
            "swaps": days.get("swaps") or {},
            "away": days.get("away") or {},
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

    # --- who did what when (#136) ----------------------------------------

    def history(self) -> list[dict[str, Any]] | None:
        """Every line, oldest first; None when the record was never written
        (the service then fills it once from the days it still holds)."""
        record = self._read(HISTORY_ID)
        if "entries" not in record:
            return None
        return [dict(e) for e in record.get("entries") or [] if isinstance(e, dict)]

    def save_history(self, entries: list[dict[str, Any]]) -> None:
        self._col.put(HISTORY_ID, {"entries": entries[-HISTORY_KEEP:]})

    # --- the wallets (#136) ----------------------------------------------

    def wallets(self) -> dict[str, Any]:
        record = self._read(WALLETS_ID)
        entries = []
        for raw in record.get("entries") or []:
            try:
                entries.append(WalletEntry.model_validate(raw))
            except ValueError:
                log.warning("chores_wallet_entry_skipped", entry=str(raw)[:120])
        return {
            "entries": entries,
            "carried": {str(k): int(v) for k, v in (record.get("carried") or {}).items()},
            "tally": dict(record.get("tally") or {}),
            "paid": dict(record.get("paid") or {}),
        }

    def save_wallets(self, book: dict[str, Any]) -> None:
        entries, carried = book["entries"], dict(book["carried"])
        if len(entries) > WALLET_KEEP:
            folded, entries = entries[: len(entries) - WALLET_KEEP], entries[-WALLET_KEEP:]
            for entry in folded:
                carried[entry.person] = carried.get(entry.person, 0) + entry.amount
        self._col.put(WALLETS_ID, {
            "entries": [entry.model_dump(mode="json") for entry in entries],
            "carried": carried,
            "tally": book["tally"],
            "paid": book["paid"],
        })
