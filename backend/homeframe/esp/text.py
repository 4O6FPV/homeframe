"""The text a room screen draws: which scripts, in which direction, and the
glyphs its fonts must hold.

The screen is ESPHome's LVGL (LVGL 9.6 in ESPHome 2026.12.2). Its fonts are
bitmaps made when the firmware is built, so every letter it may ever draw has
to be named in the config, and each one costs flash. What this module knows:

- Latin, Greek and Cyrillic come from Google Fonts' Inter, as before.
- Arabic and Hebrew come from Noto Sans Arabic and Noto Sans Hebrew. LVGL
  lays them out with its own small bidi (``LV_USE_BIDI``) and joins Arabic
  letters with its own table (``LV_USE_ARABIC_PERSIAN_CHARS``): it swaps each
  letter for its isolated, initial, medial or final presentation form
  (U+FB50-U+FEFF) and lam + alef for their ligature. Those forms are what the
  font must hold, so `lv_shape` below does what LVGL's ``lv_text_ap_proc``
  does, letter for letter, to know which.
- Chinese, Japanese and Korean come from Noto Sans SC, TC, JP or KR, only the
  characters the room's names use: a whole CJK font would not fit. A house in
  Chinese or Japanese (machine-translated words, eink/words.py) also gets the
  characters of its own fixed words, days, dates and weather, which the server
  sends once a minute (`ScreenWords.glyphs`).

What LVGL cannot do, and so the screen does not try:

- Its bidi is simpler than Unicode's: a run of Western digits keeps its
  order, but Arabic-Indic digits count as Arabic letters and a number written
  in them would come out backwards. A house that writes them (ar-EG, ar-SA)
  gets them anyway: `lv_order` writes each number back to front, so LVGL's
  reversal puts it right. Everything else gets Western digits.
- Its joining has no marks: vowel signs (harakat), Quranic marks and Hebrew
  points are stripped before the text reaches the screen (`unmarked`), with
  their isolated presentation forms, and there are no ligatures other than
  lam + alef.
- Scripts that need real shaping (Thai, the Indian scripts, and others) and
  emoji are dropped, as before.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from homeframe.core.languages import canonical, direction, is_traditional_chinese

Ranges = tuple[tuple[int, int], ...]

LATIN: Ranges = ((0x20, 0x7E), (0xA0, 0x17F))
GREEK: Ranges = ((0x370, 0x3FF),)
CYRILLIC: Ranges = ((0x400, 0x45F),)
PUNCTUATION = frozenset("‘’“”–—…•€")
ARABIC: Ranges = ((0x600, 0x6FF), (0x750, 0x77F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFC))
HEBREW: Ranges = ((0x5D0, 0x5EA), (0x5F0, 0x5F4), (0xFB1D, 0xFB4F))
HANGUL: Ranges = ((0x1100, 0x11FF), (0x3130, 0x318F), (0xAC00, 0xD7A3))
KANA: Ranges = ((0x3040, 0x30FF), (0x31F0, 0x31FF))
CJK: Ranges = (
    (0x3000, 0x303F), *KANA, (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
    (0xFF01, 0xFF60), (0xFFE0, 0xFFE6), *HANGUL,
)
RTL: Ranges = ARABIC + HEBREW

#: A left-to-right mark: LVGL's bidi reads it as a left-to-right letter, so the
#: clock and Western digits in Arabic keep their order. Noto Sans Arabic draws
#: it with no width.
LRM = "‎"
#: Arabic-Indic digits and the Arabic decimal, thousands and percent signs.
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩٫٬٪"
#: Arabic-Indic and Persian digits, and their separators, as Western ones.
_WESTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪", "01234567890123456789.,%")
#: Persian digits only (their 4, 5 and 6 differ from Arabic's): as Western ones.
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_TO_ARABIC_DIGITS = str.maketrans("0123456789", ARABIC_DIGITS[:10])
#: A number in Arabic-Indic digits, with the separators inside it.
_INDIC_NUMBER = re.compile("[٠-٩](?:[٠-٩]|[.,:/٫٬](?=[٠-٩]))*")
#: Marks LVGL would draw on their own, as separate glyphs: the isolated and
#: medial presentation forms of the harakat and shadda, and the presentation
#: ligatures made only of marks.
_MARK_FORMS: Ranges = ((0xFE70, 0xFE7F), (0xFC5E, 0xFC63), (0xFCF2, 0xFCF4))


def within(ch: str, ranges: Ranges) -> bool:
    return any(low <= ord(ch) <= high for low, high in ranges)


def has(text: str, ranges: Ranges) -> bool:
    return any(within(ch, ranges) for ch in text)


# --- LVGL's Arabic and Persian joining (lv_text_ap.c, LVGL 9.6.0) ------------------------
#
# (letter - U+0622, final form, initial, medial and isolated forms as offsets from
# the final one, joins to the letter before, joins to the letter after), copied in
# LVGL's order: its lookup takes the first row that matches.
_AP_BASE = 0x0622
_AP_TABLE = (
    (0, 0xFE81, 0, 0, 0, 0, 0), (1, 0xFE84, -1, 0, -1, 1, 0), (2, 0xFE86, -1, 0, -1, 1, 0),
    (3, 0xFE88, -1, 0, -1, 1, 0), (4, 0xFE8A, 1, 2, -1, 1, 1), (5, 0xFE8E, -1, 0, -1, 1, 0),
    (6, 0xFE90, 1, 2, -1, 1, 1), (92, 0xFB57, 1, 2, -1, 1, 1), (8, 0xFE96, 1, 2, -1, 1, 1),
    (9, 0xFE9A, 1, 2, -1, 1, 1), (10, 0xFE9E, 1, 2, -1, 1, 1), (100, 0xFB7B, 1, 2, -1, 1, 1),
    (11, 0xFEA2, 1, 2, -1, 1, 1), (12, 0xFEA6, 1, 2, -1, 1, 1), (13, 0xFEAA, -1, 0, -1, 1, 0),
    (14, 0xFEAC, -1, 0, -1, 1, 0), (15, 0xFEAE, -1, 0, -1, 1, 0), (16, 0xFEB0, -1, 0, -1, 1, 0),
    (118, 0xFB8B, -1, 0, -1, 1, 0), (17, 0xFEB2, 1, 2, -1, 1, 1), (18, 0xFEB6, 1, 2, -1, 1, 1),
    (19, 0xFEBA, 1, 2, -1, 1, 1), (20, 0xFEBE, 1, 2, -1, 1, 1), (21, 0xFEC2, 1, 2, -1, 1, 1),
    (22, 0xFEC6, 1, 2, -1, 1, 1), (23, 0xFECA, 1, 2, -1, 1, 1), (24, 0xFECE, 1, 2, -1, 1, 1),
    (30, 0x0640, 0, 0, 0, 1, 1), (31, 0xFED2, 1, 2, -1, 1, 1), (32, 0xFED6, 1, 2, -1, 1, 1),
    (135, 0xFB8F, 1, 2, -1, 1, 1), (33, 0xFEDA, 1, 2, -1, 1, 1), (141, 0xFB93, 1, 2, -1, 1, 1),
    (34, 0xFEDE, 1, 2, -1, 1, 1), (35, 0xFEE2, 1, 2, -1, 1, 1), (36, 0xFEE6, 1, 2, -1, 1, 1),
    (38, 0xFEEE, -1, 0, -1, 1, 0), (37, 0xFEEA, 1, 2, -1, 1, 1), (39, 0xFEF0, 0, 0, -1, 1, 0),
    (40, 0xFEF2, 1, 2, -1, 1, 1), (170, 0xFBFD, 1, 2, -1, 1, 1), (7, 0xFE94, -1, 2, -1, 1, 0),
    (206, 0x06F0, -1, 2, 0, 0, 0), (207, 0x06F1, 0, 0, 0, 0, 0), (208, 0x06F2, 0, 0, 0, 0, 0),
    (209, 0x06F3, 0, 0, 0, 0, 0), (210, 0x06F4, 0, 0, 0, 0, 0), (211, 0x06F5, 0, 0, 0, 0, 0),
    (212, 0x06F6, 0, 0, 0, 0, 0), (213, 0x06F7, 0, 0, 0, 0, 0), (214, 0x06F8, 0, 0, 0, 0, 0),
    (215, 0x06F9, 0, 0, 0, 0, 0),
)
_LAM_ALEF = {0x0622: 0xFEF5, 0x0623: 0xFEF7, 0x0625: 0xFEF9, 0x0627: 0xFEFB}


def _forms(row: tuple) -> tuple[int, int, int, int]:
    """(final, initial, medial, isolated) of a row."""
    end = row[1]
    return end, end + row[2], end + row[3], end + row[4]


def _ap_index(cp: int) -> int | None:
    for i, row in enumerate(_AP_TABLE):
        if cp == row[0] + _AP_BASE or cp in _forms(row):
            return i
    return None


def _vowel(cp: int) -> bool:
    return 0x064B <= cp <= 0x0652


def lv_shape(text: str) -> str:
    """`text` as LVGL's ``lv_text_ap_proc`` turns it before drawing it."""
    cps = [ord(ch) for ch in text] + [0, 0]
    n = len(text)
    out: list[int] = []
    i = 0
    previous: int | None = None
    while i < n:
        current = _ap_index(cps[i])
        following = _ap_index(cps[i + 1])
        if _vowel(cps[i]):
            out.append(cps[i])
            i += 1
            continue
        if _vowel(cps[i + 1]):
            following = _ap_index(cps[i + 2])
        if current is None:
            out.append(cps[i])
            i += 1
            previous = None
            continue
        to_previous = 0 if i == 0 or previous is None else _AP_TABLE[previous][6]
        to_next = 0 if i == n - 1 or following is None else _AP_TABLE[following][5]
        if _AP_TABLE[current][0] == 34 and following is not None:
            ligature = _LAM_ALEF.get(_AP_TABLE[following][0] + _AP_BASE)
            if ligature:
                out.append(ligature + (1 if to_previous else 0))
                previous = None
                i += 2
                continue
        end, initial, medial, isolated = _forms(_AP_TABLE[current])
        if to_previous and to_next:
            out.append(medial)
        elif to_next:
            out.append(initial)
        elif to_previous:
            out.append(end)
        else:
            out.append(isolated)
        previous = current
        i += 1
    return "".join(chr(cp) for cp in out)


