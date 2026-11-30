"""The panels' pictures are the TVs' albums (Phase 5, the window design)."""

from __future__ import annotations

import io
import time

import pytest
from PIL import Image

from homeframe.pictures import library as images
from homeframe.tv import store as tv_store
from tests.conftest import without_session


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    (tmp_path / "bundled" / "dusk.webp").write_bytes(b"RIFF")
    return tmp_path / "tv"


def _album_with_one_photo() -> tuple[str, str]:
    tv_store.x(
        "insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
        "trips",
        "Trips",
        "upload",
        "",
        time.time(),
    )
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1350), (20, 40, 60)).save(buf, "PNG")
    saved = images.save_upload("trips", buf.getvalue())
    return "trips", saved["id"]


def test_a_board_lists_the_tvs_album_and_the_bundled_set(admin_client) -> None:
    album, photo = _album_with_one_photo()
    r = admin_client.get(f"/api/wallpapers?albums={album},bundled")
    assert r.status_code == 200
    assert r.json()["photos"] == [f"u/{photo}", "b/dusk.webp"]


def test_the_photo_is_served_to_a_viewer_and_no_one_else(admin_client) -> None:
    _album, photo = _album_with_one_photo()
    r = admin_client.get(f"/api/wallpapers/img/u/{photo}?size=hd")
    assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).width == 1920
    with without_session(admin_client) as anonymous:
        assert anonymous.get(f"/api/wallpapers/img/u/{photo}").status_code == 401
        assert anonymous.get("/api/wallpapers?albums=trips").status_code == 401


def test_a_small_screen_gets_a_1280_px_rendition_made_once(admin_client) -> None:
    """The desk (1280x720, software compositing) decoded and scaled the 1920 px
    photo at every wake; "sd" is the same picture at the screen's width."""
    _album, photo = _album_with_one_photo()
    r = admin_client.get(f"/api/wallpapers/img/u/{photo}?size=sd")
    assert r.status_code == 200
    first = Image.open(io.BytesIO(r.content))
    assert first.size == (1280, 720)
    again = admin_client.get(f"/api/wallpapers/img/u/{photo}?size=sd")
    assert again.content == r.content
    # A bundled picture PIL cannot read still serves, as it is.
    assert admin_client.get("/api/wallpapers/img/b/dusk.webp?size=sd").content == b"RIFF"


def test_album_ids_and_refs_are_checked(admin_client) -> None:
    assert admin_client.get("/api/wallpapers?albums=../etc").status_code == 422
    assert admin_client.get("/api/wallpapers/img/u/..%2Fsecret").status_code == 404
    assert admin_client.get("/api/wallpapers/img/x/abc").status_code == 404
