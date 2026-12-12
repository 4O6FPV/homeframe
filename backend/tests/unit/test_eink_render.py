"""E-ink pictures: sizes, grays, dithering, crisp text, the files a panel reads.

Golden images live in tests/eink_golden/. They are compared with a small
tolerance (FreeType's hinting can move a pixel between builds); set
HOMEFRAME_EINK_GOLDEN=write to redraw them after a deliberate change, and look
at them before committing.
"""

from __future__ import annotations

import io
import os
import struct
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from homeframe.eink.dither import floyd_steinberg, grey_values, ordered, quantize_nearest
from homeframe.eink.face import Face, State, Weather, clock, sample_face
from homeframe.eink.render import (
    BLACK,
    Canvas,
    Spec,
    encode,
    fit,
    font,
    render,
    render_pairing,
    wrap,
)

GOLDEN = Path(__file__).resolve().parent.parent / "eink_golden"
DRAWN_AT = datetime(2026, 10, 31, 14, 5)
# A pixel or two of hinting drift is fine; a moved block of text is not.
TOLERANCE = 0.004


def face() -> Face:
    return sample_face(DRAWN_AT)


def _differing(a: Image.Image, b: Image.Image) -> float:
    diff = ImageChops.difference(a.convert("L"), b.convert("L")).point(lambda v: 255 if v else 0)
    return sum(1 for v in diff.getdata() if v) / (a.width * a.height)


@pytest.mark.parametrize(
    ("name", "spec"),
    [
        ("trmnl-og-800x480-1bit", Spec(800, 480, 2)),
        ("trmnl-og-800x480-4grey", Spec(800, 480, 4)),
        ("trmnl-x-1872x1404-16grey", Spec(1872, 1404, 16)),
        ("strip-296x128-1bit", Spec(296, 128, 2)),
        ("portrait-480x800-1bit", Spec(480, 800, 2)),
    ],
)
def test_the_sample_face_matches_its_golden_image(name: str, spec: Spec) -> None:
    image = render(face(), spec)
    assert image.size == (spec.width, spec.height)
    path = GOLDEN / f"{name}.png"
    if os.environ.get("HOMEFRAME_EINK_GOLDEN") == "write":
        GOLDEN.mkdir(exist_ok=True)
        image.save(path)
    golden = Image.open(path)
    assert golden.size == image.size
    assert _differing(image, golden) <= TOLERANCE, f"{name} drifted from its golden image"


def test_drawing_is_deterministic() -> None:
    spec = Spec(800, 480, 4)
    first, _ = encode(render(face(), spec), "png", 4)
    second, _ = encode(render(face(), spec), "png", 4)
    assert first == second


@pytest.mark.parametrize("levels", [2, 4, 16])
def test_only_the_panels_own_greys_are_used(levels: int) -> None:
    image = render(face(), Spec(800, 480, levels)).convert("L")
    used = {value for _, value in image.getcolors(256)}
    assert used <= set(grey_values(levels))
    # And the face really uses black and white.
    assert {0, 255} <= used


def test_a_one_bit_panel_gets_a_one_bit_image() -> None:
    assert render(face(), Spec(800, 480, 2)).mode == "1"
    assert render(face(), Spec(800, 480, 16)).mode == "L"


# --- dithering ----------------------------------------------------------------


def _flat(value: int, size=(64, 64)) -> Image.Image:
    return Image.new("L", size, value)


@pytest.mark.parametrize("method", [ordered, floyd_steinberg])
def test_black_and_white_survive_dithering_untouched(method) -> None:
    for levels in (2, 4, 16):
        assert set(method(_flat(0), levels).getdata()) == {0}
        assert set(method(_flat(255), levels).getdata()) == {255}


@pytest.mark.parametrize("method", [ordered, floyd_steinberg])
def test_a_mid_grey_on_one_bit_is_about_half_ink(method) -> None:
    out = method(_flat(128), 2)
    white = sum(1 for v in out.getdata() if v == 255) / (64 * 64)
    assert set(out.getdata()) == {0, 255}
    assert 0.4 < white < 0.6


