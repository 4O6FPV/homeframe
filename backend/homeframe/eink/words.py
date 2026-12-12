"""The words an e-ink face says itself, and its dates, times and digits.

The screens say their words from the frontend's catalogs (frontend/src/i18n);
the server draws an e-ink face on its own, with no browser and no Intl, so the
few words that face writes itself live here, per language, beside the date
and the clock in that language's own order.

English is the house's own: its output is unchanged ("Saturday", "October 31"
or "31 October", "2:05 pm"). Arabic follows what Intl gives for the same tag
under current CLDR (48): a bare "ar" writes Western digits, "ar-EG" and the
other Mashriq regions Arabic-Indic ones, and "-u-nu-arab" / "-u-nu-latn" pick
either for any region. The months are the Egyptian/MSA names, the Levant's own
for Iraq, Jordan, Lebanon, Palestine and Syria.

The Arabic words are Homeframe's own, not a catalog's: the frontend has none
yet for these.
"""

from __future__ import annotations

from datetime import datetime

from homeframe.core.languages import canonical, direction

# Where Intl's "ar-<region>" writes Arabic-Indic digits (CLDR 48 defaultNumberingSystem).
_ARAB_DIGIT_REGIONS = frozenset(
    "BH DJ EG ER IL IQ JO KM KW LB MR OM PS QA SA SD SO SS SY TD YE".split()
)
# Where Arabic names the months the Levant's way (كانون الثاني, …).
_LEVANT_REGIONS = frozenset({"IQ", "JO", "LB", "PS", "SY"})
# Where English writes the month first ("December 1"); elsewhere "1 December".
_MONTH_FIRST_REGIONS = frozenset({"US", "CA", "PH", "PR", "GU", "VI", "AS", "UM", "MP"})

_WESTERN = "0123456789"
_ARABIC_INDIC = "٠١٢٣٤٥٦٧٨٩"
_TO_ARABIC_INDIC = str.maketrans(_WESTERN + "%", _ARABIC_INDIC + "٪")

_AR_DAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_AR_MONTHS = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس",
              "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
_AR_MONTHS_LEVANT = ("كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز",
                     "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول")

