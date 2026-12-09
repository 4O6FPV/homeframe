"""Which tier a screen's hardware gets: one table for the SSH probe and for
what an agent reports about itself (provision/updates.py, api/agent.py).

- A Raspberry Pi is tiered by its model (`/proc/device-tree/model`), matched
  longest first so "Pi 4" cannot shadow "Pi 400".
- A mini PC (x86-64) is tiered by its graphics: the kernel's DRM driver for
  the GPU the kiosk draws through. A modern AMD (`amdgpu`, Mesa's radeonsi) or
  Intel (`i915`, `xe`) integrated GPU is the full tier: it out-draws a Pi 5 by
  a wide margin. Atom-class CPUs and boards with under 3 GB are standard.
  `simpledrm` (or `efifb`) alone means the real driver never loaded, usually
  for want of firmware: the screen draws in software, so the light tier.
- The top tier (`max`) is earned, never assumed: a full-tier PC whose agent
  measured at least 4 logical processors and 7 GB of memory, and whose kiosk
  browser reports GPU compositing on and hardware video decoding on with an
  H.264 decoder actually offered (agent gpuaccel.py). Any fact missing or
  short is the full tier, so an older agent, a PC without its VA-API driver,
  and every Raspberry Pi stay where they were.

Unknown hardware returns None; callers use the middle rung, never the top.
"""

from __future__ import annotations

import re

from homeframe.models.panel import PC_ARCHES

PI_MODELS: tuple[tuple[str, str], ...] = (
    ("Raspberry Pi 5", "high"),
    ("Raspberry Pi 400", "standard"),
    ("Raspberry Pi 4", "standard"),
    ("Raspberry Pi 3", "low"),
    ("Raspberry Pi Zero 2", "low"),
    ("Raspberry Pi Zero", "low"),
    ("Raspberry Pi 2", "low"),
    # A Compute Module is the board of the same number on a carrier: a CM4
    # behind a picture mount is a Pi 4, not "unknown hardware".
    ("Raspberry Pi Compute Module 5", "high"),
    ("Raspberry Pi Compute Module 4", "standard"),
    ("Raspberry Pi Compute Module 3", "low"),
)

_PC_ARCHES = PC_ARCHES
_FULL_GPUS = frozenset({"amdgpu", "i915", "xe"})
_OLDER_GPUS = frozenset({"radeon", "nouveau", "gma500"})
_NO_DRIVER = frozenset({"simpledrm", "efifb", "vesafb", "bochs-drm", "cirrus"})
#: CPUs too slow for every effect even with a working iGPU: Atom, and the
#: Celeron/Pentium N3xxx/N4xxx/J1xxx-J4xxx families (Goldmont and older).
_SLOW_CPU = re.compile(r"\bAtom\b|\b(Celeron|Pentium)\b.*\b[NJ][1-4]\d{3}\b", re.IGNORECASE)
_LOW_MEMORY_MB = 3000
#: The top tier's floor. 4 logical processors and 8 GB as sold (the kernel
#: reports a little under: firmware and the integrated GPU take their share).
_MAX_CPU_CORES = 4
_MAX_MEMORY_MB = 7000


def is_pc(arch: str | None) -> bool:
    return (arch or "").lower() in _PC_ARCHES


def _drivers(gpu: str | None) -> set[str]:
    return {part.strip() for part in (gpu or "").split(",") if part.strip()}


