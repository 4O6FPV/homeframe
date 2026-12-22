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

Simplified Chinese ("zh"), Traditional Chinese ("zh-Hant": Taiwan, Hong Kong,
Macau or the Hant script) and Japanese ("ja") are machine translations,
shipped so those houses see their own language on the ESP32 screens (#270)
and not English; a native speaker has not read them yet (docs/TRANSLATING.md
invites corrections). They write dates as 10月31日 and the clock with the
12-hour mark first (下午2:05, 午後2:05). The e-ink renderer's fonts have no CJK
glyphs, so e-ink faces keep saying English for these languages (`eink_tag`).
"""

from __future__ import annotations

from datetime import datetime

from homeframe.core.languages import canonical, direction, is_traditional_chinese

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

_ZH_DAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_ZH_SHORT = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_ZHT_SHORT = ("週一", "週二", "週三", "週四", "週五", "週六", "週日")
_JA_DAYS = ("月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日")
_JA_SHORT = ("月", "火", "水", "木", "金", "土", "日")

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
    # Simplified Chinese: a MACHINE TRANSLATION no native speaker has read yet
    # (docs/TRANSLATING.md invites corrections).
    "zh": {
        "coming_up": "接下来",
        "home": "家",
        "updated": "更新于 {time}",
        "battery": "电量 {percent}%",
        "note": "备注",
        "nothing_on": "日历上没有安排",
        "more": "另有 {count} 项",
        "high": "高 {value}",
        "low": "低 {value}",
        "today": "今天",
        "tomorrow": "明天",
        "now": "现在",
        "busy": "忙碌",
        "am": "上午",
        "pm": "下午",
        "lights": "灯光",
        "lights_on": "{count} 盏亮着",
        "off": "关",
        "on": "开",
        "heating": "供暖",
        "blinds": "窗帘",
        "open": "已打开",
        "closed": "已关闭",
        "fan": "风扇",
        "playing": "播放中",
        "unlocked": "未上锁",
        "doors_locks": "门和门锁",
        "all_secure": "全部已锁好",
        "ha_unreachable": "无法连接 Home Assistant",
        "calendar_unread": "无法读取日历",
        "clear-night": "晴",
        "cloudy": "多云",
        "exceptional": "异常天气",
        "fog": "雾",
        "hail": "冰雹",
        "lightning": "雷电",
        "lightning-rainy": "雷暴",
        "partlycloudy": "局部多云",
        "pouring": "大雨",
        "rainy": "雨",
        "snowy": "雪",
        "snowy-rainy": "雨夹雪",
        "sunny": "晴",
        "windy": "大风",
        "windy-variant": "大风",
        "esp_light": "灯 {number}",
        "esp_scene": "场景 {number}",
        "esp_heat": "供暖",
        "esp_music": "音乐",
        "esp_alert": "警报",
        "feed_calendar": "家庭日历",
        "feed_dinner": "晚餐：{title}",
        "feed_chore": "家务：{name}",
        "feed_chore_for": "{person}的家务：{name}",
        "feed_shift_for": "{person}：{label}",
        "basic_title": "基本视图",
        "basic_reconnecting": "正在重新连接…",
        "basic_unpaired": "此屏幕已不再配对。",
        "basic_no_board": "此屏幕还没有看板。请在管理页的“屏幕”中选择一个。",
        "basic_unavailable": "不可用",
        "basic_not_allowed": "此屏幕不允许",
        "basic_failed": "没有成功，请再试一次。",
        "trash_tomorrow": "明天倒垃圾",
        "trash_tomorrow_recycling": "明天倒垃圾和回收物",
        "trash_today": "今天倒垃圾",
        "trash_today_recycling": "今天倒垃圾和回收物",
        "trash_moved": "{line}，因假日顺延",
        "okwake_night": "还在睡眠时间 · {time}起床",
        "okwake_almost": "快到起床时间了 · {time}",
        "okwake_ok": "可以起床了",
        "basic_pin_title": "输入 PIN 码",
        "basic_pin_wrong": "PIN 码错误，请再试一次。",
        "basic_pin_locked": "错误次数过多，请稍后再试。",
        "basic_pin_ok": "好",
        "basic_pin_cancel": "取消",
        "basic_pin_delete": "删除",
        "basic_battery_low": "电量低",
        "basic_battery_ok": "正常",
        "pair_title": "配对此屏幕",
        "pair_new": "新屏幕",
        "pair_sub": (
            "在管理页中打开<strong>屏幕 → 添加屏幕</strong>，然后在<strong"
            ">输入屏幕上的代码</strong>下输入此代码。"
        ),
        "pair_asking": "正在向服务器请求代码…",
        "pair_basic": (
            "此浏览器太旧，无法显示完整看板，因此这块屏幕将显示基本视图"
            "：时间、天气和房间的灯光。"
        ),
        "pair_waiting": "正在等待管理员… 此代码还可使用 {time}。",
        "pair_refused": "服务器拒绝了请求。",
        "pair_unreachable": "无法连接服务器。",
        "pair_retry": "稍后重试…",
        "pair_paired": "已配对。正在打开此屏幕的看板…",
        "pair_lost": "与服务器的连接中断了片刻。",
        "pair_too_old": (
            "此浏览器太旧，无法运行 Homeframe。看板需要 Safari 15.4 或"
            "更高版本（iPad Air 2、iPad mini 4 及更新的机型可在“设置 → "
            "通用 → 软件更新”中升级到 iPadOS 15.8），或 Chrome 93 或更"
            "高版本。基本视图需要 iOS 12 或更高版本。"
        ),
        "old_title": "此浏览器太旧",
        "old_this": "此屏幕",
        "old_sub": "此浏览器太旧，无法显示 Homeframe 看板。",
        "old_needs": (
            "Homeframe 需要 <strong>Safari 15.4</strong> 或更高版本（iO"
            "S 或 iPadOS 15.4），或 <strong>Chrome 93</strong> 或更高版"
            "本。"
        ),
        "old_newer": (
            "<strong>iPad Air 2、iPad mini 4 及更新的机型：</strong>请"
            "在“设置 → 通用 → 软件更新”中更新（可升级到 iPadOS 15.8 或"
            "更高版本），然后重新打开此页面。"
        ),
        "old_older": (
            "<strong>iPad Air（第一代）、iPad mini 2 和 3：</strong>这"
            "些机型最高只能升级到 iOS 12，无法运行完整看板。作为屏幕，"
            "它们会显示基本视图（时间、天气和房间的灯光）：<a href=\"../pair\""
            ">将此 iPad 配对为屏幕</a>。"
        ),
        "old_android": (
            "<strong>Android：</strong>请在 Play 商店中更新 Chrome 或 A"
            "ndroid System WebView。"
        ),
        "old_after": "更新后，请重新打开此屏幕的地址。",
    },
    # Traditional Chinese (Taiwan, Hong Kong, Macau): a MACHINE TRANSLATION no
    # native speaker has read yet.
    "zh-Hant": {
        "coming_up": "接下來",
        "home": "家",
        "updated": "更新於 {time}",
        "battery": "電量 {percent}%",
        "note": "備註",
        "nothing_on": "行事曆上沒有安排",
        "more": "另有 {count} 項",
        "high": "高 {value}",
        "low": "低 {value}",
        "today": "今天",
        "tomorrow": "明天",
        "now": "現在",
        "busy": "忙碌",
        "am": "上午",
        "pm": "下午",
        "lights": "燈光",
        "lights_on": "{count} 盞亮著",
        "off": "關",
        "on": "開",
        "heating": "暖氣",
        "blinds": "窗簾",
        "open": "已開啟",
        "closed": "已關閉",
        "fan": "風扇",
        "playing": "播放中",
        "unlocked": "未上鎖",
        "doors_locks": "門和門鎖",
        "all_secure": "全部已鎖好",
        "ha_unreachable": "無法連線到 Home Assistant",
        "calendar_unread": "無法讀取行事曆",
        "clear-night": "晴",
        "cloudy": "多雲",
        "exceptional": "異常天氣",
        "fog": "霧",
        "hail": "冰雹",
        "lightning": "雷電",
        "lightning-rainy": "雷雨",
        "partlycloudy": "局部多雲",
        "pouring": "大雨",
        "rainy": "雨",
        "snowy": "雪",
        "snowy-rainy": "雨夾雪",
        "sunny": "晴",
        "windy": "大風",
        "windy-variant": "大風",
        "esp_light": "燈 {number}",
        "esp_scene": "情境 {number}",
        "esp_heat": "暖氣",
        "esp_music": "音樂",
        "esp_alert": "警報",
        "feed_calendar": "家庭行事曆",
        "feed_dinner": "晚餐：{title}",
        "feed_chore": "家事：{name}",
        "feed_chore_for": "{person}的家事：{name}",
        "feed_shift_for": "{person}：{label}",
        "basic_title": "基本檢視",
        "basic_reconnecting": "正在重新連線…",
        "basic_unpaired": "此螢幕已不再配對。",
        "basic_no_board": "此螢幕還沒有看板。請在管理頁的「螢幕」中選擇一個。",
        "basic_unavailable": "無法使用",
        "basic_not_allowed": "此螢幕不允許",
        "basic_failed": "沒有成功，請再試一次。",
        "trash_tomorrow": "明天倒垃圾",
        "trash_tomorrow_recycling": "明天倒垃圾和回收物",
        "trash_today": "今天倒垃圾",
        "trash_today_recycling": "今天倒垃圾和回收物",
        "trash_moved": "{line}，因假日順延",
        "okwake_night": "還在睡眠時間 · {time}起床",
        "okwake_almost": "快到起床時間了 · {time}",
        "okwake_ok": "可以起床了",
        "basic_pin_title": "輸入 PIN 碼",
        "basic_pin_wrong": "PIN 碼錯誤，請再試一次。",
        "basic_pin_locked": "錯誤次數過多，請稍後再試。",
        "basic_pin_ok": "好",
        "basic_pin_cancel": "取消",
        "basic_pin_delete": "刪除",
        "basic_battery_low": "電量低",
        "basic_battery_ok": "正常",
        "pair_title": "配對此螢幕",
        "pair_new": "新螢幕",
        "pair_sub": (
            "在管理頁中開啟<strong>螢幕 → 新增螢幕</strong>，然後在<strong"
            ">輸入螢幕上的代碼</strong>下輸入此代碼。"
        ),
        "pair_asking": "正在向伺服器要求代碼…",
        "pair_basic": (
            "此瀏覽器太舊，無法顯示完整看板，因此這塊螢幕將顯示基本檢視"
            "：時間、天氣和房間的燈光。"
        ),
        "pair_waiting": "正在等待管理員… 此代碼還可使用 {time}。",
        "pair_refused": "伺服器拒絕了要求。",
        "pair_unreachable": "無法連線到伺服器。",
        "pair_retry": "稍後重試…",
        "pair_paired": "已配對。正在開啟此螢幕的看板…",
        "pair_lost": "與伺服器的連線中斷了片刻。",
        "pair_too_old": (
            "此瀏覽器太舊，無法執行 Homeframe。看板需要 Safari 15.4 或"
            "更新版本（iPad Air 2、iPad mini 4 及更新的機型可在「設定 →"
            " 一般 → 軟體更新」中升級到 iPadOS 15.8），或 Chrome 93 或"
            "更新版本。基本檢視需要 iOS 12 或更新版本。"
        ),
        "old_title": "此瀏覽器太舊",
        "old_this": "此螢幕",
        "old_sub": "此瀏覽器太舊，無法顯示 Homeframe 看板。",
        "old_needs": (
            "Homeframe 需要 <strong>Safari 15.4</strong> 或更新版本（iO"
            "S 或 iPadOS 15.4），或 <strong>Chrome 93</strong> 或更新版"
            "本。"
        ),
        "old_newer": (
            "<strong>iPad Air 2、iPad mini 4 及更新的機型：</strong>請"
            "在「設定 → 一般 → 軟體更新」中更新（可升級到 iPadOS 15.8 "
            "或更新版本），然後重新開啟此頁面。"
        ),
        "old_older": (
            "<strong>iPad Air（第一代）、iPad mini 2 和 3：</strong>這"
            "些機型最高只能升級到 iOS 12，無法執行完整看板。作為螢幕，"
            "它們會顯示基本檢視（時間、天氣和房間的燈光）：<a href=\"../pair\""
            ">將此 iPad 配對為螢幕</a>。"
        ),
        "old_android": (
            "<strong>Android：</strong>請在 Play 商店中更新 Chrome 或 A"
            "ndroid System WebView。"
        ),
        "old_after": "更新後，請重新開啟此螢幕的網址。",
    },
    # Japanese: a MACHINE TRANSLATION no native speaker has read yet.
    "ja": {
        "coming_up": "今後の予定",
        "home": "ホーム",
        "updated": "{time} 更新",
        "battery": "電池 {percent}%",
        "note": "メモ",
        "nothing_on": "予定はありません",
        "more": "ほか {count} 件",
        "high": "最高 {value}",
        "low": "最低 {value}",
        "today": "今日",
        "tomorrow": "明日",
        "now": "今",
        "busy": "予定あり",
        "am": "午前",
        "pm": "午後",
        "lights": "照明",
        "lights_on": "{count} 灯オン",
        "off": "オフ",
        "on": "オン",
        "heating": "暖房",
        "blinds": "ブラインド",
        "open": "開いています",
        "closed": "閉まっています",
        "fan": "ファン",
        "playing": "再生中",
        "unlocked": "施錠されていません",
        "doors_locks": "ドアと鍵",
        "all_secure": "すべて施錠済み",
        "ha_unreachable": "Home Assistant に接続できません",
        "calendar_unread": "カレンダーを読み込めませんでした",
        "clear-night": "晴れ",
        "cloudy": "曇り",
        "exceptional": "異常気象",
        "fog": "霧",
        "hail": "雹",
        "lightning": "雷",
        "lightning-rainy": "雷雨",
        "partlycloudy": "晴れ時々曇り",
        "pouring": "大雨",
        "rainy": "雨",
        "snowy": "雪",
        "snowy-rainy": "みぞれ",
        "sunny": "晴れ",
        "windy": "強風",
        "windy-variant": "強風",
        "esp_light": "照明 {number}",
        "esp_scene": "シーン {number}",
        "esp_heat": "暖房",
        "esp_music": "音楽",
        "esp_alert": "警告",
        "feed_calendar": "家のカレンダー",
        "feed_dinner": "夕食：{title}",
        "feed_chore": "家事：{name}",
        "feed_chore_for": "{person}の家事：{name}",
        "feed_shift_for": "{person}：{label}",
        "basic_title": "基本表示",
        "basic_reconnecting": "再接続しています…",
        "basic_unpaired": "この画面はペアリングが解除されました。",
        "basic_no_board": (
            "この画面にはまだボードがありません。管理画面の「画面」で選"
            "んでください。"
        ),
        "basic_unavailable": "利用できません",
        "basic_not_allowed": "この画面では許可されていません",
        "basic_failed": "うまくいきませんでした。もう一度お試しください。",
        "trash_tomorrow": "明日はごみの日です",
        "trash_tomorrow_recycling": "明日はごみと資源ごみの日です",
        "trash_today": "今日はごみの日です",
        "trash_today_recycling": "今日はごみと資源ごみの日です",
        "trash_moved": "{line}（祝日のため変更）",
        "okwake_night": "まだ就寝時間 · {time} に起床",
        "okwake_almost": "もうすぐ起きる時間 · {time}",
        "okwake_ok": "起きてOK",
        "basic_pin_title": "PIN を入力",
        "basic_pin_wrong": "PIN が違います。もう一度お試しください。",
        "basic_pin_locked": "間違いが多すぎます。しばらくしてからお試しください。",
        "basic_pin_ok": "OK",
        "basic_pin_cancel": "キャンセル",
        "basic_pin_delete": "削除",
        "basic_battery_low": "残りわずか",
        "basic_battery_ok": "正常",
        "pair_title": "この画面をペアリング",
        "pair_new": "新しい画面",
        "pair_sub": (
            "管理画面で<strong>画面 → 画面を追加</strong>を開き、<strong"
            ">画面に表示されたコードを入力</strong>の下にこのコードを入"
            "力してください。"
        ),
        "pair_asking": "サーバーにコードを要求しています…",
        "pair_basic": (
            "このブラウザーは古いため、フルボードを表示できません。この"
            "画面は基本表示（時刻、天気、部屋の照明）になります。"
        ),
        "pair_waiting": "管理者の操作を待っています… このコードはあと {time} 有効です。",
        "pair_refused": "サーバーに拒否されました。",
        "pair_unreachable": "サーバーに接続できませんでした。",
        "pair_retry": "まもなく再試行します…",
        "pair_paired": "ペアリングしました。この画面のボードを開いています…",
        "pair_lost": "サーバーとの接続が一時的に切れました。",
        "pair_too_old": (
            "このブラウザーは古いため、Homeframe を実行できません。ボー"
            "ドには Safari 15.4 以降（iPad Air 2、iPad mini 4 以降は「"
            "設定 → 一般 → ソフトウェアアップデート」で iPadOS 15.8 に"
            "更新できます）または Chrome 93 以降が必要です。基本表示に"
            "は iOS 12 以降が必要です。"
        ),
        "old_title": "このブラウザーは古すぎます",
        "old_this": "この画面",
        "old_sub": "このブラウザーは古いため、Homeframe のボードを表示できません。",
        "old_needs": (
            "Homeframe には <strong>Safari 15.4</strong> 以降（iOS また"
            "は iPadOS 15.4）、または <strong>Chrome 93</strong> 以降が"
            "必要です。"
        ),
        "old_newer": (
            "<strong>iPad Air 2、iPad mini 4 以降：</strong>「設定 → 一"
            "般 → ソフトウェアアップデート」で更新してください（iPadOS "
            "15.8 以降に更新できます）。その後、このページをもう一度開"
            "いてください。"
        ),
        "old_older": (
            "<strong>iPad Air（第 1 世代）、iPad mini 2 と 3：</strong>"
            "これらは iOS 12 までで、フルボードを実行できません。画面と"
            "しては基本表示（時刻、天気、部屋の照明）になります：<a href=\"../pair\""
            ">この iPad を画面としてペアリング</a>。"
        ),
        "old_android": (
            "<strong>Android：</strong>Play ストアで Chrome または Andr"
            "oid System WebView を更新してください。"
        ),
        "old_after": "更新後、この画面のアドレスをもう一度開いてください。",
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
    """The language whose words the face says: one in WORDS, else English.
    Chinese is "zh" (Simplified) or "zh-Hant" (Traditional)."""
    lang = _parts(tag)[0]
    if lang == "zh" and is_traditional_chinese(tag):
        return "zh-Hant"
    return lang if lang in WORDS else "en"


#: The languages written with Chinese characters: the date reads 10月31日 and
#: the 12-hour clock puts its mark first.
CJK_LANGUAGES = frozenset({"zh", "zh-Hant", "ja"})


def is_cjk(tag: str | None) -> bool:
    return language(tag) in CJK_LANGUAGES


def eink_tag(tag: str | None) -> str:
    """The tag an e-ink face says its words in: a Chinese or Japanese house
    keeps its region but says English, because the e-ink fonts have no CJK
    glyphs (the ESP32 screens carry them, in their configs)."""
    if not is_cjk(tag):
        return tag or "en-US"
    region = _parts(tag)[1]
    return f"en-{region}" if region else "en"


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
    if is_cjk(tag):
        names = _JA_DAYS if language(tag) == "ja" else _ZH_DAYS
        return names[moment.weekday()], f"{moment.month}月{moment.day}日"
    if language(tag) == "ar":
        months = _AR_MONTHS_LEVANT if region in _LEVANT_REGIONS else _AR_MONTHS
        day = digits(str(moment.day), tag)
        return _AR_DAYS[moment.weekday()], f"{day} {months[moment.month - 1]}"
    if region is not None and region not in _MONTH_FIRST_REGIONS:
        return moment.strftime("%A"), f"{moment.day} {moment.strftime('%B')}"
    return moment.strftime("%A"), f"{moment.strftime('%B')} {moment.day}"


def _short_cjk(moment: datetime, tag: str | None) -> str:
    names = {"ja": _JA_SHORT, "zh-Hant": _ZHT_SHORT}.get(language(tag), _ZH_SHORT)
    return names[moment.weekday()]


def short_day(moment: datetime, tag: str | None) -> str:
    """The day's short name: "Sat", "周六", "土"; Arabic (as CLDR) has no shorter than the name."""
    if is_cjk(tag):
        return _short_cjk(moment, tag)
    if language(tag) == "ar":
        return _AR_DAYS[moment.weekday()]
    return moment.strftime("%A")[:3]


def weekday(moment: datetime, tag: str | None) -> str:
    """An event's day when it is not today or tomorrow: "Mon", "الاثنين", "周一", "月"."""
    if is_cjk(tag):
        return _short_cjk(moment, tag)
    if language(tag) == "ar":
        return _AR_DAYS[moment.weekday()]
    return moment.strftime("%a")


def clock(moment: datetime, hour12: bool, tag: str | None = None) -> str:
    """"2:05 pm", "6 pm" or "18:00": how the face says a time; "2:05 م" in
    Arabic, "下午2:05" in Chinese and "午後2:05" in Japanese (mark first, minutes always)."""
    if hour12 and is_cjk(tag):
        suffix = word(tag, "am" if moment.hour < 12 else "pm")
        return f"{suffix}{moment.hour % 12 or 12}:{moment.minute:02d}"
    if not hour12:
        text = f"{moment.hour:02d}:{moment.minute:02d}"
    else:
        hour = moment.hour % 12 or 12
        suffix = word(tag, "am" if moment.hour < 12 else "pm")
        text = f"{hour} {suffix}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {suffix}"
    return digits(text, tag)


#: The fixed words an ESP32 screen is sent in some form: the date's and the
#: weather's, the clock's marks, and its own labels.
_SCREEN_KEYS = (
    "lights", "am", "pm", "high", "low", "today", "tomorrow", "now", "esp_light", "esp_scene",
    "esp_heat", "esp_music", "esp_alert", "clear-night", "cloudy", "exceptional", "fog", "hail",
    "lightning", "lightning-rainy", "partlycloudy", "pouring", "rainy", "snowy", "snowy-rainy",
    "sunny", "windy", "windy-variant",
)


def screen_glyphs(tag: str | None) -> str:
    """The non-ASCII characters an ESP32 screen in a Chinese or Japanese house
    may be sent (its days, 月 and 日, the weather and its own labels), sorted, for
    the config's font; empty for every other language."""
    if not is_cjk(tag):
        return ""
    table = WORDS[language(tag)]
    days = _JA_DAYS if language(tag) == "ja" else _ZH_DAYS
    text = "".join(table[key] for key in _SCREEN_KEYS) + "".join(days) + "月日"
    return "".join(sorted({ch for ch in text if ord(ch) > 0x7F}))


def trash_line(tag: str | None, shown: dict | None) -> str | None:
    """Trash day as a line ("Trash goes out tomorrow"), from what
    standalone/trash.py `showing` says; None when nothing is due."""
    when = (shown or {}).get("when")
    if when not in ("today", "tomorrow"):
        return None
    key = f"trash_{when}" + ("_recycling" if shown.get("recycling") else "")
    line = word(tag, key)
    return word(tag, "trash_moved", line=line) if shown.get("moved") else line
