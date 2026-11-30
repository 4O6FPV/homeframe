"""Alert rules on disk.

Seeded on first read rather than at install time. A house that had no alerts
configured before this feature existed should get the starting set the first
time anything asks for them, not stay empty because it was already installed —
and seeding on read means an admin who deletes every rule gets an empty list
back rather than having them silently reappear.

That distinction is the only subtle thing here: "never been configured" and
"configured to nothing" are different, and a marker record is what tells them
apart.
"""

from __future__ import annotations

from homeframe.core.logging import get_logger
from homeframe.models.alert import (
    ALERT_COLLECTION,
    ALERT_SCHEMA_VERSION,
    AlertRule,
    default_rules,
    panel_battery_rule,
    panel_offline_rule,
)
from homeframe.storage.json_store import JsonStore, RecordNotFound, StorageError

log = get_logger(__name__)

# Not a rule. Its presence says "somebody has been here", so an empty list
# stays empty instead of being re-seeded on the next read.
# No leading underscore: the store requires an alphanumeric first
# character, and a marker that cannot be written is a store that
# re-seeds on every read.
SEEDED_MARKER = "hadash-seeded"
# A second marker, for the panel-offline rule that arrived after houses were
# already seeded. The main marker means "somebody has been here", so a store
# that has it never re-seeds — which would leave every existing install
# without the one alert two week-long outages proved it needed. This marker
# means "the panel rule has been offered once": absent, the rule is added;
# present, a deletion stays deleted, same contract as the main set.
PANEL_SEEDED_MARKER = "hadash-seeded-panel-offline"

# A third, for the tablet battery rule (panels/battery.py), offered once to
# every store — a fresh one with its seed, an existing one on its next read —
# on the same contract: a deletion stays deleted.
BATTERY_SEEDED_MARKER = "hadash-seeded-panel-battery"

_MARKERS = frozenset({SEEDED_MARKER, PANEL_SEEDED_MARKER, BATTERY_SEEDED_MARKER})


class AlertStore:
    def __init__(self, store: JsonStore) -> None:
        self._col = store.collection(ALERT_COLLECTION, current_version=ALERT_SCHEMA_VERSION)

    def _has_marker(self, marker: str) -> bool:
        try:
            self._col.get(marker)
        except (RecordNotFound, StorageError):
            return False
        return True

    def _is_seeded(self) -> bool:
        return self._has_marker(SEEDED_MARKER)

    def list(self) -> list[AlertRule]:
        if not self._is_seeded():
            self.seed()
        elif not self._has_marker(PANEL_SEEDED_MARKER):
            self._seed_panel_rule()
        if not self._has_marker(BATTERY_SEEDED_MARKER):
            self._seed_battery_rule()
        rules = []
        for record in self._col.list_all():
            if record.get("id") in _MARKERS:
                continue
            try:
                rules.append(AlertRule.model_validate(record))
            except Exception:  # noqa: BLE001 — one bad record must not blank the list
                log.warning("alert_rule_unreadable", record_id=record.get("id"))
        rules.sort(key=lambda rule: rule.name.lower())
        return rules

    def seed(self) -> int:
        for rule in default_rules():
            self._col.put(rule.id, rule.model_dump())
        self._col.put(SEEDED_MARKER, {"id": SEEDED_MARKER, "schema_version": ALERT_SCHEMA_VERSION})
        # The panel rule is in `default_rules`, so a fresh seed already has it;
        # the marker just says so, or the next read would "offer" it again.
        self._col.put(
            PANEL_SEEDED_MARKER,
            {"id": PANEL_SEEDED_MARKER, "schema_version": ALERT_SCHEMA_VERSION},
        )
        log.info("alerts_seeded", count=len(default_rules()))
        return len(default_rules())

    def _seed_panel_rule(self) -> None:
        """Offer the panel-offline rule to a store seeded before it existed.

        Once: the marker is written whether or not the rule is, so an admin
        who deletes it — or who already wrote their own under the same id —
        is not overruled on the next read.
        """
        if self.get(panel_offline_rule().id) is None:
            rule = panel_offline_rule()
            self._col.put(rule.id, rule.model_dump())
            log.info("alerts_seeded_panel_offline")
        self._col.put(
            PANEL_SEEDED_MARKER,
            {"id": PANEL_SEEDED_MARKER, "schema_version": ALERT_SCHEMA_VERSION},
        )

    def _seed_battery_rule(self) -> None:
        """Offer the tablet battery rule once (see BATTERY_SEEDED_MARKER)."""
        if self.get(panel_battery_rule().id) is None:
            rule = panel_battery_rule()
            self._col.put(rule.id, rule.model_dump())
            log.info("alerts_seeded_panel_battery")
        self._col.put(
            BATTERY_SEEDED_MARKER,
            {"id": BATTERY_SEEDED_MARKER, "schema_version": ALERT_SCHEMA_VERSION},
        )

    def get(self, rule_id: str) -> AlertRule | None:
        try:
            return AlertRule.model_validate(self._col.get(rule_id))
        except (RecordNotFound, StorageError):
            return None

    def save(self, rule: AlertRule) -> AlertRule:
        self._col.put(rule.id, rule.model_dump())
        # A save is also "somebody has been here", so a store seeded only by
        # hand still counts as configured — for both generations of seed, or
        # the first hand-written rule would arrive alongside an offered one.
        if not self._is_seeded():
            self._col.put(SEEDED_MARKER, {"id": SEEDED_MARKER,
                                          "schema_version": ALERT_SCHEMA_VERSION})
        for marker in (PANEL_SEEDED_MARKER, BATTERY_SEEDED_MARKER):
            if not self._has_marker(marker):
                self._col.put(marker, {"id": marker, "schema_version": ALERT_SCHEMA_VERSION})
        return rule

    def delete(self, rule_id: str) -> bool:
        try:
            self._col.delete(rule_id)
        except RecordNotFound:
            return False
        return True
