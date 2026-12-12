"""The room screens' records, and their keys: checked the way the e-ink
displays' are (eink/store.py), and never logged."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.auth.tokens import hash_token
from homeframe.core.logging import get_logger
from homeframe.eink.store import EinkStore, slug
from homeframe.esp.models import ESP_COLLECTION, ESP_SCHEMA_VERSION, EspScreen, new_key
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

# What a screen says about itself is written at most this often.
TOUCH_EVERY = timedelta(seconds=30)


class EspStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(ESP_COLLECTION, current_version=ESP_SCHEMA_VERSION)

    def list(self) -> list[EspScreen]:
        out = []
        for record in self._col.list_all():
            try:
                out.append(EspScreen.model_validate(record))
            except ValueError as exc:
                log.warning("esp_record_unreadable", record_id=record.get("id"), error=str(exc))
        return sorted(out, key=lambda s: s.name.lower())

    def get(self, screen_id: str) -> EspScreen | None:
        try:
            return EspScreen.model_validate(self._col.get(screen_id))
        except (RecordNotFound, StorageError, ValueError):
            return None

    def save(self, screen: EspScreen) -> EspScreen:
        self._col.put(screen.id, screen.to_record())
        return screen

    def delete(self, screen_id: str) -> bool:
        try:
            self._col.delete(screen_id)
        except RecordNotFound:
            return False
        log.info("esp_screen_removed", screen_id=screen_id)
        return True

    def _free_id(self, base: str) -> str:
        base = slug(base)
        candidate, n = base, 2
        while self._col.exists(candidate):
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    #: Constant-time, never raises: the e-ink displays' own check.
    check_key = staticmethod(EinkStore.check_key)

    def _with_new_key(self, screen: EspScreen) -> tuple[EspScreen, str]:
        key = new_key()
        return screen.model_copy(update={
            "token_hash": hash_token(key),
            "token_created_at": datetime.now(UTC).isoformat(),
        }), key

    def create(self, *, name: str, model: str, **settings) -> tuple[EspScreen, str]:
        screen, key = self._with_new_key(
            EspScreen(id=self._free_id(name), name=name, model=model, **settings)
        )
        self.save(screen)
        log.info("esp_screen_added", screen_id=screen.id, model=model)
        return screen, key

    def rotate_key(self, screen: EspScreen) -> tuple[EspScreen, str]:
        screen, key = self._with_new_key(screen)
        self.save(screen)
        log.info("esp_key_rotated", screen_id=screen.id)
        return screen, key

    def touch(self, screen: EspScreen, *, rssi: int | None, firmware: str | None) -> EspScreen:
        """The screen checked in. A failed write is not worth failing its request."""
        now = datetime.now(UTC)
        try:
            seen = datetime.fromisoformat(screen.last_seen) if screen.last_seen else None
        except ValueError:
            seen = None
        update = {"last_seen": now.isoformat(), "rssi": rssi if rssi is not None else screen.rssi,
                  "firmware": firmware or screen.firmware}
        changed = screen.model_copy(update=update)
        fresh = seen is not None and now - seen < TOUCH_EVERY
        if fresh and changed.firmware == screen.firmware:
            return screen
        try:
            self.save(changed)
        except Exception as exc:  # noqa: BLE001
            log.warning("esp_touch_failed", screen_id=screen.id, error=str(exc))
        return changed
