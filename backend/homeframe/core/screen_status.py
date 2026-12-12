"""One verdict per screen, judged by what kind of device it is (ADMIN-UX-PLAN P0-1).

The admin used to judge every screen as if it were a Raspberry Pi with an agent,
in the browser, three times over (the band, the Screens list, Home), each poll a
little apart. So a browser paired by code, drawing its board and checking in
seconds ago, sat under "Problem: Never seen. Check that the agent is installed",
and the band and Home disagreed about how many screens were working.

Now the server says it once. Every screen gets one of five states, in the
house's words, with one sentence about what to do:

    working    Working           it is showing its board
    asleep     Asleep            screen off on its own schedule; not a fault
    offline    Offline           not heard from; `seen` says since when
    attention  Needs attention   on, but something is wrong that somebody can fix
    setup      Setting up        not finished yet; a to-do, never a fault

Rules carried over from the old ladder (frontend PanelHealth): a reading the
device did not send is unknown, never a fault; the worst true thing wins; each
device is asked only the questions it can answer. The raw readings (agent,
browser, CDP, power, painting) stay in the screen's Diagnostics.

Inputs are the shapes the admin listings already serve, so this module is pure
and the fixtures in tests/unit/test_screen_status.py are the contract.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal

State = Literal["working", "asleep", "offline", "attention", "setup"]
Tone = Literal["ok", "idle", "warn", "alert"]
DeviceKind = Literal["wall", "tablet", "phone", "browser", "tv", "eink", "touch"]

WORDS: dict[str, str] = {
    "working": "Working",
    "asleep": "Asleep",
    "offline": "Offline",
    "attention": "Needs attention",
    "setup": "Setting up",
}

# Three missed 30-second reports: one dropped packet is not a fault, a locked-up
# Pi is not "fine" for ten minutes.
SILENT_AFTER_S = 90
# Below this a tablet off its charger is running down. Only ever a warning.
LOW_BATTERY = 15
#: The agent's backlight mechanisms that write to a backlight device of the
#: display's own (agent backlight.py); `dpms` only powers the output.
SYSFS_BACKLIGHTS = ("bl_power", "brightness")
# An e-ink display sleeps between refreshes; it is offline after missing three
# of its longest ones.
EINK_MISSED_REFRESHES = 3
# Someone's own app (#90) checks in from Android's job scheduler every 15
# minutes at most while it is closed, later when the phone is dozing: three of
# those is still "it is around", anything older is a phone that is off the
# network or asleep, which is what phones do.
PERSONAL_FRESH_S = 45 * 60


@dataclass(frozen=True)
class ScreenStatus:
    state: State
    word: str
    tone: Tone
    detail: str
    # When it was last heard from (ISO 8601), for "Last seen at 9:40".
    seen: str | None = None
    # The words the admin puts before `seen`'s time, when it says it at all
    # beyond silence: "Last checked in" for someone's own app at rest.
    seen_label: str | None = None

    def public(self) -> dict[str, Any]:
        return asdict(self)


def _status(
    state: State, tone: Tone, detail: str, seen: str | None = None, seen_label: str | None = None
) -> ScreenStatus:
    return ScreenStatus(
        state=state, word=WORDS[state], tone=tone, detail=detail, seen=seen, seen_label=seen_label
    )


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _age(value: str | None, now: datetime) -> float | None:
    at = _parse(value)
    return None if at is None else max(0.0, (now - at).total_seconds())


def _fresh(value: str | None, now: datetime) -> bool:
    age = _age(value, now)
    return age is not None and age <= SILENT_AFTER_S


def _get(record: Any, key: str) -> Any:
    if record is None:
        return None
    if isinstance(record, dict):
        return record.get(key)
    return getattr(record, key, None)


def _silent_monitors(monitors: Any) -> tuple[str, bool]:
    """The words for the monitors that stopped answering over their cable
    (`PanelHealth.ddc_monitors`), and whether that was on a wake from a
    standby asked for over the cable. "This screen’s monitor" when the
    agent names none, or the screen has only the one."""
    listed = [one for one in monitors or [] if _get(one, "status") == "unanswered"]
    not_woken = any(_get(one, "power") == "wake_failed" for one in listed)
    if not listed or len(monitors) < 2:
        return "This screen’s monitor", not_woken
    names = []
    for one in listed:
        parts = [part for part in (_get(one, "connector"), _get(one, "name")) if part]
        names.append(" ".join(str(part) for part in parts) or f"bus {_get(one, 'bus')}")
    if len(names) == 1:
        return f"This screen’s monitor on {names[0]}", not_woken
    return f"This screen’s monitors on {' and '.join(names)}", not_woken


# --- panels: wall screens, tablets and browsers ---------------------------------


def device_kind(panel: dict[str, Any]) -> DeviceKind:
    """What the panel record is, from what it has said about itself.

    A Fully tablet says so in `kind`. The tablet app speaks the agent protocol
    and adds `android.platform`. A Pi's agent writes `agent_last_seen`. A screen
    paired by code in any browser has none of those, and is judged only by its
    page checking in.
    """
    if panel.get("kind") == "fully":
        return "tablet"
    if panel.get("kind") == "kiosk":
        # TouchKio runs on a Pi with a monitor; every other adopted app on Android.
        return "wall" if panel.get("kiosk_app") == "touchkio" else "tablet"
    if _get(panel.get("android"), "platform") in ("android", "ios"):
        return "phone" if _is_phone(panel) else "tablet"
    # A Pi's agent has spoken: its own stamp, its version, or a merged
    # `last_seen` from before the stamps split with no browser stamp beside it.
    # A browser holding the token must never make a dead Pi read "Working".
    health = panel.get("health") or {}
    if panel.get("agent_last_seen") or _get(health, "agent_version"):
        return "wall"
    if panel.get("last_seen") and not panel.get("browser_last_seen"):
        return "wall"
    return "browser"


def _is_phone(panel: dict[str, Any]) -> bool:
    """The Homeframe app on a phone: what the app said it is at pairing
    (`form`), or, for one paired before it was kept, its WebView's own word:
    Android's browsers say "Mobile" on a phone and leave it out on a tablet."""
    form = panel.get("form")
    if form in ("phone", "tablet"):
        return form == "phone"
    return " Mobile" in (panel.get("browser_ua") or "")