def test_ordered_dithering_mixes_only_the_two_nearest_greys() -> None:
    # 128 on a 4-grey panel (0, 85, 170, 255) is between 85 and 170.
    assert set(ordered(_flat(128), 4).getdata()) == {85, 170}
    # A gray the panel has is left as it is.
    assert set(ordered(_flat(170), 4).getdata()) == {170}


def test_ordered_dithering_is_a_stable_pattern() -> None:
    # The same gray makes the same dots every time and everywhere (8x8 tiles).
    out = ordered(_flat(100, (32, 32)), 2)
    assert out.crop((0, 0, 8, 8)).tobytes() == out.crop((16, 8, 24, 16)).tobytes()


def test_quantizing_never_dithers() -> None:
    gradient = Image.linear_gradient("L").resize((64, 64))
    out = quantize_nearest(gradient, 4)
    # Every row of a vertical gradient is one gray: no dots.
    for y in range(64):
        assert len(set(out.crop((0, y, 64, y + 1)).getdata())) == 1


# --- text stays crisp ----------------------------------------------------------


@pytest.mark.parametrize("levels", [2, 4])
def test_text_over_a_dithered_fill_is_solid_not_dotted(levels: int) -> None:
    spec = Spec(300, 100, levels)
    canvas = Canvas(spec)
    canvas.fill((0, 0, 299, 99), 140)  # a gray that dithers on both panels
    canvas.text((10, 20), "Hamburg", font("bold", 48))
    out = canvas.image().convert("L")
    # Where the glyphs are fully inked, the picture is black: never a pattern.
    mask = canvas.mask.point(lambda v: 255 if v == 255 else 0)
    inked = [p for p, m in zip(out.getdata(), mask.getdata(), strict=True) if m]
    assert inked and set(inked) == {BLACK}
    # And the fill around them is dithered (more than one gray).
    background = out.crop((250, 0, 300, 100))
    assert len(set(background.getdata())) > 1


def test_one_bit_text_is_drawn_without_anti_aliasing() -> None:
    canvas = Canvas(Spec(200, 64, 2))
    canvas.text((5, 5), "Crisp", font("regular", 30))
    assert set(canvas.mask.getdata()) <= {0, 255}


def test_grey_panels_keep_anti_aliased_edges_on_their_own_greys() -> None:
    canvas = Canvas(Spec(200, 64, 16))
    canvas.text((5, 5), "Smooth", font("regular", 30))
    values = set(canvas.image().getdata())
    assert len(values) > 2  # edges in between black and white
    assert values <= set(grey_values(16))


# --- text fitting ----------------------------------------------------------------


def test_fit_ellipsizes_to_the_width() -> None:
    f = font("regular", 20)
    text = "A long event title that will not fit in the column"
    cut = fit(text, f, 150)
    assert cut.endswith("…")
    assert f.getlength(cut) <= 150
    assert fit("Short", f, 150) == "Short"


def test_wrap_keeps_to_the_line_count() -> None:
    f = font("regular", 20)
    lines = wrap("one two three four five six seven eight nine ten eleven", f, 120, 2)
    assert len(lines) == 2
    assert all(f.getlength(line) <= 120 for line in lines)
    assert lines[-1].endswith("…")


def test_clock_follows_the_house_setting() -> None:
    assert clock(datetime(2026, 1, 1, 14, 5), True) == "2:05 pm"
    assert clock(datetime(2026, 1, 1, 18, 0), True) == "6 pm"
    assert clock(datetime(2026, 1, 1, 0, 30), True) == "12:30 am"
    assert clock(datetime(2026, 1, 1, 14, 5), False) == "14:05"


# --- what the face says ------------------------------------------------------------


def _ink_in(image: Image.Image, box) -> int:
    return sum(1 for v in image.convert("L").crop(box).getdata() if v == 0)


