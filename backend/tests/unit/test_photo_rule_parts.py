"""Photo rules (#122): the filters, the orders and the memory, each on its own.

Nothing here talks to Immich: a photo's shape record (pictures/shape.py) is
what Immich said about it, and the rules judge by that alone.
"""

from __future__ import annotations

import datetime

import pytest
from pydantic import ValidationError

from homeframe.pictures import rules, shape, shown
from homeframe.pictures.rules import PhotoRules, RoomPhotos

TODAY = datetime.date(2026, 12, 4)


def _entries(*ids: str) -> list[dict]:
    return [{"id": i, "url": f"/api/wallpapers/img/{i.replace('_', '/', 1)}?size=hd"} for i in ids]


# --- filters ---------------------------------------------------------------------


def test_the_filters_judge_immichs_photos_and_leave_the_rest():
    shapes = {
        "i/fav": {"w": 4, "h": 3, "fav": True, "rating": 5},
        "i/plain": {"w": 4, "h": 3, "rating": 3},
        "i/hidden": {"w": 4, "h": 3, "fav": True, "rating": 5, "arch": True},
        "v/clip": {"w": 16, "h": 9, "fav": True},
    }
    refs = ["u/upload", "b/scene.jpg", "i/fav", "i/plain", "i/hidden", "v/clip", "i/unknown"]
    # Archived photos are left out unless the household says otherwise.
    assert rules.keep(refs, shapes, PhotoRules()) == [
        "u/upload", "b/scene.jpg", "i/fav", "i/plain", "v/clip", "i/unknown"]
    assert "i/hidden" in rules.keep(refs, shapes, PhotoRules(skip_archived=False))
    # Favorites only: an upload has no favorite mark to judge and stays; an
    # Immich photo nothing is known about is not a favorite.
    assert rules.keep(refs, shapes, PhotoRules(favorites_only=True)) == [
        "u/upload", "b/scene.jpg", "i/fav", "v/clip"]
    assert rules.keep(refs, shapes, PhotoRules(min_rating=4)) == [
        "u/upload", "b/scene.jpg", "i/fav"]
    assert rules.keep(refs, shapes, PhotoRules(min_rating=3)) == [
        "u/upload", "b/scene.jpg", "i/fav", "i/plain"]


def test_a_rating_is_zero_to_five():
    with pytest.raises(ValidationError):
        PhotoRules(min_rating=6)


