"""Photo rules per room (#122): filters, no repeats, a room's photos and
"same as", memories, Immich's edits, a wall's caption, and "Show this photo now".

Immich is a stand-in here (httpx.MockTransport): nothing reaches a real one,
every call it is asked is recorded, and the tests say nothing was written.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import time

import httpx
import pytest
from PIL import Image

from homeframe.api import photos as photos_api
from homeframe.core import frames
from homeframe.pictures import library, shape, shown
from homeframe.pictures.rules import PhotoRules
from homeframe.tv import store as db
from tests.conftest import without_session
from tests.doubles.boards import window_board

TODAY = datetime.date.today()


class _Today(datetime.date):
    """The server's "today" held at the day this module was read: a test run
    that crosses midnight, or an earlier test that moved the process to the
    house's time zone (core/timezone.py), must not make a memory a day off."""

    @classmethod
    def today(cls):
        return TODAY


@pytest.fixture(autouse=True)
def _same_day(monkeypatch):
    monkeypatch.setattr(photos_api, "date", _Today)


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    shape._loaded_from = None
    shown._loaded_from = None
    frames._paused.clear()
    frames._said_sizes.clear()
    library._people_photos.clear()
    library._info_cache.clear()
    monkeypatch.setattr(library, "_birthdays", (0.0, "", {}))


def _album(album_id="trips", kind="upload", immich_album_id="", photos=None):
    db.x("insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
         album_id, album_id.title(), kind, immich_album_id, time.time())
    for image_id, created in (photos or {}).items():
        db.x("insert into images (id, album_id, filename, width, height, created) "
             "values (?,?,?,?,?,?)", image_id, album_id, image_id, 1600, 1200, created)


def _screen(app, panel_id="hall", room=None):
    ctx = app.state.ctx
    if ctx.panels.get(panel_id) is None:
        ctx.panels.create(panel_id, panel_id.title())
    if room:
        ctx.panels.update(panel_id, {"room_id": room})
    return ctx.panels.get(panel_id)


def _frame(admin_client, app, panel_id="hall", room=None, **settings):
    _screen(app, panel_id, room)
    made = admin_client.put(f"/api/panels/{panel_id}/frame", json=settings)
    assert made.status_code == 200, made.text
    return made.json()


def _room(admin_client, room_id, **fields):
    saved = admin_client.put(f"/api/rooms/{room_id}", json={
        "id": room_id, "name": room_id.title(), "occupancy_sources": [], **fields})
    assert saved.status_code == 200, saved.text
    return saved.json()


def _token(app, panel_id):
    return app.state.ctx.panels.rotate_token(panel_id)[1]


def _manifest(admin_client, app, panel_id="hall", token=None):
    token = token or _token(app, panel_id)
    with without_session(admin_client) as wall:
        answer = wall.get("/api/photos/manifest?w=1920&h=1080", headers={"X-Panel-Token": token})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _ids(body):
    return [p["id"] for p in body["photos"]]


class _Immich:
    def url(self) -> str:
        return "http://immich.test"

    def api_key(self) -> str:
        return "key"