def test_an_alert_is_a_black_band_across_the_top() -> None:
    with_alert = render(face(), Spec(800, 480, 2))
    without = render(Face(**{**face().__dict__, "alerts": []}), Spec(800, 480, 2))
    band = (200, 25, 780, 55)  # right of the text: the band's own black
    assert _ink_in(with_alert, band) > 0.9 * 580 * 30
    assert _ink_in(without, band) < 0.1 * 580 * 30


def test_the_daily_note_is_a_band_above_the_footer() -> None:
    plain = Face(**{**face().__dict__, "note": None})
    noted = Face(**{**plain.__dict__, "daily_note": "A note for the day " * 10})
    for spec in (Spec(800, 480, 2), Spec(800, 480, 4), Spec(480, 800, 2), Spec(1872, 1404, 16),
                 Spec(296, 128, 2)):
        assert render(noted, spec).size == (spec.width, spec.height)
    with_note = render(noted, Spec(800, 480, 2))
    without = render(plain, Spec(800, 480, 2))
    band = (60, 390, 740, 432)  # between the columns' foot and the footer
    assert _ink_in(with_note, band) > 400
    assert _ink_in(without, band) < 50
    # The footer stays where it was, and the columns give way to the band.
    footer = (20, 440, 780, 470)
    assert _ink_in(with_note, footer) == _ink_in(without, footer)


def test_a_long_daily_note_is_cut_to_one_line_inside_the_margins() -> None:
    noted = Face(title="Home", drawn_at=DRAWN_AT, daily_note="word " * 60)
    image = render(noted, Spec(800, 480, 2))
    assert _ink_in(image, (0, 380, 20, 440)) == 0
    assert _ink_in(image, (780, 380, 800, 440)) == 0


def test_slanted_text_leans_right_and_stays_centred() -> None:
    c = Canvas(Spec(400, 100, 2))
    c.text((200, 50), "IIIIII", font("bold", 40), anchor="mm", slant=0.25)
    image = c.image().convert("L")
    rows = [[x for x in range(400) if image.getpixel((x, y)) == 0] for y in (40, 60)]
    top, foot = rows
    assert top and foot and min(top) > min(foot)  # the top is further right
    middle = (min(top) + max(foot)) / 2
    assert abs(middle - 200) < 12


def test_a_thin_face_still_draws(tmp_path) -> None:
    thin = Face(title="Home", drawn_at=DRAWN_AT, problem="Home Assistant is not reachable")
    for spec in (Spec(800, 480), Spec(296, 128), Spec(480, 800), Spec(1872, 1404, 16)):
        assert render(thin, spec).size == (spec.width, spec.height)


def test_every_weather_icon_draws() -> None:
    for icon in ("sunny", "clear-night", "partlycloudy", "cloudy", "fog", "rainy", "pouring",
                 "snowy", "snowy-rainy", "lightning", "lightning-rainy", "hail", "windy",
                 "exceptional", "something-new"):
        sky = Face(title="Home", drawn_at=DRAWN_AT, weather=Weather("3°", "Sky", icon))
        assert render(sky, Spec(800, 480)).size == (800, 480)


def test_attention_states_are_inverted() -> None:
    shown = Face(title="Home", drawn_at=DRAWN_AT,
                 states=[State("Garage", "Open", attention=True)])
    image = render(shown, Spec(800, 480, 2))
    # The pill sits at the right edge of the house column.
    right = image.convert("L").crop((700, 150, 780, 220))
    assert sum(1 for v in right.getdata() if v == 0) > 600


def test_the_pairing_picture_shows_its_code() -> None:
    a = render_pairing("ABC234", Spec(800, 480))
    b = render_pairing("XYZ789", Spec(800, 480))
    assert _differing(a, b) > 0.005
    assert render_pairing("ABC234", Spec(296, 128)).size == (296, 128)


# --- files ---------------------------------------------------------------------------