# The face's own words. A language without an entry says the English.
WORDS: dict[str, dict[str, str]] = {
    "en": {
        "coming_up": "Coming up",
        "home": "Home",
        "updated": "Updated {time}",
        "battery": "Battery {percent}%",
        "note": "Note",
        "nothing_on": "Nothing on the calendar",
        "more": "+{count} more",
        "high": "H {value}",
        "low": "L {value}",
        "today": "Today",
        "tomorrow": "Tomorrow",
        "now": "Now",
        "busy": "Busy",
        "am": "am",
        "pm": "pm",
        "lights": "Lights",
        "lights_on": "{count} on",
        "off": "Off",
        "on": "On",
        "heating": "Heating",
        "blinds": "Blinds",
        "open": "Open",
        "closed": "Closed",
        "fan": "Fan",
        "playing": "Playing",
        "unlocked": "Unlocked",
        "doors_locks": "Doors & locks",
        "all_secure": "All secure",
        "ha_unreachable": "Home Assistant is not reachable",
        "calendar_unread": "The calendar could not be read",
        "clear-night": "Clear",
        "cloudy": "Cloudy",
        "exceptional": "Unusual weather",
        "fog": "Fog",
        "hail": "Hail",
        "lightning": "Thunder",
        "lightning-rainy": "Thunderstorms",
        "partlycloudy": "Partly cloudy",
        "pouring": "Heavy rain",
        "rainy": "Rain",
        "snowy": "Snow",
        "snowy-rainy": "Sleet",
        "sunny": "Sunny",
        "windy": "Windy",
        "windy-variant": "Windy",
        # A small ESP32 touchscreen's (esp/state.py `screen_words`, #270): a
        # light, a scene, the thermostat and the speaker when the screen cannot
        # draw their own names, and an alert whose words it cannot draw.
        "esp_light": "Light {number}",
        "esp_scene": "Scene {number}",
        "esp_heat": "Heat",
        "esp_music": "Music",
        "esp_alert": "Alert",
        # The calendar feed's (core/calendar_feed.py, #173): its name in a
        # phone's calendar app, and what it calls a dinner, a chore and
        # somebody's shift.
        "feed_calendar": "Homeframe",
        "feed_dinner": "Dinner: {title}",
        "feed_chore": "Chore: {name}",
        "feed_chore_for": "Chore for {person}: {name}",
        "feed_shift_for": "{person}: {label}",
        # The basic face's (panels/basic_face.py, #77): the small page an old
        # iPad shows, sent with its words already said.
        "basic_title": "Basic view",
        "basic_reconnecting": "Reconnecting…",
        "basic_unpaired": "This screen is no longer paired.",
        "basic_no_board": (
            "This screen doesn’t have a board yet. Pick one in the admin, under Screens."
        ),
        "basic_unavailable": "Unavailable",
        "basic_not_allowed": "Not allowed on this screen",
        "basic_failed": "That didn’t work. Try again.",
        # Trash day (#157, standalone/trash.py) and the ok-to-wake clock
        # (#136, rules/okwake.py), on e-ink and the basic face.
        "trash_tomorrow": "Trash goes out tomorrow",
        "trash_tomorrow_recycling": "Trash and recycling go out tomorrow",
        "trash_today": "Trash day today",
        "trash_today_recycling": "Trash and recycling day today",
        "trash_moved": "{line}, moved for a holiday",
        "okwake_night": "Still sleep time · up at {time}",
        "okwake_almost": "Almost time to get up · {time}",
        "okwake_ok": "OK to get up",
        "basic_pin_title": "Enter the PIN",
        "basic_pin_wrong": "Wrong PIN. Try again.",
        "basic_pin_locked": "Too many wrong PINs. Try again later.",
        "basic_pin_ok": "OK",
        "basic_pin_cancel": "Cancel",
        "basic_pin_delete": "Delete",
        "basic_battery_low": "Low",
        "basic_battery_ok": "Normal",
        # The pairing page's and the "too old" page's (api/pages.py `said`): the
        # English here is the text in pages/pair.html, pages/pair.js and
        # pages/unsupported.html, character for character; another language's
        # takes its place when the page is served (tests/unit/test_page_words.py).
        "pair_title": "Pair this screen",
        "pair_new": "new screen",
        "pair_sub": (
            "In the admin, open <strong>Screens → Add a screen</strong> and type this code "
            "under <strong>Enter the code on the screen</strong>."
        ),
        "pair_asking": "Asking the server for a code…",
        "pair_basic": (
            "This browser is too old for the full boards, so this screen will show the "
            "basic view: the time, the weather and the room’s lights."
        ),
        "pair_waiting": "Waiting for the admin… This code works for {time} more.",
        "pair_refused": "The server said no.",
        "pair_unreachable": "Could not reach the server.",
        "pair_retry": "Trying again shortly…",
        "pair_paired": "Paired. Opening this screen’s board…",
        "pair_lost": "Lost the server for a moment.",
        "pair_too_old": (
            "This browser is too old for Homeframe. The boards need Safari 15.4 or later "
            "(an iPad Air 2, iPad mini 4 or newer can update to iPadOS 15.8 in Settings → "
            "General → Software Update) or Chrome 93 or later. The basic view needs iOS 12 "
            "or later."
        ),
        "old_title": "This browser is too old",
        "old_this": "this screen",
        "old_sub": "This browser is too old to show a Homeframe board.",
        "old_needs": (
            "Homeframe needs <strong>Safari 15.4</strong> or later (iOS or iPadOS 15.4), "
            "or <strong>Chrome 93</strong> or later."
        ),
        "old_newer": (
            "<strong>iPad Air 2, iPad mini 4, and newer:</strong> update in Settings → "
            "General → Software Update (they can go to iPadOS 15.8 or later), then open "
            "this page again."
        ),
        "old_older": (
            "<strong>iPad Air (first generation), iPad mini 2 and 3:</strong> these stop at "
            "iOS 12 and can’t run the full boards. As a screen they show the basic view "
            "(the time, the weather and the room’s lights): "
            "<a href=\"../pair\">pair this iPad as a screen</a>."
        ),
        "old_android": (
            "<strong>Android:</strong> update Chrome or Android System WebView from the "
            "Play Store."
        ),
        "old_after": "After updating, open this screen’s address again.",
    },
    "ar": {
        "coming_up": "القادم",
        "home": "المنزل",
        "updated": "آخر تحديث {time}",
        "battery": "البطارية {percent}%",
        "note": "ملاحظة",
        "nothing_on": "لا شيء في التقويم",
        "more": "+{count} أخرى",
        "high": "العظمى {value}",
        "low": "الصغرى {value}",
        "today": "اليوم",
        "tomorrow": "غدًا",
        "now": "الآن",
        "busy": "مشغول",
        "am": "ص",
        "pm": "م",
        "lights": "الأضواء",
        "lights_on": "{count} مضاءة",
        "off": "مطفأ",
        "on": "يعمل",
        "heating": "التدفئة",
        "blinds": "الستائر",
        "open": "مفتوح",
        "closed": "مغلق",
        "fan": "المروحة",
        "playing": "قيد التشغيل",
        "unlocked": "غير مقفل",
        "doors_locks": "الأبواب والأقفال",
        "all_secure": "كلها مؤمّنة",
        "ha_unreachable": "تعذّر الوصول إلى Home Assistant",
        "calendar_unread": "تعذّرت قراءة التقويم",
        "clear-night": "صافٍ",
        "cloudy": "غائم",
        "exceptional": "طقس غير معتاد",
        "fog": "ضباب",
        "hail": "بَرَد",
        "lightning": "رعد",
        "lightning-rainy": "عواصف رعدية",
        "partlycloudy": "غائم جزئيًا",
        "pouring": "أمطار غزيرة",
        "rainy": "مطر",
        "snowy": "ثلج",
        "snowy-rainy": "مطر وثلج",
        "sunny": "مشمس",
        "windy": "عاصف",
        "windy-variant": "عاصف",
        "esp_light": "ضوء {number}",
        "esp_scene": "مشهد {number}",
        "esp_heat": "التدفئة",
        "esp_music": "الموسيقى",
        "esp_alert": "تنبيه",
        "feed_calendar": "تقويم المنزل",
        "feed_dinner": "العشاء: {title}",
        "feed_chore": "مهمة: {name}",
        "feed_chore_for": "مهمة {person}: {name}",
        "feed_shift_for": "{person}: {label}",
        "basic_title": "العرض الأساسي",
        "basic_reconnecting": "جارٍ إعادة الاتصال…",
        "basic_unpaired": "هذه الشاشة لم تعد مقترنة.",
        "basic_no_board": (
            "لا توجد لوحة لهذه الشاشة بعد. اختر واحدة من الإدارة، ضمن الشاشات."
        ),
        "basic_unavailable": "غير متاح",
        "basic_not_allowed": "غير مسموح على هذه الشاشة",
        "basic_failed": "لم ينجح ذلك. حاول مرة أخرى.",
        "trash_tomorrow": "تُخرَج النفايات غدًا",
        "trash_tomorrow_recycling": "تُخرَج النفايات والمواد القابلة لإعادة التدوير غدًا",
        "trash_today": "اليوم يوم النفايات",
        "trash_today_recycling": "اليوم يوم النفايات وإعادة التدوير",
        "trash_moved": "{line}، مؤجَّل يومًا بسبب عطلة",
        "okwake_night": "ما زال وقت النوم · الاستيقاظ {time}",
        "okwake_almost": "اقترب وقت الاستيقاظ · {time}",
        "okwake_ok": "حان وقت الاستيقاظ",
        "basic_pin_title": "أدخل رمز PIN",
        "basic_pin_wrong": "رمز PIN غير صحيح. حاول مرة أخرى.",
        "basic_pin_locked": "محاولات خاطئة كثيرة. حاول لاحقًا.",
        "basic_pin_ok": "موافق",
        "basic_pin_cancel": "إلغاء",
        "basic_pin_delete": "حذف",
        "basic_battery_low": "منخفضة",
        "basic_battery_ok": "طبيعية",
        "pair_title": "إقران هذه الشاشة",
        "pair_new": "شاشة جديدة",
        "pair_sub": (
            "في الإدارة، افتح <strong>الشاشات ← إضافة شاشة</strong> واكتب هذا الرمز "
            "في خانة <strong>أدخل الرمز الظاهر على الشاشة</strong>."
        ),
        "pair_asking": "جارٍ طلب رمز من الخادم…",
        "pair_basic": (
            "هذا المتصفح أقدم من أن يعرض اللوحات الكاملة، لذا ستعرض هذه الشاشة العرض "
            "الأساسي: الوقت والطقس وأضواء الغرفة."
        ),
        "pair_waiting": "في انتظار المسؤول… يبقى هذا الرمز صالحًا لمدة {time}.",
        "pair_refused": "رفض الخادم الطلب.",
        "pair_unreachable": "تعذّر الوصول إلى الخادم.",
        "pair_retry": "ستُعاد المحاولة بعد قليل…",
        "pair_paired": "تم الإقران. جارٍ فتح لوحة هذه الشاشة…",
        "pair_lost": "انقطع الاتصال بالخادم للحظة.",
        "pair_too_old": (
            "هذا المتصفح أقدم من أن يشغّل Homeframe. تحتاج اللوحات إلى Safari 15.4 أو أحدث "
            "(يمكن تحديث iPad Air 2 و iPad mini 4 وما بعدهما إلى iPadOS 15.8 من الإعدادات ← "
            "عام ← تحديث البرامج) أو Chrome 93 أو أحدث. يحتاج العرض الأساسي إلى iOS 12 "
            "أو أحدث."
        ),
        "old_title": "هذا المتصفح قديم جدًا",
        "old_this": "هذه الشاشة",
        "old_sub": "هذا المتصفح أقدم من أن يعرض لوحة Homeframe.",
        "old_needs": (
            "يحتاج Homeframe إلى <strong>Safari 15.4</strong> أو أحدث (iOS أو iPadOS 15.4)، "
            "أو <strong>Chrome 93</strong> أو أحدث."
        ),
        "old_newer": (
            "<strong>iPad Air 2 و iPad mini 4 وما بعدهما:</strong> حدّث من الإعدادات ← عام ← "
            "تحديث البرامج (تصل إلى iPadOS 15.8 أو أحدث)، ثم افتح هذه الصفحة مرة أخرى."
        ),
        "old_older": (
            "<strong>iPad Air (الجيل الأول) و iPad mini 2 و 3:</strong> تتوقف عند iOS 12 "
            "ولا تستطيع تشغيل اللوحات الكاملة. كشاشة تعرض العرض الأساسي (الوقت والطقس "
            "وأضواء الغرفة): <a href=\"../pair\">أقرن هذا الـ iPad كشاشة</a>."
        ),
        "old_android": (
            "<strong>Android:</strong> حدّث Chrome أو Android System WebView من متجر Play."
        ),
        "old_after": "بعد التحديث، افتح عنوان هذه الشاشة مرة أخرى.",
    },
}


