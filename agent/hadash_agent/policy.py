"""The panel's local copy of its screen policy.

The whole point of moving configuration server-side is that deploying a new
screen is *register, install, done*. The cost is a dependency: if the server is
unreachable, a panel with no local policy has no idea what it is supposed to
do, and a bedroom panel that stays lit all night because a server rebooted is a
worse failure than any it replaced.

So the policy is cached to disk on every fetch and evaluated locally. Server
down means no *remote* control — you cannot flip the switch from Home Assistant
— but the night window and the idle timeout keep working off the last known
policy. That is strictly better than the panel having no policy of its own,
which is where this started.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path

from hadash_agent.logging import get_logger

log = get_logger(__name__)

AWAKE = "awake"
DEFAULT_CACHE = Path("/var/lib/hadash-agent/policy.json")


def _parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    try:
        hour, minute = (int(part) for part in str(value).split(":", 1))
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


@dataclass
class ScreenPolicy:
    """Mirrors the server's model. Tolerant of unknown keys so a newer server
    can add a field without every panel needing an agent update first."""

    idle_seconds: int = 0
    idle_mode: str = "clock"
    night_start: str | None = None
    night_end: str | None = None
    night_mode: str = "off"
    # Backlight percentage for `dim`. See the server-side model for why
    # `dim` exists at all: `off` is unusable at 3am and `black` shows
    # nothing you can press.
    night_brightness: int = 12
    # Backlight percentage by day (#217): what a lit screen wears outside
    # `dim`, where the server has one for it (a Frame's "Brightness by day").
    # None, or anything that is not 1..100, is full brightness (`day_level`).
    day_brightness: int | None = None
    # A dimmer stretch of the day (#217): a Frame's "Dimmer from/until" and
    # its level, served by a server that has one for this screen. A lit
    # screen wears `dimmer_brightness` inside the window, never more than
    # its day level (`lit_level`). Both ends or neither; anything else is no
    # window at all.
    dimmer_start: str | None = None
    dimmer_end: str | None = None
    dimmer_brightness: int | None = None
    # The day's level comes from a Home Assistant entity, sent by the server
    # as it changes (`brightness` directives). Only whether it is set matters
    # here: the agent then leaves a lit screen's level to those directives.
    brightness_follows: str | None = None
    # See the server-side model: the night window changes how fast the
    # panel sleeps, not whether it can be used.
    night_idle_seconds: int = 60
    wake_on: list[str] = field(default_factory=list)
    wake_on_during_night: bool = False
    # A tap is how this screen is woken. False on a display-only screen (a
    # Frame): its schedule and presence wake it, so having no touchscreen is
    # not a reason to refuse "off" (service.py `_wake_guarded`).
    touch_wakes: bool = True
    # The screen takes no touch at all (#222): the page drops it, and so does
    # the agent, so a panel sending touches nobody made stays a display.
    ignore_touch: bool = False
    # A monitor's own power mode over its cable (DDC/CI, VCP 0xD6; ddc.py,
    # #246) in addition to the output's power. Off unless the server says
    # so: a screen that updates keeps the power it had (DPMS only).
    ddc_power: bool = False

    @classmethod
    def from_dict(cls, raw: dict | None) -> ScreenPolicy:
        raw = raw or {}
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def to_dict(self) -> dict:
        return {
            "idle_seconds": self.idle_seconds,
            "idle_mode": self.idle_mode,
            "night_start": self.night_start,
            "night_end": self.night_end,
            "night_mode": self.night_mode,
            "night_idle_seconds": self.night_idle_seconds,
            "night_brightness": self.night_brightness,
            "day_brightness": self.day_brightness,
            "dimmer_start": self.dimmer_start,
            "dimmer_end": self.dimmer_end,
            "dimmer_brightness": self.dimmer_brightness,
            "brightness_follows": self.brightness_follows,
            "wake_on": list(self.wake_on),
            "wake_on_during_night": self.wake_on_during_night,
            "touch_wakes": self.touch_wakes,
            "ignore_touch": self.ignore_touch,
            "ddc_power": self.ddc_power,
        }

    @property
    def day_level(self) -> int:
        """The backlight percentage a lit screen wears by day.

        Full unless the policy holds a whole number from 1 to 100: a missing
        value, a zero, or anything a newer or broken server might put there
        must never leave a wall dark by day with nothing to say why.
        """
        level = self.day_brightness
        if isinstance(level, bool) or not isinstance(level, int):
            return 100
        return level if 1 <= level <= 100 else 100

    def in_dimmer(self, now: time) -> bool:
        """Whether `now` is inside the dimmer window (it may wrap midnight)."""
        start = _parse_hhmm(self.dimmer_start if isinstance(self.dimmer_start, str) else None)
        end = _parse_hhmm(self.dimmer_end if isinstance(self.dimmer_end, str) else None)
        if start is None or end is None or start == end:
            return False
        if start < end:
            return start <= now < end
        return now >= start or now < end

    def lit_level(self, now: time) -> int:
        """The backlight percentage a lit screen wears at `now`, outside `dim`.

        The day level, or the dimmer window's while it is open: whichever is
        lower, because a dimmer stretch must never be the brighter one. A
        window with no usable level (missing, zero, not 1..100) changes
        nothing, by the same rule as `day_level`.
        """
        day = self.day_level
        level = self.dimmer_brightness
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 100:
            return day
        return min(day, level) if self.in_dimmer(now) else day

    @property
    def has_night_window(self) -> bool:
        return bool(self.night_start and self.night_end)

    def is_night(self, now: time) -> bool:
        start = _parse_hhmm(self.night_start)
        end = _parse_hhmm(self.night_end)
        if start is None or end is None:
            return False
        if start <= end:
            return start <= now < end
        return now >= start or now < end  # wraps midnight

    def idle_timeout(self, now: datetime) -> int:
        """How long being left alone lasts *right now*.

        One timer, asked for by whoever needs it. The schedule and the wake
        override were each deciding this for themselves, and disagreed: the
        schedule counted a minute at night while the override went on counting
        the daytime fifteen, so a tap at 23:29 held the bedroom panel lit until
        23:44. The panel was doing exactly what both halves told it to.

        A night window with no timer of its own (`night_idle_seconds` 0) means
        "dark for the whole window", and there is no useful timeout to give
        back — falling through to the daytime one is what stops a tap at 2am
        from buying you a single frame before the schedule takes the screen
        away again.
        """
        if self.is_night(now.time()) and self.night_idle_seconds > 0:
            return self.night_idle_seconds
        return self.idle_seconds

    def desired_state(self, *, now: datetime, idle_seconds: float) -> str:
        """What the screen should be doing, computed locally.

        Night outranks idle: a bedroom panel at 2am is dark whether or not
        someone touched it a minute ago.
        """
        if self.is_night(now.time()):
            # Idle still counts at night — it just counts faster. A panel that
            # slept the instant the window opened could not be used at eleven
            # in the evening, which is when a bedroom panel is used most.
            if self.night_idle_seconds <= 0 or idle_seconds >= self.night_idle_seconds:
                return self.night_mode
            return AWAKE
        if self.idle_seconds > 0 and idle_seconds >= self.idle_seconds:
            return self.idle_mode
        return AWAKE


def load_cached(path: Path = DEFAULT_CACHE) -> ScreenPolicy | None:
    try:
        return ScreenPolicy.from_dict(json.loads(Path(path).read_text()))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        log.debug("policy_cache_unreadable", path=str(path), error=str(exc))
        return None


def save_cached(policy: ScreenPolicy, path: Path = DEFAULT_CACHE) -> bool:
    """Write atomically: a panel that loses power mid-write must not come back
    with a truncated policy and no idea when night is."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(policy.to_dict()))
        temp.replace(path)
        return True
    except OSError as exc:
        log.warning("policy_cache_write_failed", path=str(path), error=str(exc))
        return False
