"""Kids' drawings in the rotation, and a TV's slideshow by the photo rules (#240).

An album marked "Drawings by" is a child's drawings wherever it shows: named
and dated, shown whole, left alone by the filters and the fit, and spread
among the photos. A TV gets the rules' order and says nothing new without them.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import time

import pytest

from homeframe.api import photos as photos_api
from homeframe.core import frames
from homeframe.pictures import drawings, library, shape, shown, tv_show
from homeframe.pictures.rules import PhotoRules
from homeframe.tv import store as db
from homeframe.tv import tv_api
from tests.conftest import without_session

TODAY = datetime.date.today()
#: 14 March 2024, as an upload's "added" (local noon, whatever the zone).
MARCH = datetime.datetime(2024, 3, 14, 12).timestamp()


class _Today(datetime.date):
    @classmethod
    def today(cls):
        return TODAY


@pytest.fixture(autouse=True)
def _house(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    shape._loaded_from = None
    shown._loaded_from = None
    frames._paused.clear()
    frames._said_sizes.clear()
    monkeypatch.setattr(photos_api, "date", _Today)
    monkeypatch.setattr(library, "status_board", None)


def _album(album_id, photos, *, by=""):
    db.x("insert into albums (id, name, kind, immich_album_id, created) values (?,?,?,?,?)",
         album_id, album_id.title(), "upload", "", time.time())
    for image_id, created in photos.items():
        db.x("insert into images (id, album_id, filename, width, height, created) "
             "values (?,?,?,?,?,?)", image_id, album_id, image_id, 1200, 1600, created)
    if by:
        db.x("update albums set drawings_by = ? where id = ?", by, album_id)


def _frame(admin_client, app, **settings):
    ctx = app.state.ctx
    if ctx.panels.get("hall") is None:
        ctx.panels.create("hall", "Hall")
    made = admin_client.put("/api/panels/hall/frame", json=settings)
    assert made.status_code == 200, made.text


def _manifest(admin_client, app, token=None):
    token = token or app.state.ctx.panels.rotate_token("hall")[1]
    with without_session(admin_client) as wall:
        answer = wall.get("/api/photos/manifest?w=1920&h=1080", headers={"X-Panel-Token": token})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _photos(count=12):
    return {f"p{n:02d}": 1_700_000_000 + n for n in range(count)}


# --- marking an album ------------------------------------------------------------------


def test_an_album_is_marked_as_a_childs_drawings_and_unmarked(admin_client):
    _album("art", {"sun": MARCH})
    said = admin_client.put("/api/tv-hub/albums/art/drawings", json={"by": "  Mia \n Rose "})
    assert said.status_code == 200 and said.json() == {"ok": True, "drawings_by": "Mia Rose"}
    listed = {a["id"]: a for a in admin_client.get("/api/tv-hub/albums").json()}
    assert listed["art"]["drawings_by"] == "Mia Rose"
    assert drawings.marked() == {"art": "Mia Rose"}
    assert admin_client.put("/api/tv-hub/albums/art/drawings", json={"by": ""}).status_code == 200
    assert drawings.marked() == {}
    assert admin_client.put("/api/tv-hub/albums/nope/drawings",
                            json={"by": "Mia"}).status_code == 404


def test_marking_is_the_admins(admin_client):
    with without_session(admin_client) as anybody:
        assert anybody.put("/api/tv-hub/albums/art/drawings",
                           json={"by": "Mia"}).status_code in (401, 403)


# --- on the walls ------------------------------------------------------------------------


def test_nothing_changes_for_an_album_nobody_marked(admin_client, app):
    _album("trips", _photos())
    _album("art", {"sun": MARCH, "cat": MARCH})
    _frame(admin_client, app, albums=["trips", "art"])
    body = _manifest(admin_client, app)
    assert all("drawing" not in photo for photo in body["photos"])
    # The shuffle stays the screen's own, as before.
    assert body["ordered"] is False and body["report"] is False


def test_drawings_are_named_dated_and_spread_among_the_photos(admin_client, app):
    _album("trips", _photos())
    _album("art", {"sun": MARCH, "cat": MARCH, "boat": 0}, by="Mia")
    _frame(admin_client, app, albums=["trips", "art"])
    body = _manifest(admin_client, app)
    marks = [photo.get("drawing") for photo in body["photos"]]
    assert len(marks) == 15 and body["ordered"] is True
    # One after the first two photos, then one after every four.
    assert [at for at, mark in enumerate(marks) if mark] == [2, 7, 12]
    said = {photo["id"]: photo["drawing"] for photo in body["photos"] if "drawing" in photo}
    assert said["u_sun"] == {"by": "Mia", "month": "2024-03"}
    assert said["u_cat"] == {"by": "Mia", "month": "2024-03"}
    # The same list all day, so a screen's revalidation is a 304.
    assert [p["id"] for p in _manifest(admin_client, app)["photos"]] == [
        p["id"] for p in body["photos"]]


def test_the_fit_leaves_a_drawing_alone(admin_client, app):
    _album("trips", {"wide": 1_700_000_000})
    db.x("update images set width = 1600, height = 900 where id = 'wide'")
    _album("art", {"tall": MARCH}, by="Mia")
    _frame(admin_client, app, albums=["trips", "art"], fit_to_screen="only",
           pair_portraits=False)
    assert sorted(p["id"] for p in _manifest(admin_client, app)["photos"]) == ["u_tall", "u_wide"]


def test_by_date_a_drawing_stands_where_its_date_puts_it(admin_client, app):
    _album("trips", {"old": 1_600_000_000, "new": 1_750_000_000})
    _album("art", {"sun": MARCH}, by="Mia")
    _frame(admin_client, app, albums=["trips", "art"], order="oldest")
    body = _manifest(admin_client, app)
    assert [p["id"] for p in body["photos"]] == ["u_old", "u_sun", "u_new"]
    assert body["photos"][1]["drawing"]["by"] == "Mia"


def test_with_no_repeats_the_drawings_have_a_round_of_their_own(admin_client, app):
    _album("trips", _photos(20))
    _album("art", {"sun": MARCH, "cat": MARCH}, by="Mia")
    _frame(admin_client, app, albums=["trips", "art"], rules={"no_repeats": True})
    token = app.state.ctx.panels.rotate_token("hall")[1]
    first = [p["id"] for p in _manifest(admin_client, app, token)["photos"]]
    assert {first[2], first[7]} == {"u_sun", "u_cat"}
    with without_session(admin_client) as wall:
        assert wall.post("/api/photos/shown", json={"ids": first[:8]},
                         headers={"X-Panel-Token": token}).status_code == 200
    # Both drawings shown, fourteen photos still waiting: the drawings start
    # again among the photos not yet shown, rather than waiting for the last.
    again = [p["id"] for p in _manifest(admin_client, app, token)["photos"]]
    assert {again[2], again[7]} == {"u_sun", "u_cat"}
    assert not set(again[:2]) & set(first[:8])
    assert shown.round_of("hall") == 0


def test_weave_keeps_each_order_and_loses_nothing():
    assert drawings.weave(list("abcdefg"), list("XYZ")) == list("abXcdefYgZ")
    assert drawings.weave([], list("XY")) == list("XY")
    assert drawings.weave(list("ab"), []) == list("ab")
    assert drawings.caption("Mia", "2024-03") == "Mia · March 2024"
    assert drawings.caption("Mia", "") == "Mia"
    assert drawings.month_of({"taken": "2024-13-01T00:00:00"}) == ""
    assert drawings.clean_name("x" * 90) == "x" * drawings.NAME_MOST


# --- on a TV -------------------------------------------------------------------------------


def _bundle(app, monkeypatch, **rules):
    ctx = app.state.ctx
    monkeypatch.setattr(tv_api, "appearance", ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", ctx.screensavers)
    profile = ctx.screensavers.resolve(None)
    ctx.screensavers.put(profile.model_copy(update={
        "albums": ["trips", "art"], "rules": PhotoRules(**rules)}))
    tv = {"id": "den", "room": "den", "name": "Den", "config": json.dumps({"notes": False})}
    return asyncio.run(tv_api.bundle_for(tv))


def test_a_tv_with_no_rule_on_is_sent_what_it_always_was(app, monkeypatch):
    _album("trips", _photos(5))
    _album("art", {"sun": MARCH})
    bundle = _bundle(app, monkeypatch)
    assert bundle["screensaver"] == [f"u/p{n:02d}" for n in range(5)] + ["u/sun"]
    assert bundle["screensaver_captions"] == {} and "screensaver_show" not in bundle


def test_a_tv_is_told_no_repeats_and_keeps_its_list(app, monkeypatch):
    _album("trips", _photos(5))
    _album("art", {"sun": MARCH})
    bundle = _bundle(app, monkeypatch, no_repeats=True)
    assert bundle["screensaver"] == [f"u/p{n:02d}" for n in range(5)] + ["u/sun"]
    assert bundle["screensaver_show"] == {"no_repeats": True, "ordered": False, "whole": []}


def test_a_tv_shows_drawings_whole_with_whose_and_when(app, monkeypatch):
    _album("trips", _photos(8))
    _album("art", {"sun": MARCH}, by="Mia")
    bundle = _bundle(app, monkeypatch)
    assert bundle["screensaver"][2] == "u/sun" and len(bundle["screensaver"]) == 9
    assert bundle["screensaver_captions"] == {"u/sun": "Mia · March 2024"}
    # The facts too, for the TV to word in its own language (#240).
    assert bundle["screensaver_caption_parts"] == {
        "u/sun": {"kind": "drawing", "by": "Mia", "month": "2024-03"}}
    assert bundle["screensaver_show"] == {"no_repeats": False, "ordered": True,
                                          "whole": ["u/sun"]}


def test_a_tvs_memories_lead_and_say_so():
    try:
        then = TODAY.replace(year=TODAY.year - 3)
    except ValueError:
        then = TODAY.replace(year=TODAY.year - 3, day=28)
    # Half a year from today's date: never a memory.
    far = TODAY - datetime.timedelta(days=180)
    shapes = {"i/then": {"taken": f"{then.isoformat()}T10:00:00"},
              "i/other": {"taken": f"{far.year - 2}-{far.month:02d}-15T10:00:00"}}
    refs = ["i/other", "i/then", "u/plain", "i/other"]
    out, captions, show = tv_show.arrange(
        refs, shapes, PhotoRules(memories=True, no_repeats=True), today=TODAY, salt="tv:den")
    assert out[0] == "i/then" and sorted(out) == ["i/other", "i/then", "u/plain"]
    assert captions == {"i/then": {"kind": "this_day", "year": then.year}}
    assert show == {"no_repeats": True, "ordered": True, "whole": []}
    birthday, said, _ = tv_show.arrange(
        refs, shapes, PhotoRules(birthdays=True), today=TODAY, salt="tv:den",
        birthdays={"other": "Sam"})
    assert birthday[0] == "i/other" and said == {"i/other": {"kind": "birthday", "name": "Sam"}}
    # Favor recent is a new order each day, and the same all day.
    recent = PhotoRules(favor_recent=True)
    one = tv_show.arrange(refs, shapes, recent, today=TODAY, salt="a")
    assert one == tv_show.arrange(refs, shapes, recent, today=TODAY, salt="a")
    assert one[2]["ordered"] is True