def _parts(tag: str | None) -> tuple[str, str | None, str | None]:
    """(language, region, numbering system) of a tag, as far as it says them."""
    parts = canonical(tag or "en-US").split("-")
    region = nu = None
    for i, part in enumerate(parts[1:], start=1):
        if part == "u":
            rest = parts[i + 1:]
            if len(rest) >= 2 and rest[0] == "nu":
                nu = rest[1]
            break
        if (len(part) == 2 and part.isalpha()) or (len(part) == 3 and part.isdigit()):
            region = part
    return parts[0], region, nu


def language(tag: str | None) -> str:
    """The language whose words the face says: one in WORDS, else English."""
    lang = _parts(tag)[0]
    return lang if lang in WORDS else "en"


def is_rtl(tag: str | None) -> bool:
    return direction(tag) == "rtl"


def numbering(tag: str | None) -> str:
    """"arab" (Arabic-Indic digits) or "latn", as Intl picks for `tag`."""
    lang, region, nu = _parts(tag)
    if nu in ("arab", "latn"):
        return nu
    if lang == "ar" and region in _ARAB_DIGIT_REGIONS:
        return "arab"
    return "latn"


def digits(text: str, tag: str | None) -> str:
    """`text` with its digits (and a decimal point between two, and %) in the
    tag's numbering system; unchanged for Western digits.

    Western digits in a right-to-left language keep their % or ° on their
    right, as Intl does, with a left-to-right mark either side of it.
    """
    if not text:
        return text
    if numbering(tag) != "arab":
        if not is_rtl(tag):
            return text
        out = []
        for i, ch in enumerate(text):
            if ch in "%°" and i and text[i - 1].isdigit():
                out.append(f"\u200e{ch}\u200e")
            else:
                out.append(ch)
        return "".join(out)
    out = []
    for i, ch in enumerate(text):
        if ch == "." and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit():
            out.append("٫")
        else:
            out.append(ch)
    return "".join(out).translate(_TO_ARABIC_INDIC)