def panel_status(panel: dict[str, Any], now: datetime) -> ScreenStatus:
    if not panel.get("has_token"):
        return _status("setup", "idle", "It has not been paired yet. Add it from Add a screen.")
    board = panel.get("board")
    if not (_get(board, "board_id") if board else panel.get("dashboard_id")):
        return _status(
            "attention", "warn", "It has no board to show. Choose one for it or for its room."
        )
    if panel.get("kind") == "fully":
        return _fully_status(panel, now)
    if panel.get("kind") == "kiosk":
        return _kiosk_status(panel, now)
    if panel.get("use") == "personal":
        return _personal_status(panel, now)
    kind = device_kind(panel)
    if kind == "browser":
        return _browser_status(panel, now)
    # The app on a phone used as a room's screen is the app all the same: none
    # of a Pi's rungs (its kiosk, its backlight, its touchscreen) are its.
    return _agent_status(panel, now, tablet=kind in ("tablet", "phone"), phone=kind == "phone")


def _asleep(panel: dict[str, Any]) -> bool:
    return panel.get("screen_state") == "off"


def _browser_status(panel: dict[str, Any], now: datetime) -> ScreenStatus:
    seen = panel.get("browser_last_seen") or panel.get("last_seen")
    if panel.get("screen_connected") is True or _fresh(seen, now):
        if _asleep(panel):
            return _status("asleep", "idle", "Its screen is off on its own schedule.", seen)
        return _status("working", "ok", "Its page is open and checking in.", seen)
    if not seen:
        return _status("setup", "idle", "Waiting for it to open its board for the first time.")
    return _status("offline", "alert", "Its page is closed, or the device is off or asleep.", seen)


def _latest(*stamps: str | None) -> str | None:
    parsed = [(at, stamp) for stamp in stamps if (at := _parse(stamp)) is not None]
    return max(parsed)[1] if parsed else None