def test_immichs_answer_carries_the_rating_the_archive_and_the_edit():
    asset = {"id": "a", "type": "IMAGE", "isFavorite": True, "isArchived": True,
             "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024, "rating": 4}}
    kept = shape.from_immich(asset)
    assert (kept["fav"], kept["rating"], kept["arch"]) == (True, 4, True)
    assert "edit" not in kept
    # Newer servers say archived as a visibility; "rejected" (-1) is no rating.
    newer = shape.from_immich({**asset, "isArchived": False, "visibility": "archive",
                               "exifInfo": {**asset["exifInfo"], "rating": -1}})
    assert newer["arch"] is True and "rating" not in newer


def test_an_edited_photo_has_the_edits_shape_not_the_sensors():
    # Cropped to a portrait in Immich: its own width and height say so, the EXIF does not.
    asset = {"id": "a", "type": "IMAGE", "isEdited": True, "width": 1200, "height": 1600,
             "thumbhash": "abc", "exifInfo": {"exifImageWidth": 4032, "exifImageHeight": 3024}}
    edited = shape.from_immich(asset)
    assert (edited["w"], edited["h"]) == (1200, 1600)
    again = shape.from_immich({**asset, "thumbhash": "def"})
    assert edited["edit"] and again["edit"] and edited["edit"] != again["edit"]
    untouched = shape.from_immich({**asset, "isEdited": False})
    assert (untouched["w"], untouched["h"]) == (4032, 3024) and "edit" not in untouched


# --- order -----------------------------------------------------------------------


def test_favoring_recent_brings_new_photos_sooner_and_leaves_none_out():
    entries = _entries(*[f"i_new{n}" for n in range(60)], *[f"i_old{n}" for n in range(60)])
    shapes = {**{f"i/new{n}": {"taken": "2026-11-20T10:00:00"} for n in range(60)},
              **{f"i/old{n}": {"taken": "2015-06-01T10:00:00"} for n in range(60)}}
    out = rules.favoring_recent(entries, shapes, TODAY, "salt")
    assert sorted(e["id"] for e in out) == sorted(e["id"] for e in entries)
    first = [e["id"] for e in out[:40]]
    assert sum(1 for i in first if i.startswith("i_new")) >= 28
    # The same for the same day (the ETag holds), another order on another.
    assert out == rules.favoring_recent(entries, shapes, TODAY, "salt")
    assert out != rules.favoring_recent(entries, shapes, TODAY, "other")


def test_this_day_is_the_same_date_in_an_earlier_year_or_near_it():
    def of(taken):
        memory = rules.this_day({"taken": taken}, TODAY)
        return memory and (memory["kind"], memory["year"], memory["years"])

    assert of("2021-12-04T09:00:00") == ("this_day", 2021, 5)
    assert of("2023-12-06T09:00:00") == ("this_week", 2023, 3)
    assert of("2023-12-09T09:00:00") is None
    assert of("2026-12-04T09:00:00") is None, "today's own photos are not a memory"
    assert of("") is None
    # Either side of the new year, and 29 February in a year without one.
    assert rules.this_day({"taken": "2020-12-31T09:00:00"}, datetime.date(2026, 1, 2))
    assert rules.this_day({"taken": "2024-02-29T09:00:00"},
                          datetime.date(2026, 2, 28))["kind"] == "this_day"


def test_a_birthday_is_today_by_month_and_day():
    assert rules.birthday_today("2019-12-04", TODAY)
    assert not rules.birthday_today("2019-12-05", TODAY)
    assert not rules.birthday_today(None, TODAY) and not rules.birthday_today("soon", TODAY)
    assert rules.birthday_today("2020-02-29", datetime.date(2026, 2, 28))
    assert not rules.birthday_today("2020-02-29", datetime.date(2028, 2, 28))


def test_memories_come_first_birthdays_before_this_day():
    entries = _entries("i_plain", "i_week", "i_day", "u_upload", "i_sam")
    shapes = {"i/plain": {"taken": "2022-06-01T10:00:00"},
              "i/week": {"taken": "2022-12-02T10:00:00"},
              "i/day": {"taken": "2020-12-04T10:00:00"},
              "i/sam": {"taken": "2025-03-03T10:00:00"}}
    out = rules.with_memories(entries, shapes, PhotoRules(memories=True, birthdays=True),
                              TODAY, {"sam": "Sam"})
    assert [e["id"] for e in out] == ["i_sam", "i_day", "i_week", "i_plain", "u_upload"]
    assert out[0]["memory"] == {"kind": "birthday", "name": "Sam"}
    assert out[1]["memory"] == {"kind": "this_day", "year": 2020, "years": 6}
    assert "memory" not in out[3]
    # Each is asked for on its own.
    only_days = rules.with_memories(_entries("i_sam", "i_day"), shapes,
                                    PhotoRules(memories=True), TODAY, {"sam": "Sam"})
    assert [e["id"] for e in only_days] == ["i_day", "i_sam"]


def test_only_so_many_memories_lead_and_the_rest_keep_their_place():
    ids = [f"i_{n:03d}" for n in range(rules.LEAD_MOST + 5)]
    shapes = {i.replace("_", "/", 1): {"taken": "2020-12-04T10:00:00"} for i in ids}
    out = rules.with_memories(_entries(*ids), shapes, PhotoRules(memories=True), TODAY)
    assert [e["id"] for e in out] == ids and all("memory" in e for e in out)


def test_unshown_photos_come_before_the_ones_shown_longest_ago_first():
    entries = _entries("i_a", "i_b", "i_c", "i_d")
    out, left = rules.unshown_first(entries, {"i/a": 30.0, "i/c": 10.0})
    assert [e["id"] for e in out] == ["i_b", "i_d", "i_c", "i_a"] and left == 2


# --- the memory ------------------------------------------------------------------


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    shown._loaded_from = None
    return shown


def test_a_screens_memory_is_its_own_and_outlives_a_restart(memory):
    assert memory.mark("hall", ["i/a", "i/b"], now=100.0) == 2
    memory.mark("kitchen", ["i/a"], now=101.0)
    assert list(memory.seen("hall")) == ["i/a", "i/b"]
    assert list(memory.seen("kitchen")) == ["i/a"]
    # Read again from the file, as after a restart.
    memory._loaded_from = None
    assert memory.seen("hall")["i/b"] > memory.seen("hall")["i/a"]
    assert memory.new_round("hall") == 1
    assert memory.seen("hall") == {} and memory.round_of("hall") == 1
    assert memory.seen("kitchen"), "another screen's round is its own"
    memory.forget("kitchen")
    assert memory.seen("kitchen") == {}


def test_the_memory_keeps_only_so_many(memory, monkeypatch):
    monkeypatch.setattr(shown, "MOST", 3)
    memory.mark("hall", ["i/a", "i/b", "i/c"], now=1.0)
    memory.mark("hall", ["i/d"], now=2.0)
    assert sorted(memory.seen("hall")) == ["i/b", "i/c", "i/d"]


# --- a room's photos --------------------------------------------------------------


def test_a_rooms_photos_are_albums_or_another_rooms():
    assert not RoomPhotos().set
    assert RoomPhotos(albums=["trips", "trips"]).albums == ["trips"]
    assert RoomPhotos(same_as="kitchen").set
    with pytest.raises(ValidationError):
        RoomPhotos(albums=["Not An Id"])
    with pytest.raises(ValidationError):
        RoomPhotos(leave_out=["not a person id!"])
