"""Which tier a machine gets (provision/hardware.py), from what it says it is:
a Raspberry Pi by its model, a mini PC by its graphics driver, CPU and memory."""

from __future__ import annotations

import pytest

from homeframe.provision.hardware import is_pc, short_model, tier_for

RYZEN = "AMD Ryzen 3 5300U with Radeon Graphics"


@pytest.mark.parametrize(
    ("model", "tier"),
    [
        ("Raspberry Pi 5 Model B Rev 1.0", "high"),
        ("Raspberry Pi 400 Rev 1.0", "standard"),
        ("Raspberry Pi 4 Model B Rev 1.4", "standard"),
        ("Raspberry Pi 3 Model B Rev 1.2", "low"),
        ("Raspberry Pi Zero 2 W Rev 1.0", "low"),
        ("Raspberry Pi Compute Module 5 Rev 1.0", "high"),
        ("Raspberry Pi Compute Module 4 Rev 1.1", "standard"),
        ("Raspberry Pi Compute Module 3 Plus Rev 1.0", "low"),
    ],
)
def test_a_pi_is_tiered_by_its_model(model: str, tier: str) -> None:
    assert tier_for(model, arch="aarch64", gpu="v3d,vc4") == tier


@pytest.mark.parametrize("gpu", ["amdgpu", "i915", "xe"])
def test_a_mini_pc_with_a_modern_igpu_is_full(gpu: str) -> None:
    assert tier_for("BOSGAME E5", arch="x86_64", gpu=gpu, cpu=RYZEN, memory_mb=7600) == "high"


def test_a_mini_pc_with_little_memory_is_standard() -> None:
    assert tier_for("Mini PC", arch="x86_64", gpu="i915", memory_mb=1900) == "standard"


@pytest.mark.parametrize(
    "cpu", ["Intel(R) Atom(TM) x5-Z8350 CPU @ 1.44GHz", "Intel(R) Celeron(R) CPU N3350 @ 1.10GHz",
            "Intel(R) Celeron(R) J4125 CPU @ 2.00GHz"],
)
def test_an_old_atom_class_cpu_is_standard(cpu: str) -> None:
    assert tier_for("T8", arch="x86_64", gpu="i915", cpu=cpu, memory_mb=8000) == "standard"


def test_an_n100_is_full() -> None:
    cpu = "Intel(R) N100"
    assert tier_for("Mini PC", arch="x86_64", gpu="i915", cpu=cpu, memory_mb=16000) == "high"


def test_an_old_radeon_or_nouveau_is_standard() -> None:
    assert tier_for(None, arch="x86_64", gpu="radeon") == "standard"
    assert tier_for(None, arch="amd64", gpu="nouveau") == "standard"


def test_a_pc_whose_graphics_driver_did_not_load_is_light() -> None:
    assert tier_for("BOSGAME E5", arch="x86_64", gpu="simpledrm", cpu=RYZEN) == "low"


def test_unknown_hardware_has_no_tier() -> None:
    assert tier_for(None) is None
    assert tier_for("Some Board", arch="riscv64", gpu="foo") is None
    assert tier_for(None, arch="x86_64", gpu=None) is None


def test_is_pc() -> None:
    assert is_pc("x86_64") and is_pc("amd64")
    assert not is_pc("aarch64") and not is_pc(None)


def test_short_model() -> None:
    assert short_model("Raspberry Pi 3 Model B Rev 1.2") == "Raspberry Pi 3B"
    assert short_model("Raspberry Pi 5 Model B Rev 1.0") == "Raspberry Pi 5"
    assert short_model("BOSGAME E5") == "BOSGAME E5"