def _personal_status(panel: dict[str, Any], now: datetime) -> ScreenStatus:
    """Someone's own app (#90, panels/personal.py): opened when they want it,
    closed the rest of the time, so it never runs the room screen's always-on
    service. It checks in through `/api/agent/personal` while closed
    (`personal_last_seen`) and through its board while open. A phone in a
    pocket, or off the network, is resting, never a fault to fix: no
    "Needs attention", no "Restart the device"."""
    seen = _latest(
        panel.get("personal_last_seen"),
        panel.get("browser_last_seen"),
        panel.get("agent_last_seen"),
        panel.get("last_seen"),
    )
    device = "phone" if device_kind(panel) == "phone" else "tablet"
    owner = panel.get("owner_name")
    whose = f"{owner}’s {device}" if owner else f"its person’s {device}"
    age = _age(seen, now)
    if panel.get("screen_connected") is True or (age is not None and age <= PERSONAL_FRESH_S):
        return _status("working", "ok", f"Checks in from {whose}.", seen)
    if seen is None:
        return _status("setup", "idle", f"Waiting for {whose} to check in for the first time.")
    return _status(
        "asleep",
        "idle",
        f"The app is closed or the {device} is off the network. It checks in when it can.",
        seen,
        "Last checked in",
    )


#: How recent the agent's last `app` restart must be to be why the board is
#: not showing now (the agent looks at the kiosk's restarts every 5 minutes).
KIOSK_CRASH_FRESH_S = 15 * 60


def _kiosk_crash(health: Any, now: datetime) -> str | None:
    """The signal (or exit status) the kiosk last died of, when that was
    moments ago: "SIGSEGV", "status 1". None otherwise."""
    last = _get(health, "last_restart")
    reason = _get(last, "reason")
    at = _get(last, "at")
    if _get(last, "kind") != "app" or not isinstance(reason, str):
        return None
    if not isinstance(at, (int, float)) or abs(now.timestamp() - at) > KIOSK_CRASH_FRESH_S:
        return None
    killed = re.search(r"killed by (\w+(?: \d+)?)", reason)
    if killed:
        return killed.group(1)
    exited = re.search(r"exited with (status \d+)", reason)
    return exited.group(1) if exited else None


def _not_shown(health: Any, device: str) -> tuple[Tone, str] | None:
    """Why the board is not reaching the display though its browser runs, as
    the screen's own agent found it (agent onscreen.py, #189), with what to do
    about it (#217). None when the agent says it is shown, or says nothing."""
    if _get(health, "screen_shown") is not False:
        return None
    reason = _get(health, "screen_why_not")
    kind, _, how = (reason if isinstance(reason, str) else "").partition(":")
    line = (
        f"On the {device}, paste the install line from Add a screen again: it turns the "
        f"desktop off when the {device} starts (nothing is removed) and restarts it."
    )
    if kind == "desktop-session":
        return "alert", (
            f"A desktop (or its login screen) has this {device}’s display, so the board is "
            f"running where nobody can see it. {line}"
        )
    if kind == "desktop-at-boot":
        return "warn", (
            f"This {device} is set to start a desktop when it starts, and the desktop takes "
            f"the display from the board. {line}"
        )
    if kind == "seatd-not-running":
        return "alert", (
            f"The board can’t reach this {device}’s display or its touchscreen, because a "
            f"program it needs (seatd) isn’t running. On the {device}, run: "
            "sudo systemctl enable --now seatd"
        )
    if kind == "backlight-write-failed":
        # The backlight's own sentence, further down, says this one.
        return None
    if kind == "kiosk-crashing":
        crashed = f" ({how})" if how else ""
        return "alert", (
            f"The screen’s browser keeps crashing as it starts{crashed}, so the screen isn’t "
            f"showing its board. On the {device}, run sudo hadash-doctor and report what it "
            "prints."
        )
    return "alert", (
        f"The {device} says its board isn’t reaching the display. On the {device}, run "
        "sudo hadash-doctor and report what it prints."
    )