def _jpeg(size=(1600, 900)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(out, "JPEG")
    return out.getvalue()


def _asset(asset_id, taken="2024-07-04T10:00:00.000Z", **more):
    exif = {"exifImageWidth": 4032, "exifImageHeight": 3024, "city": "Portland",
            "state": "Oregon", **more.pop("exif", {})}
    return {"id": asset_id, "type": "IMAGE", "localDateTime": taken, "exifInfo": exif, **more}


def _years_ago(years, days=0):
    day = TODAY - datetime.timedelta(days=days)
    try:
        day = day.replace(year=day.year - years)
    except ValueError:
        day = day.replace(year=day.year - years, day=28)
    return f"{day.isoformat()}T10:00:00.000Z"


@pytest.fixture
def immich(monkeypatch):
    """A stand-in Immich: `state["photos"]` is what the album holds."""
    seen: list[tuple[str, str, dict]] = []
    state: dict = {
        "photos": [
            _asset("fav", isFavorite=True, exif={"rating": 5}),
            _asset("good", taken="2025-05-01T10:00:00.000Z", exif={"rating": 3}),
            _asset("plain", taken="2023-01-01T10:00:00.000Z"),
            _asset("archived", isFavorite=True, isArchived=True, exif={"rating": 5}),
        ],
        "people": [],
        "of": {},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}") if request.method == "POST" else {}
        seen.append((request.method, request.url.path, {**body, **dict(request.url.params)}))
        path = request.url.path
        if path == "/api/search/metadata":
            if "personIds" in body:
                ids = set(state["of"].get(body["personIds"][0], []))
                items = [a for a in state["photos"] if a["id"] in ids]
            elif body.get("type") == "VIDEO":
                items = []
            else:
                items = state["photos"]
            return httpx.Response(200, json={"assets": {"items": items, "nextPage": None}})
        if request.method == "GET" and path == "/api/albums/imm-album":
            return httpx.Response(200, json={"id": "imm-album", "assets": []})
        if request.method == "GET" and path == "/api/people":
            return httpx.Response(200, json={"people": state["people"]})
        if request.method == "GET" and path.startswith("/api/assets/") and path.count("/") == 3:
            asset = next((a for a in state["photos"] if a["id"] == path.rsplit("/", 1)[1]), None)
            return httpx.Response(200, json=asset) if asset else httpx.Response(404)
        if path.endswith("/thumbnail"):
            edited = request.url.params.get("edited") == "true"
            return httpx.Response(200, content=_jpeg((900, 1200) if edited else (1600, 900)))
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


# --- filters ---------------------------------------------------------------------------


def test_archived_photos_are_left_out_unless_the_frame_says_otherwise(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"])
    assert sorted(_ids(_manifest(admin_client, app))) == ["i_fav", "i_good", "i_plain"]
    _frame(admin_client, app, albums=["shared"], rules={"skip_archived": False})
    assert "i_archived" in _ids(_manifest(admin_client, app))
    assert _writes(immich) == []


def test_favorites_only_and_a_minimum_rating(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _album("drawings", photos={"crayon": 1_700_000_000})
    _frame(admin_client, app, albums=["shared", "drawings"], rules={"favorites_only": True})
    # The upload is the household's own choice: it has no favorite mark to judge.
    assert sorted(_ids(_manifest(admin_client, app))) == ["i_fav", "u_crayon"]
    _frame(admin_client, app, albums=["shared"], rules={"min_rating": 3})
    assert sorted(_ids(_manifest(admin_client, app))) == ["i_fav", "i_good"]
    _frame(admin_client, app, albums=["shared"], rules={"min_rating": 4})
    assert _ids(_manifest(admin_client, app)) == ["i_fav"]
    assert admin_client.put("/api/panels/hall/frame",
                            json={"rules": {"min_rating": 9}}).status_code == 422


def test_a_screensavers_rules_filter_the_walls_resting_on_it(admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    profile = admin_client.get("/api/screensavers").json()["screensavers"][0]
    body = {k: v for k, v in profile.items() if k not in ("id", "used_by", "schema_version")}
    saved = admin_client.put(f"/api/screensavers/{profile['id']}", json={
        **body, "albums": ["shared"], "rules": {**body["rules"], "favorites_only": True}})
    assert saved.status_code == 200 and saved.json()["rules"]["favorites_only"] is True
    _screen(app, "bedside")
    assert _ids(_manifest(admin_client, app, "bedside")) == ["i_fav"]


# --- no repeats --------------------------------------------------------------------------


def _report(admin_client, token, ids):
    with without_session(admin_client) as wall:
        return wall.post("/api/photos/shown", json={"ids": ids},
                         headers={"X-Panel-Token": token})


def test_a_screen_is_not_shown_a_photo_again_until_every_one_has_had_its_turn(
        admin_client, app):
    _album(photos={f"p{n}": 1_700_000_000 + n for n in range(6)})
    _frame(admin_client, app, albums=["trips"], rules={"no_repeats": True})
    token = _token(app, "hall")
    first = _manifest(admin_client, app, token=token)
    # The screen walks the server's order and says what it shows.
    assert first["ordered"] is True and first["report"] is True
    order = _ids(first)
    assert _report(admin_client, token, order[:4]).json() == {
        "ok": True, "kept": 4, "report": True}
    # As after a reload or a restart: the two it has not shown come first,
    # then the others, the one shown longest ago first.
    again = _ids(_manifest(admin_client, app, token=token))
    assert again == order[4:] + order[:4]
    # Once every photo has been shown the round is over: a new order, all unshown.
    assert _report(admin_client, token, order[4:]).status_code == 200
    fresh = _ids(_manifest(admin_client, app, token=token))
    assert sorted(fresh) == sorted(order)
    assert shown.seen("hall") == {} and shown.round_of("hall") == 1
    assert fresh != order, "the next round is another shuffle"


def test_each_screen_remembers_for_itself(admin_client, app):
    _album(photos={f"p{n}": 1_700_000_000 + n for n in range(4)})
    _frame(admin_client, app, "hall", albums=["trips"], rules={"no_repeats": True})
    _frame(admin_client, app, "kitchen", albums=["trips"], rules={"no_repeats": True})
    token = _token(app, "hall")
    order = _ids(_manifest(admin_client, app, token=token))
    _report(admin_client, token, order[:2])
    assert _ids(_manifest(admin_client, app, token=token))[:2] == order[2:]
    assert shown.seen("kitchen") == {}


def test_nothing_is_remembered_for_a_screen_that_did_not_ask(admin_client, app):
    _album(photos={"a": 1_700_000_000, "b": 1_700_000_001})
    _frame(admin_client, app, albums=["trips"])
    token = _token(app, "hall")
    body = _manifest(admin_client, app, token=token)
    assert body["report"] is False and body["ordered"] is False
    assert _report(admin_client, token, ["u_a"]).json() == {"ok": True, "kept": 0, "report": False}
    assert shown.seen("hall") == {}
    # Only a screen says what it showed, and only about itself.
    assert admin_client.post("/api/photos/shown", json={"ids": ["u_a"]}).status_code == 401
    assert _report(admin_client, token, ["../etc"]).status_code == 422


# --- a room's photos, and "same as" ------------------------------------------------------


def _houseful(admin_client, app):
    _album("kitchen-pics", photos={"k1": 1_700_000_000})
    _album("bedroom-pics", photos={"b1": 1_700_000_000})
    _album("own-pics", photos={"o1": 1_700_000_000})
    _room(admin_client, "kitchen", photos={"albums": ["kitchen-pics"]})
    _room(admin_client, "bedroom", photos={"albums": ["bedroom-pics"],
                                           "rules": {"no_repeats": True}})


def test_a_rooms_screens_show_the_rooms_photos(admin_client, app):
    _houseful(admin_client, app)
    _screen(app, "kitchen-wall", "kitchen")
    _frame(admin_client, app, "bedroom-frame", "bedroom")
    assert _ids(_manifest(admin_client, app, "kitchen-wall")) == ["u_k1"]
    bedroom = _manifest(admin_client, app, "bedroom-frame")
    # The room's rules come with its photos.
    assert _ids(bedroom) == ["u_b1"] and bedroom["report"] is True
    plan = frames.photo_plan(app.state.ctx, app.state.ctx.panels.get("bedroom-frame"))
    assert plan.source == "room:bedroom"
    # A Frame with albums of its own keeps them; so does a screen told "its own".
    _frame(admin_client, app, "bedroom-frame", "bedroom", albums=["own-pics"])
    assert _ids(_manifest(admin_client, app, "bedroom-frame")) == ["u_o1"]
    assert admin_client.patch("/api/panels/kitchen-wall",
                              json={"photos_from": "own"}).status_code == 200
    assert "u_k1" not in _ids(_manifest(admin_client, app, "kitchen-wall"))


def test_same_as_another_room_or_another_screen(admin_client, app):
    _houseful(admin_client, app)
    _room(admin_client, "living", photos={"same_as": "kitchen"})
    _screen(app, "living-wall", "living")
    assert _ids(_manifest(admin_client, app, "living-wall")) == ["u_k1"]
    # A screen anywhere can say "same as the bedroom", or "same as that screen".
    _frame(admin_client, app, "hall", albums=["own-pics"])
    patched = admin_client.patch("/api/panels/hall", json={"photos_from": "room:bedroom"})
    assert patched.status_code == 200 and patched.json()["photos_from"] == "room:bedroom"
    assert _ids(_manifest(admin_client, app, "hall")) == ["u_b1"]
    _screen(app, "desk")
    assert admin_client.patch("/api/panels/desk",
                              json={"photos_from": "screen:hall"}).status_code == 200
    assert _ids(_manifest(admin_client, app, "desk")) == ["u_b1"]
    # Back to the usual.
    assert admin_client.patch("/api/panels/hall", json={"photos_from": ""}).status_code == 200
    assert _ids(_manifest(admin_client, app, "hall")) == ["u_o1"]
    assert _ids(_manifest(admin_client, app, "desk")) == ["u_o1"]


def test_same_as_is_refused_when_it_leads_nowhere_and_survives_a_loop(admin_client, app):
    _houseful(admin_client, app)
    _screen(app, "hall")
    _screen(app, "desk")
    for wanted in ("screen:hall", "screen:nobody", "room:attic", "everything"):
        assert admin_client.patch("/api/panels/hall",
                                  json={"photos_from": wanted}).status_code == 422, wanted
    refused = admin_client.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "Kitchen", "occupancy_sources": [],
        "photos": {"same_as": "kitchen"}})
    assert refused.status_code == 422
    # Two screens pointed at each other (one saved before the other): each
    # ends at its own photos rather than going round.
    ctx = app.state.ctx
    ctx.panels.update("hall", {"photos_from": "screen:desk"})
    ctx.panels.update("desk", {"photos_from": "screen:hall"})
    assert frames.photo_plan(ctx, ctx.panels.get("hall")).source.startswith("screensaver:")
    # Rooms the same.
    _room(admin_client, "living", photos={"same_as": "kitchen"})
    room = ctx.panels.get_room("kitchen")
    ctx.panels.save_room(room.model_copy(update={
        "photos": room.photos.model_copy(update={"same_as": "living"})}))
    assert frames.room_plan(ctx, "kitchen") is None


def test_a_rename_keeps_a_rooms_photos_and_null_clears_them(admin_client, app):
    _houseful(admin_client, app)
    renamed = admin_client.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "The kitchen", "occupancy_sources": []})
    assert renamed.json()["photos"]["albums"] == ["kitchen-pics"]
    cleared = admin_client.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "The kitchen", "occupancy_sources": [], "photos": None})
    assert cleared.json()["photos"] is None