def _arabic_alphabet() -> frozenset[str]:
    """Every glyph LVGL's joining can make of an Arabic or Persian letter, the
    letters it leaves as they are, and Arabic punctuation."""
    glyphs = {chr(cp) for row in _AP_TABLE if row[0] < 200 for cp in _forms(row)}
    glyphs |= {chr(cp + i) for cp in _LAM_ALEF.values() for i in (0, 1)}
    glyphs |= {chr(cp) for cp in range(0x0621, 0x064B) if _ap_index(cp) is None}
    return frozenset(glyphs | set("،؛؟") | set(ARABIC_DIGITS) | {LRM})


#: What a house in Arabic may be sent at any time (an alert's own words): the
#: whole alphabet as LVGL draws it and the Arabic-Indic digits, under 200 glyphs.
ARABIC_ALPHABET = _arabic_alphabet()


# --- what the screen can draw ----------------------------------------------------------


@dataclass(frozen=True)
class Scripts:
    """The scripts a piece of text may use beyond Latin, Greek and Cyrillic."""

    arabic: bool = False
    hebrew: bool = False
    cjk: bool = False


#: A room's own names: the config brings a font for each.
NAMES = Scripts(arabic=True, hebrew=True, cjk=True)
#: What the server sends once a minute (the date, the weather, an alert): the
#: house language's alphabet, which every config of that house carries.
LATIN_ONLY = Scripts()
#: Houses whose own language is written with Chinese characters.
CJK_HOUSES = frozenset({"zh", "ja"})