def tier_for(
    model: str | None,
    *,
    arch: str | None = None,
    gpu: str | None = None,
    cpu: str | None = None,
    memory_mb: int | None = None,
    cpu_cores: int | None = None,
    gpu_compositing: str | None = None,
    video_decode: str | None = None,
    video_decode_profiles: list[str] | None = None,
) -> str | None:
    for needle, tier in PI_MODELS:
        if model and needle in model:
            return tier
    if not is_pc(arch):
        return None
    drivers = _drivers(gpu)
    if drivers & _FULL_GPUS:
        slow = bool(cpu and _SLOW_CPU.search(cpu))
        small = bool(memory_mb and memory_mb < _LOW_MEMORY_MB)
        if slow or small:
            return "standard"
        earned = (
            (cpu_cores or 0) >= _MAX_CPU_CORES
            and (memory_mb or 0) >= _MAX_MEMORY_MB
            and gpu_compositing == "enabled"
            and video_decode == "enabled"
            and "h264" in (video_decode_profiles or [])
        )
        return "max" if earned else "high"
    if drivers & _OLDER_GPUS:
        return "standard"
    if drivers and drivers <= _NO_DRIVER:
        return "low"
    return None


def max_tier_shortfall(
    *,
    arch: str | None,
    gpu: str | None,
    cpu: str | None = None,
    memory_mb: int | None = None,
    cpu_cores: int | None = None,
    gpu_compositing: str | None = None,
    video_decode: str | None = None,
    video_decode_profiles: list[str] | None = None,
) -> str | None:
    """Why this hardware is not the top tier, as one plain reason code, or
    None when it is (or when nothing is known about it at all).

    The admin says it next to "Watch on this screen" when that is not offered.
    """
    if not is_pc(arch):
        return "not-a-pc"
    if not (_drivers(gpu) & _FULL_GPUS):
        return "graphics-driver"
    if cpu and _SLOW_CPU.search(cpu):
        return "slow-cpu"
    if cpu_cores is None and gpu_compositing is None and video_decode is None:
        return "not-measured"
    if (cpu_cores or 0) < _MAX_CPU_CORES:
        return "few-cores"
    if (memory_mb or 0) < _MAX_MEMORY_MB:
        return "low-memory"
    if gpu_compositing != "enabled":
        return "no-gpu-compositing"
    if video_decode != "enabled" or "h264" not in (video_decode_profiles or []):
        return "no-video-decode"
    return None


def no_graphics_driver(arch: str | None, gpu: str | None) -> bool:
    """A PC drawing in software: its GPU's driver (or firmware) is missing."""
    drivers = _drivers(gpu)
    return is_pc(arch) and bool(drivers) and drivers <= _NO_DRIVER


_PLACEHOLDERS = re.compile(
    r"^(|to be filled by o\.?e\.?m\.?|default string|system (manufacturer|product name|"
    r"version)|o\.?e\.?m\.?|not applicable|none|n/a|unknown|type1productconfigid|"
    r"invalid|123456789|x\.x|0)$",
    re.IGNORECASE,
)


def _real(value: str | None) -> str:
    value = (value or "").strip()
    return "" if _PLACEHOLDERS.match(value) else value


def _join(vendor: str, product: str) -> str:
    if vendor and product.lower().startswith(vendor.lower()):
        return product
    return " ".join(part for part in (vendor, product) if part)


def model_from_dmi(fields: dict[str, str]) -> str:
    """A PC's name from its DMI fields, skipping BIOS placeholders (the same
    rule as the agent's hwinfo.model)."""
    product = _real(fields.get("product_name"))
    if product:
        return _join(_real(fields.get("sys_vendor")), product)[:96]
    board = _real(fields.get("board_name"))
    if board:
        return _join(_real(fields.get("board_vendor")), board)[:96]
    return ""


def short_model(model: str | None) -> str:
    """ "Raspberry Pi 3 Model B Rev 1.2" → "Raspberry Pi 3B"; a Pi 4 or 5 is
    just "Raspberry Pi 5" (there is only the B). Anything else as it is."""
    text = (model or "").split(" Rev ")[0].strip()
    match = re.match(r"^(Raspberry Pi \d+)\s+Model\s+B$", text)
    if match and match.group(1)[-1] in "45":
        return match.group(1)
    return re.sub(r"\s+Model\s+([A-Z]\+?)", r"\1", text)
