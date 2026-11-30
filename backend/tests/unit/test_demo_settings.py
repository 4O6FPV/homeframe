"""The read-only demo guard is wired in only when asked for (core/demo.py)."""

from __future__ import annotations

from homeframe.app import create_app
from homeframe.core.demo import DemoReadOnlyMiddleware
from homeframe.core.settings import Settings


def _has_guard(app) -> bool:
    return any(m.cls is DemoReadOnlyMiddleware for m in app.user_middleware)


def test_off_by_default(tmp_path):
    assert not _has_guard(create_app(Settings(data_dir=tmp_path)))


def test_on_with_demo_readonly(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, demo_readonly=True, demo_seed_key="k"))
    assert _has_guard(app)