def sent_scripts(locale: str) -> Scripts:
    return Scripts(arabic=lang_of(locale) == "ar", cjk=lang_of(locale) in CJK_HOUSES)


def drawable(ch: str, scripts: Scripts = NAMES) -> bool:
    if ch in PUNCTUATION or within(ch, LATIN) or within(ch, GREEK) or within(ch, CYRILLIC):
        return True
    # Marks LVGL would not place, unassigned code points, and the invisible
    # format characters (bar the one left-to-right mark the screen's own words use).
    if unicodedata.category(ch) in ("Mn", "Cn", "Co", "Cs") or (
            unicodedata.category(ch) == "Cf" and ch != LRM):
        return False
    if scripts.arabic and (within(ch, ARABIC) or ch == LRM):
        return True
    if scripts.hebrew and within(ch, HEBREW):
        return True
    return scripts.cjk and within(ch, CJK)


def unmarked(text: str) -> str:
    """`text` without the marks LVGL cannot place over a letter: Arabic vowel
    signs, shadda, sukun, Quranic marks and the dagger alef, Hebrew points and
    cantillation, as combining marks or as their presentation forms. Letters
    written with a mark as one code point (Hebrew with a dagesh, U+FB2A...)
    are taken apart first, so the letter stays and only the mark goes; the
    Arabic letters with a hamza or madda are letters, not marks, and stay."""
    out: list[str] = []
    for ch in text:
        if 0xFB1D <= ord(ch) <= 0xFB4F:  # Hebrew letters with points, as one glyph
            ch = unicodedata.normalize("NFD", ch)
        for part in ch:
            if unicodedata.category(part) == "Mn" or within(part, _MARK_FORMS):
                continue
            out.append(part)
    return "".join(out)


