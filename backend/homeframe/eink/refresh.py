"""How long an e-ink display sleeps before it wakes for a new picture.

One rule, for both kinds (TRMNL's `refresh_rate`, ESPHome's deep-sleep time),
worst case first:

  night        inside the night window: sleep until it ends, so the display
               wakes once with the morning's face. The house's sleep state
               (when the board has one and the display follows it) is night
               too; outside the window that is a long nap, not a whole night.
  in the room  someone is in the display's room: the shortest interval.
  nobody home  everyone is out: the longest daytime interval.
  daytime      otherwise.

A low battery (and not charging) doubles whatever was chosen. The answer is
always between a minute and eight hours: a display told to sleep "0 seconds"
would hammer the server and drain itself, and one told to sleep for a day
would show yesterday.

**Urgent.** Nothing can wake a sleeping display, so an alert shows on the
next wake, whenever that is (the banner costs nothing: it is drawn on a wake
that happens anyway). Two things can bring that wake forward, for an alert at
or above the display's `urgent_severity` (only "critical" at night):

  live   an alert is up: sleep `urgent_seconds` rather than the usual
         interval, so the face keeps up with it and its end shows soon —
         the wake that finds it gone draws the face without it;
  due    a rule alert is counting down its delay ("unlocked for 10 min",
         alerts/engine.py): wake just after it is due, so it shows then
         rather than up to an interval later.

Battery comes first, so each is bounded: `urgent_per_alert` early wakes for
one alert (then its usual pace, the alert still on the face) and
`urgent_per_day` in all, the wake that finds it cleared included because it
is one of them. A low battery wakes early for nothing.

**Ok-to-wake (#136).** A child's clock in the display's room changes its
picture at set times (rules/okwake.py `changes`): the moon at the night's
start, the sun coming up, the full sun, and the clock done. Asleep through
the night window the display would show the moon past the wake time, so the
sleep is cut to end just after the next change (`DUE_MARGIN` late, never
early: a display that wakes a little early draws the old picture and sleeps
on). That is at most four wakes a night, and none when nothing changes before
the display would have woken anyway; a low battery keeps them, since a sun
that comes late is the one thing the clock must not do. Times are local wall
times, counted across a clock change (`seconds_until`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from homeframe.eink.models import RefreshSettings, UrgentLog

MIN_SECONDS = 60
MAX_SECONDS = 8 * 3600
# Asleep by the house's word but outside the night window (an early night).
NAP_SECONDS = 3600
# A rule alert's due wake comes this long after its delay ends: the server's
# clock and the display's drift apart over a sleep, and early is a wasted wake.
DUE_MARGIN = 30
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


@dataclass(frozen=True)
class Presence:
    """What the house says, each `None` when it does not know."""

    someone_home: bool | None = None
    in_room: bool | None = None
    asleep: bool | None = None


@dataclass(frozen=True)
class Watched:
    """An alert for this display: live now, or a rule alert due in `due_in` s."""

    key: str
    title: str
    severity: str
    due_in: int | None = None


@dataclass(frozen=True)
class Refresh:
    seconds: int
    reason: str
    # The alert this sleep was shortened for, charged to the budget (`spend`).
    urgent_key: str | None = None
    # Every alert live or due now, so the budget forgets the ones that ended.
    watched: tuple[str, ...] = field(default=())


def _hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def _in_window(now: time, start: time, end: time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end  # wraps midnight, the usual case


def seconds_until(now: datetime, wall: datetime) -> int:
    """Real seconds from `now` to the local wall time `wall` (naive), the
    hour a clock change adds or takes away counted. An aware `now` says the
    zone; a naive one is the server's local time."""
    target = wall.replace(tzinfo=now.tzinfo) if now.tzinfo else wall
    return int((target.astimezone(UTC) - now.astimezone(UTC)).total_seconds())


def _until(now: datetime, end: time) -> int:
    wall = now.replace(tzinfo=None)
    target = wall.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if target <= wall:
        target += timedelta(days=1)
    return seconds_until(now, target)


#: What a display wakes to see, per ok-to-wake stage (None: the clock is done).
CHANGE_WORDS = {"night": "the moon", "almost": "the sun coming up", "ok": "the sun",
                None: "the ok-to-wake clock ending"}


def _change(now: datetime, changes: Sequence[tuple[datetime, str | None]],
            seconds: int) -> tuple[int, str] | None:
    """The sleep cut short for the first ok-to-wake change before `seconds`
    are up, as (seconds, reason); None when none comes sooner."""
    for wall, stage in changes:
        until = seconds_until(now, wall)
        if until < 0:
            continue
        cut = max(MIN_SECONDS, until + DUE_MARGIN)
        if cut < seconds:
            return cut, f"ok-to-wake: {CHANGE_WORDS.get(stage, 'a change')} at {wall:%H:%M}"
        return None
    return None


def _usual(settings: RefreshSettings, now: datetime, presence: Presence) -> tuple[int, str, bool]:
    """The interval with no alert in it, its reason, and whether it is night."""
    if settings.night_start and settings.night_end and _in_window(
        now.time(), _hhmm(settings.night_start), _hhmm(settings.night_end)
    ):
        return _until(now, _hhmm(settings.night_end)), f"night, until {settings.night_end}", True
    if settings.follow_sleep_state and presence.asleep:
        return NAP_SECONDS, "the house is asleep", True
    if presence.in_room:
        return settings.active_seconds, "someone is in the room", False
    if presence.someone_home is False:
        return settings.away_seconds, "nobody is home", False
    return settings.day_seconds, "daytime", False


