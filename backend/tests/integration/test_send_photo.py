"""A photo from a phone to the screens (roadmap section 3; pictures/send.py).

Signed in on a phone, a person sends a picture from the camera roll to one
screen, a room's screens or every screen. It lands in the picture library
(upright, resized, without its EXIF location), shows on the walls' attention
card and as the TVs' announcement, leaves a wall that is at night dark unless
that very wall was picked, and is rate limited and audited like the other
things a person does.
"""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from homeframe.auth.csrf import CSRF_HEADER_NAME
from homeframe.pictures import send
from homeframe.tv import pubsub
from homeframe.tv import store as tv_db
from tests.conftest import without_session
from tests.doubles.boards import window_board

VIEWER = "sam"
VIEWER_PASSWORD = "a-viewer-password-long-enough"


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture
def tv_sent(monkeypatch):
    """What each TV was sent (every TV here is connected)."""
    sent: list[tuple[str, dict]] = []

    async def send_one(tv_id, message):
        sent.append((tv_id, message))
        return True

    monkeypatch.setattr(pubsub.hub, "send", send_one)
    return sent


def _photo(*, size=(640, 480), gps=True, orientation=None, fmt="JPEG") -> bytes:
    im = Image.new("RGB", size, (200, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    if gps:
        # GPSInfo: latitude 12° N, longitude 34° E (made up).
        exif[0x8825] = {1: "N", 2: (12.0, 0.0, 0.0), 3: "E", 4: (34.0, 0.0, 0.0)}
    if orientation:
        exif[0x0112] = orientation
    out = io.BytesIO()
    im.save(out, fmt, exif=exif.tobytes())
    return out.getvalue()


def _wall(admin, app, panel_id: str, room: str) -> list[dict]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post("/api/panels", json={
        "id": panel_id, "name": panel_id.replace("-", " ").title(), "room_id": room,
        "dashboard_id": "kitchen-window",
    })
    assert created.status_code == 201, created.text
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen


def _tv(tv_id: str, room: str, name: str) -> None:
    tv_db.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        tv_id, room, name, "x", "{}", 0,
    )


@pytest.fixture
def house(admin_client, app, tv_sent):
    """A kitchen wall, a bedroom wall, a living-room TV; then signed in as a
    family member (not the admin) on the same client."""
    walls = {
        "kitchen": _wall(admin_client, app, "kitchen", "kitchen"),
        "bedroom": _wall(admin_client, app, "bedroom", "bedroom"),
    }
    _tv("living", "living_room", "Living room TV")
    app.state.ctx.users.create(VIEWER, "Sam", VIEWER_PASSWORD, role="viewer")
    login = admin_client.raw.post(
        "/api/auth/login", json={"username": VIEWER, "password": VIEWER_PASSWORD}
    )
    assert login.status_code == 200, login.text
    admin_client.csrf_token = login.json()["csrf_token"]
    woken: list[str] = []
    app.state.ctx.screens.force = lambda panel_id, target, source="": woken.append(panel_id)
    return {"client": admin_client, "walls": walls, "woken": woken, "tvs": tv_sent}


def _send(client, data: bytes | None = None, *, filename="IMG_0001.jpg",
          content_type="image/jpeg", **fields):
    files = {"photo": (filename, data if data is not None else _photo(), content_type)}
    return client.post("/api/photos/send", files=files, data={k: str(v) for k, v in fields.items()})


def _photos(seen: list[dict]) -> list[dict]:
    return [d for d in seen if d.get("type") == "photo"]


# --- where it goes ---------------------------------------------------------------


def test_everywhere_reaches_every_wall_and_tv(house) -> None:
    out = _send(house["client"], target="everywhere", caption="Look at this", seconds=45)

    assert out.status_code == 200, out.text
    body = out.json()
    assert sorted(body["walls"]) == ["bedroom", "kitchen"]
    assert body["tvs"] == ["living"]
    assert body["shown"] == 3
    card = _photos(house["walls"]["kitchen"])[-1]
    assert card["image"] == f"/api/wallpapers/img/{body['image']}?size=hd"
    assert (card["title"], card["message"], card["seconds"]) == ("From Sam", "Look at this", 45)
    tv_id, message = [(t, m) for t, m in house["tvs"] if m.get("action") == "announce"][-1]
    assert tv_id == "living" and message["action"] == "announce"
    assert message["data"]["image"] == body["image"] and message["data"]["chime"] is False
    assert sorted(house["woken"]) == ["bedroom", "kitchen"]


def test_a_room_is_only_that_rooms_screens(house) -> None:
    body = _send(house["client"], target="room:kitchen").json()

    assert body["walls"] == ["kitchen"] and body["tvs"] == []
    assert _photos(house["walls"]["kitchen"]) and not _photos(house["walls"]["bedroom"])


def test_one_screen_is_only_that_screen(house) -> None:
    to_tv = _send(house["client"], target="screen:tv:living").json()
    assert (to_tv["walls"], to_tv["tvs"]) == ([], ["living"])
    assert not _photos(house["walls"]["kitchen"])

    to_wall = _send(house["client"], target="screen:bedroom").json()
    assert (to_wall["walls"], to_wall["tvs"]) == (["bedroom"], [])


def test_a_wall_at_night_stays_dark_unless_it_was_picked(house, app) -> None:
    app.state.ctx.screens.is_night = lambda panel, now=None: panel.id == "bedroom"

    everywhere = _send(house["client"], target="everywhere").json()
    assert everywhere["walls"] == ["kitchen"]
    assert everywhere["held"] == ["Bedroom"]
    assert not _photos(house["walls"]["bedroom"])
    assert "bedroom" not in house["woken"]

    room = _send(house["client"], target="room:bedroom").json()
    assert room["walls"] == [] and room["shown"] == 0

    picked = _send(house["client"], target="screen:bedroom").json()
    assert picked["walls"] == ["bedroom"]
    assert _photos(house["walls"]["bedroom"])
    assert "bedroom" in house["woken"]


def test_a_tv_in_a_room_at_night_waits_with_its_walls(house, app, admin_client) -> None:
    _tv("bedtv", "bedroom", "Bedroom TV")
    app.state.ctx.screens.is_night = lambda panel, now=None: panel.id == "bedroom"

    body = _send(house["client"], target="everywhere").json()
    assert body["tvs"] == ["living"]
    assert "Bedroom TV" in body["held"]


def test_the_targets_list_rooms_and_screens(house, app) -> None:
    app.state.ctx.screens.is_night = lambda panel, now=None: panel.id == "bedroom"
    out = house["client"].get("/api/photos/send/targets")

    assert out.status_code == 200, out.text
    body = out.json()
    assert {r["id"] for r in body["rooms"]} == {"kitchen", "bedroom", "living_room"}
    screens = {s["id"]: s for s in body["screens"]}
    assert screens["tv:living"]["kind"] == "tv"
    assert screens["bedroom"]["night"] is True and screens["kitchen"]["night"] is False
    assert body["max_bytes"] == send.MAX_SEND_BYTES


def test_a_bad_target_is_refused(house) -> None:
    assert _send(house["client"], target="garage").status_code == 422


# --- the library -------------------------------------------------------------------


def test_it_is_kept_in_the_sent_album_and_on_request_the_family_album(house) -> None:
    first = _send(house["client"]).json()
    assert first["kept"] is False
    sent = tv_db.q("select id from images where album_id = ?", send.PHONES_ALBUM_ID)
    assert [f"u/{r['id']}" for r in sent] == [first["image"]]
    assert (
        tv_db.q("select name from albums where id = ?", send.PHONES_ALBUM_ID)[0]["name"]
        == "Sent from phones"
    )

    kept = _send(house["client"], keep="true").json()
    assert kept["kept"] is True
    family = tv_db.q("select id from images where album_id = ?", send.FAMILY_ALBUM_ID)
    assert len(family) == 1


def test_keeping_uses_the_households_own_family_album(house) -> None:
    tv_db.x("insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
            "abc123", "Our family", "upload", "", 1.0)
    _send(house["client"], keep="true")
    assert len(tv_db.q("select id from images where album_id = 'abc123'")) == 1
    assert not tv_db.q("select id from albums where id = ?", send.FAMILY_ALBUM_ID)


def test_the_location_is_stripped_and_the_photo_stood_upright(house) -> None:
    # 640 x 480 with orientation 6 ("rotate 90° clockwise to view"): a portrait photo.
    body = _send(house["client"], _photo(orientation=6)).json()
    image_id = body["image"].removeprefix("u/")
    from homeframe.pictures import library

    for size in ("hd", "4k"):
        stored = Image.open(library.image_path_sync("u", image_id, size))
        assert stored.size == (480, 640)
        exif = stored.getexif()
        assert 0x8825 not in exif and len(exif) == 0
        assert "exif" not in stored.info and "xmp" not in stored.info


def test_a_big_photo_is_resized_for_the_screens(house) -> None:
    body = _send(house["client"], _photo(size=(5000, 2500), gps=False)).json()
    from homeframe.pictures import library

    image_id = body["image"].removeprefix("u/")
    assert Image.open(library.image_path_sync("u", image_id, "hd")).size == (1920, 960)
    assert Image.open(library.image_path_sync("u", image_id, "4k")).size == (3840, 1920)


def test_the_sent_album_keeps_only_the_newest(house, monkeypatch) -> None:
    monkeypatch.setattr(send, "KEEP_SENT", 2)
    refs = [_send(house["client"]).json()["image"] for _ in range(3)]
    kept = {
        f"u/{r['id']}"
        for r in tv_db.q("select id from images where album_id = ?", send.PHONES_ALBUM_ID)
    }
    assert kept == set(refs[1:])


# --- limits ----------------------------------------------------------------------------


def test_not_a_picture_is_refused(house) -> None:
    out = _send(house["client"], b"%PDF-1.4 not a picture", filename="x.jpg")
    assert out.status_code == 422
    assert "not a photo" in out.json()["detail"]


def test_a_file_that_says_it_is_not_an_image_is_refused(house) -> None:
    out = _send(house["client"], b"hello", filename="notes.txt", content_type="text/plain")
    assert out.status_code == 415


def test_too_large_is_refused(house, monkeypatch) -> None:
    monkeypatch.setattr(send, "MAX_SEND_BYTES", 10_000)
    out = _send(house["client"], _photo(size=(1200, 1200)))
    assert out.status_code == 413
    assert not tv_db.q("select id from images")


def test_a_declared_size_over_the_limit_is_refused_before_the_form_is_read(house) -> None:
    out = house["client"].post(
        "/api/photos/send", content=b"x",
        headers={"content-type": "multipart/form-data; boundary=x",
                 "content-length": str(send.MAX_SEND_BYTES + 10 * 1024 * 1024)},
    )
    assert out.status_code == 413


def test_a_long_caption_is_refused(house) -> None:
    assert _send(house["client"], caption="x" * (send.CAPTION_MAX + 1)).status_code == 422


def test_sending_is_rate_limited_and_audited(house, app) -> None:
    for _ in range(10):
        assert _send(house["client"], target="room:kitchen").status_code == 200
    limited = _send(house["client"])
    assert limited.status_code == 429
    assert limited.headers.get("retry-after")

    trail = [json.loads(line) for line in app.state.ctx.audit._path.read_text().splitlines()]
    sends = [e for e in trail if e["action"] == "photo.send"]
    user_id = VIEWER
    assert len([e for e in sends if e["outcome"] == "ok"]) == 10
    assert sends[-1]["outcome"] == "failed 429" and sends[-1]["actor"] == user_id
    assert sends[0]["detail"]["to"] == "room:kitchen" and sends[0]["detail"]["walls"] == ["kitchen"]


# --- who may --------------------------------------------------------------------------


def test_signed_out_is_refused(house) -> None:
    with without_session(house["client"]) as anon:
        assert anon.get("/api/photos/send/targets").status_code == 401
        out = anon.post("/api/photos/send", files={"photo": ("a.jpg", _photo(), "image/jpeg")},
                        headers={CSRF_HEADER_NAME: house["client"].csrf_token})
        # No session, so no CSRF cookie either: refused before anything is read.
        assert out.status_code in (401, 403)
        assert not tv_db.q("select id from images")


def test_a_walls_device_token_is_not_a_sender(house, app) -> None:
    _, token = app.state.ctx.panels.rotate_token("kitchen")
    with without_session(house["client"]) as wall:
        headers = {"X-Panel-Token": token}
        # The token is good (the wall reads its photos)...
        assert wall.get("/api/photos/manifest", headers=headers).status_code == 200
        # ...and sends none to the other screens.
        assert wall.get("/api/photos/send/targets", headers=headers).status_code == 401


def test_without_csrf_it_is_refused(house) -> None:
    out = house["client"].raw.post(
        "/api/photos/send", files={"photo": ("a.jpg", _photo(), "image/jpeg")}
    )
    assert out.status_code == 403
