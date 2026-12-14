"""The house's appliances, kept for the day something breaks (#136).

One record per appliance in the `house_records` collection: what it is, its
model and serial number, when it was bought, when its warranty ends, and its
manual, as a link or an uploaded PDF. A reminder goes to the adults' phones a
set number of days before a warranty ends (house_records/remind.py).

The records are adults' (api/house_records.py): a serial number and a receipt
date are not a wall's business. They are in the backup file like every other
collection (api/backup_more.py); an uploaded manual is a file beside them, in
`<data>/manuals`, listed in the backup and carried by the volume copy, the
same as people's photos.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "house_records"
SCHEMA_VERSION = 1
MAX_RECORDS = 300
#: A manual is a PDF; a scanned one is rarely past a few megabytes.
MAX_MANUAL_BYTES = 25 * 1024 * 1024
DEFAULT_REMIND_DAYS = 30

_ISO_DATE = r"^(\d{4}-\d{2}-\d{2})?$"
_LINK = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)


class RecordsError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ApplianceFields(BaseModel):
    """What a person writes about one appliance."""

    name: str = Field(min_length=1, max_length=80)
    brand: str = Field(default="", max_length=60)
    model: str = Field(default="", max_length=80)
    serial: str = Field(default="", max_length=80)
    purchased: str = Field(default="", pattern=_ISO_DATE)
    warranty_ends: str = Field(default="", pattern=_ISO_DATE)
    manual_url: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=500)
    #: Days before the warranty ends that the adults hear about it; 0 is never.
    remind_days: int = Field(default=DEFAULT_REMIND_DAYS, ge=0, le=365)

    @field_validator("name", "brand", "model", "serial", "notes", "manual_url")
    @classmethod
    def _tidy(cls, value: str) -> str:
        return value.strip()

    @field_validator("manual_url")
    @classmethod
    def _web_link(cls, value: str) -> str:
        if value and not _LINK.match(value):
            raise ValueError("A manual's link starts with https:// or http://")
        return value

    @field_validator("purchased", "warranty_ends")
    @classmethod
    def _real_day(cls, value: str) -> str:
        if value:
            date.fromisoformat(value)
        return value


class Appliance(ApplianceFields):
    id: str
    #: The uploaded manual: `{"name", "size"}`, or None.
    manual_file: dict[str, Any] | None = None
    #: The warranty end a reminder was sent for (a new end date reminds again).
    reminded_for: str = ""

    def public(self, today: date) -> dict[str, Any]:
        body = self.model_dump()
        body["manual_file"] = (
            {"name": self.manual_file.get("name", "manual.pdf"),
             "size": self.manual_file.get("size", 0)}
            if self.manual_file else None
        )
        body["warranty_days_left"] = days_left(self.warranty_ends, today)
        return body


def days_left(warranty_ends: str, today: date) -> int | None:
    """Days until a warranty ends (negative once it has); None without one."""
    if not warranty_ends:
        return None
    try:
        return (date.fromisoformat(warranty_ends) - today).days
    except ValueError:
        return None


class HouseRecords:
    def __init__(self, collection: JsonCollection, manuals_dir: Path) -> None:
        self._col = collection
        self._dir = Path(manuals_dir)

    # --- the records -------------------------------------------------------------

    def all(self) -> list[Appliance]:
        out = []
        for record in self._col.list_all():
            try:
                out.append(Appliance.model_validate(record))
            except ValueError:
                log.warning("house_record_unreadable", record_id=record.get("id"))
        return sorted(out, key=lambda item: (item.name.casefold(), item.id))

    def get(self, record_id: str) -> Appliance:
        try:
            return Appliance.model_validate(self._col.get(record_id))
        except (RecordNotFound, StorageError, ValueError) as exc:
            raise RecordsError(404, "There is no such appliance here.") from exc

    def _put(self, item: Appliance) -> Appliance:
        self._col.put(item.id, {**item.model_dump(), "schema_version": SCHEMA_VERSION})
        return item

    def add(self, fields: ApplianceFields) -> Appliance:
        if len(self._col.list_ids()) >= MAX_RECORDS:
            raise RecordsError(409, f"The house keeps up to {MAX_RECORDS} appliances.")
        item = Appliance(id=uuid.uuid4().hex[:12], **fields.model_dump())
        log.info("house_record_added", record_id=item.id)
        return self._put(item)

    def change(self, record_id: str, fields: ApplianceFields) -> Appliance:
        old = self.get(record_id)
        item = Appliance(id=old.id, manual_file=old.manual_file,
                         reminded_for=old.reminded_for, **fields.model_dump())
        return self._put(item)

    def remove(self, record_id: str) -> None:
        item = self.get(record_id)
        self._col.delete(item.id)
        self._manual_path(item.id).unlink(missing_ok=True)
        log.info("house_record_removed", record_id=item.id)

    def mark_reminded(self, record_id: str, warranty_ends: str) -> None:
        item = self.get(record_id)
        item.reminded_for = warranty_ends
        self._put(item)

    # --- the manual's file ---------------------------------------------------------

    def _manual_path(self, record_id: str) -> Path:
        return self._dir / f"{record_id}.pdf"

    def manual_path(self, record_id: str) -> tuple[Path, str]:
        """The uploaded manual's file and the name it was uploaded as."""
        item = self.get(record_id)
        path = self._manual_path(item.id)
        if not item.manual_file or not path.is_file():
            raise RecordsError(404, "This appliance has no uploaded manual.")
        return path, str(item.manual_file.get("name") or "manual.pdf")

    def save_manual(self, record_id: str, data: bytes, filename: str) -> Appliance:
        item = self.get(record_id)
        if not data:
            raise RecordsError(422, "The file is empty.")
        if len(data) > MAX_MANUAL_BYTES:
            raise RecordsError(
                413, f"A manual can be up to {MAX_MANUAL_BYTES // (1024 * 1024)} MB.")
        # The bytes decide, not the name: this is handed back as a PDF.
        if not data.startswith(b"%PDF-"):
            raise RecordsError(415, "Choose a PDF file.")
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._manual_path(item.id)
        tmp = path.with_suffix(".pdf.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        name = Path(filename or "manual.pdf").name[:120] or "manual.pdf"
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        item.manual_file = {"name": name, "size": len(data)}
        log.info("house_record_manual_saved", record_id=item.id, size=len(data))
        return self._put(item)

    def remove_manual(self, record_id: str) -> Appliance:
        item = self.get(record_id)
        self._manual_path(item.id).unlink(missing_ok=True)
        item.manual_file = None
        return self._put(item)

    # --- reminders -------------------------------------------------------------------

    def due(self, today: date) -> list[Appliance]:
        """Appliances whose warranty ends within their reminder window and that
        have not been reminded about that end date."""
        out = []
        for item in self.all():
            left = days_left(item.warranty_ends, today)
            if (left is not None and item.remind_days > 0 and 0 <= left <= item.remind_days
                    and item.reminded_for != item.warranty_ends):
                out.append(item)
        return out


def records_of(ctx: Any) -> HouseRecords:
    """The one store per context, made on first use (as messages_of)."""
    found = getattr(ctx, "_house_records", None)
    if found is None:
        found = HouseRecords(
            ctx.store.collection(COLLECTION, current_version=SCHEMA_VERSION),
            Path(ctx.settings.data_dir) / "manuals",
        )
        ctx._house_records = found  # noqa: SLF001
    return found