def lv_order(text: str) -> str:
    """`text` with each number in Arabic-Indic digits written back to front.

    LVGL's bidi (lv_bidi.c, 9.6) counts U+0600-U+06FF as right-to-left letters,
    digits included, and reverses a right-to-left run letter by letter; only
    Western digits are kept in order. A number sent back to front comes out
    the right way round, with its separators (٢١:٣٠, ١٢٫٥). Apply it once, to
    the text as it is sent: it is its own inverse."""
    return _INDIC_NUMBER.sub(lambda m: m.group(0)[::-1], text)


def screen_text(text: str, limit: int = 0, scripts: Scripts = NAMES, *,
                indic: bool = False) -> str:
    """`text` as the screen can draw it: one line, the letters its fonts have.

    A letter the fonts lack is dropped rather than drawn as a box; "$" goes
    too, because ESPHome reads `$name` in a config as a substitution. Digits
    become Western ones, unless `indic` (an Arabic house that writes
    Arabic-Indic digits: they stay, in logical order, and the caller sends
    them through `lv_order`). Arabic vowel signs and Hebrew points go (LVGL
    places no marks: `unmarked`). Returns "" when nothing readable is left (a
    name in a script LVGL cannot shape, emoji), and the caller says something
    plainer instead.
    """
    digits = _PERSIAN_DIGITS if indic and scripts.arabic else _WESTERN_DIGITS
    raw = " ".join(unmarked(str(text)).translate(digits).split())
    kept = "".join(ch for ch in raw if ch != "$" and drawable(ch, scripts))
    kept = " ".join(kept.split())
    letters = sum(1 for ch in kept if ch.isalnum())
    wanted = sum(1 for ch in raw if ch.isalnum())
    if not letters or letters * 2 < wanted:
        return ""
    if limit and len(kept) > limit:
        kept = kept[: limit - 1].rstrip() + "…"
    return kept


# --- the house's language on the screen ------------------------------------------------


def lang_of(tag: str) -> str:
    return canonical(tag or "en-US").split("-")[0]


def region_of(tag: str) -> str | None:
    for part in canonical(tag or "en-US").split("-")[1:]:
        if part == "u":
            break
        if len(part) == 2 and part.isalpha():
            return part
    return None


def is_rtl(tag: str) -> bool:
    return direction(tag) == "rtl"


