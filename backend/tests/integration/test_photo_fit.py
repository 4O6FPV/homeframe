"""Photos that fit the screen (#83): each photo's shape in the manifest, "Fit to
this screen" on a Frame and a screensaver, and the admin's "Best for this
screen" suggestions with their one-tap "Add to an album".

Immich is a stand-in here (httpx.MockTransport): nothing reaches a real one.
"""

from __future__ import annotations

import io
import json
import time

import httpx
import pytest
from PIL import Image

from homeframe.core import frames
from homeframe.pictures import library, shape
from homeframe.tv import store as db
from tests.conftest import without_session

PORTRAITS = {"p1": (3024, 4032), "p2": (2160, 3840), "p3": (1512, 2688)}
LANDSCAPES = {"l1": (4032, 3024), "l2": (1920, 1080)}


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    shape._loaded_from = None
    frames._paused.clear()
    frames._said_sizes.clear()


def _album(album_id="trips", kind="upload", immich_album_id="", photos=None):
    db.x("insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
         album_id, album_id.title(), kind, immich_album_id, time.time())
    for n, (image_id, (w, h)) in enumerate((photos or {}).items()):
        db.x("insert into images (id, album_id, filename, width, height, created) "
             "values (?,?,?,?,?,?)", image_id, album_id, image_id, w, h, 1_700_000_000 + n)


def _frame(admin_client, app, panel_id="hall", **settings):
    app.state.ctx.panels.create(panel_id, panel_id.title())
    made = admin_client.put(f"/api/panels/{panel_id}/frame", json=settings)
    assert made.status_code == 200, made.text


def _manifest(admin_client, app, panel_id="hall", query="?w=1080&h=1920"):
    _, token = app.state.ctx.panels.rotate_token(panel_id)
    with without_session(admin_client) as wall:
        answer = wall.get(f"/api/photos/manifest{query}", headers={"X-Panel-Token": token})
    assert answer.status_code == 200, answer.text
    return answer.json()["photos"]


def test_a_new_frame_prefers_photos_that_fit(admin_client, app):
    app.state.ctx.panels.create("hall", "Hall")
    defaults = admin_client.get("/api/panels/hall/frame").json()["defaults"]
    assert defaults["fit_to_screen"] == "prefer"
    # Made from the admin's button (it saves the defaults) or with nothing said.
    assert frames.make(app.state.ctx, "hall").frame.fit_to_screen == "prefer"
    # A Frame saved before the setting existed keeps showing every photo.
    saved = admin_client.put("/api/panels/hall/frame", json={}).json()
    assert saved["frame"]["fit_to_screen"] == "all"


def test_every_photo_carries_its_shape(admin_client, app):
    _album(photos={**PORTRAITS, **LANDSCAPES})
    _frame(admin_client, app, albums=["trips"])
    photos = _manifest(admin_client, app)
    assert {p["id"]: p["aspect"] for p in photos} == {
        "u_p1": 0.75, "u_p2": 0.562, "u_p3": 0.562, "u_l1": 1.333, "u_l2": 1.778}


def test_a_portrait_frame_on_only_shows_portraits(admin_client, app):
    _album(photos={**PORTRAITS, **LANDSCAPES})
    _frame(admin_client, app, albums=["trips"], fit_to_screen="only")
    assert sorted(p["id"] for p in _manifest(admin_client, app)) == ["u_p1", "u_p2", "u_p3"]
    # The same Frame told it is a landscape screen: two portraits side by side
    # fit there, and so do the landscapes.
    wide = _manifest(admin_client, app, query="?w=1920&h=1080")
    assert sorted(p["id"] for p in wide) == ["u_l1", "u_l2", "u_p1", "u_p2", "u_p3"]


def test_without_its_size_the_screen_is_judged_by_what_it_reported(admin_client, app):
    _album(photos={**PORTRAITS, **LANDSCAPES})
    _frame(admin_client, app, albums=["trips"], fit_to_screen="only", pair_portraits=False)
    app.state.ctx.browser_reports["hall"] = {"viewport": {"w": 540, "h": 960, "dpr": 2}}
    assert sorted(p["id"] for p in _manifest(admin_client, app, query="")) == [
        "u_p1", "u_p2", "u_p3"]
    # Nothing reported: a landscape wall is assumed.
    app.state.ctx.browser_reports.clear()
    frames._said_sizes.clear()
    assert sorted(p["id"] for p in _manifest(admin_client, app, query="")) == ["u_l1", "u_l2"]


def test_prefer_shows_the_rest_only_when_nothing_fits(admin_client, app):
    _album(photos=LANDSCAPES)
    _frame(admin_client, app, albums=["trips"], fit_to_screen="prefer")
    assert len(_manifest(admin_client, app)) == 2


def test_a_screensaver_fits_the_walls_resting_on_it(admin_client, app):
    _album(photos={**PORTRAITS, **LANDSCAPES})
    profile = admin_client.get("/api/screensavers").json()["screensavers"][0]
    body = {k: v for k, v in profile.items() if k not in ("id", "used_by", "schema_version")}
    saved = admin_client.put(f"/api/screensavers/{profile['id']}",
                             json={**body, "albums": ["trips"], "fit_to_screen": "only"})
    assert saved.status_code == 200 and saved.json()["fit_to_screen"] == "only"
    app.state.ctx.panels.create("bedside", "Bedside")
    resting = _manifest(admin_client, app, "bedside")
    assert sorted(p["id"] for p in resting) == ["u_p1", "u_p2", "u_p3"]


