"""A deploy has to reach the wall.

Reported as "make sure when we make changes in the backend they apply to the
front end". The live-reload push added earlier fires on publish, on rollback, on
a profile save and on an ignore-list change — none of which happens when a new
bundle is deployed. So a fix could be live on the server and absent from every
panel for hours, until somebody published a dashboard or power-cycled a screen.

`build_id` is a digest of the served `index.html`. Vite emits hash-named assets,
so its references change exactly when the bundle does. The panel compares the
value across reconnects and reloads itself when it moves.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from homeframe.api.runtime import build_id
from homeframe.core.settings import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Overrides conftest's, which leaves `runtime_dir` at its default — the
    *package* tree. These tests write and, in the missing-bundle case, delete
    `index.html`, and with the default they were doing it to the real built
    bundle: every suite run quietly destroyed `homeframe/web/runtime/index.html`,
    which is the "bundle can go away during a run" mystery test_runtime_serving
    documents. The subject under test is the digest, not the deploy."""
    return Settings(data_dir=tmp_path, runtime_dir=tmp_path / "runtime")


def test_the_build_id_is_stable_for_one_bundle(settings: Settings) -> None:
    """Stable, or every reconnect would look like a new deploy and the panel
    would reload itself forever."""
    index = settings.resolved_runtime_dir / "index.html"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("<html><script src='/assets/app.abc123.js'></script></html>")

    assert build_id(settings) == build_id(settings)
    assert build_id(settings) != ""


def test_the_build_id_moves_when_the_bundle_does(settings: Settings) -> None:
    index = settings.resolved_runtime_dir / "index.html"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("<html><script src='/assets/app.abc123.js'></script></html>")
    before = build_id(settings)

    # What a rebuild actually changes: the hashed asset name.
    index.write_text("<html><script src='/assets/app.def456.js'></script></html>")

    assert build_id(settings) != before


def test_a_missing_bundle_disables_the_check_rather_than_looping(
    settings: Settings,
) -> None:
    """An empty id must read as "do not compare" on the panel. Returning
    something that varied per call would put a panel into a reload loop, which is
    a far worse failure than not noticing a deploy."""
    index = settings.resolved_runtime_dir / "index.html"
    if index.exists():
        index.unlink()

    assert build_id(settings) == ""
