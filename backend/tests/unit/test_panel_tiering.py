"""Which tier a screen's page renders at (panels/tiering.py): the admin's pin,
then what a mini PC's agent measured, then the profile."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.panels import tiering

PC = {"model": "BOSGAME E5", "arch": "x86_64", "gpu": "amdgpu", "memory_mb": 15400,
      "cpu": "AMD Ryzen 3 5300U with Radeon Graphics"}
MEASURED = {"cpu_cores": 8, "gpu_compositing": "enabled", "video_decode": "enabled",
            "video_decode_profiles": ["h264"]}
PI5 = {"model": "Raspberry Pi 5 Model B Rev 1.0", "arch": "aarch64", "gpu": "v3d,vc4",
       "memory_mb": 8000}


@pytest.fixture
def ctx(monkeypatch):
    records: dict[str, dict] = {}
    store = SimpleNamespace(get=lambda panel_id: records.get(panel_id, {"id": panel_id}))
    monkeypatch.setattr(tiering, "software_of", lambda _ctx: store)
    return SimpleNamespace(records=records)


def panel(tier: str = "auto"):
    return SimpleNamespace(id="kitchen", performance_tier=tier)


PROFILE = SimpleNamespace(resolved_tier="standard")


def test_a_pinned_tier_is_the_answer(ctx) -> None:
    ctx.records["kitchen"] = {"hardware": {**PC, **MEASURED}}
    assert tiering.panel_tier(ctx, panel("low"), PROFILE) == "low"


def test_an_auto_pc_renders_at_what_its_agent_measured(ctx) -> None:
    ctx.records["kitchen"] = {"hardware": PC}
    assert tiering.panel_tier(ctx, panel(), PROFILE) == "high"
    ctx.records["kitchen"] = {"hardware": {**PC, **MEASURED}}
    assert tiering.panel_tier(ctx, panel(), PROFILE) == "max"


def test_an_auto_pi_follows_its_profile_as_before(ctx) -> None:
    ctx.records["kitchen"] = {"hardware": PI5}
    assert tiering.panel_tier(ctx, panel(), PROFILE) == "standard"


def test_nothing_known_is_the_profile(ctx) -> None:
    assert tiering.panel_tier(ctx, panel(), PROFILE) == "standard"
    assert tiering.panel_tier(ctx, None, PROFILE) == "standard"
    assert tiering.panel_tier(ctx, panel(), None) == "standard"


def test_the_shortfall_for_the_admin(ctx) -> None:
    assert tiering.top_tier_shortfall(ctx, panel()) == "not-measured"
    ctx.records["kitchen"] = {"hardware": PI5}
    assert tiering.top_tier_shortfall(ctx, panel()) == "not-a-pc"
    ctx.records["kitchen"] = {"hardware": PC}
    assert tiering.top_tier_shortfall(ctx, panel()) == "not-measured"
    ctx.records["kitchen"] = {"hardware": {**PC, **MEASURED, "video_decode": "disabled_software"}}
    assert tiering.top_tier_shortfall(ctx, panel()) == "no-video-decode"
    ctx.records["kitchen"] = {"hardware": {**PC, **MEASURED}}
    assert tiering.top_tier_shortfall(ctx, panel()) is None
