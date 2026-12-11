"""Which features are on, and each feature's state (ADMIN-UX-PLAN §16.2).

Features are opt-in: core features are always on; recommended and optional
ones are off until somebody turns them on. One record in the config
collection holds the switches. `enabled()` is the one question the admin
nav, ⌘K and the screens all ask, so a feature that is off vanishes from all
of them at once.

**The upgrade migration.** An install that was running before this record
existed must not lose anything: the first time the switches are read, every
feature is switched on (`migrated: "existing"`). A fresh install (no Home
Assistant yet, no screens) starts with only the core (`migrated: "fresh"`).
Until the migration has run, every feature reads as on.

**Opt-in features** (`opt_in` in the registry: AI assistants) are the
exception to all of that: off before the migration, off after it, never
switched on by anything but a person's switch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.features import detect
from homeframe.features.registry import Feature, Need, Registry
from homeframe.storage.json_store import RecordNotFound, StorageError

log = get_logger(__name__)

RECORD_ID = "features"
# The switches' record revision: 2 = unused legacy features switched off.
REVISION = 2
RANK = {state: i for i, state in enumerate(detect.STATES)}


@dataclass(frozen=True)
class NeedState:
    need: Need
    # The dependency that serves it best (for an any_of, the one furthest along).
    best: detect.DependencyState

    @property
    def satisfied(self) -> bool:
        return self.best.usable


def need_state(
    probe: detect.Probe, need: Need, deps: dict[str, detect.DependencyState]
) -> NeedState:
    if need.detect:
        # A feature-specific check replaces the dependency's own (registry rule).
        own = detect.evaluate(probe, need.ids[0], need.detect)
        return NeedState(need, own)
    # The one that does the job wins: a tablet whose own charge limit cannot be
    # set is no problem when its charger is on a smart plug.
    best = max(
        (deps[i] for i in need.ids), key=lambda s: (s.usable, RANK[s.state], s.checked)
    )
    return NeedState(need, best)


def confirmed_failure(ns: NeedState) -> bool:
    """Set up, checked, and not working: the only state that is a problem."""
    return ns.best.state == "not_working" and ns.best.checked


def feature_state(needs: list[NeedState]) -> str:
    """ready: everything it needs does its job (an optional extra it could
    also use is not a shortfall: the house may simply not want it);
    unavailable: something it needs is not there or not set up;
    problem: something it needs is set up and confirmed not working."""
    required = [n for n in needs if n.need.required]
    if any(confirmed_failure(n) for n in required):
        return "problem"
    if any(not n.satisfied for n in required):
        return "unavailable"
    return "ready"


def confirmed_missing(ns: NeedState) -> bool:
    return ns.best.state == "missing" and ns.best.checked


class FeatureGates:
    def __init__(self, collection: Any) -> None:
        self._col = collection

    def _record(self) -> dict[str, Any] | None:
        try:
            return dict(self._col.get(RECORD_ID))
        except (RecordNotFound, StorageError):
            return None

    def switches(self) -> dict[str, bool]:
        record = self._record()
        return dict(record.get("enabled") or {}) if record else {}

    def migrated(self) -> str | None:
        record = self._record()
        return record.get("migrated") if record else None

    def enabled(self, feature: Feature) -> bool:
        if feature.tier == "core":
            return True
        record = self._record()
        if record is None:
            # Not migrated yet: nothing disappears while we find out, and
            # nothing opt-in appears.
            return not feature.opt_in
        return bool((record.get("enabled") or {}).get(feature.id, False))

    def set(self, feature: Feature, on: bool) -> None:
        if feature.tier == "core":
            raise ValueError(f"{feature.name} is part of Homeframe and is always on.")
        record = self._record()
        if record is None:
            # Before the migration a switch would read every other feature as
            # off: the migration has to run first (api/features.py runs it).
            raise RuntimeError("the feature switches have not been set up yet")
        record.setdefault("enabled", {})[feature.id] = bool(on)
        self._col.put(RECORD_ID, record)
        log.info("feature_switched", feature=feature.id, on=bool(on))

    def migrate(
        self,
        ctx: Any,
        registry: Registry,
        needs: dict[str, list[NeedState]] | None = None,
    ) -> str | None:
        """Run the upgrade migration once, then its later corrections.

        An install that was running before the switches existed gets its
        features switched on: detection cannot prove a house does not use
        something (it may use Frigate without Home Assistant's Frigate
        integration, sensors HA hides, a TV the listing missed), and the rule is
        that nothing disappears on upgrade. Two exceptions, both only where
        detection is sure (`needs`, each feature's needs as detected): a legacy
        feature (Fully Kiosk) whose required piece is confirmed missing stays
        off, since nobody can be using it. A fresh install (no Home Assistant
        yet, no screens) starts with only the core: the opt-in default.
        """
        record = self._record()
        if record is not None:
            return self._correct(record, registry, needs)
        existing = bool(ctx.ha_config.is_configured or ctx.panels.list())
        enabled = {
            f.id: existing and not f.opt_in and not self._unused_legacy(f, needs)
            for f in registry.features.values()
            if f.tier != "core"
        }
        kind = "existing" if existing else "fresh"
        self._col.put(
            RECORD_ID,
            {"id": RECORD_ID, "enabled": enabled, "migrated": kind, "revision": REVISION},
        )
        log.info("features_migrated", kind=kind)
        return kind

    def start_fresh(self, registry: Registry) -> bool:
        """The first account was just made: this is a new install whatever else is
        set (an add-on is connected to Home Assistant from its first second), so
        only the core is on, and "What do you have?" turns on the rest. Never
        over a record that exists."""
        if self._record() is not None:
            return False
        enabled = {f.id: False for f in registry.features.values() if f.tier != "core"}
        self._col.put(
            RECORD_ID,
            {"id": RECORD_ID, "enabled": enabled, "migrated": "fresh", "revision": REVISION},
        )
        log.info("features_migrated", kind="fresh", at="first_account")
        return True

    @staticmethod
    def _unused_legacy(f: Feature, needs: dict[str, list[NeedState]] | None) -> bool:
        if not f.legacy or needs is None or f.id not in needs:
            return False
        return any(n.need.required and confirmed_missing(n) for n in needs[f.id])

    def _correct(
        self,
        record: dict[str, Any],
        registry: Registry,
        needs: dict[str, list[NeedState]] | None,
    ) -> None:
        """Revision 2: the first migration switched on every feature, legacy
        ones too. Switch off a legacy feature the house cannot be using (its
        required piece confirmed missing), once, and keep what was switched
        off in the record so it can be put back."""
        if int(record.get("revision") or 1) >= REVISION or needs is None:
            return None
        enabled = record.setdefault("enabled", {})
        off = [
            f.id
            for f in registry.features.values()
            if enabled.get(f.id) and self._unused_legacy(f, needs)
        ]
        for feature_id in off:
            enabled[feature_id] = False
        record["revision"] = REVISION
        record["corrected"] = {"revision": REVISION, "switched_off": off}
        self._col.put(RECORD_ID, record)
        log.info("features_corrected", revision=REVISION, switched_off=off)
        return None


# --- a feature's own page switching it (#157) ------------------------------------------


def gates_for(ctx: Any) -> FeatureGates:
    """The house's switches, from a context (no request at hand)."""
    from homeframe.ha.config import CONFIG_COLLECTION, HA_SCHEMA_VERSION

    return FeatureGates(ctx.store.collection(CONFIG_COLLECTION, current_version=HA_SCHEMA_VERSION))


def feature_on(ctx: Any, feature_id: str) -> bool:
    """Whether a feature is switched on. Unknown to this build: off."""
    from homeframe.features import registry

    feature = registry.load().feature(feature_id)
    return feature is not None and gates_for(ctx).enabled(feature)


def switch_on_use(ctx: Any, feature_id: str, on: bool = True) -> None:
    """Setting an opt-in feature up on its own page switches it on (and
    clearing it, off), so the Features list says what the house uses, and
    its switch there turns it off. The switches are made first when this
    install has none yet (the same migration the Features page runs)."""
    from homeframe.features import registry

    reg = registry.load()
    feature = reg.feature(feature_id)
    if feature is None:
        return
    gates = gates_for(ctx)
    try:
        gates.migrate(ctx, reg)
        if gates.enabled(feature) != on:
            gates.set(feature, on)
    except Exception:  # noqa: BLE001 - the page's own save has already happened
        log.exception("feature_not_switched", feature=feature_id, on=on)