def word(tag: str | None, key: str, **values: object) -> str:
    """One of the face's words in the tag's language, its numbers in its digits."""
    table = WORDS[language(tag)]
    text = table.get(key) or WORDS["en"][key]
    if values:
        text = text.format(**{k: digits(str(v), tag) for k, v in values.items()})
    return digits(text, tag)


def phrase(tag: str | None, key: str, **values: object) -> str:
    """One of the words with what the household wrote put in as it wrote it:
    a dinner's or a chore's name keeps its own digits (the calendar feed)."""
    table = WORDS[language(tag)]
    return (table.get(key) or WORDS["en"][key]).format(**values)


def day_and_date(moment: datetime, tag: str | None) -> tuple[str, str]:
    """("Saturday", "October 31"), ("Saturday", "31 October") or ("السبت", "31 أكتوبر")."""
    _, region, _ = _parts(tag)
    if language(tag) == "ar":
        months = _AR_MONTHS_LEVANT if region in _LEVANT_REGIONS else _AR_MONTHS
        day = digits(str(moment.day), tag)
        return _AR_DAYS[moment.weekday()], f"{day} {months[moment.month - 1]}"
    if region is not None and region not in _MONTH_FIRST_REGIONS:
        return moment.strftime("%A"), f"{moment.day} {moment.strftime('%B')}"
    return moment.strftime("%A"), f"{moment.strftime('%B')} {moment.day}"


