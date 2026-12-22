"""Chinese (Simplified and Traditional) and Japanese words, dates and clock
(#270): machine translations, so these tests hold their shape (every word,
the placeholders, the date order, the glyphs the screen's font is built with),
not their wording."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import yaml

from homeframe.core.languages import is_traditional_chinese
from homeframe.eink.words import (
    WORDS,
    clock,
    day_and_date,
    eink_tag,
    language,
    screen_glyphs,
    short_day,
    weekday,
    word,
)
from homeframe.esp.config import Spec, config_yaml
from homeframe.esp.samples import CHINESE, JA_WORDS, JAPANESE, ZH_WORDS
from homeframe.esp.state import date_line, screen_words, sent, weather_line
from homeframe.esp.text import CJK, extra_glyphs, sent_scripts, within
from tests.unit.test_esp_config import Loader
from tests.unit.test_esp_text import clock_text, extras, font

SATURDAY = datetime(2026, 10, 31, 14, 5)
HOLDERS = ("zh", "zh-Hant", "ja")


def test_the_language_a_tag_gets() -> None:
    assert language("zh") == language("zh-CN") == language("zh-Hans-HK") == "zh"
    for tag in ("zh-TW", "zh-HK", "zh-MO", "zh-Hant", "zh-Hant-CN"):
        assert language(tag) == "zh-Hant", tag
        assert is_traditional_chinese(tag)
    assert language("ja-JP") == "ja"
    assert not is_traditional_chinese("en-TW") and not is_traditional_chinese("zh-CN")


@pytest.mark.parametrize("lang", HOLDERS)
def test_every_english_word_is_there_with_its_placeholders(lang: str) -> None:
    assert set(WORDS[lang]) == set(WORDS["en"])
    for key, english in WORDS["en"].items():
        theirs = WORDS[lang][key]
        assert theirs.strip(), key
        for shape in (r"\{\w+\}", r"<[^>]+>"):
            assert sorted(re.findall(shape, theirs)) == sorted(re.findall(shape, english)), key


def test_traditional_is_not_simplified() -> None:
    assert word("zh-CN", "lights") == "灯光" and word("zh-TW", "lights") == "燈光"
    assert word("zh-HK", "nothing_on") != word("zh-CN", "nothing_on")
    assert word("ja", "lights") == "照明"
    assert word("ja", "lights_on", count=3) == "3 灯オン"


def test_dates_in_their_own_order() -> None:
    assert day_and_date(SATURDAY, "zh-CN") == ("星期六", "10月31日")
    assert day_and_date(SATURDAY, "zh-TW") == ("星期六", "10月31日")
    assert day_and_date(SATURDAY, "ja-JP") == ("土曜日", "10月31日")
    assert day_and_date(datetime(2026, 11, 2), "ja") == ("月曜日", "11月2日")
    assert day_and_date(datetime(2026, 11, 1), "zh") == ("星期日", "11月1日")
    assert date_line(SATURDAY, "zh-CN") == "10月31日 星期六"
    assert date_line(SATURDAY, "ja-JP") == "10月31日 土曜日"
    assert date_line(SATURDAY, "en-US") == "Saturday, October 31"


def test_short_days_and_weekdays() -> None:
    assert short_day(SATURDAY, "zh-CN") == weekday(SATURDAY, "zh-CN") == "周六"
    assert short_day(SATURDAY, "zh-TW") == weekday(SATURDAY, "zh-TW") == "週六"
    assert short_day(SATURDAY, "ja") == weekday(SATURDAY, "ja") == "土"
    assert short_day(SATURDAY, "en-US") == "Sat"
    week = [datetime(2026, 11, 2) + timedelta(days=d) for d in range(7)]
    assert [short_day(d, "ja") for d in week] == list("月火水木金土日")


def test_the_clock_puts_its_mark_first() -> None:
    assert clock(SATURDAY, True, "zh-CN") == "下午2:05"
    assert clock(SATURDAY, True, "ja-JP") == "午後2:05"
    assert clock(datetime(2026, 10, 31, 0, 0), True, "ja") == "午前12:00"
    assert clock(datetime(2026, 10, 31, 18, 0), True, "zh-TW") == "下午6:00"
    assert clock(SATURDAY, False, "ja") == "14:05"
    assert clock(SATURDAY, True, "en-US") == "2:05 pm"


def test_e_ink_keeps_english_for_these_languages() -> None:
    # The e-ink fonts have no CJK glyphs: the region stays, the words are English.
    assert eink_tag("zh-CN") == "en-CN" and eink_tag("ja-JP") == "en-JP"
    assert eink_tag("zh") == "en" and eink_tag("ar-EG") == "ar-EG"
    assert day_and_date(SATURDAY, eink_tag("ja-JP")) == ("Saturday", "31 October")
    assert word(eink_tag("zh-TW"), "today") == "Today"


def test_the_screens_words_and_the_samples_agree() -> None:
    assert screen_words("zh-CN") == ZH_WORDS
    assert screen_words("ja-JP") == JA_WORDS
    assert screen_words("zh-TW").lights == "燈光" and screen_words("zh-TW").locale == "zh-TW"
    assert screen_words("zh-CN").cjk and not screen_words("en-US").cjk
    assert screen_words("en-US").glyphs == "" and screen_words("ar-EG").glyphs == ""


def test_the_weather_line_is_drawn_in_chinese() -> None:
    weather = SimpleNamespace(condition=word("zh-CN", "partlycloudy"), temperature="12°",
                              high="15°", low="7°")
    assert weather_line(weather, "zh-CN") == "局部多云 12° • 15° / 7°"
    assert sent("今天 晴", 40, "zh-CN") == "今天 晴"
    assert sent("今天 晴", 40, "en-US") == ""  # an English house has no CJK font for it


@pytest.mark.parametrize("tag", ["zh-CN", "zh-TW", "zh-HK", "ja-JP"])
def test_everything_the_server_sends_is_in_the_fonts(tag: str) -> None:
    words = screen_words(tag)
    family = next(iter(extra_glyphs([], tag, words.glyphs)))
    assert family == ("Noto Sans JP" if tag == "ja-JP" else
                      "Noto Sans TC" if is_traditional_chinese(tag) else "Noto Sans SC")
    in_font = set(extra_glyphs([], tag, words.glyphs)[family])
    start = datetime(2026, 1, 5)
    keys = [k for k in WORDS[language(tag)]
            if k in ("lights", "high", "low", "today", "tomorrow", "now", "am", "pm",
                     "clear-night", "cloudy", "exceptional", "fog", "hail", "lightning",
                     "lightning-rainy", "partlycloudy", "pouring", "rainy", "snowy",
                     "snowy-rainy", "sunny", "windy", "windy-variant", "esp_heat",
                     "esp_music", "esp_alert")]
    texts = [word(tag, k, value="9°") for k in keys]
    texts += [word(tag, "esp_light", number=1), word(tag, "esp_scene", number=2)]
    texts += [date_line(start + timedelta(days=d), tag) for d in range(0, 366, 3)]
    weather = SimpleNamespace(condition=word(tag, "snowy-rainy"), temperature="1°",
                              high="3°", low="-2°")
    texts.append(weather_line(weather, tag))
    for text in texts:
        for ch in sent(text, 96, tag):
            assert not within(ch, CJK) or ch in in_font, (tag, text, ch)
    assert set(screen_glyphs(tag)) == in_font


@pytest.mark.parametrize(("tag", "controls", "family", "marks"), [
    ("zh-CN", CHINESE, "Noto Sans SC", "上下午"),
    ("zh-TW", CHINESE, "Noto Sans TC", "上下午"),
    ("ja-JP", JAPANESE, "Noto Sans JP", "前午後"),
])
def test_the_config_carries_the_words_and_the_clock(tag, controls, family, marks) -> None:
    words = screen_words(tag)
    spec = Spec(id="den-remote", name="Den remote", model="guition_4848s040",
                server="http://192.0.2.10:8080", room="客厅", controls=controls, words=words)
    config = yaml.load(config_yaml(spec), Loader=Loader)  # noqa: S506 - a SafeLoader subclass
    glyphs = set(extras(config)[family])
    assert set(words.glyphs) <= glyphs
    # The 12-hour marks, in the clock's own font, and the mark first.
    assert set(marks) <= set(extras(config, "font_clock")[family])
    text = clock_text(config)
    assert text["format"] == "%s%d:%02d"
    assert text["args"][1] == "(id(clock_time).now().hour + 11) % 12 + 1"
    plain = replace(spec, hour12=False)
    assert "extras" not in font(yaml.load(config_yaml(plain), Loader=Loader), "font_clock")
    assert sent_scripts(tag).cjk
