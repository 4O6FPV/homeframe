"""The demo image (deploy/Dockerfile, target `demo`) runs the repo's mock Home
Assistant from backend/tests/doubles. Every double it imports must be both let
through .dockerignore and copied by the Dockerfile, or the image builds and then
exits at start (mock_house.py, 2026-12-01)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOUBLES = ROOT / "backend" / "tests" / "doubles"


def _needed() -> set[str]:
    """mock_ha.py and every tests.doubles module it pulls in, transitively."""
    seen: set[str] = set()
    todo = ["mock_ha"]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        text = (DOUBLES / f"{name}.py").read_text()
        todo += re.findall(r"^\s*from tests\.doubles\.(\w+) import", text, re.M)
        todo += re.findall(r"^\s*import tests\.doubles\.(\w+)", text, re.M)
    return {f"backend/tests/doubles/{n}.py" for n in seen} | {"backend/tests/doubles/__init__.py"}


def test_demo_image_has_every_double_it_imports() -> None:
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    dockerfile = (ROOT / "deploy" / "Dockerfile").read_text()
    for path in sorted(_needed()):
        assert f"!{path}" in ignore, f".dockerignore keeps {path} out of the demo image"
        assert path in dockerfile, f"deploy/Dockerfile's demo stage does not copy {path}"