@dataclass(frozen=True)
class ScreenWords:
    """The few words the screen says itself, in the house's language.

    The server fills them from the product's words (eink/words.py, through
    esp/state.py `screen_words`); this module imports nothing of the server's,
    so ESPHome's checker can write the sample configs without it.
    """

    locale: str = "en-US"
    #: The clock in Arabic-Indic digits (an Arabic house that writes them).
    indic: bool = False
    lights: str = "Lights"
    #: A light, a scene whose name the screen cannot draw: "{number}" is its place.
    light: str = "Light {number}"
    scene: str = "Scene {number}"
    heat: str = "Heat"
    music: str = "Music"
    #: The 12-hour clock's marks.
    am: str = "AM"
    pm: str = "PM"
    #: The Chinese or Japanese characters the server may send in this language
    #: (days, dates, weather, alerts' fixed words): their glyphs go in the font.
    glyphs: str = ""

    @property
    def rtl(self) -> bool:
        return is_rtl(self.locale)

    @property
    def cjk(self) -> bool:
        """A Chinese or Japanese house: 下午2:05, the 12-hour mark first."""
        return lang_of(self.locale) in CJK_HOUSES

    @property
    def arabic(self) -> bool:
        return lang_of(self.locale) == "ar"


# --- the fonts -------------------------------------------------------------------------


def cjk_family(text: str, locale: str) -> str:
    """The Noto Sans that draws a name the way its readers expect: Korean when
    it has Hangul, Japanese when it has kana, else Chinese (Traditional in
    Taiwan, Hong Kong and Macau). Google Fonts' Japanese and Korean cuts lack
    many Simplified Chinese characters, so a name with neither is Chinese
    (Japanese in a house whose language is Japanese)."""
    if has(text, HANGUL):
        return "Noto Sans KR"
    if has(text, KANA) or lang_of(locale) == "ja":
        return "Noto Sans JP"
    return house_cjk_family(locale)


def house_cjk_family(locale: str) -> str:
    """The Noto Sans a Chinese or Japanese house's own words are drawn in."""
    if lang_of(locale) == "ja":
        return "Noto Sans JP"
    traditional = is_traditional_chinese(locale) or region_of(locale) in ("TW", "HK", "MO")
    return "Noto Sans TC" if traditional else "Noto Sans SC"


def extra_glyphs(texts: list[str], locale: str, fixed: str = "") -> dict[str, str]:
    """{font family: the glyphs it draws} for the body font's extras: what the
    names use (shaped as LVGL shapes them) and, in an Arabic house, the whole
    alphabet. `fixed` is a Chinese or Japanese house's own characters (days,
    weather...), drawn in the house's family. Latin, Greek and Cyrillic are
    Inter's and are not here."""
    shaped = "".join(lv_shape(screen_text(t)) for t in texts)
    arabic = {ch for ch in shaped if within(ch, ARABIC)}
    if lang_of(locale) == "ar":
        arabic |= ARABIC_ALPHABET
    hebrew = {ch for ch in shaped if within(ch, HEBREW)}
    # Each CJK name in its own family's cut; a character two families share
    # is drawn by the first that needs it (a font holds each glyph once).
    cjk: dict[str, set[str]] = {}
    seen: set[str] = {ch for ch in fixed if within(ch, CJK)}
    if seen:
        cjk[house_cjk_family(locale)] = set(seen)
    for name in texts:
        chars = {ch for ch in screen_text(name) if within(ch, CJK)} - seen
        if chars:
            cjk.setdefault(cjk_family(name, locale), set()).update(chars)
            seen |= chars
    out: dict[str, str] = {}
    if arabic:
        out["Noto Sans Arabic"] = "".join(sorted(arabic))
    if hebrew:
        out["Noto Sans Hebrew"] = "".join(sorted(hebrew))
    for family, chars in cjk.items():
        out[family] = "".join(sorted(chars))
    return out


def needs_bidi(texts: list[str], locale: str) -> bool:
    return is_rtl(locale) or any(has(t, RTL) for t in texts)


def needs_joining(texts: list[str], locale: str) -> bool:
    return lang_of(locale) == "ar" or any(has(t, ARABIC) for t in texts)
