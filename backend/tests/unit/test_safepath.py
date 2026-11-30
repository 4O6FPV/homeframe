"""A name from a request becomes a file only inside the folder meant for it."""

from __future__ import annotations

import os

import pytest

from homeframe.core.safepath import PathEscape, inside


def test_a_plain_name_is_joined_and_normalised(tmp_path) -> None:
    assert inside(tmp_path, "a.webp") == str(tmp_path / "a.webp")
    assert inside(str(tmp_path) + "/", "x", "..", "b.png") == str(tmp_path / "b.png")


@pytest.mark.parametrize(
    "name", ["..", "../secrets.json", "a/../../etc/passwd", "/etc/passwd", ".", ""]
)
def test_a_name_that_leaves_the_folder_is_refused(tmp_path, name) -> None:
    with pytest.raises(PathEscape):
        inside(tmp_path, name)


def test_a_sibling_folder_sharing_the_prefix_is_outside(tmp_path) -> None:
    base = tmp_path / "images"
    with pytest.raises(PathEscape):
        inside(base, "../images-old/a.webp")


def test_symlinks_inside_are_kept(tmp_path) -> None:
    # A bundled folder may link to the house's own photo share: not resolved.
    (tmp_path / "share").mkdir()
    os.symlink(tmp_path / "share", tmp_path / "bundled-link")
    assert inside(tmp_path, "bundled-link") == str(tmp_path / "bundled-link")


def test_picture_files_stay_in_their_folders(tmp_path, monkeypatch) -> None:
    from homeframe.pictures import library
    from homeframe.tv import icons

    monkeypatch.setattr(library, "img_dir", lambda: str(tmp_path / "images"))
    monkeypatch.setattr(library, "bundled_source", lambda: str(tmp_path / "bundled"))
    monkeypatch.setattr(icons, "icon_dir", lambda: str(tmp_path / "icons"))
    assert library.image_path_sync("u", "abc", "hd") == str(tmp_path / "images" / "abc-hd.webp")
    # basename() leaves ".." as it is; the folder check is what refuses it.
    assert library.image_path_sync("b", "..", "hd") is None
    assert library.image_path_sync("b", ".", "hd") is None
    assert icons.icon_path("com.example.app") == str(tmp_path / "icons" / "com.example.app.png")
    monkeypatch.setattr(library.db, "x", lambda *args: None)
    library.delete_image("../../x")  # nothing outside is touched, nothing raised
