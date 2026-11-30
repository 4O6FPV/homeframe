"""The pages served before any bundle ship inside the installed package.

The image installs `homeframe` with pip, which copies only Python files unless
told otherwise — staging's first build of homeframe/pages died at start with
"Directory .../pages does not exist" (2026-10-30).
"""

import tomllib
from pathlib import Path

from homeframe.api.pages import PAGES_DIR


def test_every_page_file_is_package_data() -> None:
    pyproject = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    globs = pyproject["tool"]["setuptools"]["package-data"]["homeframe"]
    shipped = {path for pattern in globs for path in (PAGES_DIR.parent).glob(pattern)}
    assert sorted(PAGES_DIR.iterdir()) == sorted(shipped)