def _png_depth(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return data[24], data[25]  # bit depth, color type


def test_one_bit_png_and_bmp() -> None:
    image = render(face(), Spec(800, 480, 2))
    png, media = encode(image, "png", 2)
    assert media == "image/png"
    assert _png_depth(png) == (1, 0)
    # The TRMNL OG's limit is 90,000 bytes.
    assert len(png) < 90_000
    bmp, media = encode(image, "bmp", 2)
    assert media == "image/bmp"
    assert bmp[:2] == b"BM"
    width, height = struct.unpack("<ii", bmp[18:26])
    bits = struct.unpack("<H", bmp[28:30])[0]
    assert (width, abs(height), bits) == (800, 480, 1)


@pytest.mark.parametrize(("levels", "bits"), [(4, 2), (16, 4)])
def test_grey_pngs_are_indexed_at_the_panels_depth(levels: int, bits: int) -> None:
    image = render(face(), Spec(1872, 1404, levels))
    png, _ = encode(image, "png", levels)
    assert _png_depth(png) == (bits, 3)
    # The TRMNL X's limit is 750,000 bytes.
    assert len(png) < 750_000
    back = Image.open(io.BytesIO(png)).convert("L")
    assert back.tobytes() == image.convert("L").tobytes()


def test_bmp_is_refused_for_greys() -> None:
    with pytest.raises(ValueError):
        encode(render(face(), Spec(800, 480, 4)), "bmp", 4)


def test_impossible_sizes_and_levels_are_refused() -> None:
    with pytest.raises(ValueError):
        Spec(10, 10)
    with pytest.raises(ValueError):
        Spec(800, 480, 3)


#: Drawn in a fresh process, so its peak memory is the render's and nothing else's.
_LARGEST = """
import resource, sys, time
from datetime import datetime
from homeframe.eink.face import sample_face
from homeframe.eink.render import Spec, encode, render
face = sample_face(datetime(2026, 10, 31, 14, 5))
render(face, Spec(800, 480, 2))  # fonts and caches loaded before the measure
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
started = time.monotonic()
spec = Spec(1860, 2480, 16, "floyd")
image = render(face, spec)
png, _ = encode(image, "png8", 16)
took = time.monotonic() - started
grew = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
print(image.size[0], image.size[1], len(png), round(took, 2), grew // 1024)
"""


def test_the_largest_size_a_kindle_scribe_is_drawn_whole_in_bounded_time_and_memory() -> None:
    """MAX_SIZE is 2560 for the Kindle Scribe (1860x2480 upright): its own pixels,
    16 grays and the costlier dither, timed and its peak memory read in a process
    of its own. The bounds are a few times what it takes, for a busy machine."""
    import subprocess
    import sys

    out = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-c", _LARGEST], capture_output=True, text=True, timeout=120, check=True
    ).stdout.split()
    width, height, png_bytes, grew_mb = int(out[0]), int(out[1]), int(out[2]), int(out[4])
    seconds = float(out[3])
    note = f"{seconds} s, +{grew_mb} MB peak, {png_bytes} bytes"
    assert (width, height) == (1860, 2480), note
    assert seconds < 20, note
    assert grew_mb < 200, note
    assert png_bytes < 4_000_000, note
    # The limit itself: 2560 drawn, one more refused.
    assert render(face(), Spec(2560, 64)).size == (2560, 64)
    with pytest.raises(ValueError):
        Spec(2561, 1440)


def test_the_trip_countdown_sits_under_the_date_in_the_header() -> None:
    plain = Face(**{**face().__dict__, "trip": None})
    counted = Face(**{**plain.__dict__, "trip": "Vietnam · day 3 of 15"})
    for spec in (Spec(800, 480, 2), Spec(800, 480, 4), Spec(480, 800, 2), Spec(1872, 1404, 16),
                 Spec(296, 128, 2)):
        assert render(counted, spec).size == (spec.width, spec.height)
    with_trip = render(counted, Spec(800, 480, 2))
    without = render(plain, Spec(800, 480, 2))
    line = (20, 151, 420, 174)  # under the date, left of the weather, above the rule
    assert _ink_in(with_trip, line) > 300
    assert _ink_in(without, line) == 0
    # The rest of the face does not move for it.
    columns = (20, 200, 780, 440)
    assert _ink_in(with_trip, columns) == _ink_in(without, columns)


