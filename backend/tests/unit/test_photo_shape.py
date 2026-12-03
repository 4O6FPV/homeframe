"""A photo's shape and whether it fits a screen (pictures/shape.py, #83)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from homeframe.pictures import shape

PORTRAIT_SCREEN = (1080, 1920)
WALL = (1920, 1080)

# --- the shape, upright -------------------------------------------------------------


@pytest.mark.parametrize(("orientation", "expected"), [
    (None, (5712, 4284)), ("1", (5712, 4284)), (1, (5712, 4284)), ("3", (5712, 4284)),
    ("5", (4284, 5712)), ("6", (4284, 5712)), (7, (4284, 5712)), ("8", (4284, 5712)),
    ("nonsense", (5712, 4284)),
])
def test_a_quarter_turn_in_exif_swaps_width_and_height(orientation, expected) -> None:
    assert shape.upright(5712, 4284, orientation) == expected


@pytest.mark.parametrize("bad", [(0, 10), (10, None), ("x", 3), (-4, 3)])
def test_no_size_is_no_shape(bad) -> None:
    assert shape.upright(*bad) is None


def test_an_immich_phone_photo_held_upright_is_a_portrait() -> None:
    # As Immich 3 answers for an iPhone HEIC taken upright: the sensor's
    # landscape size, orientation 6.
    asset = {"id": "a", "width": 4284, "height": 5712, "isFavorite": True,
             "localDateTime": "2026-11-19T05:36:00.488Z",
             "people": [{"name": "Alex"}, {"name": ""}],
             "exifInfo": {"exifImageWidth": 5712, "exifImageHeight": 4284, "orientation": "6"}}
    found = shape.from_immich(asset)
    assert (found["w"], found["h"]) == (4284, 5712)
    assert found["mp"] == 24.5 and found["fav"] is True and found["people"] == 1
    assert found["taken"] == "2026-11-19T05:36:00"
    assert shape.aspect(found) == 0.75


def test_without_exif_immichs_own_upright_size_is_used() -> None:
    found = shape.from_immich({"id": "b", "width": 1080, "height": 1920, "exifInfo": None})
    assert (found["w"], found["h"]) == (1080, 1920) and "fav" not in found
    assert shape.from_immich({"id": "c"}) is None


def test_a_files_shape_is_read_from_its_header_turned_by_its_exif(tmp_path) -> None:
    image = Image.new("RGB", (400, 300))
    exif = Image.Exif()
    exif[0x0112] = 6
    image.save(tmp_path / "turned.jpg", exif=exif)
    found = shape._from_file(str(tmp_path / "turned.jpg"))
    assert (found["w"], found["h"]) == (300, 400)
    assert shape._from_file(str(tmp_path / "missing.jpg")) is None


def test_shapes_are_kept_and_read_back(tmp_path) -> None:
    cache = str(tmp_path / "cache")
    shape.remember(cache, [("i/a", shape.make(3000, 4000)), ("i/b", None)])
    shape._loaded_from = None  # as after a restart
    assert shape.known(cache, "i/a") == {"w": 3000, "h": 4000, "mp": 12.0}
    assert shape.known(cache, "i/b") is None


# --- does it fit? -------------------------------------------------------------------


def test_a_portrait_photo_fits_a_portrait_screen_and_a_landscape_one_does_not() -> None:
    assert shape.judge(shape.make(3024, 4032), PORTRAIT_SCREEN)["fits"]      # 3:4
    assert shape.judge(shape.make(2160, 3840), PORTRAIT_SCREEN)["fits"]      # 9:16
    assert not shape.judge(shape.make(4032, 3024), PORTRAIT_SCREEN)["fits"]  # 4:3
    assert not shape.judge(shape.make(2000, 2000), PORTRAIT_SCREEN)["fits"]  # square
    # The other way up on a landscape wall.
    assert shape.judge(shape.make(4032, 3024), WALL)["fits"]
    assert not shape.judge(shape.make(3024, 4032), WALL)["fits"]


def test_the_exif_turn_decides_the_fit() -> None:
    sensor = {"exifImageWidth": 5712, "exifImageHeight": 4284}
    upright = shape.from_immich({"exifInfo": {**sensor, "orientation": "6"}})
    level = shape.from_immich({"exifInfo": {**sensor, "orientation": "1"}})
    assert shape.judge(upright, PORTRAIT_SCREEN)["fits"]
    assert not shape.judge(level, PORTRAIT_SCREEN)["fits"]


def test_the_fit_limit_is_the_frames_crop_limit() -> None:
    # pages/frame-look.js CROP_LIMIT: a photo that fits is cropped, never filled.
    look = Path(__file__).resolve().parents[3] / "frontend/src/pages/frame-look.js"
    assert f"CROP_LIMIT = {shape.FIT_TOLERANCE}" in look.read_text()


def test_a_photo_too_small_for_the_screen_does_not_fit() -> None:
    small = shape.judge(shape.make(450, 800), PORTRAIT_SCREEN)
    assert small["closeness"] == 1.0 and not small["fits"]
    # About 70% of the screen's pixels is enough.
    assert shape.judge(shape.make(760, 1351), PORTRAIT_SCREEN)["fits"]
    assert not shape.judge(shape.make(740, 1316), PORTRAIT_SCREEN)["fits"]


def test_two_portraits_side_by_side_fit_a_wide_screen() -> None:
    tall = {"u/a": shape.make(3024, 4032), "u/b": shape.make(1512, 2688)}
    assert shape.choose(list(tall), tall, "only", WALL, pair=True) == ["u/a", "u/b"]
    # Without pairing, or with only one portrait to pair, they do not.
    assert shape.choose(list(tall), tall, "only", WALL, pair=False) == []
    one = {"u/a": tall["u/a"]}
    assert shape.choose(["u/a"], one, "only", WALL, pair=True) == []
    # A portrait screen is not wide: no pairs there.
    assert not shape.judge(tall["u/a"], PORTRAIT_SCREEN, pair=True)["paired"]


def _mixed() -> dict[str, dict | None]:
    return {
        "u/wide": shape.make(4032, 3024),
        "u/tall": shape.make(3024, 4032),
        "u/unknown": None,
        "u/tall2": shape.make(2160, 3840),
    }


def test_every_photo_with_all() -> None:
    shapes = _mixed()
    assert shape.choose(list(shapes), shapes, "all", PORTRAIT_SCREEN) == list(shapes)


def test_only_keeps_the_ones_that_fit_in_their_order() -> None:
    shapes = _mixed()
    assert shape.choose(list(shapes), shapes, "only", PORTRAIT_SCREEN) == ["u/tall", "u/tall2"]


def test_prefer_falls_back_to_every_photo_when_none_fits() -> None:
    shapes = _mixed()
    assert shape.choose(list(shapes), shapes, "prefer", PORTRAIT_SCREEN) == ["u/tall", "u/tall2"]
    wide = {"u/wide": shapes["u/wide"], "u/unknown": None}
    assert shape.choose(list(wide), wide, "prefer", PORTRAIT_SCREEN) == ["u/wide", "u/unknown"]
    assert shape.choose(list(wide), wide, "only", PORTRAIT_SCREEN) == []


def test_ranked_by_fit_then_sharpness_then_favorites_then_newest() -> None:
    shapes = {
        "i/wide": shape.make(4032, 3024, favorite=True),
        "i/old": shape.make(2160, 3840, taken="2019-01-01T00:00:00"),
        "i/new": shape.make(2160, 3840, taken="2025-01-01T00:00:00"),
        "i/fav": shape.make(2160, 3840, favorite=True, taken="2018-01-01T00:00:00"),
        "i/soft": shape.make(800, 1422),
        "i/sharp34": shape.make(3024, 4032),
    }
    order = [row["ref"] for row in shape.rank(list(shapes), shapes, PORTRAIT_SCREEN)]
    # The closest shape first; among the same shape the sharper.
    assert order == ["i/fav", "i/new", "i/old", "i/soft", "i/sharp34", "i/wide"]
    top = shape.rank(list(shapes), shapes, PORTRAIT_SCREEN)[0]
    assert top["fits"] and top["fav"] and (top["w"], top["h"]) == (2160, 3840)


# --- the crawl's portrait Frame (tools/uiqa/crawl/gate.py frame-fit) -----------------


def test_the_crawls_portrait_frame_gets_what_the_server_would_choose() -> None:
    fixture = Path(__file__).resolve().parents[3] / "frontend/src/harness/frame-fit.json"
    data = json.loads(fixture.read_text())
    shapes = {p["ref"]: shape.make(p["w"], p["h"]) for p in data["photos"]}
    chosen = shape.choose([p["ref"] for p in data["photos"]], shapes, "only",
                          tuple(data["screen"]), pair=True)
    assert chosen == data["only"]
