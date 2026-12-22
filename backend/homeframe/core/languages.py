"""The languages Homeframe has words for, and which way each is written.

The screens and the admin say their words from catalogs
(frontend/src/i18n/<tag>/, listed with their coverage in the languages
manifest frontend/tools/i18n-languages.js makes from them at build time). A
house or a person may choose any language with a catalog: CATALOGS below is
that list, and tests/unit/test_languages.py holds it the same as the
frontend's catalog folders.

A chosen tag may carry a region ("ar-EG": Egyptian dates and digits) or a
numbering system ("ar-u-nu-arab": Arabic-Indic digits, "ar-u-nu-latn":
Western ones) over a catalog's language: the words are the catalog's, the
formatting is Intl's for the full tag (docs/TRANSLATING.md, "Digits").

This module imports nothing of Homeframe's, so the models can use it.
"""

from __future__ import annotations

import re
from typing import Literal

#: Every language with a catalog (the folders of frontend/src/i18n; en/ is en-US and en-GB).
CATALOGS: tuple[str, ...] = ("en-US", "en-GB", "ar", "ja", "zh", "zh-Hant")

#: Languages written right to left (frontend core/i18n.js RTL_LANGUAGES).
RTL_LANGUAGES = frozenset({"ar", "he", "iw", "fa", "ur", "ps", "sd", "ug", "yi", "ckb", "dv"})
_RTL_SCRIPTS = frozenset({"Arab", "Hebr", "Thaa", "Syrc", "Nkoo", "Adlm", "Rohg"})

# language[-Script][-REGION][-u-nu-system]: the shapes a picker or an address sends.
_TAG = re.compile(
    r"^(?P<lang>[a-z]{2,3})(?:-(?P<script>[A-Z][a-z]{3}))?(?:-(?P<region>[A-Z]{2}|\d{3}))?"
    r"(?:-u-nu-(?P<nu>arab|arabext|latn))?"
)
_CATALOG_LANGUAGES = frozenset(tag.split("-")[0] for tag in CATALOGS)


def canonical(tag: str) -> str:
    """`tag` with its subtags in their usual case ("AR-eg" -> "ar-EG")."""
    out = []
    parts = tag.strip().replace("_", "-").split("-")
    in_ext = False
    for i, part in enumerate(parts):
        if i == 0 or in_ext:
            out.append(part.lower())
        elif part.lower() == "u":
            in_ext = True
            out.append("u")
        elif len(part) == 4 and part.isalpha():
            out.append(part.title())
        elif len(part) == 2 and part.isalpha():
            out.append(part.upper())
        else:
            out.append(part.lower())
    return "-".join(out)


def is_traditional_chinese(tag: str | None) -> bool:
    """Whether a Chinese tag is written in Traditional characters: the Hant
    script, or Taiwan, Hong Kong or Macau without a script ("zh-Hans-HK" is
    Simplified). False for anything that is not Chinese."""
    parts = canonical(tag or "en-US").split("-")
    if parts[0] != "zh":
        return False
    for part in parts[1:]:
        if part == "u":
            break
        if part in ("Hant", "Hans"):
            return part == "Hant"
    return any(part in ("TW", "HK", "MO") for part in parts[1:] if part != "u")


def is_supported(tag: str | None) -> bool:
    """True when `tag` is a language with a catalog (with a region or digits of its own, or not)."""
    if not tag or not isinstance(tag, str) or len(tag) > 35:
        return False
    if tag in CATALOGS:
        return True
    m = _TAG.fullmatch(tag)
    # The pseudo-locales (en-XA, ar-XB) are for a screen's address, never a choice.
    return (
        bool(m)
        and m.group("lang") in _CATALOG_LANGUAGES
        and m.group("region") not in ("XA", "XB")
    )


def validate_locale(tag: str) -> str:
    """A chosen language, canonical, or ValueError for one Homeframe has no words for."""
    clean = canonical(tag) if isinstance(tag, str) else tag
    if not is_supported(clean):
        raise ValueError(
            f"no catalog for the language {tag!r} (choose one of {', '.join(CATALOGS)})"
        )
    return clean


def screen_choice(
    house: str | None, screen: str | None = None, person: str | None = None
) -> str:
    """The language a screen says its words in, as chosen (docs/TRANSLATING.md,
    "Which language on which screen").

    1. A signed-in person's own language (Account → Your language), on a
       screen that is theirs: their phone, their browser.
    2. The screen's own (its page → "Language on this screen"; an e-ink
       display's settings). None: it uses the house's.
    3. The house's (Design → Look → Language and units), which may be "auto":
       each device's own language, resolved by the screen itself.

    A screen's address (`?locale=`) still wins over all three, in the browser.
    A choice Homeframe no longer has words for is passed over.
    """
    for chosen in (person, screen):
        if chosen and is_supported(chosen):
            return chosen
    return house if house == "auto" or is_supported(house) else "en-US"


def validate_screen_locale(tag: str | None) -> str | None:
    """A screen's own language: None or "" (use the house's), else a chosen one."""
    if tag is None or (isinstance(tag, str) and not tag.strip()):
        return None
    return validate_locale(tag)


def direction(tag: str | None) -> Literal["ltr", "rtl"]:
    """"rtl" when `tag` is written right to left: its script, else its language."""
    if not tag:
        return "ltr"
    parts = canonical(tag).split("-")
    for part in parts[1:]:
        if part == "u":
            break
        if len(part) == 4 and part.isalpha():
            return "rtl" if part in _RTL_SCRIPTS else "ltr"
    return "rtl" if parts[0] in RTL_LANGUAGES else "ltr"