def test_a_frame_following_a_room_still_leaves_out_its_own_people(admin_client, app):
    _houseful(admin_client, app)
    _frame(admin_client, app, "bedroom-frame", "bedroom", leave_out=["person-sam"])
    options = frames.photo_options(app.state.ctx, app.state.ctx.panels.get("bedroom-frame"))
    assert options.leave_out == ("person-sam",) and options.rules.no_repeats is True


# --- recent photos and memories ------------------------------------------------------------


def test_favoring_recent_is_the_servers_order_for_the_day():
    entries = [{"id": f"i_{n}", "url": ""} for n in range(8)]
    options = frames.PhotoOptions(rules=PhotoRules(favor_recent=True))
    out, ordered, report = photos_api.arrange(list(entries), {}, options, today=TODAY,
                                              screen="hall")
    assert ordered is True and report is False
    assert sorted(e["id"] for e in out) == sorted(e["id"] for e in entries)
    again, _, _ = photos_api.arrange(list(entries), {}, options, today=TODAY, screen="hall")
    assert [e["id"] for e in again] == [e["id"] for e in out]


def test_this_days_photos_come_first_and_say_so(admin_client, app, immich):
    immich["state"]["photos"] = [
        # Half a year and forty days from today's date: never a memory.
        _asset("plain", taken=_years_ago(2, days=180)),
        _asset("lately", taken=_years_ago(0, days=40)),
        _asset("memory", taken=_years_ago(3)),
    ]
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"], rules={"memories": True})
    body = _manifest(admin_client, app)
    assert body["ordered"] is True and _ids(body)[0] == "i_memory"
    assert body["photos"][0]["memory"] == {
        "kind": "this_day", "year": TODAY.year - 3, "years": 3}
    assert all("memory" not in p for p in body["photos"][1:])
    # Without the rule nothing is marked, and the screen shuffles as before.
    _frame(admin_client, app, albums=["shared"])
    plain = _manifest(admin_client, app)
    assert plain["ordered"] is False and all("memory" not in p for p in plain["photos"])