def _agent_status(
    panel: dict[str, Any], now: datetime, *, tablet: bool, phone: bool = False
) -> ScreenStatus:
    agent_seen = panel.get("agent_last_seen") or panel.get("last_seen")
    browser_seen = panel.get("browser_last_seen")
    connected = panel.get("screen_connected")
    health = panel.get("health") or {}
    # A mini PC runs the Pi's agent; its record says which it is
    # (`Panel.platform`, from the processor the agent reported).
    device = (
        "phone" if phone
        else "tablet" if tablet
        else ("mini PC" if panel.get("platform") == "pc" else "Pi")
    )

    if not _fresh(agent_seen, now):
        if connected is True or _fresh(browser_seen, now):
            return _status(
                "attention",
                "warn",
                f"The board is showing, but the Homeframe service on the {device} has stopped. "
                "Restart the device.",
                agent_seen,
            )
        where = (
            "It may be switched off or off the network."
            if not tablet
            else "It may be off or off the network."
        )
        return _status(
            "offline", "alert", f"Homeframe can’t reach this {device}. {where}", agent_seen
        )

    hidden = None if tablet else _not_shown(health, device)
    if hidden:
        # Before "restart the screen" and the paint probe's word: a picture
        # nobody can see may well read as frozen or have no page, and
        # restarting the screen does not bring it back.
        return _status("attention", hidden[0], hidden[1], agent_seen)
    if connected is False:
        crashed = _kiosk_crash(health, now) if not tablet else None
        if crashed:
            # The agent's last restart says how the kiosk ended (agent
            # restarts.py, #189): a compositor killed at every start leaves
            # the text console on the screen, and "restart the screen" does
            # not help.
            return _status(
                "attention",
                "alert",
                f"The screen’s browser keeps crashing as it starts ({crashed}), so the "
                f"screen isn’t showing its board. On the {device}, run sudo hadash-doctor "
                "and report what it prints.",
                agent_seen,
            )
        return _status(
            "attention",
            "alert",
            f"The {device} is on, but the screen isn’t showing its board. "
            "Restart the screen from its page.",
            agent_seen,
        )
    if _get(health, "page_painting") is False:
        return _status(
            "attention",
            "alert",
            "The screen has frozen on its last picture. Restart the screen from its page.",
            agent_seen,
        )
    blocked = [why for why in _get(health, "touch_blocked") or () if why != "asked" and not tablet]
    if blocked and not panel.get("ignore_touch"):
        # The screen is up because its touch is off (the Pi's kiosk guard,
        # agent touchguard.py, #189): said until touch is back or the screen
        # is set to ignore touch.
        if blocked == ["crash_loop"]:
            return _status(
                "attention",
                "warn",
                "This screen kept stopping as it started, so it now runs without touch. "
                "A mouse and a keyboard still work. See the screen’s Device page.",
                agent_seen,
            )
        return _status(
            "attention",
            "warn",
            "This screen’s touch panel is sending touches nobody made, so the screen runs "
            "without touch to stay up. Homeframe keeps listening and switches touch back "
            "on when the panel goes quiet. A mouse and a keyboard still work. See the "
            "screen’s Device page.",
            agent_seen,
        )
    if not tablet and _get(health, "touch_faults") and not panel.get("ignore_touch"):
        # The touch panel or its driver, not Homeframe (agent touchhealth.py,
        # #222): said until it stops or the screen is set to ignore touch.
        return _status(
            "attention",
            "warn",
            "This screen’s touch panel is sending touches nobody made, so taps may do "
            "nothing or open things by themselves. See the screen’s Device page.",
            agent_seen,
        )
    if not tablet and _get(health, "cdp_ok") is False:
        return _status(
            "attention", "warn", "Homeframe can’t reload this screen until it restarts.", agent_seen
        )
    if not tablet and _get(health, "backlight_unanswered"):
        # A display whose backlight did not answer a write (agent
        # backlight.py `unanswered`, #189): the agent leaves it alone from
        # then on, and the touchscreen on the same bus wants the power cut.
        return _status(
            "attention",
            "warn",
            "This screen’s backlight did not answer, so Homeframe leaves it alone and the "
            "screen rests on a black page. If touch acts up, unplug the screen once. "
            "See the screen’s Device page.",
            agent_seen,
        )
    if not tablet and _get(health, "ddc") == "unanswered":
        # A monitor that answered brightness commands over its cable and then
        # stopped (agent ddc.py `unanswered`, #246): the agent leaves its
        # brightness alone until it answers a read again.
        # With more than one monitor (agent 0.7.27), which one.
        which, not_woken = _silent_monitors(_get(health, "ddc_monitors"))
        if not_woken:
            return _status(
                "attention",
                "warn",
                f"{which} did not answer after Homeframe woke it from standby over its "
                "cable. If it is dark, press its power button. Homeframe no longer puts "
                "it in standby that way.",
                agent_seen,
            )
        return _status(
            "attention",
            "warn",
            f"{which} stopped answering brightness commands, so night dim "
            "can’t change it. It may be switched off at its own button. Homeframe looks "
            "again the next time the brightness should change.",
            agent_seen,
        )
    if (
        not tablet
        and _get(health, "power_ok") is False
        and _get(health, "backlight") in SYSFS_BACKLIGHTS
    ):
        # A Pi display with a backlight of its own whose writes fail (agent
        # backlight.py, #189). After a failed write nobody knows where the
        # backlight is (it can be dark and read "on"); the agent writes "on"
        # again until one goes through, and stops dimming a display that
        # keeps refusing.
        return _status(
            "attention",
            "warn",
            "This display’s brightness can’t be controlled: its screen may be dark, "
            "or stay on at full brightness. Check the display’s cable and power.",
            agent_seen,
        )
    if _get(health, "power_ok") is False:
        detail = (
            "Its screen only goes black at night instead of off. "
            f"Set the {device}’s screen timeout to a few minutes."
            if tablet
            else "Homeframe can’t switch this screen off at night, so it only goes black."
        )
        return _status("attention", "warn", detail, agent_seen)
    android = panel.get("android")
    battery = _get(android, "battery")
    if (
        tablet
        and isinstance(battery, int)
        and battery < LOW_BATTERY
        and _get(android, "plugged") is False
    ):
        return _status(
            "attention",
            "warn",
            f"Battery {battery}% and not charging. Plug the tablet in.",
            agent_seen,
        )
    if _asleep(panel):
        return _status("asleep", "idle", "Its screen is off on its own schedule.", agent_seen)
    return _status("working", "ok", "Showing its board.", agent_seen)


