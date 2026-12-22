"""What a room screen asks for once a minute: the date, the weather line, the
alert of the moment, and whether it is night.

All of it comes from where the e-ink displays get theirs (eink/data.py
`gather`): the room's board for the weather, the alert watcher for the room's
alerts, the room's night setting, in the screen's language (the house's, or
the one chosen for it). The words are sent as the screen can draw them
(esp/text.py `screen_text`): Latin, Greek and Cyrillic, and in an Arabic
house the Arabic alphabet, whose font every config of that house carries.
A house that writes Arabic-Indic digits (ar-EG, ar-SA) gets them, each number
sent back to front for LVGL's bidi (esp/text.py `lv_order`); every other
house gets Western digits.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from homeframe.core.locale import house_locale
from homeframe.core.logging import get_logger
from homeframe.eink.data import gather
from homeframe.eink.models import EinkDisplay
from homeframe.eink.refresh import SEVERITY_RANK
from homeframe.eink.words import (
    day_and_date,
    is_cjk,
    language,
    numbering,
    screen_glyphs,
    word,
)
from homeframe.esp.config import POLL_SECONDS
from homeframe.esp.models import EspScreen
from homeframe.esp.text import ScreenWords, lv_order, region_of, screen_text, sent_scripts

log = get_logger(__name__)

# A house that has not said when it sleeps (no sleep entity): these hours.
NIGHT_START, NIGHT_END = time(23, 0), time(6, 0)
MAX_WEATHER, MAX_ALERT, MAX_DATE = 48, 96, 40


def screen_locale(ctx, screen: EspScreen) -> str:
    """The screen's language: its own choice, else the house's."""
    return str(house_locale(ctx.appearance.get(), screen=screen.locale))


def western_digits(tag: str) -> str:
    """`tag` with Western digits: what the screen's words are said with."""
    if numbering(tag) != "arab":
        return tag
    lang, region = tag.split("-")[0], region_of(tag)
    return f"{lang}-{region}-u-nu-latn" if region else f"{lang}-u-nu-latn"


def indic(tag: str) -> bool:
    """Whether the screen writes Arabic-Indic digits: an Arabic house whose
    numbers are written in them."""
    return language(tag) == "ar" and numbering(tag) == "arab"


def sent(text: str, limit: int, tag: str) -> str:
    """Text the server sends the screen, as it will draw it."""
    kept = screen_text(text, limit, sent_scripts(tag), indic=indic(tag))
    return lv_order(kept) if indic(tag) else kept


def screen_words(tag: str) -> ScreenWords:
    """The words the config writes onto the screen, from the product's words
    (eink/words.py), in `tag`'s language. The names and these words keep
    Western digits ("ضوء 1"); the clock follows the house (`indic`)."""
    said = western_digits(tag)
    english = language(said) == "en"
    return ScreenWords(
        locale=said,
        indic=indic(tag),
        lights=word(said, "lights"),
        light=word(said, "esp_light", number="{number}"),
        scene=word(said, "esp_scene", number="{number}"),
        heat=word(said, "esp_heat"),
        music=word(said, "esp_music"),
        # The English clock says "AM" and "PM", as it always has.
        am="AM" if english else word(said, "am"),
        pm="PM" if english else word(said, "pm"),
        glyphs=screen_glyphs(said),
    )


def date_line(moment: datetime, tag: str) -> str:
    day, date = day_and_date(moment, tag)
    if is_cjk(tag):
        return f"{date} {day}"  # 10月31日 星期六
    return f"{day}، {date}" if language(tag) == "ar" else f"{day}, {date}"


def by_the_clock(now: datetime) -> bool:
    return now.time() >= NIGHT_START or now.time() < NIGHT_END


def weather_line(weather: Any, tag: str = "en-US") -> str:
    """"Sunny 72° • 75° / 60°". In Arabic the high and the low are said in
    words ("مشمس 72° • العظمى 75° الصغرى 60°"): LVGL's simple bidi would put
    three bare numbers in the wrong order."""
    if weather is None:
        return ""
    line = f"{weather.condition} {weather.temperature}".strip()
    if weather.high and weather.low:
        if language(tag) == "ar":
            high, low = word(tag, "high", value=weather.high), word(tag, "low", value=weather.low)
            line += f" • {high} {low}"
        else:
            line += f" • {weather.high} / {weather.low}"
    return sent(line, MAX_WEATHER, tag)


async def state_for(ctx, screen: EspScreen, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now()
    # In the house's own digits: Arabic-Indic ones where it writes them.
    locale = screen_locale(ctx, screen)
    out: dict[str, Any] = {
        "date": sent(date_line(now, locale), MAX_DATE, locale), "weather": "", "alert": "",
        "critical": False, "night": by_the_clock(now), "poll": POLL_SECONDS,
    }
    draft = EinkDisplay(id=screen.id, name=screen.name, protocol="esphome", model="preview",
                        width=800, height=480, room_id=screen.room_id, board_id=screen.board_id,
                        locale=locale)
    try:
        gathered = await gather(ctx, draft, now, cjk=True)
    except Exception as exc:  # noqa: BLE001 - the screen still gets its date
        log.info("esp_state_unread", screen_id=screen.id, error=str(exc))
        return out
    out["weather"] = weather_line(gathered.face.weather, locale)
    live = sorted((a for a in gathered.alerts if a.due_in is None),
                  key=lambda a: -SEVERITY_RANK.get(a.severity, -1))
    if live:
        # An alert whose words the screen cannot draw still shows as an alert.
        out["alert"] = sent(live[0].title, MAX_ALERT, locale) or word(locale, "esp_alert")
        out["critical"] = live[0].severity == "critical"
    if gathered.presence.asleep is not None:
        out["night"] = bool(gathered.presence.asleep)
    return out
