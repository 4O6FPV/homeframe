"""A Frame's and a screensaver's video clips, people left out and date order (#83).

Immich is a stand-in here (httpx.MockTransport): nothing reaches a real one,
and every call it is asked is recorded, so the tests can say nothing was
written and only the transcoded playback was fetched.
"""

from __future__ import annotations

import io
import json
import time

import httpx
import pytest
from PIL import Image

from homeframe.core import frames
from homeframe.core.screensavers import tv_block
from homeframe.models.screensaver import Screensaver
from homeframe.pictures import library, rotation, shape
from homeframe.tv import store as db
from tests.conftest import without_session


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    shape._loaded_from = None
    frames._paused.clear()
    frames._said_sizes.clear()
    library._people_photos.clear()


def _album(album_id="trips", kind="upload", immich_album_id="", photos=None):
    db.x("insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
         album_id, album_id.title(), kind, immich_album_id, time.time())
    for image_id, created in (photos or {}).items():
        db.x("insert into images (id, album_id, filename, width, height, created) "
             "values (?,?,?,?,?,?)", image_id, album_id, image_id, 1600, 1200, created)


def _frame(admin_client, app, panel_id="hall", **settings):
    if app.state.ctx.panels.get(panel_id) is None:
        app.state.ctx.panels.create(panel_id, panel_id.title())
    made = admin_client.put(f"/api/panels/{panel_id}/frame", json=settings)
    assert made.status_code == 200, made.text
    return made.json()


def _manifest(admin_client, app, panel_id="hall"):
    _, token = app.state.ctx.panels.rotate_token(panel_id)
    with without_session(admin_client) as wall:
        answer = wall.get("/api/photos/manifest?w=1920&h=1080", headers={"X-Panel-Token": token})
    assert answer.status_code == 200, answer.text
    return answer.json()["photos"]


def _save_screensaver(admin_client, **changes):
    profile = admin_client.get("/api/screensavers").json()["screensavers"][0]
    body = {k: v for k, v in profile.items() if k not in ("id", "used_by", "schema_version")}
    saved = admin_client.put(f"/api/screensavers/{profile['id']}", json={**body, **changes})
    assert saved.status_code == 200, saved.text
    return saved.json()


# --- date order ------------------------------------------------------------------------


def test_newest_and_oldest_walk_the_photos_by_when_they_were_taken(admin_client, app):
    _album(photos={"middle": 1_700_000_000, "old": 1_600_000_000, "new": 1_750_000_000})
    _frame(admin_client, app, albums=["trips"], order="newest")
    assert [p["id"] for p in _manifest(admin_client, app)] == ["u_new", "u_middle", "u_old"]
    _frame(admin_client, app, albums=["trips"], order="oldest")
    assert [p["id"] for p in _manifest(admin_client, app)] == ["u_old", "u_middle", "u_new"]
    # The page is told the order, so it walks the server's instead of shuffling.
    config = frames.widget_config(app.state.ctx, app.state.ctx.panels.get("hall"))
    assert config["order"] == "oldest"


def test_undated_pictures_come_last_in_the_same_order_every_time():
    entries = [{"id": "b_z.jpg"}, {"id": "u_a"}, {"id": "b_a.jpg"}, {"id": "u_b"}]
    shapes = {"u/a": {"taken": "2024-01-01T00:00:00"}, "u/b": {"taken": "2025-01-01T00:00:00"}}
    newest = rotation.by_date(entries, shapes, newest=True)
    assert [e["id"] for e in newest] == ["u_b", "u_a", "b_a.jpg", "b_z.jpg"]


def test_a_screensaver_can_walk_its_photos_oldest_first(admin_client, app):
    _album(photos={"new": 1_750_000_000, "old": 1_600_000_000})
    assert _save_screensaver(admin_client, albums=["trips"], order="oldest")["order"] == "oldest"
    app.state.ctx.panels.create("bedside", "Bedside")
    assert [p["id"] for p in _manifest(admin_client, app, "bedside")] == ["u_old", "u_new"]


def test_a_frame_cannot_be_given_an_order_it_does_not_know(admin_client, app):
    app.state.ctx.panels.create("hall", "Hall")
    assert admin_client.put("/api/panels/hall/frame", json={"order": "random"}).status_code == 422


