"""Which features are on (homeframe/features/gates.py), and the upgrade migration.

Opt-in for a new home, and nothing lost for a home that was running before
the switches existed (ADMIN-UX-PLAN §13 H2).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.features import registry
from homeframe.features.gates import FeatureGates
from homeframe.storage.json_store import JsonStore


@pytest.fixture
def gates(tmp_path) -> FeatureGates:
    return FeatureGates(JsonStore(tmp_path).collection("config"))


def ctx(*, ha: bool, panels: int = 0, synced: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        ha_config=SimpleNamespace(is_configured=ha),
        panels=SimpleNamespace(list=lambda: [object()] * panels),
        registry=SimpleNamespace(is_synced=synced),
    )


def test_core_is_always_on_and_cannot_be_switched_off(gates: FeatureGates) -> None:
    reg = registry.load()
    gates.migrate(ctx(ha=False), reg)
    boards = reg.features["boards"]
    assert gates.enabled(boards)
    with pytest.raises(ValueError):
        gates.set(boards, False)


def test_before_the_migration_everything_reads_on_and_nothing_can_be_switched(
    gates: FeatureGates,
) -> None:
    reg = registry.load()
    # Everything but an opt-in feature (AI assistants), which nothing but a
    # person's switch turns on.
    assert all(gates.enabled(f) != f.opt_in for f in reg.features.values())
    assert not gates.enabled(reg.features["ai_assistants"])
    # A switch now would read every other feature as off.
    with pytest.raises(RuntimeError):
        gates.set(reg.features["chores"], False)


def test_a_fresh_install_starts_with_only_the_core(gates: FeatureGates) -> None:
    reg = registry.load()
    assert gates.migrate(ctx(ha=False), reg) == "fresh"
    on = {f.id for f in reg.features.values() if gates.enabled(f)}
    assert on == {f.id for f in reg.features.values() if f.tier == "core"}


def test_an_existing_install_loses_nothing(gates: FeatureGates) -> None:
    """Detection cannot prove a house does not use something, so an upgrade
    switches every feature on; the household switches off what it does not want."""
    reg = registry.load()
    assert gates.migrate(ctx(ha=True, synced=False), reg) == "existing"
    assert all(gates.enabled(f) != f.opt_in for f in reg.features.values())
    assert gates.migrate(ctx(ha=False, panels=1), registry.load()) is None


def test_the_migration_runs_once_and_a_switch_sticks(gates: FeatureGates) -> None:
    reg = registry.load()
    gates.migrate(ctx(ha=False), reg)
    gates.set(reg.features["chores"], True)
    assert gates.migrate(ctx(ha=True), reg) is None
    assert gates.enabled(reg.features["chores"])
    assert not gates.enabled(reg.features["music_mode"])
