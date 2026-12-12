"""A small ESP32 touchscreen in the house's language (#270): Arabic laid out
right to left and joined as LVGL joins it, CJK and Hebrew names drawn, and
only the glyphs the screen can be asked to draw in its fonts."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import yaml

from homeframe.eink.words import WORDS, day_and_date, word
from homeframe.esp.config import Controls, Light, Spec, config_yaml
from homeframe.esp.samples import ARABIC, ARABIC_WORDS, CJK_NAMES, MIXED_NAMES
from homeframe.esp.state import date_line, screen_words, weather_line, western_digits
from homeframe.esp.text import (
    ARABIC_ALPHABET,
    LATIN_ONLY,
    LRM,
    ScreenWords,
    extra_glyphs,
    lv_shape,
    screen_text,
    sent_scripts,
)
from tests.unit.test_esp_config import Loader, page, widgets


def load(controls: Controls, words: ScreenWords | None = None, **over) -> dict:
    spec = Spec(**{"id": "den-remote", "name": "Den remote", "model": "guition_4848s040",
                   "server": "http://192.0.2.10:8080", "room": "Den", "controls": controls,
                   "words": words or ScreenWords(), **over})
    return yaml.load(config_yaml(spec), Loader=Loader)  # noqa: S506 - a SafeLoader subclass


def font(config: dict, font_id: str) -> dict:
    return next(f for f in config["font"] if f["id"] == font_id)


def extras(config: dict, font_id: str = "font_body") -> dict[str, str]:
    return {x["file"]["family"]: x["glyphs"] for x in font(config, font_id).get("extras", [])}


# --- LVGL's joining, letter for letter ----------------------------------------------------


def test_letters_join_as_lvgl_joins_them() -> None:
    # Alef isolated, lam initial, sin and beh medial, teh final.
    assert lv_shape("السبت") == "ﺍﻟﺴﺒﺖ"
    # Lam + alef is one ligature; after a letter that joins, its final form.
    assert lv_shape("لا") == "ﻻ"
    assert lv_shape("الأضواء") == "ﺍﻷﺿﻮﺍء"
    # A letter alone is isolated; Latin, digits and spaces pass through and break the joins.
    assert lv_shape("م") == "ﻡ" and lv_shape("ص") == "ﺹ"
    assert lv_shape("Lamp 2") == "Lamp 2"
    # Persian letters are in LVGL's table too.
    assert lv_shape("پ") == "ﭖ"


def test_the_arabic_alphabet_is_every_form_lvgl_makes() -> None:
    every_letter = "".join(chr(cp) for cp in range(0x0621, 0x064B)) + "پچژکگی"
    for a in every_letter:
        for b in every_letter:
            assert set(lv_shape(a + b + a)) <= ARABIC_ALPHABET, (a, b)
    assert LRM in ARABIC_ALPHABET and len(ARABIC_ALPHABET) < 200


def test_what_the_screen_keeps() -> None:
    # Vowel signs go (LVGL places no marks), Arabic-Indic digits become Western
    # (LVGL's bidi would reverse them), an invisible Arabic letter mark goes.
    assert screen_text("غدًا ٣١ أكتوبر") == "غدا 31 أكتوبر"
    assert screen_text("21٫5٪") == "21.5%"
    assert screen_text("a؜b") == "ab"
    # The server sends Arabic only to an Arabic house, whose configs carry the alphabet.
    assert screen_text("تنبيه", scripts=LATIN_ONLY) == ""
    assert screen_text("تنبيه", scripts=sent_scripts("ar")) == "تنبيه"
    assert screen_text("客厅", scripts=sent_scripts("ar")) == ""


# --- the words are the product's -----------------------------------------------------------


def test_the_screens_words_come_from_the_products_words() -> None:
    assert screen_words("en-US") == ScreenWords()
    assert screen_words("en-GB") == ScreenWords(locale="en-GB")
    # The sample configs ESPHome checks cannot import the server: the same words.
    assert screen_words("ar-EG") == ARABIC_WORDS
    assert screen_words("ar").locale == "ar"
    assert screen_words("ar").lights == WORDS["ar"]["lights"]
    for lang in WORDS:
        assert all(WORDS[lang].get(key) for key in WORDS["en"] if key.startswith("esp_"))


def test_western_digits_keep_the_region() -> None:
    assert western_digits("ar-EG") == "ar-EG-u-nu-latn"
    assert western_digits("ar-u-nu-arab") == "ar-u-nu-latn"
    assert western_digits("ar") == "ar"
    assert western_digits("en-US") == "en-US"


def test_the_date_and_the_weather_in_arabic() -> None:
    moment = datetime(2026, 10, 31, 9, 0)
    tag = western_digits("ar-EG")
    assert date_line(moment, tag) == "السبت، 31 أكتوبر"
    assert date_line(moment, "en-US") == "Saturday, October 31"
    weather = SimpleNamespace(condition="مطر", temperature="11‎°‎",
                              high="14‎°‎", low="6‎°‎")
    line = weather_line(weather, tag)
    assert line.startswith("مطر 11") and "العظمى 14" in line and "الصغرى 6" in line
    english = SimpleNamespace(condition="Rain", temperature="52°", high="57°", low="43°")
    assert weather_line(english) == "Rain 52° • 57° / 43°"


@pytest.mark.parametrize("tag", ["ar", "ar-EG", "ar-SY", "ar-u-nu-arab"])
def test_everything_an_arabic_house_is_sent_is_in_its_font(tag: str) -> None:
    said = western_digits(tag)
    texts = [word(said, key) for key in WORDS["ar"] if key in WORDS["en"]
             and "{" not in WORDS["en"][key] and not key.startswith(("pair_", "old_", "basic_"))]
    start = datetime(2026, 1, 5)
    texts += [date_line(start + timedelta(days=d), said) for d in range(0, 366, 3)]
    texts += [" ".join(day_and_date(start + timedelta(days=d), said)) for d in range(7)]
    texts += [word(said, "high", value="14°"), word(said, "low", value="6°")]
    font_has = ARABIC_ALPHABET | {chr(cp) for cp in range(0x20, 0x7F)} | set("°•")
    for text in texts:
        drawn = lv_shape(screen_text(text, scripts=sent_scripts(said)))
        assert set(drawn) <= font_has, (text, set(drawn) - font_has)


# --- the configs ---------------------------------------------------------------------------


def test_an_arabic_house_is_right_to_left_in_arabic() -> None:
    config = load(ARABIC, ARABIC_WORDS, room="المجلس")
    assert page(config)["base_dir"] == "RTL"
    assert config["esphome"]["build_flags"] == [
        "-DLV_USE_BIDI=1", "-DLV_USE_ARABIC_PERSIAN_CHARS=1"]
    texts = [w["text"] for w in widgets(page(config), "label")]
    assert "الأضواء" in texts and "Lights" not in texts and "المجلس" in texts
    date = next(w for w in widgets(page(config), "label") if w.get("id") == "date_label")
    assert date["text_align"] == "RIGHT"
    # The whole alphabet (an alert may be in any Arabic words), nothing of CJK.
    assert set(extras(config)) == {"Noto Sans Arabic"}
    assert set(extras(config)["Noto Sans Arabic"]) == ARABIC_ALPHABET
    # "2:05 م": the marks are Arabic, and a left-to-right mark keeps the time in order.
    show = next(s for s in config["script"] if s["id"] == "show_clock")
    text = show["then"][0]["if"]["then"][0]["lvgl.label.update"]["text"]
    assert text["format"] == f"%d:%02d{LRM} %s"
    assert '"ص"' in text["args"][2] and '"م"' in text["args"][2]
    assert extras(config, "font_clock") == {"Noto Sans Arabic": "ﺹﻡ" + LRM}
    # A 24-hour Arabic clock needs no marks.
    assert "extras" not in font(load(ARABIC, ARABIC_WORDS, hour12=False), "font_clock")


def test_names_with_no_drawable_letters_fall_back_to_the_houses_words() -> None:
    thai = Controls(lights=(Light("light.a", "ไฟ"), Light("light.b", "ไฟสอง")))
    texts = [w["text"] for w in widgets(page(load(thai, ARABIC_WORDS)), "label")]
    assert "ضوء 1" in texts and "ضوء 2" in texts
    texts = [w["text"] for w in widgets(page(load(thai)), "label")]
    assert "Light 1" in texts and "Light 2" in texts


def test_cjk_names_bring_only_their_own_characters() -> None:
    config = load(CJK_NAMES, room="客厅")
    glyphs = extras(config)
    # Chinese names in Simplified Chinese, Japanese ones (with kana) in Japanese.
    assert set(glyphs) == {"Noto Sans SC", "Noto Sans JP"}
    assert "フ" in glyphs["Noto Sans JP"] and "書" in glyphs["Noto Sans JP"]
    assert "厅" in glyphs["Noto Sans SC"]
    used = {ch for light in CJK_NAMES.lights for ch in light.label} | set("客厅")
    used |= {ch for scene in CJK_NAMES.scenes for ch in scene.label}
    used |= set(CJK_NAMES.climate.label)
    assert set("".join(glyphs.values())) == used
    # No glyph twice, no right-to-left machinery, the page left to right.
    assert sum(len(g) for g in glyphs.values()) == len(used)
    assert "build_flags" not in config["esphome"] and "base_dir" not in page(config)
    assert extra_glyphs(["客厅"], "en-TW") == {"Noto Sans TC": "厅客"}
    assert extra_glyphs(["책상"], "en-US") == {"Noto Sans KR": "상책"}


def test_right_to_left_names_in_an_english_house() -> None:
    config = load(MIXED_NAMES, room="חדר עבודה")
    assert "base_dir" not in page(config)
    assert config["esphome"]["build_flags"] == [
        "-DLV_USE_BIDI=1", "-DLV_USE_ARABIC_PERSIAN_CHARS=1"]
    named = {w["text"]: w for w in widgets(page(config), "label")}
    assert named["מנורת קריאה"]["base_dir"] == "AUTO"
    assert named["ضوء السقف"]["base_dir"] == "AUTO"
    assert "base_dir" not in named["Movie"] and named["Lights"]["text_align"] == "CENTER"
    glyphs = extras(config)
    assert set(glyphs) == {"Noto Sans Arabic", "Noto Sans Hebrew", "Noto Sans KR"}
    # Only the forms these names take, not the alphabet.
    assert set(glyphs["Noto Sans Arabic"]) == set(lv_shape("ضوء السقف")) - {" "}
    assert set(glyphs["Noto Sans Hebrew"]) == set("מנורתקריאהחדעבודה") - {" "}


def test_an_english_house_is_as_it_was() -> None:
    from homeframe.esp.samples import FULL

    config = load(FULL)
    assert "build_flags" not in config["esphome"] and "base_dir" not in page(config)
    assert "extras" not in font(config, "font_body") and "extras" not in font(config, "font_clock")
    show = next(s for s in config["script"] if s["id"] == "show_clock")
    assert show["then"][0]["if"]["then"][0]["lvgl.label.update"]["text"]["format"] == "%d:%02d %s"