def test_the_admin_judges_by_the_size_the_screen_said(admin_client, app):
    _album(photos=PORTRAITS)
    _frame(admin_client, app, albums=["trips"])
    before = admin_client.get("/api/panels/hall/frame/suggestions").json()
    assert before["screen"]["source"] == "assumed"
    _manifest(admin_client, app)
    said = admin_client.get("/api/panels/hall/frame/suggestions").json()
    assert said["screen"] == {"w": 1080, "h": 1920, "source": "screen"} and said["fitting"] == 3


def test_suggestions_rank_the_photos_that_fit_and_count_them(admin_client, app):
    _album(photos={**PORTRAITS, **LANDSCAPES, "tiny": (450, 800)})
    _frame(admin_client, app, albums=["trips"])
    app.state.ctx.browser_reports["hall"] = {"viewport": {"w": 1080, "h": 1920, "dpr": 1}}
    answer = admin_client.get("/api/panels/hall/frame/suggestions")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["screen"] == {"w": 1080, "h": 1920, "source": "reported"}
    assert (body["fitting"], body["total"]) == (3, 6)
    refs = [p["ref"] for p in body["photos"]]
    # The 9:16 photos first (the sharper of the two first), then 3:4, then the
    # rest: the one too small for the screen, then by how far off their shape is.
    assert refs == ["u/p2", "u/p3", "u/p1", "u/tiny", "u/l1", "u/l2"]
    assert [p["fits"] for p in body["photos"]] == [True, True, True, False, False, False]
    assert body["photos"][0]["url"] == "/api/wallpapers/img/u/p2?size=sd"
    assert all(p["in_rotation"] for p in body["photos"])
    assert body["targets"] == [{"id": "trips", "name": "Trips", "kind": "upload", "shown": True}]
    # Admins only.
    with without_session(admin_client) as anyone:
        assert anyone.get("/api/panels/hall/frame/suggestions").status_code in (401, 403)


# --- the whole Immich library, and adding to an album --------------------------------


class _Immich:
    def url(self) -> str:
        return "http://immich.test"

    def api_key(self) -> str:
        return "key"


def _jpeg(size=(1200, 1600)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def immich(monkeypatch):
    seen: list[tuple[str, str, dict]] = []
    library_assets = [
        {"id": "tall", "isFavorite": True, "localDateTime": "2025-06-01T10:00:00.000Z",
         "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024, "orientation": "6"}},
        {"id": "flat",
         "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024, "orientation": "1"}},
        {"id": "phone", "width": 1170, "height": 2532, "exifInfo": {}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}") if request.method != "GET" else {}
        seen.append((request.method, request.url.path, body))
        if request.url.path == "/api/search/metadata":
            return httpx.Response(200, json={"assets": {"items": library_assets, "nextPage": None}})
        if request.method == "PUT" and request.url.path.startswith("/api/albums/"):
            return httpx.Response(200, json=[{"id": i, "success": True} for i in body["ids"]])
        if request.url.path.endswith("/thumbnail"):
            return httpx.Response(200, content=_jpeg())
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    monkeypatch.setattr(library.httpx, "AsyncClient", client)
    monkeypatch.setattr(library, "immich_config", _Immich())
    monkeypatch.setattr(library, "status_board", None)
    return seen


def test_the_whole_library_is_judged_by_immichs_own_shapes(admin_client, app, immich):
    _album(photos=PORTRAITS)
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["trips"])
    app.state.ctx.browser_reports["hall"] = {"viewport": {"w": 1080, "h": 1920, "dpr": 1}}
    body = admin_client.get("/api/panels/hall/frame/suggestions?scope=library").json()
    search = next(b for m, path, b in immich if path == "/api/search/metadata")
    assert search["withExif"] is True
    assert (body["fitting"], body["total"]) == (2, 3)
    # The phone's tall shot is closest to the screen's shape; the camera's,
    # turned upright by its EXIF, fits too; the level one does not.
    assert [p["ref"] for p in body["photos"]] == ["i/phone", "i/tall", "i/flat"]
    tall = body["photos"][1]
    assert tall["fits"] and tall["fav"] and (tall["w"], tall["h"]) == (3024, 4032)
    assert {t["id"] for t in body["targets"]} == {"trips", "shared"}
    # Kept with the picture cache: the manifest knows the shape without asking again.
    assert shape.known(library.cache_dir(), "i/tall")["h"] == 4032


def test_adding_to_an_immich_album_only_adds(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"])
    added = admin_client.post("/api/panels/hall/frame/suggestions/add",
                              json={"ref": "i/tall", "album": "shared"})
    assert added.status_code == 200, added.text
    writes = [(m, path, b) for m, path, b in immich
              if m != "GET" and path != "/api/search/metadata"]
    assert writes == [("PUT", "/api/albums/imm-album/assets", {"ids": ["tall"]})]
    # An upload is not in Immich, so it cannot go in an Immich album.
    _album(photos=PORTRAITS)
    refused = admin_client.post("/api/panels/hall/frame/suggestions/add",
                                json={"ref": "u/p1", "album": "shared"})
    assert refused.status_code == 422


def test_adding_to_a_homeframe_album_keeps_a_copy(admin_client, app, immich):
    _album(photos={})
    _frame(admin_client, app, albums=["trips"])
    added = admin_client.post("/api/panels/hall/frame/suggestions/add",
                              json={"ref": "i/tall", "album": "trips"})
    assert added.status_code == 200, added.text
    rows = db.q("select width, height from images where album_id = 'trips'")
    assert [(r["width"], r["height"]) for r in rows] == [(1200, 1600)]
    fetched = [path for m, path, b in immich if path.endswith("/thumbnail")]
    assert fetched == ["/api/assets/tall/thumbnail"]
    missing = admin_client.post("/api/panels/hall/frame/suggestions/add",
                                json={"ref": "i/tall", "album": "nope"})
    assert missing.status_code == 404
