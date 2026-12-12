"""The pairing page and the "too old" page in the house's language
(api/pages.py `said`, eink/words.py).

The files are the English pages; another language's words take the place of
the English runs when a page is served. So the English in words.py must be the
text in the files, character for character, and every language the server has
words for must have all of them."""

import html as html_lib
import json
import re

import pytest

from homeframe.api.pages import PAGE_WORDS, PAGES_DIR, said
from homeframe.eink.words import WORDS

OTHERS = sorted(lang for lang in WORDS if lang != "en")
TAGS = re.compile(r"<[^>]+>")


@pytest.mark.parametrize("page", sorted(PAGE_WORDS))
def test_the_english_of_every_word_is_in_the_file_as_it_is_written(page: str) -> None:
    in_markup, in_script = PAGE_WORDS[page]
    text = (PAGES_DIR / page).read_text(encoding="utf-8")
    for key in in_markup:
        assert WORDS["en"][key] in text, key
    script = (PAGES_DIR / page.replace(".html", ".js"))
    for key in in_script:
        assert f"t('{key}', '{WORDS['en'][key]}')" in script.read_text(encoding="utf-8"), key


@pytest.mark.parametrize("page", sorted(PAGE_WORDS))
def test_english_is_served_as_the_file(page: str) -> None:
    text = (PAGES_DIR / page).read_text(encoding="utf-8")
    for locale in ("en-US", "en-GB", None, "de-DE"):
        assert said(page, locale) == text


@pytest.mark.parametrize("lang", OTHERS)
@pytest.mark.parametrize("page", sorted(PAGE_WORDS))
def test_another_language_replaces_every_english_run(page: str, lang: str) -> None:
    in_markup, in_script = PAGE_WORDS[page]
    served = said(page, lang)
    for key in in_markup:
        assert WORDS[lang][key] in served, key
        assert WORDS["en"][key] not in served, key
    opening = re.search(r"<html [^>]*>", served)
    assert opening is not None
    assert f'lang="{lang}"' in opening.group(0)
    assert ('dir="rtl"' in opening.group(0)) == (lang == "ar")
    words = re.search(r'data-words="([^"]*)"', opening.group(0))
    if in_script:
        assert words is not None
        assert json.loads(html_lib.unescape(words.group(1))) == {
            key: WORDS[lang][key] for key in in_script
        }
    else:
        assert words is None
    # Nothing else of the page changed: the same elements, in the same order.
    plain = (PAGES_DIR / page).read_text(encoding="utf-8")
    def rest(text: str) -> list[str]:
        return [tag for tag in TAGS.findall(text) if not tag.startswith("<html")]

    assert rest(served) == rest(plain)


@pytest.mark.parametrize("lang", OTHERS)
def test_every_language_has_every_word_with_the_same_markup_and_blanks(lang: str) -> None:
    for in_markup, in_script in PAGE_WORDS.values():
        for key in (*in_markup, *in_script):
            theirs = WORDS[lang].get(key)
            assert theirs, f"{lang} has no {key}"
            assert sorted(TAGS.findall(theirs)) == sorted(TAGS.findall(WORDS["en"][key])), key
            assert re.findall(r"\{\w+\}", theirs) == re.findall(r"\{\w+\}", WORDS["en"][key]), key


def test_a_region_or_digits_of_its_own_keeps_the_language() -> None:
    assert WORDS["ar"]["pair_new"] in said("pair.html", "ar-EG")
    assert 'lang="ar"' in said("pair.html", "ar-u-nu-arab")
