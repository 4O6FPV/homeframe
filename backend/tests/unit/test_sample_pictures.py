"""The built-in album on a new install: the shipped sample scenes, until the
house puts its own pictures in the bundled folder."""

from __future__ import annotations

import os
from pathlib import Path

from homeframe.pictures import library


def test_a_new_install_shows_the_sample_scenes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))  # not even created yet
    names = library.bundled()
    assert len(names) >= 8 and all(n.endswith(".jpg") for n in names)
    path = library.image_path_sync("b", names[0], "hd")
    assert path is not None and os.path.isfile(path)
    assert os.path.dirname(path) == library.SAMPLES_DIR


def test_the_house_s_own_pictures_replace_the_samples(tmp_path: Path, monkeypatch) -> None:
    own = tmp_path / "bundled"
    own.mkdir()
    (own / "garden.webp").write_bytes(b"RIFF")
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(own))
    assert library.bundled() == ["garden.webp"]
    assert library.image_path_sync("b", "garden.webp", "hd") == str(own / "garden.webp")
    # A ref cannot climb out of the folder.
    assert library.image_path_sync("b", "../../etc/passwd", "hd") == str(own / "passwd")
