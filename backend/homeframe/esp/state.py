"""What a room screen asks for once a minute: the date, the weather line, the
alert of the moment, and whether it is night.

All of it comes from where the e-ink displays get theirs (eink/data.py
`gather`): the room's board for the weather, the alert watcher for the room's
alerts, the room's night setting. The words are sent as the screen can draw
them (config.py `screen_text`): its fonts hold Latin, Greek and Cyrillic
letters and LVGL there lays text out left to right only, so a house in Arabic
or Hebrew gets this screen's few words in English.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from homeframe.core.locale import house_locale
from homeframe.core.logging import get_logger
from homeframe.eink.data import gather
from homeframe.eink.models import EinkDisplay
from homeframe.eink.refresh import SEVERITY_RANK
from homeframe.eink.words import day_and_date, is_rtl
from homeframe.esp.config import POLL_SECONDS, screen_text
from homeframe.esp.models import EspScreen

log = get_logger(__name__)

# A house that has not said when it sleeps (no sleep entity): these hours.
NIGHT_START, NIGHT_END = time(23, 0), time(6, 0)
MAX_WEATHER, MAX_ALERT, MAX_DATE = 48, 96, 40


def screen_locale(ctx, screen: EspScreen) -> str:
    tag = str(house_locale(ctx.appearance.get(), screen=screen.locale))
    return "en-US" if is_rtl(tag) else tag


def by_the_clock(now: datetime) -> bool:
    return now.time() >= NIGHT_START or now.time() < NIGHT_END


def weather_line(weather: Any) -> str:
    if weather is None:
        return ""
    line = f"{weather.condition} {weather.temperature}".strip()
    if weather.high and weather.low:
        line += f" · {weather.high} / {weather.low}"
    return screen_text(line.replace("·", "•"), MAX_WEATHER)


async def state_for(ctx, screen: EspScreen, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now()
    locale = screen_locale(ctx, screen)
    day, date = day_and_date(now, locale)
    out: dict[str, Any] = {
        "date": screen_text(f"{day}, {date}", MAX_DATE), "weather": "", "alert": "",
        "critical": False, "night": by_the_clock(now), "poll": POLL_SECONDS,
    }
    draft = EinkDisplay(id=screen.id, name=screen.name, protocol="esphome", model="preview",
                        width=800, height=480, room_id=screen.room_id, board_id=screen.board_id,
                        locale=locale)
    try:
        gathered = await gather(ctx, draft, now)
    except Exception as exc:  # noqa: BLE001 - the screen still gets its date
        log.info("esp_state_unread", screen_id=screen.id, error=str(exc))
        return out
    out["weather"] = weather_line(gathered.face.weather)
    live = sorted((a for a in gathered.alerts if a.due_in is None),
                  key=lambda a: -SEVERITY_RANK.get(a.severity, -1))
    if live:
        # An alert whose words the screen cannot draw still shows as an alert.
        out["alert"] = screen_text(live[0].title, MAX_ALERT) or "Alert"
        out["critical"] = live[0].severity == "critical"
    if gathered.presence.asleep is not None:
        out["night"] = bool(gathered.presence.asleep)
    return out