def test_on_a_birthday_that_persons_photos_come_first(admin_client, app, immich):
    immich["state"]["photos"] = [_asset("a", taken=_years_ago(2, days=180)),
                                 _asset("b", taken=_years_ago(3, days=170)),
                                 _asset("sam", taken=_years_ago(4, days=160))]
    another_day = TODAY - datetime.timedelta(days=100)
    immich["state"]["people"] = [
        # 2016 had a 29 February, so this is a date whatever today is.
        {"id": "person-sam", "name": "Sam", "birthDate": f"2016-{TODAY:%m-%d}"},
        {"id": "person-alex", "name": "Alex", "birthDate": f"1988-{another_day:%m-%d}"},
        {"id": "person-none", "name": "Riley", "birthDate": None},
    ]
    immich["state"]["of"] = {"person-sam": ["sam"], "person-alex": ["a"]}
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"], rules={"birthdays": True})
    body = _manifest(admin_client, app)
    assert _ids(body)[0] == "i_sam"
    assert body["photos"][0]["memory"] == {"kind": "birthday", "name": "Sam"}
    # Somebody this Frame leaves out is not celebrated on it.
    _frame(admin_client, app, albums=["shared"], rules={"birthdays": True},
           leave_out=["person-sam"])
    assert "i_sam" not in _ids(_manifest(admin_client, app))
    assert _writes(immich) == []