# --- Immich: clips and people ------------------------------------------------------------


class _Immich:
    def url(self) -> str:
        return "http://immich.test"

    def api_key(self) -> str:
        return "key"


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1600, 900), (90, 120, 150)).save(out, "JPEG")
    return out.getvalue()


PHOTOS = [
    {"id": "beach", "type": "IMAGE", "localDateTime": "2024-07-04T10:00:00.000Z",
     "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024}},
    {"id": "picnic", "type": "IMAGE", "localDateTime": "2025-05-01T10:00:00.000Z",
     "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024}},
]
CLIPS = [
    {"id": "waves", "type": "VIDEO", "duration": "0:00:07.500000",
     "localDateTime": "2025-06-01T10:00:00.000Z",
     "exifInfo": {"exifImageWidth": 1920, "exifImageHeight": 1080}},
    # Longer than a Frame plays: left out.
    {"id": "concert", "type": "VIDEO", "duration": 250_000,
     "exifInfo": {"exifImageWidth": 1920, "exifImageHeight": 1080}},
]
#: Who is in what: person id -> asset ids (the person search filter's answer).
PEOPLE = {"person-sam": ["picnic", "waves"], "person-alex": ["beach"]}


@pytest.fixture
def immich(monkeypatch):
    seen: list[tuple[str, str, dict]] = []
    state = {"people_fail": False}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}") if request.method == "POST" else {}
        seen.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/api/search/metadata":
            if "personIds" in body:
                if state["people_fail"]:
                    return httpx.Response(500)
                ids = set(PEOPLE.get(body["personIds"][0], []))
                items = [a for a in PHOTOS + CLIPS if a["id"] in ids]
            elif body.get("type") == "VIDEO":
                items = CLIPS
            else:
                items = PHOTOS
            return httpx.Response(200, json={"assets": {"items": items, "nextPage": None}})
        if request.method == "GET" and path == "/api/albums/imm-album":
            return httpx.Response(200, json={"id": "imm-album", "assets": []})
        if path.endswith("/thumbnail"):
            return httpx.Response(200, content=_jpeg())
        if path == "/api/assets/waves/video/playback":
            return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42" + b"x" * 4000,
                                  headers={"content-type": "video/mp4"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    monkeypatch.setattr(library.httpx, "AsyncClient", client)
    monkeypatch.setattr(library, "immich_config", _Immich())
    monkeypatch.setattr(library, "status_board", None)
    return {"seen": seen, "state": state}


def _writes(immich):
    return [(m, p) for m, p, _ in immich["seen"]
            if m != "GET" and p != "/api/search/metadata"]


def test_videos_are_off_until_a_frame_asks_for_them(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"])
    assert sorted(p["id"] for p in _manifest(admin_client, app)) == ["i_beach", "i_picnic"]
    assert not any(b.get("type") == "VIDEO" for _, _, b in immich["seen"])


def test_short_clips_come_with_a_poster_and_their_length(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"], videos=True)
    photos = {p["id"]: p for p in _manifest(admin_client, app)}
    # The four-minute clip is left out; the short one plays.
    assert sorted(photos) == ["i_beach", "i_picnic", "v_waves"]
    clip = photos["v_waves"]
    assert clip["video"] == "/api/wallpapers/video/waves"
    assert clip["url"] == "/api/wallpapers/img/v/waves?size=hd"
    assert clip["seconds"] == 7.5 and clip["aspect"] == 1.778
    search = next(b for _, path, b in immich["seen"]
                  if path == "/api/search/metadata" and b.get("type") == "VIDEO")
    assert search["albumIds"] == ["imm-album"]
    assert _writes(immich) == []


def test_a_clip_is_immichs_transcoded_playback_with_byte_ranges(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"], videos=True)
    _, token = app.state.ctx.panels.rotate_token("hall")
    with without_session(admin_client) as wall:
        whole = wall.get("/api/wallpapers/video/waves", headers={"X-Panel-Token": token})
        part = wall.get("/api/wallpapers/video/waves",
                        headers={"X-Panel-Token": token, "Range": "bytes=0-99"})
        again = wall.get("/api/wallpapers/video/waves", headers={"X-Panel-Token": token})
        missing = wall.get("/api/wallpapers/video/concert", headers={"X-Panel-Token": token})
        odd = wall.get("/api/wallpapers/video/a.b", headers={"X-Panel-Token": token})
        poster = wall.get("/api/wallpapers/img/v/waves?size=hd", headers={"X-Panel-Token": token})
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4"
    assert len(whole.content) == 4012
    assert part.status_code == 206 and len(part.content) == 100
    assert again.status_code == 200 and missing.status_code == 404 and odd.status_code == 404
    assert poster.status_code == 200
    fetched = [p for m, p, _ in immich["seen"] if "/video/" in p or p.endswith("/original")]
    # Fetched once (kept in the cache after), never the original file.
    assert fetched == ["/api/assets/waves/video/playback", "/api/assets/concert/video/playback"]
    # Nobody without a screen's token or a session gets a clip.
    with without_session(admin_client) as anyone:
        assert anyone.get("/api/wallpapers/video/waves").status_code in (401, 403)


def test_people_left_out_are_never_shown(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _album(photos={"upload": 1_700_000_000})
    _frame(admin_client, app, albums=["shared", "trips"], videos=True, leave_out=["person-sam"])
    # Sam's photo and Sam's clip are gone; the upload is not Immich's to judge.
    assert sorted(p["id"] for p in _manifest(admin_client, app)) == ["i_beach", "u_upload"]
    asked = [b["personIds"] for _, path, b in immich["seen"]
             if path == "/api/search/metadata" and "personIds" in b]
    assert asked == [["person-sam"]]
    # Read again only when stale: the next poll asks Immich nothing more about Sam.
    _manifest(admin_client, app)
    assert sum(1 for _, _, b in immich["seen"] if "personIds" in b) == 1
    assert _writes(immich) == []


def test_when_immich_cannot_say_whose_photos_they_are_none_are_shown(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _album(photos={"upload": 1_700_000_000})
    immich["state"]["people_fail"] = True
    _frame(admin_client, app, albums=["shared", "trips"], leave_out=["person-alex"])
    assert [p["id"] for p in _manifest(admin_client, app)] == ["u_upload"]


def test_a_frame_on_its_screensavers_photos_leaves_out_the_screensavers_people(
        admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _save_screensaver(admin_client, albums=["shared"], leave_out=["person-alex"])
    _frame(admin_client, app, leave_out=["person-sam"])
    assert _manifest(admin_client, app) == []
    # A resting wall leaves out only the screensaver's.
    app.state.ctx.panels.create("bedside", "Bedside")
    assert [p["id"] for p in _manifest(admin_client, app, "bedside")] == ["i_picnic"]


def test_people_left_out_are_ids_only(admin_client, app):
    app.state.ctx.panels.create("hall", "Hall")
    bad = admin_client.put("/api/panels/hall/frame", json={"leave_out": ["../people"]})
    assert bad.status_code == 422


def test_a_tv_is_told_whom_its_screensaver_leaves_out():
    profile = Screensaver(id="default", name="Walls", leave_out=["person-sam"])
    assert tv_block(profile, None)["leave_out"] == ["person-sam"]


async def test_a_tvs_screensaver_list_leaves_them_out(immich):
    refs = ["i/beach", "i/picnic", "v/waves", "u/upload"]
    assert await library.leave_out(refs, ["person-sam"]) == ["i/beach", "u/upload"]
    assert await library.leave_out(refs, []) == refs


def test_immichs_clip_length_reads_as_seconds():
    assert shape.clip_seconds("0:00:07.500000") == 7.5
    assert shape.clip_seconds("1:02:03.000000") == 3723.0
    assert shape.clip_seconds("0:00:00.00000") is None
    assert shape.clip_seconds(None) is None and shape.clip_seconds("soon") is None
    # Immich 3.x says milliseconds.
    assert shape.clip_seconds(7500) == 7.5 and shape.clip_seconds("12000") == 12.0
    assert shape.clip_seconds(0) is None and shape.clip_seconds(True) is None
