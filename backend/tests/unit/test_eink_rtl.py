"""E-ink faces in Arabic: the Arabic face, shaping, right-to-left order and layout.

Shaping needs libraqm (with FriBiDi), which Pillow loads when the system has
it: the production image does, a bare test image may not. The tests that look
at joined letters skip without it; everything else holds either way.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageOps

from homeframe.eink import text as script
from homeframe.eink import words
from homeframe.eink.data import doors_from, events_from, weather_from
from homeframe.eink.face import Event, Face, Person, State, Weather, sample_face
from homeframe.eink.render import Canvas, Spec, fit, font, length, render, weather_icon

GOLDEN = Path(__file__).resolve().parent.parent / "eink_golden"
DRAWN_AT = datetime(2026, 10, 31, 14, 5)
TOLERANCE = 0.004
needs_raqm = pytest.mark.skipif(not script.RAQM, reason="Pillow has no libraqm here")


def arabic_face(locale: str = "ar") -> Face:
    """The sample household, said in Arabic (a Latin name or two left in)."""
    return Face(
        title="المطبخ",
        drawn_at=DRAWN_AT,
        locale=locale,
        # As data.py says them: in the tag's digits, the degree after the number.
        weather=Weather(words.digits("12°", locale), "غائم جزئيًا", "partlycloudy",
                        high=words.digits("14°", locale), low=words.digits("6°", locale)),
        events=[
            Event("اليوم 3:30 م", "درس السباحة"),
            Event("اليوم 6:30 م", "عشاء مع الجيران"),
            Event("غدًا", "إخراج القمامة"),
            Event("الاثنين 8:15 ص", "طبيب الأسنان — Sam"),
        ],
        people=[Person("Alex", True), Person("سامي", False)],
        states=[State("الباب الأمامي", "مقفل"), State("المرآب", "مفتوح", attention=True)],
        alerts=["باب الفريزر مفتوح — 12 دقيقة"],
        note="اشترِ الحليب والخبز في طريق العودة",
        trip="لشبونة بعد 12 يومًا",
        battery=82,
    )


def _ink_box(image: Image.Image) -> tuple[int, int, int, int] | None:
    return ImageOps.invert(image.convert("L")).getbbox()


# --- the Arabic face, and where it is used -----------------------------------------


def test_arabic_letters_get_the_arabic_face_and_latin_keeps_its_own() -> None:
    f = font("regular", 24)
    runs = script.runs("موعد مع Sam", f, rtl=True)
    faces = {run.text.strip(): run.font.getname()[0] for run in runs if run.text.strip()}
    assert faces["Sam"] == "Inter"
    assert faces["موعد مع"] == "Noto Sans Arabic"
    assert script.runs("Kitchen", f, rtl=True)[0].font is f


def test_the_arabic_face_follows_the_weight() -> None:
    assert script.runs("مرحبا", font("bold", 20), rtl=True)[0].font.getname()[1] == "Bold"
    assert script.runs("مرحبا", font("regular", 20), rtl=True)[0].font.getname()[1] == "Regular"


def test_arabic_is_drawn_in_glyphs_not_in_missing_boxes() -> None:
    word = "مرحبا"
    c = Canvas(Spec(300, 80, 2), rtl=False)
    c.text((10, 10), word, font("regular", 30))
    tofu = Canvas(Spec(300, 80, 2), rtl=False)
    tofu._ink.text((10, 10), word, font=font("regular", 30), fill=0)  # Inter alone: .notdef
    assert c.mask.getbbox() is not None
    assert c.ink.tobytes() != tofu.ink.tobytes()


def test_a_font_is_loaded_once() -> None:
    a = script.runs("مرحبا", font("regular", 21), rtl=True)[0].font
    b = script.runs("سلام", font("regular", 21), rtl=True)[0].font
    assert a is b


# --- shaping -------------------------------------------------------------------------


@needs_raqm
def test_a_joined_word_is_shaped_not_a_row_of_letters() -> None:
    f = script.arabic_font(False, 40)
    word = "مرحبا"
    joined = f.getlength(word, direction="rtl", language="ar")
    alone = sum(f.getlength(ch, direction="rtl", language="ar") for ch in word)
    assert joined != alone
    # The joined word's glyphs are not the isolated letters side by side.
    c = Canvas(Spec(300, 80, 2), rtl=True)
    c.text((10, 10), word, font("regular", 40))
    apart = Canvas(Spec(300, 80, 2), rtl=True)
    apart.text((10, 10), "‌".join(word), font("regular", 40))  # ZWNJ: no joining
    assert c.mask.tobytes() != apart.mask.tobytes()


@needs_raqm
def test_measuring_uses_the_same_shaping_as_drawing() -> None:
    f = font("regular", 30)
    text = "درس السباحة"
    c = Canvas(Spec(400, 80, 2), rtl=False)
    c.text((10, 10), text, f)
    box = c.mask.getbbox()
    assert box is not None
    assert abs((box[2] - box[0]) - length(text, f)) <= 6


def test_without_shaping_arabic_still_reads_right_to_left(monkeypatch) -> None:
    monkeypatch.setattr(script, "RAQM", False)
    run = script.runs("مرحبا", font("regular", 20), rtl=True)[0]
    assert run.font.getname()[0] == "Noto Sans Arabic"
    assert not run.shaped and run.kwargs() == {}
    assert run.drawn == "ابحرم"  # display order, left to right


def test_fitting_arabic_keeps_to_the_width() -> None:
    f = font("regular", 20)
    cut = fit("نادي الكتاب في المكتبة، أحضروا الرواية الطويلة", f, 150)
    assert cut.endswith("…")
    assert length(cut, f) <= 150


# --- order (the bidirectional algorithm) ----------------------------------------------


def _visual(text: str, rtl: bool = True) -> list[str]:
    return [run.text for run in script.runs(text, font("regular", 20), rtl)]


def test_a_day_and_its_month_read_right_to_left() -> None:
    # "31 أكتوبر": the day is read first, so it is drawn rightmost.
    assert _visual("31 أكتوبر") == ["أكتوبر", " ", "31"]


def test_a_time_inside_arabic_keeps_its_digits_in_order() -> None:
    assert _visual("اليوم 3:30 م") == [" م", "3:30", "اليوم "]


def test_a_latin_name_inside_arabic_stays_left_to_right() -> None:
    assert _visual("طبيب الأسنان — Sam") == ["Sam", "— ", "طبيب الأسنان "]


def test_arabic_inside_an_english_line_is_reordered_in_place() -> None:
    assert _visual("Dinner at مطعم سلام tonight", rtl=False) == [
        "Dinner at ", "مطعم سلام", " ", "tonight"]


def test_percent_with_western_digits_stays_on_the_right_as_intl_has_it() -> None:
    said = words.word("ar", "battery", percent=82)
    assert said == "البطارية 82‎%‎"
    assert _visual(said) == ["82", "%", "البطارية "]  # % in Inter, read after the number
    assert words.word("ar-EG", "battery", percent=82) == "البطارية ٨٢٪"


# --- the layout, mirrored ------------------------------------------------------------


def test_an_rtl_house_sets_the_day_against_the_right_margin() -> None:
    thin = Face(title="المطبخ", drawn_at=DRAWN_AT, locale="ar")
    english = Face(title="Kitchen", drawn_at=DRAWN_AT)
    header = (0, 0, 800, 70)
    ar_box = _ink_box(render(thin, Spec(800, 480, 2)).crop(header))
    en_box = _ink_box(render(english, Spec(800, 480, 2)).crop(header))
    assert ar_box and en_box
    assert 770 <= ar_box[2] <= 781  # hugs the right margin (20 px)
    assert ar_box[0] > 400  # and nothing at the left
    assert en_box[0] <= 25  # English: the left margin, as ever


def test_an_rtl_footer_puts_the_update_time_on_the_left() -> None:
    thin = Face(title="المطبخ", drawn_at=DRAWN_AT, locale="ar", battery=50)
    footer = render(thin, Spec(800, 480, 2)).crop((0, 440, 800, 480))
    left, right = footer.crop((0, 0, 400, 40)), footer.crop((400, 0, 800, 40))
    assert _ink_box(left) is not None and _ink_box(right) is not None
    left_box = _ink_box(left)
    assert left_box is not None and left_box[0] <= 25


def test_shapes_are_mirrored_about_the_middle() -> None:
    c = Canvas(Spec(200, 100, 2), rtl=True)
    c.rect((10, 10, 29, 19), fill=0)
    assert c.mask.getbbox() == (170, 10, 190, 20)


def test_the_weather_icon_is_never_mirrored() -> None:
    sky = Weather("3°", "Sky", "partlycloudy")
    rtl = Canvas(Spec(400, 120, 4), rtl=True)
    weather_icon(rtl, sky, (20, 10, 86, 76))
    ltr = Canvas(Spec(400, 120, 4), rtl=False)
    weather_icon(ltr, sky, (313, 10, 379, 76))  # where the RTL one lands
    assert ImageChops.difference(rtl.image(), ltr.image()).getbbox() is None
    flipped = ImageOps.mirror(ltr.image())
    at_home = Canvas(Spec(400, 120, 4), rtl=False)
    weather_icon(at_home, sky, (20, 10, 86, 76))
    assert ImageChops.difference(flipped, at_home.image()).getbbox() is not None


def test_text_itself_is_not_mirrored() -> None:
    ltr = Canvas(Spec(300, 64, 2), rtl=False)
    ltr.text((290, 10), "Kitchen", font("bold", 24), anchor="ra")
    rtl = Canvas(Spec(300, 64, 2), rtl=True)
    rtl.text((10, 10), "Kitchen", font("bold", 24))  # "la" lands as "ra" at 290
    assert ltr.mask.tobytes() == rtl.mask.tobytes()


def test_every_layout_draws_in_arabic() -> None:
    for locale in ("ar", "ar-EG", "ar-u-nu-arab"):
        for spec in (Spec(800, 480, 2), Spec(800, 480, 4), Spec(480, 800, 2),
                     Spec(1872, 1404, 16), Spec(296, 128, 2)):
            assert render(arabic_face(locale), spec).size == (spec.width, spec.height)


def test_english_is_untouched_by_the_rtl_machinery() -> None:
    a = render(sample_face(DRAWN_AT), Spec(800, 480, 4))
    b = render(Face(**{**sample_face(DRAWN_AT).__dict__, "locale": "en-US"}), Spec(800, 480, 4))
    assert a.tobytes() == b.tobytes()


@needs_raqm
@pytest.mark.parametrize(
    ("name", "locale", "spec"),
    [("arabic-800x480-4grey", "ar", Spec(800, 480, 4)),
     ("arabic-eg-296x128-1bit", "ar-EG", Spec(296, 128, 2))],
)
def test_the_arabic_face_matches_its_golden_image(name: str, locale: str, spec: Spec) -> None:
    image = render(arabic_face(locale), spec)
    path = GOLDEN / f"{name}.png"
    if os.environ.get("HOMEFRAME_EINK_GOLDEN") == "write":
        image.save(path)
    golden = Image.open(path)
    diff = ImageChops.difference(image.convert("L"), golden.convert("L")).point(
        lambda v: 255 if v else 0)
    assert sum(1 for v in diff.getdata() if v) / (spec.width * spec.height) <= TOLERANCE


# --- dates, times, digits and words ---------------------------------------------------


def test_digits_follow_the_tag_as_intl_does() -> None:
    assert words.numbering("ar") == "latn"
    assert words.numbering("ar-AE") == "latn"
    assert words.numbering("ar-EG") == "arab"
    assert words.numbering("ar-SA") == "arab"
    assert words.numbering("ar-u-nu-arab") == "arab"
    assert words.numbering("ar-EG-u-nu-latn") == "latn"
    assert words.numbering("en-US") == "latn"
    assert words.digits("20.5", "ar-EG") == "٢٠٫٥"
    assert words.digits("20.5", "en-GB") == "20.5"


def test_dates_in_each_language() -> None:
    day = datetime(2026, 12, 1, 14, 5)
    assert words.day_and_date(day, "en-US") == ("Tuesday", "December 1")
    assert words.day_and_date(day, "en-GB") == ("Tuesday", "1 December")
    assert words.day_and_date(day, "ar") == ("الثلاثاء", "1 ديسمبر")
    assert words.day_and_date(day, "ar-EG") == ("الثلاثاء", "١ ديسمبر")
    assert words.day_and_date(day, "ar-IQ") == ("الثلاثاء", "١ كانون الأول")


def test_clocks_in_each_language() -> None:
    at = datetime(2026, 12, 1, 14, 5)
    assert words.clock(at, True, "en-US") == "2:05 pm"
    assert words.clock(at, True, "ar") == "2:05 م"
    assert words.clock(at, True, "ar-EG") == "٢:٠٥ م"
    assert words.clock(at, False, "ar-u-nu-arab") == "١٤:٠٥"
    assert words.clock(datetime(2026, 12, 1, 9, 0), True, "ar") == "9 ص"


def test_the_face_data_is_said_in_arabic() -> None:
    now = datetime(2026, 10, 31, 12, 0)
    raw = [{"summary": "سباحة", "start": "2026-10-31T15:30:00", "end": "2026-10-31T16:30:00"},
           {"summary": "", "start": "2026-11-02T08:15:00", "end": "2026-11-02T09:00:00"}]
    assert events_from(raw, now, hour12=True, locale="ar") == [
        Event("اليوم 3:30 م", "سباحة"), Event("الاثنين 8:15 ص", "مشغول")]
    states = {"weather.home": {"entity_id": "weather.home", "state": "rainy",
                               "attributes": {"temperature": 7}}}
    said = weather_from(states, "weather.home", [], locale="ar-EG")
    assert said is not None and said.condition == "مطر" and said.temperature == "٧°"
    assert doors_from({}, {"entities": ["lock.front"]}, locale="ar") == [
        State("الأبواب والأقفال", "كلها مؤمّنة")]
