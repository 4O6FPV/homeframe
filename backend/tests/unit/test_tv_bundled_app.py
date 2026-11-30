"""The release image's TV app becomes installable without an upload (tv/bundled_app.py)."""

import os

from homeframe.tv import bundled_app, deploy


def test_bundled_apks_are_copied_once_keeping_their_build_time(tmp_path, monkeypatch) -> None:
    bundled, store = tmp_path / "bundled", tmp_path / "store"
    bundled.mkdir()
    apk = bundled / "homeframe-tv-0.9.25.apk"
    apk.write_bytes(b"apk")
    os.utime(apk, (1_700_000_000, 1_700_000_000))
    (bundled / "README.md").write_text("not an apk")
    monkeypatch.setattr(deploy, "apk_dir", lambda: str(store))

    assert bundled_app.seed(str(bundled)) == ["homeframe-tv-0.9.25.apk"]
    assert os.path.getmtime(store / "homeframe-tv-0.9.25.apk") == 1_700_000_000
    assert bundled_app.seed(str(bundled)) == [], "already there: left alone"


def test_no_bundled_folder_is_fine(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(deploy, "apk_dir", lambda: str(tmp_path / "store"))

    assert bundled_app.seed(str(tmp_path / "missing")) == []
