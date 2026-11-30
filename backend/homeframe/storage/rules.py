"""Context rule persistence — FR-R-7.

"A rule created in the UI persists, exports, and reloads."
"""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.rules import RULE_COLLECTION, RULE_SCHEMA_VERSION, ContextRule
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)


class RuleStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(RULE_COLLECTION, current_version=RULE_SCHEMA_VERSION)

    def list(self) -> list[ContextRule]:
        rules = []
        for record in self._col.list_all():
            try:
                rules.append(ContextRule.model_validate(record))
            except Exception as exc:  # noqa: BLE001
                # One malformed rule must not disable every other rule — the
                # reactive engine losing all behaviour because of a typo in an
                # unrelated rule would be a poor failure mode.
                log.error("rule_load_failed", record_id=record.get("id"), error=str(exc))
        return sorted(rules, key=lambda rule: (-rule.priority, rule.id))

    def get(self, rule_id: str) -> ContextRule | None:
        try:
            return ContextRule.model_validate(self._col.get(rule_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, rule: ContextRule) -> ContextRule:
        self._col.put(rule.id, rule.to_record())
        return rule

    def delete(self, rule_id: str) -> None:
        try:
            self._col.delete(rule_id)
        except RecordNotFound:
            pass
