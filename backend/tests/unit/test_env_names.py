"""HOMEFRAME_* is the name; HADASH_* (the project's old name) still works.

Every installed server's compose file sets HADASH_* variables, so the rename
must not break one on upgrade — and when both are set, the new name wins.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from homeframe.core.env import getenv
from homeframe.core.settings import Settings
from homeframe.tv import store


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path) -> None:
    # Neither prefix leaks in from the runner, and no stray .env is read.
    monkeypatch.chdir(tmp_path)
    for prefix in ("HOMEFRAME_", "HADASH_"):
        for name in ("PORT", "DATA_DIR", "LOG_LEVEL", "TV_DATA", "TRUSTED_LOCAL_CIDRS"):
            monkeypatch.delenv(prefix + name, raising=False)


def test_settings_read_the_new_name(monkeypatch) -> None:
    monkeypatch.setenv("HOMEFRAME_PORT", "18080")
    monkeypatch.setenv("HOMEFRAME_DATA_DIR", "/srv/homeframe")

    settings = Settings()

    assert settings.port == 18080
    assert settings.data_dir == Path("/srv/homeframe")


def test_settings_still_read_the_old_name(monkeypatch) -> None:
    monkeypatch.setenv("HADASH_PORT", "18081")
    monkeypatch.setenv("HADASH_TRUSTED_LOCAL_CIDRS", "192.0.2.0/24")

    settings = Settings()

    assert settings.port == 18081
    assert settings.trusted_local_cidrs == "192.0.2.0/24"


def test_the_new_name_wins_when_both_are_set(monkeypatch) -> None:
    monkeypatch.setenv("HADASH_PORT", "1111")
    monkeypatch.setenv("HOMEFRAME_PORT", "2222")
    monkeypatch.setenv("HADASH_LOG_LEVEL", "debug")
    monkeypatch.setenv("HOMEFRAME_LOG_LEVEL", "warning")

    settings = Settings()

    assert settings.port == 2222
    assert settings.log_level == "warning"


def test_the_old_name_in_a_dotenv_file_is_read_and_loses_to_the_new(tmp_path) -> None:
    (tmp_path / ".env").write_text(
        "HADASH_PORT=3333\nHADASH_LOG_LEVEL=error\nHOMEFRAME_LOG_LEVEL=info\n"
    )

    settings = Settings()

    assert settings.port == 3333
    assert settings.log_level == "info"


def test_direct_reads_follow_the_same_rule(monkeypatch, tmp_path) -> None:
    assert getenv("TV_DATA") is None
    assert getenv("TV_DATA", "fallback") == "fallback"

    monkeypatch.setenv("HADASH_TV_DATA", str(tmp_path / "old"))
    assert getenv("TV_DATA") == str(tmp_path / "old")

    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "new"))
    assert getenv("TV_DATA") == str(tmp_path / "new")


def test_the_tv_store_honours_both_names(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(store, "_configured", None, raising=False)
    monkeypatch.setenv("HADASH_DATA_DIR", str(tmp_path / "legacy"))
    assert store.data_dir() == str(tmp_path / "legacy" / "tv")

    monkeypatch.setenv("HOMEFRAME_DATA_DIR", str(tmp_path / "current"))
    assert store.data_dir() == str(tmp_path / "current" / "tv")