def budget_today(log: UrgentLog | None, now: datetime) -> UrgentLog:
    """The log as it stands today: yesterday's count is no use."""
    log = log or UrgentLog()
    day = now.date().isoformat()
    if log.day != day:
        return UrgentLog(day=day, today=0, alerts=dict(log.alerts))
    return log


def _short(title: str, limit: int = 72) -> str:
    """An alert's title in a reason, which the display's record keeps to 128."""
    title = " ".join(title.split())
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def _floor(settings: RefreshSettings, night: bool) -> int | None:
    """The least severity that wakes this display early now; None: nothing does."""
    if settings.urgent_severity == "off":
        return None
    floor = SEVERITY_RANK[settings.urgent_severity]
    return max(floor, SEVERITY_RANK["critical"]) if night else floor


def _urgent(
    settings: RefreshSettings,
    alerts: Sequence[Watched],
    log: UrgentLog,
    usual: int,
) -> tuple[int, str, str] | str | None:
    """The early wake one of `alerts` earns, as (seconds, reason, alert key);
    or why none does when one could have (the budget spent); or None."""
    choices: list[tuple[int, str, str]] = []
    spent = False
    for alert in alerts:
        if log.today >= settings.urgent_per_day or \
                log.alerts.get(alert.key, 0) >= settings.urgent_per_alert:
            spent = spent or alert.due_in is None
            continue
        if alert.due_in is None:
            choices.append((settings.urgent_seconds, f"urgent: {_short(alert.title)}", alert.key))
        else:
            choices.append((max(MIN_SECONDS, alert.due_in + DUE_MARGIN),
                            f"urgent: {_short(alert.title)} (due)", alert.key))
    best = min(choices, key=lambda choice: choice[0]) if choices else None
    # Only ever sooner: an alert never makes a display sleep longer.
    if best is not None and best[0] < usual:
        return best
    if spent:
        return "early wakes for today used up" if log.today >= settings.urgent_per_day \
            else "early wakes for this alert used up"
    return None


def next_refresh(
    settings: RefreshSettings,
    *,
    now: datetime,
    presence: Presence,
    battery: int | None = None,
    charging: bool | None = None,
    alerts: Sequence[Watched] = (),
    log: UrgentLog | None = None,
    after_urgent: bool = False,
    changes: Sequence[tuple[datetime, str | None]] = (),
) -> Refresh:
    """How long to sleep. `alerts` are this display's (any severity), live or
    due; `log` its budget so far; `after_urgent` that its last sleep was urgent;
    `changes` the room's coming ok-to-wake changes, in order."""
    seconds, reason, night = _usual(settings, now, presence)
    watched = tuple(sorted({alert.key for alert in alerts}))
    floor = _floor(settings, night)
    eligible = [] if floor is None else [
        a for a in alerts if SEVERITY_RANK.get(a.severity, -1) >= floor
    ]
    low = battery is not None and battery < settings.low_battery and not charging
    urgent = None if low else _urgent(settings, eligible, budget_today(log, now), seconds)

    key = None
    if isinstance(urgent, tuple):
        seconds, reason, key = urgent
    else:
        if after_urgent and not any(a.due_in is None for a in eligible):
            # The early wake that found it over: this face is drawn without it.
            reason = f"all clear; {reason}"
        if isinstance(urgent, str):
            reason += f"; {urgent}"
        if low:
            seconds *= 2
            reason += f"; battery {battery}%, so half as often"
    change = _change(now, changes, seconds)
    if change is not None:
        # Sooner than an urgent wake too: that alert's budget is not charged.
        seconds, reason = change
        key = None
    clamped = max(MIN_SECONDS, min(MAX_SECONDS, seconds))
    if clamped != seconds and clamped == MAX_SECONDS:
        reason += " (at most 8 hours)"
    return Refresh(clamped, reason[:128], key, watched)


def spend(log: UrgentLog | None, refresh: Refresh, now: datetime) -> UrgentLog:
    """The budget after this answer: one early wake charged to its alert and
    the day, and the alerts that have ended forgotten."""
    log = budget_today(log, now)
    alerts = {k: v for k, v in log.alerts.items() if k in refresh.watched}
    today = log.today
    if refresh.urgent_key is not None:
        alerts[refresh.urgent_key] = alerts.get(refresh.urgent_key, 0) + 1
        today += 1
    return UrgentLog(day=log.day, today=today, alerts=alerts)


def battery_percent(voltage: float | None) -> int | None:
    """A single Li-ion cell's charge from its voltage, roughly.

    TRMNL's own firmware reports volts; this is the usual 3.0-4.2 V curve
    flattened to a line between 3.3 V (empty for practical purposes: the
    ESP32 browns out not long after) and 4.1 V (full).
    """
    if voltage is None or voltage <= 0:
        return None
    return max(0, min(100, round((voltage - 3.3) / 0.8 * 100)))