# --- Immich's own edits ---------------------------------------------------------------------


def test_a_photo_edited_in_immich_shows_as_edited(admin_client, app, immich):
    immich["state"]["photos"] = [
        _asset("crop", isEdited=True, width=1200, height=1600, thumbhash="first"),
        _asset("asis"),
    ]
    _album("shared", kind="immich", immich_album_id="imm-album")
    _frame(admin_client, app, albums=["shared"])
    token = _token(app, "hall")
    photos = {p["id"]: p for p in _manifest(admin_client, app, token=token)["photos"]}
    # Its shape is the edit's (a portrait now), and its address carries the edit.
    assert photos["i_crop"]["aspect"] == 0.75
    assert "&e=" in photos["i_crop"]["url"] and "&e=" not in photos["i_asis"]["url"]
    with without_session(admin_client) as wall:
        edited = wall.get(photos["i_crop"]["url"], headers={"X-Panel-Token": token})
        plain = wall.get(photos["i_asis"]["url"], headers={"X-Panel-Token": token})
    assert Image.open(io.BytesIO(edited.content)).size == (900, 1200)
    assert Image.open(io.BytesIO(plain.content)).size == (1600, 900)
    asked = {p.split("/")[3]: params for m, p, params in immich["seen"]
             if p.endswith("/thumbnail")}
    assert asked["crop"].get("edited") == "true" and "edited" not in asked["asis"]

    def copies():
        return sorted(n for n in os.listdir(library.cache_dir()) if n.startswith("immich-crop"))

    first = copies()
    assert len(first) == 1 and first[0] != "immich-crop.jpg"
    # Edited again: a new address, fetched again, and the older copy dropped.
    immich["state"]["photos"][0]["thumbhash"] = "second"
    later = {p["id"]: p for p in _manifest(admin_client, app, token=token)["photos"]}
    assert later["i_crop"]["url"] != photos["i_crop"]["url"]
    with without_session(admin_client) as wall:
        assert wall.get(later["i_crop"]["url"],
                        headers={"X-Panel-Token": token}).status_code == 200
    assert len(copies()) == 1 and copies() != first
    assert _writes(immich) == []


# --- a caption on a resting wall ---------------------------------------------------------------