def _fully_status(panel: dict[str, Any], now: datetime) -> ScreenStatus:
    device = panel.get("fully_health") or {}
    seen = panel.get("agent_last_seen") or panel.get("last_seen")
    unreachable = _get(device, "unreachable")
    if not seen:
        reason = (
            f" It said: {unreachable}"
            if unreachable
            else " Check its address and that Fully’s remote admin is on."
        )
        return _status("offline", "alert", "Homeframe hasn’t reached this tablet yet." + reason)
    if not _fresh(seen, now) or unreachable:
        reason = f" It said: {unreachable}" if unreachable else " It may be off or off the network."
        return _status("offline", "alert", "The tablet has stopped answering." + reason, seen)
    if _get(device, "page_ok") is False:
        return _status(
            "attention",
            "alert",
            "Something else is covering the board. Homeframe brings it back on the next check.",
            seen,
        )
    battery = _get(device, "battery_level")
    if (
        isinstance(battery, int)
        and battery < LOW_BATTERY
        and _get(device, "plugged_in") is not True
    ):
        return _status(
            "attention", "warn", f"Battery {battery}% and not charging. Plug the tablet in.", seen
        )
    if _get(device, "screen_on") is False or _asleep(panel):
        return _status("asleep", "idle", "Its screen is off on its own schedule.", seen)
    return _status("working", "ok", "Showing its board.", seen)


def _kiosk_status(panel: dict[str, Any], now: datetime) -> ScreenStatus:
    """A screen adopted with the kiosk app it already runs (kiosk/bridge.py)."""
    device = panel.get("kiosk_health") or {}
    seen = panel.get("agent_last_seen") or panel.get("last_seen")
    unreachable = _get(device, "unreachable")
    if not seen:
        reason = f" It said: {unreachable}" if unreachable else ""
        return _status(
            "offline", "alert", "Homeframe hasn’t heard from its screen app yet." + reason
        )
    if not _fresh(seen, now) or unreachable:
        reason = f" It said: {unreachable}" if unreachable else " It may be off or off the network."
        return _status("offline", "alert", "Its screen app has stopped answering." + reason, seen)
    if _get(device, "page_ok") is False:
        return _status(
            "attention",
            "alert",
            "Its screen app is showing another page. Homeframe sends it back on the next check.",
            seen,
        )
    battery = _get(device, "battery_level")
    if isinstance(battery, int) and battery < LOW_BATTERY and _get(device, "charging") is False:
        return _status(
            "attention", "warn", f"Battery {battery}% and not charging. Plug it in.", seen
        )
    if _get(device, "screen_on") is False or _asleep(panel):
        return _status("asleep", "idle", "Its screen is off on its own schedule.", seen)
    return _status("working", "ok", "Showing its board.", seen)


# --- TVs ---------------------------------------------------------------------------


