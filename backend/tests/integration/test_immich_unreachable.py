"""Immich configured but not answering: pictures degrade, nothing 500s (pictures/library.py)."""

from __future__ import annotations

import pytest

from homeframe.pictures import library
from homeframe.tv import pictures as tv_pictures

# Nothing listens on the discard port: a connection refused, at once.
DOWN = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    (tmp_path / "bundled" / "lake.jpg").write_bytes(b"not decoded here")


def _immich_album(app) -> str:
    app.state.ctx.immich_config.save(DOWN, api_key="k")
    return tv_pictures.new_album("Family", "immich", "abc")


def test_an_immich_only_rotation_falls_back_to_the_bundled_pictures(admin_client, app):
    album = _immich_album(app)
    r = admin_client.get("/api/wallpapers", params={"albums": album})
    assert r.status_code == 200
    assert r.json()["photos"] == ["b/lake.jpg"]
    status = app.state.ctx.status.get("immich")
    assert status.state == "degraded" and "not answering" in status.message
    assert status.help == "immich"


def test_an_immich_picture_that_cannot_be_fetched_is_a_404_not_a_500(admin_client, app):
    _immich_album(app)
    assert admin_client.get("/api/wallpapers/img/i/some-asset").status_code == 404


def test_the_albums_list_is_empty_and_health_names_immich(admin_client, app):
    _immich_album(app)
    assert admin_client.get("/api/tv-hub/immich/albums").json() == []
    assert "immich" in admin_client.get("/healthz").json()["degraded"]
    deps = admin_client.get("/api/status/dependencies").json()["dependencies"]
    assert [d["key"] for d in deps if d["state"] == "degraded"] == ["immich"]


def test_the_manifest_answers_while_immich_is_down(admin_client, app):
    album = _immich_album(app)
    from homeframe.models.screensaver import Screensaver
    from homeframe.storage.screensavers import DEFAULT_SCREENSAVER

    app.state.ctx.screensavers.put(Screensaver(id=DEFAULT_SCREENSAVER, name="Default",
                                               albums=[album]))
    r = admin_client.get("/api/photos/manifest")
    assert r.status_code == 200
    assert app.state.ctx.status.get("immich").state == "degraded"


async def test_immich_answering_again_clears_the_status(app, monkeypatch):
    board = app.state.ctx.status
    library.status_board = board
    library.note_probe(board, {"ok": False, "error": "Could not reach Immich (ConnectError)"})
    assert board.get("immich").state == "degraded"
    library.note_probe(board, {"ok": True})
    assert board.get("immich").state == "ok"