def test_a_resting_wall_captions_its_photos_when_its_screensaver_says_so(
        admin_client, app, immich):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _screen(app, "bedside")
    token = _token(app, "bedside")

    def save(**changes):
        profile = admin_client.get("/api/screensavers").json()["screensavers"][0]
        body = {k: v for k, v in profile.items() if k not in ("id", "used_by", "schema_version")}
        saved = admin_client.put(f"/api/screensavers/{profile['id']}",
                                 json={**body, "albums": ["shared"], **changes})
        assert saved.status_code == 200, saved.text

    def info():
        with without_session(admin_client) as wall:
            return wall.get("/api/frame/photo/i/fav", headers={"X-Panel-Token": token}).json()

    save()
    assert _manifest(admin_client, app, token=token)["caption"] is False
    assert info() == {"taken": None, "place": None}
    save(caption=True)
    assert _manifest(admin_client, app, token=token)["caption"] is True
    assert info() == {"taken": "2024-07-04", "place": None}
    save(caption=True, caption_place=True)
    assert info() == {"taken": "2024-07-04", "place": "Portland, Oregon"}


# --- show this photo now -------------------------------------------------------------------------


@pytest.fixture
def walls(admin_client, app):
    admin_client.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
    admin_client.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    seen: dict[str, list[dict]] = {}
    for panel_id in ("kitchen", "bedroom"):
        created = admin_client.post("/api/panels", json={
            "id": panel_id, "name": panel_id.title(), "room_id": panel_id,
            "dashboard_id": "kitchen-window"})
        assert created.status_code == 201, created.text
        seen[panel_id] = []
        app.state.ctx.directives.subscribe(panel_id, seen[panel_id].append, kind="browser")
    app.state.ctx.screens.force = lambda panel_id, target, source="": None
    return seen


def _cards(seen):
    return [d for d in seen if d.get("type") == "photo"]


def test_a_library_photo_is_picked_and_shown_on_a_chosen_screen(
        admin_client, app, immich, walls):
    _album("shared", kind="immich", immich_album_id="imm-album")
    _album("trips", photos={"old": 1_600_000_000, "new": 1_750_000_000})
    albums = admin_client.get("/api/photos/pick").json()["albums"]
    assert [a["id"] for a in albums] == ["shared", "trips", "immich"]
    page = admin_client.get("/api/photos/pick/shared").json()
    # Newest first, archived left out, each with a small picture to choose by.
    assert [p["ref"] for p in page["photos"]] == ["i/good", "i/fav", "i/plain"]
    assert page["total"] == 3 and page["photos"][0]["url"] == "/api/wallpapers/img/i/good?size=sd"
    assert page["photos"][0]["taken"] == "2025-05-01"
    second = admin_client.get("/api/photos/pick/trips?offset=1&limit=1").json()
    assert [p["ref"] for p in second["photos"]] == ["u/old"] and second["total"] == 2

    shown_now = admin_client.post("/api/photos/show", json={
        "ref": "i/fav", "album": "shared", "target": "screen:kitchen", "caption": "Remember?",
        "seconds": 45})
    assert shown_now.status_code == 200, shown_now.text
    assert shown_now.json()["walls"] == ["kitchen"]
    card = _cards(walls["kitchen"])[-1]
    assert card["image"] == "/api/wallpapers/img/i/fav?size=hd"
    assert (card["message"], card["seconds"]) == ("Remember?", 45)
    assert not _cards(walls["bedroom"])
    # Nothing was copied into the library, and nothing written to Immich.
    assert db.q("select count(*) as n from images")[0]["n"] == 2
    assert _writes(immich) == []


def test_only_a_photo_of_that_album_can_be_shown(admin_client, app, immich, walls):
    _album("trips", photos={"new": 1_750_000_000})
    for body in ({"ref": "u/elsewhere", "album": "trips"},
                 {"ref": "u/new", "album": "nowhere"}):
        assert admin_client.post("/api/photos/show", json=body).status_code == 404
    assert admin_client.post("/api/photos/show",
                             json={"ref": "v/clip", "album": "trips"}).status_code == 422
    assert admin_client.get("/api/photos/pick/nowhere").status_code == 404
    assert not _cards(walls["kitchen"])