def test_a_long_trip_name_stops_short_of_the_weather() -> None:
    counted = Face(**{**face().__dict__, "trip": "A very long trip name " * 8})
    image = render(counted, Spec(800, 480, 2))
    weather_column = (590, 151, 780, 174)  # the weather, right of where the line stops
    plain = render(Face(**{**face().__dict__, "trip": None}), Spec(800, 480, 2))
    assert _ink_in(image, weather_column) == _ink_in(plain, weather_column)


def test_a_strip_says_the_trip_when_the_calendar_is_empty() -> None:
    bare = Face(title="Home", drawn_at=DRAWN_AT, trip="Vietnam in 4 days")
    image = render(bare, Spec(296, 128, 2))
    assert _ink_in(image, (8, 60, 288, 120)) > 100


def test_the_wake_clock_and_trash_day_go_under_the_date_and_the_header_grows() -> None:
    from homeframe.eink.face import OkWake

    plain = Face(**{**face().__dict__, "trip": None})
    full = Face(**{**plain.__dict__, "okwake": OkWake("night", "Still sleep time · up at 7 am"),
                   "trip": "Vietnam in 4 days", "trash": "Trash goes out tomorrow"})
    for spec in (Spec(800, 480, 2), Spec(800, 480, 4), Spec(480, 800, 2), Spec(296, 128, 2)):
        assert render(full, spec).size == (spec.width, spec.height)
    drawn = render(full, Spec(800, 480, 2))
    without = render(plain, Spec(800, 480, 2))
    for line in ((20, 151, 420, 174), (20, 179, 420, 202), (20, 207, 420, 230)):
        assert _ink_in(drawn, line) > 200
    assert _ink_in(without, (20, 151, 420, 174)) == 0
    # The header grew two lines: what follows starts lower.
    assert _ink_in(drawn, (20, 179, 420, 230)) != _ink_in(without, (20, 179, 420, 230))
    for stage in ("almost", "ok"):
        sunny = Face(**{**plain.__dict__, "okwake": OkWake(stage, "OK to get up")})
        assert _ink_in(render(sunny, Spec(800, 480, 2)), (20, 151, 420, 174)) > 100


def test_a_strip_in_a_child_s_room_says_the_clock_first() -> None:
    from homeframe.eink.face import OkWake

    bare = Face(title="Home", drawn_at=DRAWN_AT, events=face().events,
                okwake=OkWake("ok", "OK to get up"))
    image = render(bare, Spec(296, 128, 2))
    plain = render(Face(title="Home", drawn_at=DRAWN_AT, events=face().events), Spec(296, 128, 2))
    assert _ink_in(image, (8, 60, 288, 120)) != _ink_in(plain, (8, 60, 288, 120))


def test_large_text_changes_the_lists_and_leaves_the_default_alone() -> None:
    spec = Spec(800, 480, 2, "ordered")
    plain = render(face(), spec)
    assert _differing(plain, render(face(), spec, large_text=False)) == 0
    large = render(face(), spec, large_text=True)
    assert large.size == plain.size
    assert _differing(plain, large) > 0.01


def test_large_text_keeps_the_header_where_it_is() -> None:
    import dataclasses

    spec = Spec(800, 480, 2, "ordered")
    calm = dataclasses.replace(face(), alerts=[])
    plain = render(calm, spec).convert("L")
    large = render(calm, spec, large_text=True).convert("L")
    # The day heading (top-left) is not part of the lists: it does not move.
    header = (20, 10, 360, 80)
    assert _differing(plain.crop(header), large.crop(header)) == 0