def tv_status(tv: dict[str, Any], now: datetime) -> ScreenStatus:
    last = tv.get("last_seen")
    seen = datetime.fromtimestamp(last, UTC).isoformat() if last else None
    state = tv.get("state")
    apple = isinstance(state, dict) and state.get("platform") == "tvos"
    if not tv.get("app_version"):
        if apple:
            return _status("setup", "idle", "Open Homeframe on the Apple TV to finish.")
        return _status("setup", "idle", "Install the Homeframe app on it from its page.")
    if apple and not tv.get("connected"):
        # An Apple TV app is connected only while it is open on the screen
        # (docs/APPLE-TV.md): closed is its usual state, not a fault.
        return _status(
            "asleep", "idle", "Homeframe isn't open on it. An Apple TV connects only while it is.",
            seen,
        )
    if tv.get("connected"):
        if (tv.get("state") or {}).get("awake") is False:
            return _status("asleep", "idle", "Its screen is off.", seen)
        return _status("working", "ok", _tv_doing(tv.get("state") or {}), seen)
    return _status(
        "offline", "alert", "It may be switched off at the wall, or off the network.", seen
    )


def _tv_doing(state: dict[str, Any]) -> str:
    """What a working TV is doing, from its last heartbeat."""
    if state.get("screensaver_active"):
        return "Showing its screensaver."
    if state.get("home_visible"):
        return "On its home screen."
    if state.get("foreground"):
        return f"Watching {state['foreground']}."
    return "Showing its board."


# --- e-ink -------------------------------------------------------------------------


def eink_status(display: dict[str, Any], now: datetime) -> ScreenStatus:
    seen = display.get("last_seen")
    if display.get("status") == "pending" or not seen:
        return _status("setup", "idle", "Waiting for the display to check in for the first time.")
    refresh = display.get("refresh") or {}
    longest = (
        max(int(refresh.get(k) or 0) for k in ("day_seconds", "active_seconds", "away_seconds"))
        or 3600
    )
    # The sleep it was last told to take counts too: a display asleep through
    # its night window (up to 8 h) is doing what it was told, not offline.
    expected = max(longest, int(display.get("last_refresh_seconds") or 0))
    age = _age(seen, now)
    if age is None or age > EINK_MISSED_REFRESHES * expected:
        return _status(
            "offline",
            "alert",
            "It has missed its last few refreshes. Its battery may be flat.",
            seen,
        )
    battery = display.get("battery_percent")
    low = int(refresh.get("low_battery") or LOW_BATTERY)
    if isinstance(battery, int) and battery <= low and display.get("charging") is not True:
        return _status(
            "attention",
            "warn",
            f"Battery {battery}%. Charge it soon; "
            "it keeps showing its last picture when it runs out.",
            seen,
        )
    return _status("working", "ok", "Refreshing on schedule.", seen)


# --- small ESP32 touchscreens (homeframe/esp) ----------------------------------------

# A room screen asks for its state every minute; five missed is unplugged, off
# Wi-Fi, or never installed.
ESP_SILENT_AFTER_S = 5 * 60
ESP_WEAK_WIFI_DBM = -80


def esp_status(screen: dict[str, Any], now: datetime) -> ScreenStatus:
    seen = screen.get("last_seen")
    if not seen:
        return _status(
            "setup", "idle",
            "Waiting for the screen to check in. Install its config from ESPHome first.",
        )
    age = _age(seen, now)
    if age is None or age > ESP_SILENT_AFTER_S:
        return _status(
            "offline", "alert",
            "It has stopped checking in. It may be unplugged or off the Wi-Fi.", seen,
        )
    rssi = screen.get("rssi")
    if isinstance(rssi, int) and rssi <= ESP_WEAK_WIFI_DBM:
        return _status(
            "attention", "warn",
            f"Its Wi-Fi is weak ({rssi} dBm). It may miss updates and be slow to answer.", seen,
        )
    return _status("working", "ok", "Checking in every minute.", seen)


# --- the house's totals -----------------------------------------------------------------


def counts(states: Iterable[str]) -> dict[str, int]:
    """Totals every reader shows the same way: screens still being set up are
    to-dos, not screens that work or fail, so they stay out of the total."""
    tally = {"total": 0, "working": 0, "attention": 0, "setup": 0}
    for state in states:
        if state == "setup":
            tally["setup"] += 1
            continue
        tally["total"] += 1
        if state in ("working", "asleep"):
            tally["working"] += 1
        else:
            tally["attention"] += 1
    return tally