def test_all_of_immich_is_an_admins_to_pick_from(admin_client, app, immich, walls):
    _album("trips", photos={"new": 1_750_000_000})
    everything = admin_client.get("/api/photos/pick/immich").json()
    assert "i/fav" in [p["ref"] for p in everything["photos"]]
    assert admin_client.post("/api/photos/show", json={
        "ref": "i/fav", "album": "immich", "target": "room:bedroom"}).status_code == 200
    assert _cards(walls["bedroom"])

    app.state.ctx.users.create("sam", "Sam", "a-viewer-password-long-enough", role="viewer")
    login = admin_client.raw.post("/api/auth/login", json={
        "username": "sam", "password": "a-viewer-password-long-enough"})
    admin_client.csrf_token = login.json()["csrf_token"]
    assert [a["id"] for a in admin_client.get("/api/photos/pick").json()["albums"]] == ["trips"]
    assert admin_client.get("/api/photos/pick/immich").status_code == 404
    assert admin_client.post("/api/photos/show", json={
        "ref": "i/fav", "album": "immich"}).status_code == 404
    # The house's own albums are anybody's who is signed in.
    assert admin_client.post("/api/photos/show", json={
        "ref": "u/new", "album": "trips", "target": "screen:kitchen"}).status_code == 200
    with without_session(admin_client) as nobody:
        assert nobody.get("/api/photos/pick").status_code == 401


def test_the_phone_app_picks_a_library_photo_and_shows_it(admin_client, app, immich, walls):
    """Share to Homeframe's "Show on a screen", with a photo from the house's
    albums instead of one from the phone (api/agent.py)."""
    from tests.integration.test_personal_app import _pair, _sam

    _album("shared", kind="immich", immich_album_id="imm-album")
    _sam(admin_client)
    token = _pair(admin_client, "personal", {
        "id": "sams-pixel", "name": "Sam's Pixel", "use": "personal", "user_id": "sam",
    })["delivered"]["token"]
    headers = {"X-Panel-Token": token}
    with without_session(admin_client) as phone:
        albums = phone.get("/api/agent/personal/photos", headers=headers)
        assert albums.status_code == 200, albums.text
        page = phone.get("/api/agent/personal/photos/shared?limit=2", headers=headers).json()
        assert [p["ref"] for p in page["photos"]] == ["i/good", "i/fav"] and page["total"] == 3
        # The small pictures come with the app's own key.
        thumb = phone.get(page["photos"][0]["url"], headers=headers)
        assert thumb.status_code == 200 and Image.open(io.BytesIO(thumb.content)).width > 0
        done = phone.post("/api/agent/personal/show", headers=headers, json={
            "ref": "i/good", "album": "shared", "target": "screen:kitchen", "seconds": 60,
            "note": "Look"})
        assert done.status_code == 200, done.text
        assert done.json()["walls"] == ["kitchen"]
        # Never onto somebody's own app, never a photo it was not offered,
        # and never without the app's key in the header.
        assert phone.post("/api/agent/personal/show", headers=headers, json={
            "ref": "i/good", "album": "shared", "target": "screen:sams-pixel",
        }).status_code == 422
        assert phone.post("/api/agent/personal/show", headers=headers, json={
            "ref": "i/elsewhere", "album": "shared"}).status_code == 404
        assert phone.get("/api/agent/personal/photos").status_code == 401
    card = _cards(walls["kitchen"])[-1]
    assert (card["title"], card["message"]) == ("From Sam", "Look")
    assert _writes(immich) == []


def test_no_repeats_holds_in_date_order_too(admin_client, app):
    _album(photos={"old": 1_600_000_000, "middle": 1_700_000_000, "new": 1_750_000_000})
    _frame(admin_client, app, albums=["trips"], order="newest", rules={"no_repeats": True})
    token = _token(app, "hall")
    first = _manifest(admin_client, app, token=token)
    assert _ids(first) == ["u_new", "u_middle", "u_old"] and first["report"] is True
    _report(admin_client, token, ["u_new"])
    # A wall that rests again starts from the newest it has not shown.
    assert _ids(_manifest(admin_client, app, token=token)) == ["u_middle", "u_old", "u_new"]
    _report(admin_client, token, ["u_middle", "u_old"])
    assert _ids(_manifest(admin_client, app, token=token)) == ["u_new", "u_middle", "u_old"]