def short_day(moment: datetime, tag: str | None) -> str:
    """The day's short name: "Sat"; Arabic (as CLDR) has no shorter than the name."""
    if language(tag) == "ar":
        return _AR_DAYS[moment.weekday()]
    return moment.strftime("%A")[:3]


def weekday(moment: datetime, tag: str | None) -> str:
    """An event's day when it is not today or tomorrow: "Mon", "الاثنين"."""
    if language(tag) == "ar":
        return _AR_DAYS[moment.weekday()]
    return moment.strftime("%a")


def clock(moment: datetime, hour12: bool, tag: str | None = None) -> str:
    """"2:05 pm", "6 pm" or "18:00": how the face says a time; "2:05 م" in Arabic."""
    if not hour12:
        text = f"{moment.hour:02d}:{moment.minute:02d}"
    else:
        hour = moment.hour % 12 or 12
        suffix = word(tag, "am" if moment.hour < 12 else "pm")
        text = f"{hour} {suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {suffix}"
    return digits(text, tag)


def trash_line(tag: str | None, shown: dict | None) -> str | None:
    """Trash day as a line ("Trash goes out tomorrow"), from what
    standalone/trash.py `showing` says; None when nothing is due."""
    when = (shown or {}).get("when")
    if when not in ("today", "tomorrow"):
        return None
    key = f"trash_{when}" + ("_recycling" if shown.get("recycling") else "")
    line = word(tag, key)
    return word(tag, "trash_moved", line=line) if shown.get("moved") else line
