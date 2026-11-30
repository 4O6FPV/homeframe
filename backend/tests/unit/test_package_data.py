"""Every data file the server reads from its own package ships in the wheel.

The image installs the backend with `pip install .`, which copies only Python
files and what `[tool.setuptools.package-data]` names. A data folder added
without an entry works in tests (they run from the source tree) and is missing
from every image: the themes' catalog was (2026-11-30).
"""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PACKAGE = BACKEND / "homeframe"
# Built frontend output: the Dockerfile copies it into /app/web separately.
NOT_PACKAGE_DATA = ("web/",)


def test_every_data_file_in_the_package_is_package_data() -> None:
    config = tomllib.loads((BACKEND / "pyproject.toml").read_text())
    patterns = config["tool"]["setuptools"]["package-data"]
    missing = []
    for path in sorted(PACKAGE.rglob("*")):
        if not path.is_file() or path.suffix in (".py", ".pyc") or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(PACKAGE).as_posix()
        if rel.startswith(NOT_PACKAGE_DATA):
            continue
        covered = False
        for package, globs in patterns.items():
            sub = package.removeprefix("homeframe").lstrip(".").replace(".", "/")
            for glob in globs:
                if fnmatch.fnmatch(rel, f"{sub}/{glob}" if sub else glob):
                    covered = True
        if not covered:
            missing.append(rel)
    assert missing == [], f"add these to package-data in backend/pyproject.toml: {missing}"
