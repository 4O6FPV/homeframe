"""The e-ink displays' records, and their keys.

Keys are checked the way every device key here is: only a digest is stored
(auth/tokens.py), the compare is constant-time, and nothing in this module
ever logs a key or a header that carries one.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from homeframe.auth.tokens import MAX_TOKEN_LENGTH, hash_token, verify_token
from homeframe.core.logging import get_logger
from homeframe.eink.models import (
    EINK_COLLECTION,
    EINK_SCHEMA_VERSION,
    MODELS,
    EinkDisplay,
    new_code,
    new_key,
    new_reader_mac,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

# Displays waiting to be added: a cap, so a stranger on the network cannot
# fill the disk by inventing MAC addresses, and an age past which a display
# nobody added is forgotten.
MAX_PENDING = 10
PENDING_FOR = timedelta(days=7)
# Telemetry is written at most this often per display.
TOUCH_EVERY = timedelta(seconds=30)


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (out or "display")[:48]


class EinkStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(EINK_COLLECTION, current_version=EINK_SCHEMA_VERSION)

    # --- reading -------------------------------------------------------------

    def list(self) -> list[EinkDisplay]:
        out = []
        for record in self._col.list_all():
            try:
                out.append(EinkDisplay.model_validate(record))
            except ValueError as exc:
                log.warning("eink_record_unreadable", record_id=record.get("id"), error=str(exc))
        return sorted(out, key=lambda d: (d.status != "pending", d.name.lower()))

    def get(self, display_id: str) -> EinkDisplay | None:
        try:
            return EinkDisplay.model_validate(self._col.get(display_id))
        except (RecordNotFound, StorageError, ValueError):
            return None

    def by_mac(self, mac: str) -> EinkDisplay | None:
        return next((d for d in self.list() if d.mac == mac), None)

    def by_code(self, code: str) -> EinkDisplay | None:
        code = code.strip().upper()
        return next(
            (d for d in self.list() if d.status == "pending" and d.code == code), None
        )

    def save(self, display: EinkDisplay) -> EinkDisplay:
        self._col.put(display.id, display.to_record())
        return display

    def delete(self, display_id: str) -> bool:
        try:
            self._col.delete(display_id)
        except RecordNotFound:
            return False
        log.info("eink_display_removed", display_id=display_id)
        return True

    def _free_id(self, base: str) -> str:
        base = slug(base)
        candidate, n = base, 2
        while self._col.exists(candidate):
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    # --- keys ----------------------------------------------------------------

    @staticmethod
    def check_key(display: EinkDisplay | None, presented: str | None) -> bool:
        """Whether `presented` is this display's key. Constant-time; never raises."""
        if display is None or not display.token_hash:
            # Hash something anyway, so a miss costs what a hit does.
            hash_token(presented or "-")
            return False
        if not presented or len(presented) > MAX_TOKEN_LENGTH:
            return False
        return verify_token(display.token_hash, presented)

    def _with_new_key(self, display: EinkDisplay) -> tuple[EinkDisplay, str]:
        key = new_key()
        display = display.model_copy(
            update={
                "token_hash": hash_token(key),
                "token_created_at": datetime.now(UTC).isoformat(),
            }
        )
        return display, key

    def rotate_key(self, display: EinkDisplay) -> tuple[EinkDisplay, str]:
        display, key = self._with_new_key(display)
        self.save(display)
        log.info("eink_key_rotated", display_id=display.id)
        return display, key

    # --- TRMNL: a display registers itself, the admin adds it -----------------

    def prune_pending(self, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        for display in self.list():
            if display.status != "pending":
                continue
            try:
                age = now - datetime.fromisoformat(display.created_at)
            except ValueError:
                continue
            if age > PENDING_FOR:
                self.delete(display.id)

    def register_trmnl(
        self, *, mac: str, model: str, width: int, height: int, firmware: str | None
    ) -> tuple[EinkDisplay, str] | None:
        """A TRMNL at /api/setup: a fresh key, and back to waiting for the admin.

        A display already known keeps its name, room and board but waits again
        under a new code: setup is what a display does after a reset, and the
        old key is gone from it. None when too many are already waiting.
        """
        self.prune_pending()
        known = self.by_mac(mac)
        if known is None:
            if sum(1 for d in self.list() if d.status == "pending") >= MAX_PENDING:
                log.warning("eink_pending_full")
                return None
            spec = MODELS.get(model) or MODELS["trmnl_other"]
            known = EinkDisplay(
                id=self._free_id(f"trmnl-{mac.replace(':', '')[-6:].lower()}"),
                name=f"TRMNL {mac[-5:]}",
                protocol="trmnl",
                model=spec.id,
                status="pending",
                width=width or spec.width,
                height=height or spec.height,
                levels=spec.levels,
                mac=mac,
            )
        code = new_code()
        while self.by_code(code) is not None:
            code = new_code()
        display, key = self._with_new_key(
            known.model_copy(
                update={
                    "status": "pending",
                    "code": code,
                    "firmware": firmware,
                    "created_at": datetime.now(UTC).isoformat(),
                    "last_seen": datetime.now(UTC).isoformat(),
                }
            )
        )
        self.save(display)
        log.info("eink_trmnl_registered", display_id=display.id, model=display.model)
        return display, key

    def claim(self, code: str, **settings) -> EinkDisplay | None:
        """The admin typed the code a waiting display shows: it is added."""
        display = self.by_code(code)
        if display is None:
            return None
        display = EinkDisplay.model_validate(
            {**display.to_record(), **settings, "status": "active", "code": None}
        )
        self.save(display)
        log.info("eink_display_added", display_id=display.id)
        return display

    # --- ESPHome: the admin adds it and gets its key --------------------------

    def create_esphome(self, *, name: str, model: str, **settings) -> tuple[EinkDisplay, str]:
        spec = MODELS[model]
        display = EinkDisplay.model_validate(
            {
                "id": self._free_id(name),
                "name": name,
                "protocol": "esphome",
                "model": model,
                "width": spec.width,
                "height": spec.height,
                "levels": spec.levels,
                **settings,
            }
        )
        display, key = self._with_new_key(display)
        self.save(display)
        log.info("eink_display_added", display_id=display.id, model=model)
        return display, key

    # --- An e-reader: the admin adds it and pastes its key into the client ----

    def create_reader(self, *, name: str, model: str, **settings) -> tuple[EinkDisplay, str]:
        """An e-reader running a TRMNL client (eink/readers.py). It gets an
        address of its own to say as its `ID` (a client that says the
        reader's own is known by its key at its first wake)."""
        spec = MODELS[model]
        mac = new_reader_mac()
        while self.by_mac(mac) is not None:
            mac = new_reader_mac()
        display = EinkDisplay.model_validate(
            {
                "id": self._free_id(name),
                "name": name,
                "protocol": "trmnl",
                "model": model,
                "width": spec.width,
                "height": spec.height,
                "levels": spec.levels,
                "image_format": spec.image_format,
                "mac": mac,
                **settings,
            }
        )
        display, key = self._with_new_key(display)
        self.save(display)
        log.info("eink_display_added", display_id=display.id, model=model)
        return display, key

    def reader_by_key(self, presented: str | None, mac: str | None) -> EinkDisplay | None:
        """The e-reader this key belongs to, when the `ID` it says is not one
        we know: a Kindle says its own address, which nobody typed. The reader
        is known by that address from then on. Only e-readers: a TRMNL's key
        was made for the address it registered with."""
        if not presented:
            return None
        for display in self.list():
            model = MODELS.get(display.model)
            if display.protocol != "trmnl" or model is None or not model.reader:
                continue
            if self.check_key(display, presented):
                if mac and self.by_mac(mac) is None:
                    display = self.save(display.model_copy(update={"mac": mac}))
                    log.info("eink_reader_address_learned", display_id=display.id)
                return display
        return None

    # --- telemetry -----------------------------------------------------------

    def touch(self, display: EinkDisplay, **report) -> EinkDisplay:
        """What the display said on this wake (battery, signal, firmware)."""
        now = datetime.now(UTC)
        update = {k: v for k, v in report.items() if v is not None}
        update["last_seen"] = now.isoformat()
        changed = display.model_copy(update=update)
        stale = True
        if display.last_seen:
            try:
                stale = now - datetime.fromisoformat(display.last_seen) >= TOUCH_EVERY
            except ValueError:
                stale = True
        meaningful = any(
            getattr(display, key) != getattr(changed, key)
            for key in update
            if key != "last_seen"
        )
        if stale or meaningful:
            try:
                self.save(changed)
            except (OSError, StorageError) as exc:
                log.warning("eink_touch_failed", display_id=display.id, error=str(exc))
        if display.firmware and changed.firmware and display.firmware != changed.firmware:
            # The household report (#239): its firmware updated itself, and
            # it is the new firmware that checked in.
            from homeframe.system import household_report

            household_report.update_result("eink", display.id, ok=True)
        return changed
