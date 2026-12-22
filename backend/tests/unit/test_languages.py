"""The languages a house or a person may choose (homeframe.core.languages),
the same as the catalogs the frontend has (the folders of frontend/src/i18n,
which its languages manifest is made from: frontend/tools/i18n-languages.js),
and which way each is written."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from homeframe.core.languages import (
    CATALOGS,
    RTL_LANGUAGES,
    direction,
    is_supported,
    validate_locale,
)
from homeframe.core.locale import hour12, house_locale
from homeframe.models.appearance import Appearance

FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
I18N = FRONTEND / "src" / "i18n"
GENERATOR = FRONTEND / "tools" / "i18n-languages.js"


def _frontend_languages() -> set[str]:
    """What the frontend's manifest lists: US and British English (one catalog,
    `en/`) and every other catalog folder (tools/i18n-languages.js build)."""
    folders = {p.name for p in I18N.iterdir() if p.is_dir() and p.name != "en"}
    return {"en-US", "en-GB"} | folders


def _frontend_rtl() -> set[str]:
    match = re.search(r"const RTL = new Set\(\[([^\]]*)\]\)", GENERATOR.read_text(encoding="utf-8"))
    assert match, "frontend/tools/i18n-languages.js RTL table not found"
    return set(re.findall(r"'([a-z]+)'", match.group(1)))


@pytest.mark.skipif(not GENERATOR.exists(), reason="no frontend tree beside the backend")
def test_the_server_accepts_exactly_the_languages_with_a_catalog() -> None:
    languages = _frontend_languages()
    assert set(CATALOGS) == languages, (
        "add the language to homeframe.core.languages CATALOGS (docs/TRANSLATING.md)"
    )
    rtl = _frontend_rtl()
    assert rtl == set(RTL_LANGUAGES)
    for tag in languages:
        assert direction(tag) == ("rtl" if tag.split("-")[0] in rtl else "ltr"), tag


def test_a_language_with_a_catalog_is_accepted_with_its_region_or_digits() -> None:
    for tag in (
        "en-US", "en-GB", "en-AU", "ar", "ar-EG", "ar-SA", "ar-u-nu-arab", "ar-EG-u-nu-latn",
        "zh", "zh-CN", "zh-TW", "zh-Hant", "zh-Hant-HK", "ja", "ja-JP",
    ):
        assert is_supported(tag), tag
    for tag in (
        "he", "fr", "de-DE", "", None, "ar-", "ar-u-ca-islamic", "en-US-x-private", "ar\n",
        "ar-XB", "en-XA", "ar-u-nu-thai",
    ):
        assert not is_supported(tag), tag


def test_a_tag_is_kept_in_its_usual_case() -> None:
    assert validate_locale("AR-eg") == "ar-EG"
    assert validate_locale("ar_u_nu_ARAB") == "ar-u-nu-arab"
    with pytest.raises(ValueError):
        validate_locale("klingon")


def test_right_to_left_by_language_or_script() -> None:
    assert {"ar", "he", "fa", "ur"} <= RTL_LANGUAGES
    for tag in ("ar", "ar-EG", "ar-u-nu-arab", "he-IL", "fa", "ur-PK", "az-Arab"):
        assert direction(tag) == "rtl", tag
    for tag in ("en-US", "en-GB", "de", "pa-Guru", None, ""):
        assert direction(tag) == "ltr", tag


def test_the_house_can_speak_arabic() -> None:
    house = Appearance(locale="ar")
    assert house.locale == "ar"
    assert house_locale(house) == "ar"
    assert house_locale(Appearance(locale="en-US"), "ar-u-nu-arab") == "ar-u-nu-arab"
    assert house_locale(Appearance(locale="auto")) == "en-US"
    with pytest.raises(ValidationError):
        Appearance(locale="tlh")


def test_arabic_clocks_are_12_hour_as_intl_writes_them() -> None:
    house = Appearance(locale="ar")
    assert hour12(house) is True
    assert hour12(house, "ar-MA") is False
    # The digits choice is no region (not Niue): still Arabic's 12-hour clock.
    assert hour12(Appearance(locale="ar-u-nu-arab")) is True
    assert hour12(Appearance(locale="en-GB")) is False


def test_the_basic_view_speaks_every_language_the_e_ink_words_have() -> None:
    """#148: the basic view for old iPads (panels/basic_face.py) says its words
    from `WORDS` (`basic_*`), the e-ink faces' own table and translation flow.
    A language there has all of them, so no screen gets a half-English basic
    view; and every shipped catalog's language is there."""
    from homeframe.eink.words import WORDS, word

    wanted = {key for key in WORDS["en"] if key.startswith("basic_")}
    assert len(wanted) >= 15
    for tag, table in WORDS.items():
        missing = sorted(key for key in wanted if not table.get(key))
        assert not missing, f"{tag} lacks the basic view's {missing}"
    for catalog in CATALOGS:
        assert catalog.split("-")[0] in WORDS, f"{catalog} has no words for the basic view"
    # British English is US English's words; another language falls back to English.
    assert word("en-GB", "basic_title") == word("en-US", "basic_title") == "Basic view"
    assert word("de-DE", "basic_title") == "Basic view"
    assert word("ar", "basic_title") != "Basic view"