def test_the_support_sentence_for_a_mini_pc() -> None:
    from homeframe.provision.updates import Hardware, support

    found = support(Hardware(model="BOSGAME E5", arch="x86_64", gpu="amdgpu", cpu=RYZEN,
                             memory_mb=7600, os_codename="trixie"))
    full = "BOSGAME E5: works in the full tier (everything, with every effect)."
    assert found == {"tier": "high", "supported": True, "sentence": full}
    soft = support(Hardware(model="BOSGAME E5", arch="x86_64", gpu="simpledrm"))
    assert soft["tier"] == "low" and "graphics firmware" in soft["sentence"]
    old = support(Hardware(arch="i686"))
    assert old["supported"] is False and "32-bit PCs" in old["sentence"]


def test_an_agent_report_is_tiered_from_its_dict() -> None:
    from homeframe.provision.updates import hardware_tier

    assert hardware_tier({"model": "BOSGAME E5", "arch": "x86_64", "gpu": "amdgpu",
                          "extra": "ignored"}) == "high"
    assert hardware_tier({"model": "Raspberry Pi 3 Model B Rev 1.2"}) == "low"
    assert hardware_tier(None) is None


# --- the top tier is earned from measured facts (#234) -----------------------

MEASURED = {
    "cpu_cores": 8,
    "gpu_compositing": "enabled",
    "video_decode": "enabled",
    "video_decode_profiles": ["h264", "hevc", "vp9"],
}


def _pc(**changes) -> str | None:
    facts = {"arch": "x86_64", "gpu": "amdgpu", "cpu": RYZEN, "memory_mb": 15400, **MEASURED}
    facts.update(changes)
    return tier_for("BOSGAME E5", **facts)


def test_a_capable_pc_that_measured_hardware_video_is_the_top_tier() -> None:
    assert _pc() == "max"
    assert _pc(gpu="i915", cpu="Intel(R) N100", cpu_cores=4, memory_mb=7600) == "max"


@pytest.mark.parametrize(
    "short",
    [
        {"cpu_cores": None},
        {"cpu_cores": 2},
        {"memory_mb": 3800},
        {"gpu_compositing": "disabled_software"},
        {"gpu_compositing": None},
        {"video_decode": "disabled_software"},
        {"video_decode": None},
        # The status says on, and the decoder offered nothing: VA-API is missing.
        {"video_decode_profiles": []},
        {"video_decode_profiles": ["vp9"]},
        {"video_decode_profiles": None},
    ],
)
def test_any_fact_missing_or_short_is_the_full_tier(short: dict) -> None:
    assert _pc(**short) == "high"


def test_being_a_pc_is_not_enough() -> None:
    # What an agent older than 0.6.5 reports: nothing measured.
    assert tier_for("BOSGAME E5", arch="x86_64", gpu="amdgpu", cpu=RYZEN, memory_mb=15400) == "high"


def test_a_slow_cpu_is_never_the_top_tier() -> None:
    assert _pc(cpu="Intel(R) Celeron(R) J4125 CPU @ 2.00GHz") == "standard"


def test_a_pi_is_never_the_top_tier_whatever_it_reports() -> None:
    assert (
        tier_for("Raspberry Pi 5 Model B Rev 1.0", arch="aarch64", gpu="v3d,vc4",
                 memory_mb=16000, **MEASURED)
        == "high"
    )


def test_the_shortfall_says_the_first_thing_missing() -> None:
    from homeframe.provision.hardware import max_tier_shortfall

    base = {"arch": "x86_64", "gpu": "amdgpu", "cpu": RYZEN, "memory_mb": 15400, **MEASURED}
    assert max_tier_shortfall(**base) is None
    assert max_tier_shortfall(**{**base, "arch": "aarch64"}) == "not-a-pc"
    assert max_tier_shortfall(**{**base, "gpu": "simpledrm"}) == "graphics-driver"
    assert max_tier_shortfall(**{**base, "cpu_cores": 2}) == "few-cores"
    assert max_tier_shortfall(**{**base, "memory_mb": 3800}) == "low-memory"
    assert max_tier_shortfall(**{**base, "video_decode_profiles": []}) == "no-video-decode"
    assert (
        max_tier_shortfall(arch="x86_64", gpu="amdgpu", cpu=RYZEN, memory_mb=15400)
        == "not-measured"
    )
