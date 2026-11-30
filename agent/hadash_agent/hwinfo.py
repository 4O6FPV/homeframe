"""What this machine is: a Raspberry Pi or a mini PC, its CPU and its GPU.

For the support table and the tier, nothing that names a person or a house.
Every reader takes a `root` so the tests can hand it a fixture tree.

- A Raspberry Pi names itself in the device tree (`/proc/device-tree/model`).
- A PC names itself in DMI (`/sys/class/dmi/id`). Cheap boards fill those
  fields with their BIOS vendor's placeholders ("To Be Filled By O.E.M.",
  "Default string"), so a placeholder is skipped, and the board's own fields
  are the second choice.
- The GPU is the kernel's DRM driver for each card (`amdgpu`, `i915`, `xe`,
  `v3d`, `vc4`, ...): what the kiosk actually draws through. `simpledrm` alone
  means the real driver did not load (usually missing firmware).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_PLACEHOLDERS = re.compile(
    r"^(|to be filled by o\.?e\.?m\.?|default string|system (manufacturer|product name|"
    r"version)|o\.?e\.?m\.?|not applicable|none|n/a|unknown|type1productconfigid|"
    r"invalid|123456789|x\.x|0)$",
    re.IGNORECASE,
)


def _read(root: Path, rel: str) -> str:
    try:
        return (root / rel).read_text(errors="replace").replace("\x00", "").strip()
    except OSError:
        return ""


def _real(value: str) -> str:
    return "" if _PLACEHOLDERS.match(value.strip()) else value.strip()


def _join(vendor: str, product: str) -> str:
    if vendor and product.lower().startswith(vendor.lower()):
        return product
    return " ".join(part for part in (vendor, product) if part)


def model(root: Path = Path("/")) -> str | None:
    found = _read(root, "proc/device-tree/model")
    if found:
        return found[:96]
    dmi = "sys/class/dmi/id/"
    product = _real(_read(root, dmi + "product_name"))
    if product:
        return _join(_real(_read(root, dmi + "sys_vendor")), product)[:96]
    board = _real(_read(root, dmi + "board_name"))
    if board:
        return _join(_real(_read(root, dmi + "board_vendor")), board)[:96]
    return None


def cpu(root: Path = Path("/")) -> str | None:
    for line in _read(root, "proc/cpuinfo").splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "model name" and value.strip():
            return " ".join(value.split())[:96]
    return None


def gpu(root: Path = Path("/")) -> str | None:
    drm = root / "sys/class/drm"
    try:
        cards = [entry for entry in drm.iterdir() if re.fullmatch(r"card\d+", entry.name)]
    except OSError:
        return None
    drivers: set[str] = set()
    for card in cards:
        try:
            drivers.add(os.path.basename(os.readlink(card / "device" / "driver")))
        except OSError:
            continue
    return ",".join(sorted(drivers))[:64] or None
