"""The agent end to end against fakes — FR-P-1..6.

The architecture under test: the agent *decides* locally from a cached policy
and is *told* remotely over a socket. Both paths matter, and the interesting
cases are where they disagree.

What none of this can cover is FR-P-2's measured criterion — that a real
display actually goes dark. That needs the panel, and it is why the on-device
check stays on the list rather than being quietly declared done.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from hadash_agent import backlight as backlight_module
from hadash_agent.backlight import BacklightController, discover
from hadash_agent.config import AgentConfig
from hadash_agent.policy import AWAKE, load_cached
from hadash_agent.service import ScreenAgent
from tests.conftest import make_backlight_sysfs


class FakeServer:
    def __init__(self, config=None):
        self.config = config
        self.reports: list[dict] = []
        self.reply: dict | None = None
        self.reachable = True
        self.base_url = "https://homeframe.lan"
        self.unreachable_streak = 0
        self.rejected_by_adopted = False
        self.rejected_streak = 0

    def repoint(self, base_url):
        self.base_url = base_url
        self.unreachable_streak = 0

    def fetch_config(self, hardware=None):
        self.config_hardware = hardware
        return self.config if self.reachable else None

    def report(self, **fields):
        self.reports.append(fields)
        return self.reply if self.reachable else None

    def listen(self, *_a, **_k):
        pass

    def upload_screenshot(self, image):
        self.screenshots = [*getattr(self, "screenshots", []), image]
        return True


class FakeKiosk:
    # The homing tick asks where the browser is; "somewhere on the server"
    # leaves every existing scenario untouched.
    def current_url(self):
        return "http://server.lan/panel"

    def __init__(self):
        self.navigated, self.reloaded, self.alive_notes = [], 0, 0
        self.alive = True
        self.last_probe = {"available": False, "painting": None, "screensaver": None}

    def is_alive(self):
        return self.alive

    def screenshot(self, *, quality=70):
        return b"\xff\xd8jpeg"

    def tap(self, x, y):
        self.taps = [*getattr(self, "taps", []), (x, y)]
        return True

    def navigate(self, url):
        self.navigated.append(url)
        return True

    def reload(self):
        self.reloaded += 1
        return True

    def check(self, **_k):
        return "alive"

    def note_alive(self):
        self.alive_notes += 1

    def give_page_time(self):
        self.given_time = getattr(self, "given_time", 0) + 1

    def restart(self):
        self.restarts = getattr(self, "restarts", 0) + 1
        return True

    def apply_topology(self, *, service, user_service, restart):
        self.topology = {"service": service, "user_service": user_service,
                         "restart": restart}


class Clock:
    def __init__(self, at="2026-07-26 12:00:00"):
        self.now = datetime.fromisoformat(at)
        self.mono = 1000.0

    def wall(self):
        return self.now

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        self.mono += seconds


KITCHEN_CONFIG = {
    "panel": {"id": "kitchen", "name": "Kitchen"},
    "kiosk_path": "/dashboards/kitchen",
    "screen": {
        "idle_seconds": 900,
        "idle_mode": "clock",
        "wake_on": ["binary_sensor.kitchen_presence_occupancy"],
    },
}
BEDROOM_SCREEN = {
    "idle_seconds": 600, "idle_mode": "black",
    "night_start": "22:00", "night_end": "07:00", "night_mode": "off",
    # Zero, so these tests exercise the *window* rather than the night idle
    # timer — which has its own tests in test_policy.py. A bedroom in the
    # field waits a minute; a fixture asserting "is it night" should not.
    "night_idle_seconds": 0,
}


def build(
    tmp_path, sysfs, *, server_config=KITCHEN_CONFIG, at="2026-07-26 12:00:00",
    notify=None,
):
    make_backlight_sysfs(sysfs)
    clock = Clock(at)
    config = AgentConfig(
        server_url="https://homeframe.lan",
        device_token="tok",
        cache_dir=tmp_path,
        touch_devices=["/dev/null"],
    )
    server = FakeServer(server_config)
    agent = ScreenAgent(
        config,
        server=server,
        backlight=BacklightController(discover(sysfs)),
        kiosk=FakeKiosk(),
        clock=clock.wall,
        monotonic=clock.monotonic,
        notify=notify,
    )
    return agent, server, clock


# --- provisioning: the point of the whole refactor --------------------------


def test_the_agent_learns_everything_from_the_server(tmp_path, sysfs) -> None:
    """Two values in the config file; the rest arrives. This is what makes
    deploying the bedroom identical to deploying the kitchen."""
    agent, _server, _clock = build(tmp_path, sysfs)
    assert agent.sync() is True
    assert agent.panel_id == "kitchen"
    assert agent.kiosk_path == "/dashboards/kitchen"
    assert agent.policy.idle_seconds == 900


def test_the_policy_is_cached_to_disk_on_sync(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.sync()
    assert load_cached(tmp_path / "policy.json").idle_seconds == 900


def test_a_bedroom_panel_needs_only_a_different_record(tmp_path, sysfs) -> None:
    """Same code, same image, same install command."""
    agent, _server, _clock = build(
        tmp_path,
        sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 23:30:00",
    )
    agent.sync()
    assert agent.desired_state() == "off"


# --- offline ----------------------------------------------------------------


def test_a_cached_policy_still_blanks_the_bedroom_with_the_server_down(
    tmp_path, sysfs
) -> None:
    """The regression this design had to avoid: a server reboot must not leave
    a bedroom panel lit all night."""
    agent, server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 12:00:00",
    )
    agent.sync()

    server.reachable = False
    clock.advance(11.5 * 3600)  # 23:30
    assert agent.sync() is False
    assert agent.desired_state() == "off"


def test_it_starts_from_the_cache_when_the_server_is_down_at_boot(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
    )
    agent.sync()

    # A fresh agent, server unreachable — reads the cache written above.
    second, server2, _clock2 = build(tmp_path, sysfs, server_config=None)
    server2.reachable = False
    assert second.policy.night_start == "22:00"


def _raw_backlight(sysfs) -> tuple[str, int]:
    device = sysfs / "10-0045"
    return (device / "bl_power").read_text().strip(), int((device / "brightness").read_text())


def _reboot_with_no_server(tmp_path, sysfs, screen: dict, at: str):
    """A screen that has had its policy from the server once, then started
    again with the server gone: what is on its disk is all it has."""
    first, _server, _clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": screen, "screen_target": "awake"},
    )
    assert first.sync() is True
    first.backlight.close()
    agent, server, clock = build(tmp_path, sysfs, server_config=None, at=at)
    server.reachable = False
    server.unreachable_streak = 1  # as the real client counts a failed request
    assert agent.sync() is False
    assert agent.panel_id is None, "nothing came from a server in this run"
    return agent, clock


def test_a_reboot_with_no_server_dims_at_night_and_lights_in_the_morning(tmp_path, sysfs) -> None:
    """#217: the day and night of a screen are its own to keep. The policy
    saved at the last sync is read at the start, and the backlight itself
    (not only the decision) follows it across both edges with no server."""
    agent, clock = _reboot_with_no_server(
        tmp_path, sysfs,
        {"idle_seconds": 0, "night_start": "22:00", "night_end": "07:00",
         "night_mode": "dim", "night_brightness": 12, "night_idle_seconds": 0},
        at="2026-07-26 21:58:00",
    )
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 255), "evening: lit, at the day level"
        clock.advance(180)  # 22:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31), "night: lit, at 12% of 255"
        clock.advance(4 * 3600)  # 02:01, nobody about
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        clock.advance(5 * 3600)  # 07:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 255), "morning: the day level is back"
    finally:
        agent.backlight.close()


def test_a_reboot_with_no_server_switches_off_at_night_and_on_in_the_morning(tmp_path, sysfs) -> None:
    agent, clock = _reboot_with_no_server(
        tmp_path, sysfs,
        {"idle_seconds": 0, "night_start": "22:00", "night_end": "07:00",
         "night_mode": "off", "night_idle_seconds": 0},
        at="2026-07-26 21:58:00",
    )
    try:
        agent.tick()
        assert _raw_backlight(sysfs)[0] == "0"
        clock.advance(180)  # 22:01
        agent.tick()
        assert _raw_backlight(sysfs)[0] == "4", "night: the backlight is off"
        clock.advance(9 * 3600)  # 07:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 255), "morning: lit again, at the day level"
    finally:
        agent.backlight.close()


def test_with_no_server_a_tap_at_night_lights_the_screen_for_the_nights_minute(tmp_path, sysfs) -> None:
    """The night's own idle timer is in the saved policy too: a tap lights the
    screen, and it goes back to its night a minute after the last one."""
    agent, clock = _reboot_with_no_server(
        tmp_path, sysfs,
        {"idle_seconds": 0, "night_start": "22:00", "night_end": "07:00",
         "night_mode": "dim", "night_brightness": 12, "night_idle_seconds": 60},
        at="2026-07-26 23:30:00",
    )
    try:
        clock.advance(61)
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        agent.on_touch()
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 255)
        clock.advance(61)
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
    finally:
        agent.backlight.close()


def test_with_no_server_morning_on_a_resting_face_is_not_left_at_the_nights_level(tmp_path, sysfs) -> None:
    """A wall with a screensaver and a dimmed night, nobody up yet: at the end
    of the night the saved policy asks for the resting face, not for AWAKE.
    The face was drawn on a backlight still at the night's 12%, all day, until
    somebody tapped it (with the server answering, its power-on at that edge
    put the day level back). Leaving `dim` for any lit face now does."""
    agent, clock = _reboot_with_no_server(
        tmp_path, sysfs,
        {"idle_seconds": 900, "idle_mode": "clock", "night_start": "22:00", "night_end": "07:00",
         "night_mode": "dim", "night_brightness": 12, "night_idle_seconds": 0},
        at="2026-07-26 23:30:00",
    )
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        clock.advance(8 * 3600)  # 07:30, idle since last night
        agent.tick()
        assert agent.desired_state() == "clock"
        assert _raw_backlight(sysfs) == ("0", 255)
    finally:
        agent.backlight.close()


# --- the day's brightness (#217) ----------------------------------------------

DAY_60 = {"idle_seconds": 0, "night_start": "22:00", "night_end": "07:00", "night_mode": "dim",
          "night_brightness": 12, "night_idle_seconds": 60, "day_brightness": 60}


def test_with_no_server_the_saved_day_brightness_is_worn_by_day_and_after_a_tap_at_night(
    tmp_path, sysfs
) -> None:
    """The server's day level was served and never used: a Pi screen was at
    100% by day whatever its Frame's "Brightness by day" said. It is in the
    saved policy now, so a start with no server wears it too."""
    agent, clock = _reboot_with_no_server(tmp_path, sysfs, DAY_60, at="2026-07-26 21:58:00")
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 153), "evening: lit, at 60% of 255"
        clock.advance(180)  # 22:01, a minute after the last touch
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31), "night: 12%"
        agent.on_touch()
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 153), "a tap at night: the day level, not full"
        clock.advance(61)
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        clock.advance(9 * 3600)  # morning
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 153), "morning: the day level is back"
    finally:
        agent.backlight.close()


def test_with_no_server_morning_on_a_resting_face_wears_the_day_brightness(tmp_path, sysfs) -> None:
    agent, clock = _reboot_with_no_server(
        tmp_path, sysfs,
        {**DAY_60, "idle_seconds": 900, "idle_mode": "clock", "night_idle_seconds": 0},
        at="2026-07-26 23:30:00",
    )
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        clock.advance(8 * 3600)  # 07:30, idle since last night
        agent.tick()
        assert agent.desired_state() == "clock"
        assert _raw_backlight(sysfs) == ("0", 153)
    finally:
        agent.backlight.close()


@pytest.mark.parametrize("served", [None, 0, 250, "60"])
def test_a_day_brightness_that_is_missing_or_not_a_percentage_is_full(tmp_path, sysfs, served) -> None:
    agent, _clock = _reboot_with_no_server(
        tmp_path, sysfs, {**DAY_60, "day_brightness": served}, at="2026-07-26 12:00:00"
    )
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 255)
    finally:
        agent.backlight.close()


def _day_level_served(tmp_path, sysfs, screen: dict, at: str):
    """A lit screen in step with its server, and what it writes to its
    backlight from here on."""
    agent, server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "frame"}, "kiosk_path": "/dashboards/frame", "screen": screen},
        at=at,
    )
    agent.sync()
    agent.tick()
    written: list[int] = []
    real = agent.backlight.set_brightness

    def record(percent, ramp_ms=0):
        written.append(percent)
        return real(percent, ramp_ms=ramp_ms)

    agent.backlight.set_brightness = record
    return agent, server, clock, written


def test_a_day_brightness_changed_in_the_admin_reaches_a_lit_screen_at_once(tmp_path, sysfs) -> None:
    agent, server, _clock, written = _day_level_served(
        tmp_path, sysfs, {"idle_seconds": 0}, at="2026-07-26 12:00:00"
    )
    try:
        assert _raw_backlight(sysfs) == ("0", 255), "none served: full, as before"
        server.config = {**server.config, "screen": {"idle_seconds": 0, "day_brightness": 40}}
        agent.sync()
        assert written == [40]
        assert _raw_backlight(sysfs) == ("0", 102)
        agent.sync()
        assert written == [40], "the same policy again writes nothing"
        server.config = {**server.config, "screen": {"idle_seconds": 0, "day_brightness": None}}
        agent.sync()
        assert written == [40, 100], "taken away again: full"
    finally:
        agent.backlight.close()


def test_a_day_brightness_changed_at_night_waits_for_the_morning(tmp_path, sysfs) -> None:
    night = {**DAY_60, "night_idle_seconds": 0}
    agent, server, clock, written = _day_level_served(tmp_path, sysfs, night, at="2026-07-26 23:30:00")
    try:
        assert _raw_backlight(sysfs) == ("0", 31)
        server.config = {**server.config, "screen": {**night, "day_brightness": 80}}
        agent.sync()
        assert written == [] and _raw_backlight(sysfs) == ("0", 31), "the night's level stands"
        clock.advance(8 * 3600)
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 204), "morning: the new day level"
    finally:
        agent.backlight.close()


def test_a_day_brightness_does_not_fight_a_level_that_follows_the_room(tmp_path, sysfs) -> None:
    """A screen whose brightness follows an entity is sent its level by the
    server. The day level is what it wakes to before the next one arrives; a
    change of it in the policy does not move a lit screen off the room's."""
    follows = {"idle_seconds": 0, "day_brightness": 60, "brightness_follows": "sensor.hall_lux"}
    agent, server, _clock, written = _day_level_served(tmp_path, sysfs, follows, at="2026-07-26 12:00:00")
    try:
        agent.on_directive({"type": "brightness", "percent": 35, "ramp_ms": 0})
        assert _raw_backlight(sysfs) == ("0", 89)
        server.config = {**server.config, "screen": {**follows, "day_brightness": 90}}
        agent.sync()
        assert written == [35] and _raw_backlight(sysfs) == ("0", 89)
    finally:
        agent.backlight.close()


def test_a_backlight_left_alone_is_not_written_for_the_day_brightness(
    tmp_path, sysfs, monkeypatch
) -> None:
    """"Leave it alone" outranks the day level, as it does every other one."""
    backlight_module.keep_mode(tmp_path, "leave")
    agent, server, device = _own_backlight(
        tmp_path, sysfs, monkeypatch, {"idle_seconds": 0, "day_brightness": 40, "backlight": "leave"}
    )
    try:
        (device / "brightness").write_text("255 untouched\n")
        agent.sync()
        agent.tick()
        server.config = {**server.config, "screen": {**server.config["screen"], "day_brightness": 70}}
        agent.sync()
        agent.tick()
        assert agent.policy.day_level == 70
        assert agent.backlight.mechanism.value == "none"
        assert (device / "brightness").read_text() == "255 untouched\n"
    finally:
        agent.backlight.close()


# --- a dimmer stretch of the day (#217) ---------------------------------------

DIMMER = {"idle_seconds": 0, "day_brightness": 80,
          "dimmer_start": "20:00", "dimmer_end": "22:00", "dimmer_brightness": 40}


def test_with_no_server_the_saved_dimmer_window_dims_a_lit_screen_and_lets_go(tmp_path, sysfs) -> None:
    """A Frame's "Dimmer from/until" did nothing on a backlight the agent can
    set: the window was the page's alone, and the page leaves such a screen
    to its backlight. It is in the saved policy now, so it holds with the
    server gone too."""
    agent, clock = _reboot_with_no_server(tmp_path, sysfs, DIMMER, at="2026-07-26 19:59:00")
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 204), "before the window: the day's 80%"
        clock.advance(120)  # 20:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 102), "inside: 40%"
        clock.advance(2 * 3600)  # 22:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 204), "after: the day level is back"
    finally:
        agent.backlight.close()


def test_a_start_inside_the_dimmer_window_wears_its_level(tmp_path, sysfs) -> None:
    agent, _clock = _reboot_with_no_server(tmp_path, sysfs, DIMMER, at="2026-07-26 21:00:00")
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 102)
    finally:
        agent.backlight.close()


def test_a_dimmer_window_saved_in_the_admin_reaches_a_lit_screen_and_writes_once(tmp_path, sysfs) -> None:
    agent, server, clock, written = _day_level_served(
        tmp_path, sysfs, {"idle_seconds": 0, "day_brightness": 80}, at="2026-07-26 21:00:00"
    )
    try:
        server.config = {**server.config, "screen": DIMMER}
        agent.sync()
        assert written == [40]
        agent.tick()
        clock.advance(600)
        agent.tick()
        assert written == [40], "inside the window nothing more is written"
        server.config = {**server.config, "screen": {"idle_seconds": 0, "day_brightness": 80}}
        agent.sync()
        assert written == [40, 80], "the window taken away: the day level"
    finally:
        agent.backlight.close()


def test_a_screen_with_no_dimmer_window_is_never_written_between_targets(tmp_path, sysfs) -> None:
    agent, _server, clock, written = _day_level_served(
        tmp_path, sysfs, {"idle_seconds": 0, "day_brightness": 80}, at="2026-07-26 19:59:00"
    )
    try:
        for _ in range(4):
            clock.advance(3600)
            agent.tick()
        assert written == []
    finally:
        agent.backlight.close()


def test_the_dimmer_window_does_not_touch_the_nights_level(tmp_path, sysfs) -> None:
    """A window that runs into the night: the night's `dim` level stands, and
    the window's edge inside the night writes nothing."""
    night = {**DIMMER, "dimmer_end": "23:30", "night_start": "23:00", "night_end": "07:00",
             "night_mode": "dim", "night_brightness": 12, "night_idle_seconds": 0}
    agent, clock = _reboot_with_no_server(tmp_path, sysfs, night, at="2026-07-26 22:59:00")
    try:
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 102)
        clock.advance(120)  # 23:01
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31), "night: 12%"
        clock.advance(1800)  # 23:31, the window has closed
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 31)
        clock.advance(8 * 3600)
        agent.tick()
        assert _raw_backlight(sysfs) == ("0", 204), "morning: the day level"
    finally:
        agent.backlight.close()


def test_the_dimmer_window_does_not_fight_a_level_that_follows_the_room(tmp_path, sysfs) -> None:
    follows = {**DIMMER, "brightness_follows": "sensor.hall_lux"}
    agent, _server, clock, written = _day_level_served(tmp_path, sysfs, follows, at="2026-07-26 19:59:00")
    try:
        clock.advance(120)
        agent.tick()
        assert written == []
    finally:
        agent.backlight.close()



def test_an_unwritable_cache_dir_falls_back_to_the_state_directory(
    tmp_path, sysfs, monkeypatch, caplog
) -> None:
    """The kitchen, for months: a toml cache_dir under another user's home,
    the unit running as `hadash`, every fetch logging policy_cache_write_failed
    and the offline cache — the thing the whole design rests on — never once
    written. The rung is asserted at startup now: the configured directory is
    probed, and the unit's own $STATE_DIRECTORY takes over when it fails."""
    blocked = tmp_path / "ro"
    blocked.mkdir()
    blocked.chmod(0o500)
    state = tmp_path / "state"
    monkeypatch.setenv("STATE_DIRECTORY", str(state))
    make_backlight_sysfs(sysfs)
    config = AgentConfig(
        server_url="https://homeframe.lan", device_token="tok", cache_dir=blocked,
        touch_devices=["/dev/null"],
    )
    try:
        with caplog.at_level("WARNING"):
            agent = ScreenAgent(
                config,
                server=FakeServer(KITCHEN_CONFIG),
                backlight=BacklightController(discover(sysfs)),
                kiosk=FakeKiosk(),
            )
        assert agent.config.cache_dir == state
        assert agent.sync() is True
        assert (state / "policy.json").exists(), "the cache lands where it can"
    finally:
        blocked.chmod(0o700)
    assert "cache_dir_unwritable" in caplog.text


def test_the_cache_probe_leaves_nothing_behind(tmp_path, sysfs) -> None:
    build(tmp_path, sysfs)
    assert not list(tmp_path.glob(".write-probe-*"))


# --- directives -------------------------------------------------------------


def test_screen_power_off_cuts_the_backlight(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "screen_power", "on": False})
    device = next(sysfs.iterdir())
    assert (device / "bl_power").read_text().strip() == "4"


def test_a_directive_outranks_the_schedule_until_something_changes(tmp_path, sysfs) -> None:
    """Turning the screen on at 2am must stay on. Without this the next tick
    undoes it and the switch in Home Assistant looks broken."""
    agent, _server, _clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    agent.tick()
    assert agent.desired_state() == "off"

    agent.on_directive({"type": "screen_power", "on": True})
    assert agent.desired_state() == AWAKE
    agent.tick()
    assert agent.desired_state() == AWAKE


def test_an_override_does_not_outlive_the_night_it_was_for(tmp_path, sysfs) -> None:
    """"On" at 2am must not keep the bedroom lit tomorrow night as well."""
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    agent.on_directive({"type": "screen_power", "on": True})
    assert agent.desired_state() == AWAKE

    clock.advance(24 * 3600)  # 02:00 the next day
    assert agent.desired_state() == "off"


def test_a_touch_at_night_holds_the_panel_for_the_night_timer(tmp_path, sysfs) -> None:
    """The bug the bedroom panel showed at 23:29 and the log made obvious.

    The schedule and the override each decided for themselves how long being
    left alone lasts, and disagreed. The schedule counted the night's minute;
    the override went on counting the daytime ten, so a tap held the bedroom
    lit until 23:39 while every log line said the timer was working.

    Nothing in the suite could see it, because nothing had ever touched the
    panel *and then waited* inside the night window.
    """
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={
            "panel": {"id": "bedroom"},
            # A real bedroom's shape: ten minutes by day, one at night.
            "screen": {**BEDROOM_SCREEN, "night_idle_seconds": 60},
        },
        at="2026-07-26 23:29:00",
    )
    agent.sync()

    agent.on_touch()
    assert agent.desired_state() == AWAKE

    clock.advance(59)
    assert agent.desired_state() == AWAKE, "a minute is a minute, not 59 seconds"

    clock.advance(2)
    assert agent.desired_state() == "off", (
        "the tap bought a minute; the night takes the screen back after it"
    )


def test_a_touch_by_day_still_gets_the_whole_day_window(tmp_path, sysfs) -> None:
    # The other side of the same fix. Sharing one timeout must not shorten the
    # daytime one to the night's minute.
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={
            "panel": {"id": "bedroom"},
            "screen": {**BEDROOM_SCREEN, "night_idle_seconds": 60},
        },
        at="2026-07-26 12:00:00",
    )
    agent.sync()
    agent.on_touch()

    clock.advance(120)
    assert agent.desired_state() == AWAKE

    clock.advance(600)
    assert agent.desired_state() == "black"


def test_a_night_window_with_no_timer_still_gives_a_tap_time_to_be_useful(
    tmp_path, sysfs
) -> None:
    """`night_idle_seconds: 0` means "dark all window" — and a tap must survive it.

    Expiring the override on a zero timeout would give you a panel that lights
    for one tick and goes out, which is the failure the override exists to
    prevent. It falls back to the daytime window instead.
    """
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    agent.on_touch()

    clock.advance(120)
    assert agent.desired_state() == AWAKE


def test_brightness_and_navigate_and_reload(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "brightness", "percent": 40})
    assert agent.backlight.brightness_percent == 40

    # A level that follows the room says how long to take over it (#247).
    asked = []
    agent.backlight.set_brightness = lambda pct, ramp_ms=0: asked.append((pct, ramp_ms))
    agent.on_directive({"type": "brightness", "percent": 55, "ramp_ms": 3000})
    agent.on_directive({"type": "brightness", "percent": 60})
    agent.on_directive({"type": "brightness", "percent": 65, "ramp_ms": "soon"})
    assert asked == [(55, 3000), (60, 0), (65, 0)]

    agent.on_directive({"type": "navigate", "url": "/dashboards/other"})
    assert agent.kiosk.navigated == ["https://homeframe.lan/dashboards/other"]

    agent.on_directive({"type": "reload"})
    assert agent.kiosk.reloaded == 1


def test_a_clock_screensaver_leaves_the_backlight_on(tmp_path, sysfs) -> None:
    """Cutting the backlight would make the mode meaningless."""
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "screensaver", "state": "on", "mode": "clock"})
    assert agent.backlight.is_on is True


@pytest.mark.adversarial
def test_an_unknown_directive_is_ignored(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "self_destruct"})


# --- the directive model: page modes verbatim, the glass decides -------------


@pytest.mark.parametrize("order", ["page-then-power", "power-then-page"])
@pytest.mark.parametrize("mode", ["ambient", "night", "photos", "clock", "black"])
def test_the_servers_ambient_pair_leaves_the_agent_on_the_screensaver(
    tmp_path, sysfs, mode, order
) -> None:
    """agent-1/tests-2: the scheduler sends every page face with a companion
    screen_power on (either order, rules/screen.py). The old agent knew only
    black and clock, mapped ambient to black, then read the companion as a
    person waking the panel — AWAKE, fresh idle clock, reported "on" — while
    the kitchen wall rested. Every mode the server can emit is accepted
    verbatim, and the companion only lights the backlight."""
    from hadash_agent.service import PAGE_MODES

    assert mode in PAGE_MODES
    agent, server, _clock = build(tmp_path, sysfs)
    agent.sync()
    face = {"type": "screensaver", "state": "on", "mode": mode}
    power = {"type": "screen_power", "on": True}
    pair = (face, power) if order == "page-then-power" else (power, face)
    for directive in pair:
        agent.on_directive(directive)

    assert agent._applied == mode
    assert agent.desired_state() == mode
    assert agent.backlight.is_on is True
    agent.report()
    assert server.reports[-1]["screen_state"] == "screensaver"
    agent.tick()
    assert agent._applied == mode, "the face holds across a tick"


def test_a_local_rest_reports_the_screensaver(tmp_path, sysfs) -> None:
    # Offline the cached policy drives the same faces; HA's screensaver
    # switch must read ON for them too, not only for black and clock.
    agent, server, clock = build(
        tmp_path, sysfs,
        server_config={**KITCHEN_CONFIG,
                       "screen": {**KITCHEN_CONFIG["screen"], "idle_mode": "ambient"}},
    )
    agent.sync()
    agent.tick()
    clock.advance(901)
    agent.tick()
    assert agent._applied == "ambient"
    agent.report()
    assert server.reports[-1]["screen_state"] == "screensaver"


def test_the_glass_decides_the_reported_state(tmp_path, sysfs) -> None:
    """The probe reads the runtime's own data-saver attribute; when it has
    an answer, that outranks the agent's bookkeeping — which lags a face the
    page applied on its own, or never applied at all (the desk's night face
    at noon reported "on")."""
    agent, server, _clock = build(tmp_path, sysfs)
    agent.tick()
    assert agent._applied == AWAKE
    agent.kiosk.last_probe = {"available": True, "painting": True, "screensaver": "night"}
    agent.report()
    assert server.reports[-1]["screen_state"] == "screensaver"

    agent.on_directive({"type": "screensaver", "state": "on", "mode": "ambient"})
    agent.kiosk.last_probe = {"available": True, "painting": True, "screensaver": "awake"}
    agent.report()
    assert server.reports[-1]["screen_state"] == "on"


def test_a_bare_screen_on_is_still_a_person_style_override(tmp_path, sysfs) -> None:
    # HA's switch at 02:00 on a panel with nothing on the page: an override
    # that survives the night schedule, exactly as before.
    agent, _server, _clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    assert agent._applied is None
    agent.on_directive({"type": "screen_power", "on": True})
    assert agent.desired_state() == AWAKE
    agent.tick()
    assert agent.desired_state() == AWAKE
    assert agent._applied == AWAKE


def test_the_report_carries_the_rest_sentinel(tmp_path, sysfs) -> None:
    """The kitchen's weather SVG animated at 60 fps under an opaque ambient
    face for weeks; only the page can see that, and only the agent asks the
    page. True with a saver up and animations running outside it, False for
    a quiet rest, None when awake or uncounted — never a verdict from
    absent evidence."""
    agent, server, _clock = build(tmp_path, sysfs)

    def sent(**probe):
        agent.kiosk.last_probe = {"available": True, "painting": True, **probe}
        agent.report()
        return server.reports[-1]["animating_at_rest"]

    assert sent(screensaver="ambient", animating=3) is True
    assert sent(screensaver="ambient", animating=0) is False
    assert sent(screensaver="awake", animating=5) is None
    assert sent(screensaver="ambient") is None
    assert sent(screensaver=None) is None


def test_the_report_says_how_much_disk_is_free(tmp_path, sysfs, monkeypatch) -> None:
    """A full card fails one write at a time with nothing saying why
    (resilience drill 2026-11-30): every report carries the free space."""
    import collections

    import hadash_agent.service as service_module

    agent, server, _clock = build(tmp_path, sysfs)
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(service_module.shutil, "disk_usage", lambda _p: usage(1, 1, 150 * 1024 * 1024))
    agent.report()
    assert server.reports[-1]["disk_free_mb"] == 150.0

    def unreadable(_p):
        raise OSError("gone")

    monkeypatch.setattr(service_module.shutil, "disk_usage", unreadable)
    agent.report()
    assert server.reports[-1]["disk_free_mb"] is None


def test_the_report_carries_the_vitals(tmp_path, sysfs, monkeypatch) -> None:
    """Wi-Fi, temperature and uptime for the Device health page (#123); a
    reading that fails costs the report nothing."""
    import hadash_agent.service as service_module

    agent, server, _clock = build(tmp_path, sysfs)
    monkeypatch.setattr(
        service_module.vitals, "report",
        lambda: {"wifi_rssi_dbm": -61, "network": "wifi", "temp_c": 48.2, "uptime_s": 900},
    )
    agent.report()
    sent = server.reports[-1]
    assert (sent["wifi_rssi_dbm"], sent["network"], sent["temp_c"], sent["uptime_s"]) == (
        -61, "wifi", 48.2, 900,
    )

    def broken():
        raise RuntimeError("sysfs went away")

    monkeypatch.setattr(service_module.vitals, "report", broken)
    agent.report()
    assert "wifi_rssi_dbm" not in server.reports[-1]
    assert server.reports[-1]["agent_version"]


def test_restart_browser_restarts_the_kiosk(tmp_path, sysfs) -> None:
    """Device health's Restart (#123): the browser, as the watchdog does."""
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "restart_browser"})
    assert agent.kiosk.restarts == 1


def test_the_agent_knows_every_mode_the_server_can_emit() -> None:
    """PAGE_MODES mirrors the backend's ScreenMode minus the two backlight
    modes; a mode added on one side without the other is the ambient bug
    again (mapped to black, reported "on")."""
    import re
    from pathlib import Path

    from hadash_agent.service import PAGE_MODES

    panel_py = (
        Path(__file__).resolve().parents[2] / "backend" / "homeframe" / "models" / "panel.py"
    )
    if not panel_py.exists():
        pytest.skip("backend source not beside the agent")
    literal = re.search(r"ScreenMode = Literal\[([^\]]*)\]", panel_py.read_text())
    assert literal, "ScreenMode moved; update this test and PAGE_MODES together"
    server_modes = set(re.findall(r'"([a-z]+)"', literal.group(1)))
    assert server_modes - {"dim", "off"} == set(PAGE_MODES)


# --- overrides: an HA screen-off by day, and the lock ---------------------------


def test_an_ha_screen_off_by_day_holds_until_a_person_or_the_night(
    tmp_path, sysfs
) -> None:
    """agent-7: the local override expired on idle, so an HA "screen off"
    at noon was undone after idle_seconds by the schedule's idle face — lit —
    while the server held the off until a person or the night boundary."""
    agent, _server, clock = build(tmp_path, sysfs)  # kitchen: idle 900 by day
    agent.sync()
    agent.tick()
    agent.on_directive({"type": "screen_power", "on": False})
    assert agent.backlight.is_on is False

    clock.advance(901)
    assert agent.desired_state() == "off"
    agent.tick()
    assert agent.backlight.is_on is False

    agent.on_touch()
    assert agent.desired_state() == AWAKE
    assert agent.backlight.is_on is True


def test_the_night_boundary_ends_an_external_off(tmp_path, sysfs) -> None:
    # Mirrors rules/screen.py: a forced off lasts until the phase flips, so
    # at 22:00 the night face takes over even inside the idle window.
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"},
                       "screen": {**BEDROOM_SCREEN, "night_mode": "black"}},
        at="2026-07-26 21:59:00",
    )
    agent.sync()
    agent.tick()
    agent.on_directive({"type": "screen_power", "on": False})
    clock.advance(90)  # 22:00:30 — 90 s idle, well inside the day window
    assert agent.desired_state() == "black"


def test_a_directive_landing_mid_tick_is_applied_after_the_tick(tmp_path, sysfs) -> None:
    """agent-10: on_directive ran on the listener thread while tick() ran on
    the main thread, both reaching the backlight through _apply with no lock
    — the last writer won at random. The directive now waits for the tick's
    apply to finish, and lands after it."""
    import threading

    agent, _server, _clock = build(tmp_path, sysfs)
    started, release = threading.Event(), threading.Event()
    writes: list[tuple[str, bool]] = []

    def set_power(on):
        writes.append(("begin", on))
        if on and not started.is_set():
            started.set()
            release.wait(2)
        writes.append(("end", on))
        return True

    agent.backlight.set_power = set_power

    ticker = threading.Thread(target=agent.tick)
    ticker.start()
    assert started.wait(2), "the tick's apply(AWAKE) should be in progress"
    listener = threading.Thread(
        target=agent.on_directive, args=({"type": "screen_power", "on": False},)
    )
    listener.start()
    listener.join(0.2)
    assert listener.is_alive(), "the directive must wait for the tick's apply"
    assert ("begin", False) not in writes

    release.set()
    ticker.join(2)
    listener.join(2)
    assert writes == [("begin", True), ("end", True), ("begin", False), ("end", False)]
    assert agent._applied == "off"


def test_the_local_schedule_refuses_to_sleep_a_panel_nothing_can_wake(
    tmp_path, sysfs, monkeypatch, caplog
) -> None:
    """agent-6: offline, a panel with a dead touchscreen slept on schedule
    with nothing left that could wake it (the kitchen; unplugged to recover).
    The server refuses that when it hears touch_ok=False; the local schedule
    now refuses it too — after a grace for the watchers to open a device, so
    a healthy bedroom does not light the room at every 04:30 reboot."""
    import hadash_agent.service as service_module

    class StillbornThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(service_module.threading, "Thread", StillbornThread)

    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    agent.start_touch_watchers()
    assert agent.touch_ok is False, "watchers exist; none has opened a device"

    # Inside the grace the schedule stands: the watcher has had no chance yet.
    assert agent.desired_state() == "off"

    clock.advance(31)
    with caplog.at_level("WARNING"):
        for _ in range(5):
            agent.tick()
    assert agent.desired_state() == AWAKE
    assert agent.backlight.is_on is True
    assert caplog.text.count("local_sleep_refused_unwakeable") == 1

    # A device opening ends the refusal, and the schedule resumes.
    agent._watchers[0]._connected = True
    assert agent.touch_ok is True
    assert agent.desired_state() == "off"


def test_a_display_only_screen_sleeps_without_a_touchscreen(
    tmp_path, sysfs, monkeypatch, caplog
) -> None:
    """A Frame has no touch by design (server `touch_wakes: false`): the guard
    above must not keep it lit all night (the photo frame CM4, 2026-12-02)."""
    import hadash_agent.service as service_module

    class StillbornThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(service_module.threading, "Thread", StillbornThread)
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "frame"},
                       "screen": {**BEDROOM_SCREEN, "touch_wakes": False}},
        at="2026-07-26 02:00:00",
    )
    agent.sync()
    agent.start_touch_watchers()
    assert agent.touch_ok is False
    clock.advance(31)
    with caplog.at_level("WARNING"):
        for _ in range(3):
            agent.tick()
    assert agent.desired_state() == "off"
    assert "local_sleep_refused_unwakeable" not in caplog.text


def test_watchdog_outcomes_are_logged_on_change_not_per_tick(
    tmp_path, sysfs, caplog
) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    outcomes = iter(
        ["restart-failed"] * 3 + ["alive", "reboot-deferred", "reboot-deferred"]
    )
    agent.kiosk.check = lambda **_k: next(outcomes)
    with caplog.at_level("WARNING"):
        for _ in range(6):
            agent.tick()
    assert caplog.text.count("kiosk_watchdog") == 2


# --- touch ------------------------------------------------------------------


def test_a_touch_wakes_a_dark_panel_before_telling_the_server(tmp_path, sysfs) -> None:
    """The <500ms budget is measured to the backlight; a server that is down
    must not sit in front of it."""
    agent, server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "screen_power", "on": False})
    server.reachable = False

    agent.on_touch()
    assert agent.backlight.is_on is True
    assert server.reports == [], "no network call happened before the wake"


def test_a_screen_set_to_ignore_touch_is_not_woken_or_kept_awake_by_one(tmp_path, sysfs) -> None:
    """#222: a panel sending touches nobody made must not hold itself awake,
    or tell the server somebody is there, twenty times a second."""
    agent, server, _clock = build(
        tmp_path, sysfs,
        server_config={**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"], "ignore_touch": True}},
    )
    agent.sync()
    server.reply = {"ok": True}
    agent.on_directive({"type": "screen_power", "on": False})
    agent.on_touch()
    assert agent.backlight.is_on is False
    agent.report()
    assert server.reports[-1]["touched"] is False


def test_the_report_says_what_the_touchscreen_is_doing(tmp_path, sysfs, monkeypatch) -> None:
    import hadash_agent.service as service_module
    from hadash_agent.touchhealth import TouchHealth

    class Watcher:
        connected = True
        observer = TouchHealth()

    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    assert "touch_faults" not in server.reports[-1], "no touchscreen open: not measured"

    agent._watchers.append(Watcher())
    agent.report()
    assert server.reports[-1]["touch_faults"] == []
    assert "touch_device" not in server.reports[-1]

    monkeypatch.setattr(service_module, "device_name", lambda _path: "a touch panel")
    health = Watcher.observer
    health.path = "/dev/input/event5"
    health.downs_per_second = 20.4
    for latch in health._latches.values():
        latch.on = True
    agent.report()
    assert server.reports[-1]["touch_faults"] == ["off_screen", "stream"]
    assert server.reports[-1]["touch_device"] == "a touch panel"
    assert server.reports[-1]["touch_downs_per_s"] == 20.4

    Watcher.connected = False
    agent.report()
    assert "touch_faults" not in server.reports[-1], "the device is gone: not measured"


def test_a_touch_is_reported_on_the_next_report(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    # A delivered report answers with a body; a falsy reply now means the
    # server never heard it, and the touch is deliberately kept for retry.
    server.reply = {"ok": True}
    agent.on_touch()
    agent.report()
    assert server.reports[-1]["touched"] is True
    # ...and only once.
    agent.report()
    assert server.reports[-1]["touched"] is False


def test_a_touch_survives_a_report_the_server_never_heard(tmp_path, sysfs) -> None:
    """The flag was cleared before the network call — a one-way door.

    `ServerClient.report` returns None on any failure, so a touch reported
    into a down server was simply gone: the server's idle clock never learned
    the panel was in use, and it slept the panel mid-use on schedule. The
    recorded touch must outlive the failed report and go out again as soon as
    the server answers.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.on_touch()

    server.reachable = False
    agent.report()
    assert server.reports[-1]["touched"] is True, "the attempt itself carried it"

    server.reachable = True
    agent.report()
    assert server.reports[-1]["touched"] is True, "the failed attempt must not eat it"
    agent.report()
    assert server.reports[-1]["touched"] is False, "delivered once, then done"


def test_unpinned_watchers_get_the_strict_periodic_rescan(
    tmp_path, sysfs, monkeypatch
) -> None:
    """The desk latch, at the wiring level.

    The timer-based re-look in touch.py is dead code unless the service hands
    every unpinned watcher a strict rescan to look with — and strict is the
    point: the only move worth making without an error in hand is
    fallback-to-touchscreen, so the periodic scan must ask for
    capability-advertising devices only.
    """
    import hadash_agent.service as service_module

    calls = []
    monkeypatch.setattr(
        service_module,
        "find_touch_devices",
        lambda **kwargs: (calls.append(kwargs), ["/dev/input/event0"])[1],
    )

    class StillbornThread:
        # The watchers must exist without running: a real thread here would
        # spin on device nodes this machine does not have.
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(service_module.threading, "Thread", StillbornThread)

    make_backlight_sysfs(sysfs)
    config = AgentConfig(
        server_url="https://homeframe.lan", device_token="tok", cache_dir=tmp_path
    )
    agent = ScreenAgent(
        config,
        server=FakeServer(KITCHEN_CONFIG),
        backlight=BacklightController(discover(sysfs)),
        kiosk=FakeKiosk(),
    )
    agent.start_touch_watchers()

    strict = agent._watchers[0]._rescan_capability
    assert strict is not None
    calls.clear()
    strict()
    assert calls == [{"allow_fallback": False}]


def test_a_pinned_device_gets_no_periodic_second_guessing(
    tmp_path, sysfs, monkeypatch
) -> None:
    # Ops pinned screen.touch_devices by-id on the desk after the incident. A
    # pin is a decision; re-litigating it against /proc once a minute would
    # fight the operator with the operator's own tool.
    import hadash_agent.service as service_module

    monkeypatch.setattr(
        service_module, "find_touch_devices", lambda **_kwargs: []
    )

    class StillbornThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(service_module.threading, "Thread", StillbornThread)

    make_backlight_sysfs(sysfs)
    config = AgentConfig(
        server_url="https://homeframe.lan",
        device_token="tok",
        cache_dir=tmp_path,
        touch_devices=["/dev/input/by-id/usb-ILITEK-event"],
    )
    agent = ScreenAgent(
        config,
        server=FakeServer(KITCHEN_CONFIG),
        backlight=BacklightController(discover(sysfs)),
        kiosk=FakeKiosk(),
    )
    agent.start_touch_watchers()

    assert agent._watchers[0]._rescan_capability is None


def test_a_touch_clears_an_override_so_the_schedule_resumes(tmp_path, sysfs) -> None:
    agent, _server, clock = build(
        tmp_path, sysfs,
        server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 23:00:00",
    )
    agent.sync()
    agent.tick()
    agent.on_touch()
    assert agent.desired_state() == AWAKE
    # Idle back out, and the night window takes over again.
    clock.advance(700)
    assert agent.desired_state() == "off"


# --- idle -------------------------------------------------------------------


def test_the_kitchen_shows_a_clock_after_its_idle_window(tmp_path, sysfs) -> None:
    agent, _server, clock = build(tmp_path, sysfs)
    agent.sync()
    assert agent.desired_state() == AWAKE
    clock.advance(901)
    assert agent.desired_state() == "clock"


def test_report_carries_the_state_the_server_needs(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    sent = server.reports[-1]
    assert sent["screen_state"] == "on"
    assert sent["mechanism"] in ("bl_power", "brightness", "dpms", "none")
    assert sent["agent_version"]


def test_a_reassignment_arrives_in_the_report_reply(tmp_path, sysfs) -> None:
    """So a panel moved to another dashboard follows even if its socket was
    down when the directive was pushed."""
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"kiosk_path": "/dashboards/guest", "screen": {"idle_seconds": 30}}
    agent.report()
    assert agent.kiosk_path == "/dashboards/guest"
    assert agent.policy.idle_seconds == 30


# --- the assertion that must not depend on anything changing ----------------


def test_x_blanking_is_disowned_on_every_tick_not_only_on_a_wake(tmp_path, sysfs) -> None:
    """The kitchen panel went black twice, and the second time is why this is here.

    Asserting `xset` on the way up sounds sufficient — it is the moment before
    the screen is handed back to somebody standing in front of it. But X can
    re-arm its own blanking with no state change for the agent to react to, and
    when it does the agent believes the screen is already on, makes no
    transition, and so never runs the assertion that would have saved it. The
    screen is then black, the agent is heartbeating happily, the server record
    says `screen_state: on`, and nothing short of pulling the power recovers it.

    A guarantee that only holds when something else happens to change is not a
    guarantee. So it runs unconditionally, and this asserts the *unconditional*
    part: a tick that changes nothing at all still re-asserts.
    """
    from tests.conftest import FakeRunner

    agent, _server, _clock = build(tmp_path, sysfs)
    runner = FakeRunner()
    agent.backlight._runner = runner

    # Settle first, so the tick under test is one that makes no transition —
    # which is exactly the situation the panel was actually in.
    agent.tick()
    applied = agent._applied
    runner.calls.clear()

    agent.tick()

    assert agent._applied == applied, "this tick was supposed to change nothing"
    xset = [call for call in runner.calls if call and call[0] == "xset"]
    assert ["xset", "-dpms"] in xset
    assert ["xset", "s", "off"] in xset
    assert ["xset", "s", "noblank"] in xset


def test_it_notices_the_display_went_off_without_us_and_puts_it_back(
    tmp_path, sysfs
) -> None:
    """The third kitchen incident, and the one the previous two fixes missed.

    Both earlier fixes were *assertions* — run `xset` on the way up, then run
    it every tick. Neither could see anything. The agent's `is_on` is a memory
    of what it last did, so when X powered the output down on its own the
    agent's bookkeeping still said "on", every layer behaved exactly as
    designed, and the room was left with a dark panel that a tap could not
    recover.

    Asserting harder was never going to close that gap. Observing does: the
    kernel's DRM `dpms` attribute is the display's actual state, and when it
    disagrees with what we asked for, the agent puts it back.
    """
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.tick()
    assert agent._applied == AWAKE

    # X powers the output down behind the agent's back. Nothing tells it, and
    # its own state is unchanged — which is exactly why nothing acted before.
    # The fake behaves like a display that genuinely comes back when driven,
    # because the recovery count is now verified against the observation — a
    # fake that stays off would rightly not be counted.
    powered = []

    def set_power(on):
        powered.append(on)
        return True

    agent.backlight.set_power = set_power
    agent.backlight.observed_off = lambda: not powered

    agent.tick()

    assert powered == [True], "the agent should have driven the display back on"
    assert agent._recovered_displays == 1


def test_it_leaves_a_display_alone_when_it_asked_for_it_to_be_off(
    tmp_path, sysfs
) -> None:
    # A bedroom panel asleep at 2am reads exactly the same from the kernel.
    # Fighting that would light the room every ten seconds.
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={
            "panel": {"id": "bedroom", "name": "Bedroom"},
            "kiosk_path": "/dashboards/bedroom",
            "screen": {**BEDROOM_SCREEN, "idle_seconds": 1},
        },
        at="2026-07-26 23:00:00",
    )
    agent.sync()
    agent.backlight.observed_off = lambda: True
    powered = []
    agent.backlight.set_power = lambda on: powered.append(on)

    agent.tick()

    assert agent.desired_state() == "off"
    assert powered == [] or powered == [False]
    assert agent._recovered_displays == 0


def test_a_recovery_that_cannot_be_verified_is_not_claimed(tmp_path, sysfs) -> None:
    """Forty 'display_recovered_by_agent' lines in 48 minutes, one per tick.

    The desk panel's own journal said dpms_all_candidates_failed on every rung
    — xset, wlopm, vcgencmd all dead under cage/KMS on that Pi 3B — yet the
    backend recorded a self-heal every ~69 seconds. The count moved on the
    attempt, not the outcome, so the record told the story of a panel healing
    itself while the room looked at a dark screen.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    agent.tick()

    agent.backlight.observed_off = lambda: True
    agent.backlight.set_power = lambda on: False

    agent.tick()
    agent.tick()
    agent.tick()

    assert agent._recovered_displays == 0
    agent.report()
    assert server.reports[-1]["display_recoveries"] == 0


def test_a_display_stuck_off_is_one_line_per_blackout_not_per_tick(
    tmp_path, sysfs, caplog
) -> None:
    """A permanent condition repeated every tick teaches the reader to ignore
    the log — the same lesson power_ok already encodes. One line when the
    blackout is noticed, one when recovery proves impossible, then quiet until
    the state actually changes."""
    import logging as stdlib_logging

    agent, _server, _clock = build(tmp_path, sysfs)
    agent.tick()

    down = {"value": True}
    agent.backlight.observed_off = lambda: down["value"]
    agent.backlight.set_power = lambda on: False

    with caplog.at_level(stdlib_logging.WARNING, logger="hadash_agent.service"):
        for _ in range(5):
            agent.tick()
        # The display comes back by some other hand — a new blackout after
        # that is a new event and gets its own lines.
        down["value"] = False
        agent.tick()
        down["value"] = True
        agent.tick()
        agent.tick()

    noticed = [r for r in caplog.records if "display_off_without_us" in r.getMessage()]
    failed = [r for r in caplog.records if "display_recovery_failed" in r.getMessage()]
    assert len(noticed) == 2
    assert len(failed) == 2


def test_a_rung_that_starts_working_again_is_counted_when_it_verifies(
    tmp_path, sysfs
) -> None:
    # The other half of honesty: the claim is withheld until verified, not
    # forever. When the compositor can finally be asked and the kernel state
    # really flips, that is a recovery and the count must move.
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.tick()

    state = {"off": True, "works": False}
    agent.backlight.observed_off = lambda: state["off"]

    def set_power(on):
        if state["works"]:
            state["off"] = not on
            return True
        return False

    agent.backlight.set_power = set_power

    agent.tick()
    assert agent._recovered_displays == 0

    state["works"] = True
    agent.tick()
    assert agent._recovered_displays == 1


def test_an_unreadable_display_state_is_not_read_as_off(tmp_path, sysfs) -> None:
    # A Wayland panel has no DRM dpms attribute to read. Treating unknown as
    # "off" would have the agent fighting a display that is working perfectly.
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.backlight._state_reader = None
    agent.tick()

    assert agent.backlight.observed_off() is False
    assert agent._recovered_displays == 0


def test_dim_keeps_the_screen_on_and_drops_the_backlight(tmp_path, sysfs) -> None:
    """The bedroom answer, and it is not any of the other three.

    `off` is unusable at three in the morning — you cannot see whether the
    garage was left open without waking the panel and being blinded by it.
    `black` and `clock` show nothing you can press. `dim` leaves the dashboard
    exactly where it was and moves only the backlight, so a glance is enough
    and a tap works first time.
    """
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={
            "panel": {"id": "bedroom", "name": "Bedroom"},
            "kiosk_path": "/dashboards/bedroom",
            "screen": {"idle_seconds": 0, "idle_mode": "black",
                       "night_start": "22:00", "night_end": "07:00",
                       "night_mode": "dim", "night_brightness": 8,
                       # Straight to it: this test is about what `dim` does,
                       # not about how long the window waits first.
                       "night_idle_seconds": 0},
        },
        at="2026-07-26 23:30:00",
    )
    agent.sync()

    powered, brightness = [], []
    agent.backlight.set_power = lambda on: powered.append(on)
    agent.backlight.set_brightness = lambda pct: brightness.append(pct)

    agent.tick()

    assert agent.desired_state() == "dim"
    # On, not off — that is the whole distinction from `night_mode: off`.
    assert powered == [True]
    assert brightness == [8]


def test_morning_brings_the_backlight_back_up(tmp_path, sysfs) -> None:
    # Without this the panel spends the day at eight per cent, which reads as
    # a failed screen rather than a setting.
    agent, _server, clock = build(
        tmp_path, sysfs, server_config={
            "panel": {"id": "bedroom", "name": "Bedroom"},
            "kiosk_path": "/dashboards/bedroom",
            "screen": {"idle_seconds": 0, "night_start": "22:00",
                       "night_end": "07:00", "night_mode": "dim",
                       "night_brightness": 8},
        },
        at="2026-07-26 23:30:00",
    )
    agent.sync()
    brightness = []
    agent.backlight.set_brightness = lambda pct: brightness.append(pct)

    agent.tick()
    clock.advance(9 * 3600)  # into the morning
    agent.tick()

    assert agent.desired_state() == AWAKE
    assert brightness[-1] == 100


# --- the browser is a different process ------------------------------------


def test_the_watchdog_does_not_take_its_own_health_as_the_browsers(
    tmp_path, sysfs
) -> None:
    """The bug that made the kiosk watchdog dead on every healthy panel.

    `note_alive` fired whenever the *agent's* report to the server succeeded.
    The agent and Chromium are separate processes on the same box; one being
    fine says nothing about the other. Reports go out every 30s against a 90s
    hang threshold, so on any panel that could reach its server the timer was
    reset before it could ever expire, and a browser that had crashed, hung, or
    was simply unreachable over DevTools would never be noticed by the thing
    whose entire job is noticing.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True, "browser_connected": False}

    agent.report()

    assert agent.kiosk.alive_notes == 0, (
        "a successful agent report is not evidence the browser is alive"
    )


def test_browser_connected_is_no_longer_read_as_the_page_being_alive(
    tmp_path, sysfs
) -> None:
    """The desk's black day, at the wiring level.

    `browser_connected` means "a websocket from this panel is attached", and
    the socket outlives the page: a frozen renderer's network process answers
    the transport's pings for days, so the flag held the hang timer fresh
    through the bedroom EGL freeze and the desk's night-face-at-noon. The
    page's aliveness now comes from the kiosk's own paint probe, which asks
    the page itself — a server flag about a socket must not touch the clock.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True, "browser_connected": True}

    agent.report()

    assert agent.kiosk.alive_notes == 0


def test_an_older_server_that_says_nothing_is_not_read_as_a_dead_browser(
    tmp_path, sysfs
) -> None:
    # Absent means unknown. Treating it as "no browser" would have every panel
    # talking to an older server restarting its kiosk every 90 seconds.
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}

    agent.report()

    assert agent.kiosk.alive_notes == 0
    assert agent.kiosk.reloaded == 0


def test_it_tells_the_server_when_the_devtools_port_is_not_there(
    tmp_path, sysfs
) -> None:
    """One report, not one failure per feature.

    With no `--remote-debugging-port` the panel looks completely healthy —
    heartbeating, obeying screen power, reporting brightness — while navigate,
    reload and the on-screen keyboard never work. Each fails on its own and
    each looks like a separate small bug. The bedroom panel ran that way from
    the day it was installed.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    agent.kiosk.alive = False

    agent.report()

    assert server.reports[-1]["cdp_ok"] is False


def test_the_report_carries_the_glass_check(tmp_path, sysfs) -> None:
    """The subject every other health field misses (the desk's black day).

    power_ok, cdp_ok and screen_state were all honestly green while the desk
    showed the near-black night face at noon: none of them measures the page.
    The report now carries the kiosk probe's verdict — is the page's main
    thread advancing frames, and which resting face does the runtime itself
    say it is showing — without changing what the old fields mean.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "night",
    }
    agent.report()
    sent = server.reports[-1]
    assert sent["page_painting"] is True
    assert sent["screensaver_shown"] == "night"
    # The old fields keep their old meaning alongside.
    assert sent["cdp_ok"] is True
    assert "power_ok" in sent


def test_an_unprobeable_page_reports_unknown_not_broken(tmp_path, sysfs) -> None:
    # No websocket-client, no debugger URL: `None`, the same contract as
    # touch_ok — absent evidence must never be read as a dead page.
    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    assert server.reports[-1]["page_painting"] is None
    assert server.reports[-1]["screensaver_shown"] is None


# --- the systemd watchdog (Type=notify) --------------------------------------


def test_run_declares_ready_before_the_first_sync(tmp_path, sysfs) -> None:
    """READY=1 must not wait on the network.

    With Type=notify, systemd counts the start timeout until READY arrives.
    sync() blocks on an unreachable server for its full timeout, so a READY
    sent after it would have systemd killing a healthy-but-offline agent at
    boot — precisely the panel that most needs its cached policy running.
    """
    events = []
    agent, _server, _clock = build(tmp_path, sysfs, notify=events.append)
    real_sync = agent.sync
    agent.sync = lambda: (events.append("sync"), real_sync())[1]
    agent.start_touch_watchers = lambda: 0

    real_tick = agent.tick

    def tick_once():
        real_tick()
        agent._stop.set()

    agent.tick = tick_once
    agent.run()

    assert events[0] == "READY=1"
    assert events.index("READY=1") < events.index("sync")
    assert "WATCHDOG=1" in events, "a completed pass pets the watchdog"


def test_a_pass_that_fails_still_pets_the_watchdog(tmp_path, sysfs) -> None:
    # The pet asserts "the loop completed a pass", not "the pass worked": a
    # tick that *raised* still finished, and an offline panel erroring every
    # pass must not be watchdog-looped. Only a pass that wedges — never
    # returns — is allowed to starve the pet.
    events = []
    agent, _server, _clock = build(tmp_path, sysfs, notify=events.append)
    agent.sync = lambda: True
    agent.start_touch_watchers = lambda: 0

    def bad_tick():
        agent._stop.set()
        raise RuntimeError("boom")

    agent.tick = bad_tick
    agent.run()

    assert "WATCHDOG=1" in events


def test_sd_notify_reaches_the_socket_systemd_names(tmp_path, monkeypatch) -> None:
    import socket as socket_module

    from hadash_agent.service import sd_notify

    path = str(tmp_path / "notify.sock")
    listener = socket_module.socket(socket_module.AF_UNIX, socket_module.SOCK_DGRAM)
    listener.bind(path)
    listener.settimeout(1)
    monkeypatch.setenv("NOTIFY_SOCKET", path)

    sd_notify("READY=1")

    assert listener.recv(64) == b"READY=1"
    listener.close()


@pytest.mark.adversarial
def test_sd_notify_is_a_silent_no_op_outside_systemd(tmp_path, monkeypatch) -> None:
    """By hand, under Type=simple, or against a socket systemd tore down:
    the watchdog exists to catch a wedged agent, and a failed notify must not
    become one."""
    from hadash_agent.service import sd_notify

    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    sd_notify("WATCHDOG=1")

    monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "gone.sock"))
    sd_notify("WATCHDOG=1")


# --- discovery: the server moved and nobody SSH'd anywhere -------------------


def test_the_real_agent_boots_with_nothing_injected(tmp_path) -> None:
    """Construct the agent exactly as __main__ does — no fakes.

    Every other test here injects its collaborators, which means the default
    construction path is the one path the suite never walked. That is how a
    missing import of `load_adopted` reached two panels: `None if server else
    load_adopted(...)` never evaluates when a FakeServer is passed. This test
    is the tripwire for that whole class."""
    config = AgentConfig(
        server_url="https://homeframe.lan", device_token="tok", cache_dir=tmp_path
    )
    agent = ScreenAgent(config)
    assert agent.server.base_url == "https://homeframe.lan"


def test_a_boot_prefers_a_previously_adopted_url(tmp_path) -> None:
    from hadash_agent.discovery import save_adopted

    save_adopted(tmp_path, "http://192.0.2.200:8080")
    config = AgentConfig(
        server_url="https://homeframe.lan", device_token="tok", cache_dir=tmp_path
    )
    agent = ScreenAgent(config)
    # The toml stays the address of last resort; the cache wins at boot.
    assert agent.server.base_url == "http://192.0.2.200:8080"


def test_a_failure_streak_adopts_a_discovered_server(
    tmp_path, sysfs, monkeypatch
) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    agent.config.discovery_secret = "shared"
    server.unreachable_streak = 5
    asked = []

    def discover(*, current_url, secret):
        asked.append(secret)
        return "http://192.0.2.200:8080"

    monkeypatch.setattr("hadash_agent.service.discover_server", discover)
    agent.tick()
    assert asked == ["shared"], "discovery is handed the toml's secret"
    assert server.base_url == "http://192.0.2.200:8080"
    # Both survive: the restart (cache) and the homing tick (config).
    assert agent.config.server_url == "http://192.0.2.200:8080"
    from hadash_agent.discovery import load_adopted

    assert load_adopted(tmp_path) == "http://192.0.2.200:8080"


def test_a_candidate_is_adopted_only_after_an_authenticated_sync(
    tmp_path, sysfs, monkeypatch, caplog
) -> None:
    """Proving the secret says "a Homeframe server of this install"; only a
    token-authenticated sync says "this panel's". The cache and the config
    URL — which the homing tick turns into a token-bearing browser URL —
    move after the second, never the first."""
    from hadash_agent.discovery import load_adopted

    agent, server, _clock = build(tmp_path, sysfs)
    agent.config.discovery_secret = "shared"
    monkeypatch.setattr(
        "hadash_agent.service.discover_server",
        lambda *, current_url, secret: "http://192.0.2.200:8080",
    )

    # The candidate does not know this panel: fetch_config fails.
    server.unreachable_streak = 5
    server.config = None
    with caplog.at_level("WARNING"):
        agent.tick()
    assert server.base_url == "https://homeframe.lan"
    assert agent.config.server_url == "https://homeframe.lan"
    assert load_adopted(tmp_path) is None
    assert "server_candidate_not_adopted" in caplog.text
    assert "server_adopted" not in caplog.text

    # A candidate that authenticates the panel is adopted, and both move.
    server.unreachable_streak = 5
    server.config = KITCHEN_CONFIG
    agent.tick()
    assert server.base_url == "http://192.0.2.200:8080"
    assert agent.config.server_url == "http://192.0.2.200:8080"
    assert load_adopted(tmp_path) == "http://192.0.2.200:8080"


def test_no_secret_means_no_discovery(tmp_path, sysfs, monkeypatch) -> None:
    """Fail closed, at the service level: the real discover_server with no
    secret never browses, however long the streak."""
    import hadash_agent.discovery as discovery_module

    agent, server, _clock = build(tmp_path, sysfs)
    assert agent.config.discovery_secret is None
    server.unreachable_streak = 9

    def boom(_t):
        raise AssertionError("browsed the network with no secret")

    monkeypatch.setattr(discovery_module, "_browse", boom)
    monkeypatch.setattr(discovery_module, "_healthy", lambda url, _t: False)
    agent.tick()
    assert server.base_url == "https://homeframe.lan"
    assert agent.config.server_url == "https://homeframe.lan"


def test_a_rejection_from_an_adopted_host_reverts_to_the_toml_address(
    tmp_path, sysfs, caplog
) -> None:
    """An adopted host that answers 401 is not our server. Home is the toml
    address, and the cache that would re-adopt the rogue at the next boot
    is cleared with it."""
    from hadash_agent.discovery import load_adopted, save_adopted

    agent, server, _clock = build(tmp_path, sysfs)
    save_adopted(tmp_path, "http://192.0.2.50:8080")
    server.base_url = "http://192.0.2.50:8080"
    agent.config.server_url = "http://192.0.2.50:8080"
    server.rejected_by_adopted = True

    with caplog.at_level("WARNING"):
        agent.tick()

    assert server.base_url == "https://homeframe.lan"
    assert agent.config.server_url == "https://homeframe.lan"
    assert load_adopted(tmp_path) is None
    assert server.rejected_by_adopted is False
    assert "server_adoption_reverted" in caplog.text


def test_a_short_blip_does_not_browse_the_network(
    tmp_path, sysfs, monkeypatch
) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    server.unreachable_streak = 4

    def boom(**_k):
        raise AssertionError("discovery ran below the threshold")

    monkeypatch.setattr("hadash_agent.service.discover_server", boom)
    agent.tick()
    assert server.base_url == "https://homeframe.lan"


def test_finding_nothing_changes_nothing(tmp_path, sysfs, monkeypatch) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    server.unreachable_streak = 9
    monkeypatch.setattr(
        "hadash_agent.service.discover_server", lambda *, current_url, secret: None
    )
    agent.tick()
    assert server.base_url == "https://homeframe.lan"
    assert agent.config.server_url == "https://homeframe.lan"


# --- served tuning: poll and log level are policy, not hardware (#105) -------


@pytest.fixture
def _root_level_restored():
    """set_level moves the root logger — global state the other tests inherit."""
    import logging as stdlib_logging

    before = stdlib_logging.getLogger().level
    yield
    stdlib_logging.getLogger().setLevel(before)


def test_served_poll_and_log_level_win_over_the_file(
    tmp_path, sysfs, _root_level_restored
) -> None:
    """The file says 30/INFO on every panel; the server says otherwise once,
    centrally. That is the whole point of ENDPOINT-CONTRACT.md."""
    import logging as stdlib_logging

    served = {**KITCHEN_CONFIG, "tuning": {"poll_seconds": 60, "log_level": "debug"}}
    agent, _server, _clock = build(tmp_path, sysfs, server_config=served)
    agent.sync()
    assert agent.poll_seconds == 60
    assert stdlib_logging.getLogger().level == stdlib_logging.DEBUG


def test_a_reply_without_tuning_resets_nothing(tmp_path, sysfs) -> None:
    """Heartbeat replies carry no tuning block. 'Not mentioned' must mean
    'unchanged', not 'back to the file' — otherwise every report undoes sync."""
    served = {**KITCHEN_CONFIG, "tuning": {"poll_seconds": 60}}
    agent, server, _clock = build(tmp_path, sysfs, server_config=served)
    agent.sync()
    assert agent.poll_seconds == 60
    server.reply = {
        "kiosk_path": "/dashboards/kitchen",
        "screen": KITCHEN_CONFIG["screen"],
    }
    agent.report()
    assert agent.poll_seconds == 60


def test_junk_tuning_is_ignored(tmp_path, sysfs, _root_level_restored) -> None:
    """A poll of zero would spin the loop; a non-string level would crash
    set_level. Neither is worth trusting from any payload."""
    served = {**KITCHEN_CONFIG, "tuning": {"poll_seconds": 0, "log_level": 7}}
    agent, _server, _clock = build(tmp_path, sysfs, server_config=served)
    agent.sync()
    assert agent.poll_seconds == 30


def test_the_report_carries_power_ok(tmp_path, sysfs) -> None:
    """The server hears whether software can actually power the display —
    same contract as touch_ok and cdp_ok (#137)."""
    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    assert "power_ok" in server.reports[0]


def test_the_report_says_a_backlight_that_did_not_answer(tmp_path, sysfs) -> None:
    """#189: a backlight left alone because a write once timed out is said in
    every report, so the admin can tell the person (and that the screen wants
    its power cut once)."""
    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    assert server.reports[-1]["backlight_unanswered"] is False
    agent.backlight = BacklightController(None, leave_lit=True)
    agent.report()
    assert server.reports[-1]["backlight_unanswered"] is True


def test_the_report_says_whether_the_monitor_is_dimmed_over_its_cable(tmp_path, sysfs) -> None:
    """#59: `ddc` is the monitor's word, and `mechanism` is `ddc` while its
    brightness goes over the cable, so the server stops drawing the dim."""

    class Monitor:
        usable = True
        status = "ok"

        def request(self, _percent: int) -> bool:
            return True

        def close(self) -> None:
            pass

    agent, server, _clock = build(tmp_path, sysfs)
    agent.report()
    assert server.reports[-1]["ddc"] is None
    agent.backlight = BacklightController(None, ddc=Monitor())
    agent.report()
    assert server.reports[-1]["ddc"] == "ok"
    assert server.reports[-1]["mechanism"] == "ddc"
    assert server.reports[-1]["ddc_monitors"] is None


def test_monitor_standby_reaches_the_monitors_only_when_the_policy_says_so(
    tmp_path, sysfs
) -> None:
    """#246: a monitor's power over its cable is opt-in. Each monitor is in
    the report."""
    said: list[bool] = []

    class Monitors:
        usable = True
        status = "ok"
        monitors = ({"bus": 3, "connector": "HDMI-A-1", "name": "ACM Wall", "status": "ok",
                     "power": "ok"},)

        def request(self, _percent: int, ramp_ms: int = 0) -> bool:
            return True

        def power(self, _on: bool) -> bool:
            return True

        def set_power_enabled(self, enabled: bool) -> None:
            said.append(enabled)

        def close(self) -> None:
            pass

    agent, server, _clock = build(tmp_path, sysfs)
    agent.backlight = BacklightController(None, ddc=Monitors())
    server.config = {**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"]}}
    agent.sync()
    assert said == [] or said[-1] is False
    server.config = {**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"], "ddc_power": True}}
    agent.sync()
    assert said[-1] is True
    agent.report()
    assert server.reports[-1]["ddc_monitors"][0]["bus"] == 3
    server.config = {**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"], "ddc_power": "yes"}}
    agent.sync()
    assert said[-1] is False  # anything but true is off


def _own_backlight(tmp_path, sysfs, monkeypatch, screen: dict | None = None):
    """An agent that opens its backlight itself (the fixture's sysfs), as on
    a Pi, and a server that serves `screen` on top of the kitchen's."""
    device = make_backlight_sysfs(sysfs)
    monkeypatch.setattr("hadash_agent.service.discover", lambda: discover(sysfs))
    served = {**KITCHEN_CONFIG, "screen": {**KITCHEN_CONFIG["screen"], **(screen or {})}}
    config = AgentConfig(server_url="https://homeframe.lan", device_token="tok",
                         cache_dir=tmp_path, touch_devices=["/dev/null"])
    clock = Clock("2026-07-26 12:00:00")
    server = FakeServer(served)
    agent = ScreenAgent(config, server=server, kiosk=FakeKiosk(),
                        clock=clock.wall, monotonic=clock.monotonic)
    return agent, server, device


def test_leave_the_backlight_alone_takes_effect_without_a_restart(
    tmp_path, sysfs, monkeypatch
) -> None:
    """#189: the admin's setting arrives in the screen block. The backlight is
    let go of at once (lit first, if it was off), nothing writes to it after,
    and the report says which setting the agent works from."""
    agent, server, device = _own_backlight(tmp_path, sysfs, monkeypatch)
    try:
        agent.sync()
        agent.report()
        assert server.reports[-1]["backlight_mode"] == "auto"
        assert server.reports[-1]["mechanism"] == "bl_power"
        agent.on_directive({"type": "screen_power", "on": False})
        assert (device / "bl_power").read_text().strip() == "4"

        server.reply = {"ok": True, "screen": {**KITCHEN_CONFIG["screen"], "backlight": "leave"}}
        agent.report()
        assert (device / "bl_power").read_text().strip() == "0", "lit before it is let go of"
        assert agent.backlight.mechanism.value == "none"
        (device / "bl_power").write_text("0 untouched\n")
        agent.tick()
        agent.on_directive({"type": "screen_power", "on": False})
        agent.on_directive({"type": "screen_power", "on": True})
        agent.report()
        assert (device / "bl_power").read_text() == "0 untouched\n"
        said = server.reports[-1]
        assert said["backlight_mode"] == "leave" and said["mechanism"] == "none"
        # The admin chose it: it is not "a backlight that did not answer".
        assert said["backlight_unanswered"] is False
    finally:
        agent.backlight.close()

    # The next start reads the kept setting before it has heard the server.
    later, _server, _device = _own_backlight(tmp_path, sysfs, monkeypatch)
    assert later.backlight.mechanism.value == "none"
    (device / "bl_power").write_text("4\n")
    later.tick()
    assert (device / "bl_power").read_text() == "4\n"


def test_control_it_opens_a_backlight_that_was_left_alone(tmp_path, sysfs, monkeypatch) -> None:
    device = make_backlight_sysfs(sysfs)
    memory = tmp_path / backlight_module.UNANSWERED_FILE
    backlight_module.remember_unanswered(memory, device.name)
    agent, server, device = _own_backlight(tmp_path, sysfs, monkeypatch, {"backlight": "control"})
    try:
        assert agent.backlight.mechanism.value == "none"
        agent.report()
        assert server.reports[-1]["backlight_unanswered"] is True
        agent.sync()
        assert agent.backlight.mechanism.value == "bl_power"
        assert not memory.exists()
        agent.report()
        assert server.reports[-1]["backlight_unanswered"] is False
        assert server.reports[-1]["backlight_mode"] == "control"
        agent.on_directive({"type": "screen_power", "on": False})
        assert (device / "bl_power").read_text().strip() == "4"
    finally:
        agent.backlight.close()


def test_a_server_that_does_not_say_keeps_the_setting(tmp_path, sysfs, monkeypatch) -> None:
    """An older server's screen block has no `backlight`: nothing changes,
    and nonsense is not a setting."""
    backlight_module.keep_mode(tmp_path, "leave")
    agent, server, _device = _own_backlight(tmp_path, sysfs, monkeypatch)
    agent.sync()
    assert agent.backlight.mechanism.value == "none"
    server.reply = {"ok": True, "screen": {**KITCHEN_CONFIG["screen"], "backlight": "bright"}}
    agent.report()
    assert agent.backlight.mechanism.value == "none"
    assert backlight_module.kept_mode(tmp_path) == "leave"


def test_the_served_recovery_decision_reaches_the_kiosk(tmp_path, sysfs) -> None:
    """#130: how to restart the browser is served, not read from a file on
    each machine. Absent from a reply = unchanged."""
    served = {**KITCHEN_CONFIG,
              "kiosk": {"service": "hadash-kiosk.service",
                        "user_service": False, "restart": "unit"}}
    agent, server, _clock = build(tmp_path, sysfs, server_config=served)
    agent.sync()
    assert agent.kiosk.topology == {
        "service": "hadash-kiosk.service", "user_service": False,
        "restart": "unit",
    }

    server.reply = {"kiosk_path": "/dashboards/kitchen",
                    "screen": KITCHEN_CONFIG["screen"]}
    agent.report()
    assert agent.kiosk.topology["service"] == "hadash-kiosk.service"


# --- the glass check acting on the served target -----------------------------


def test_a_diverged_glass_earns_one_reload_per_episode(tmp_path, sysfs) -> None:
    """Two consecutive misses, one reload, and silence until the face changes.

    The desk's night-face-at-noon needed exactly this: the ambient transition
    was queued to a page that never applied it, and the agent — the one party
    that can both see the divergence and end it — watched all day. Once per
    episode mirrors the server's own resend rule, so a page that genuinely
    cannot comply is not hammered every thirty seconds.
    """
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"screen_target": "ambient"}
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "night",
    }

    agent.report()
    assert agent.kiosk.reloaded == 0  # one miss could be a transition in flight

    agent.report()
    assert agent.kiosk.reloaded == 1

    agent.report()
    assert agent.kiosk.reloaded == 1  # the episode already spent its reload

    # The page lands on the target: the episode ends...
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "ambient",
    }
    agent.report()
    # ...and a fresh divergence earns a fresh reload.
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "night",
    }
    agent.report()
    agent.report()
    assert agent.kiosk.reloaded == 2


def test_the_glass_matcher_speaks_both_dialects(tmp_path, sysfs) -> None:
    # `awake` leaves the page on the dashboard, which the runtime calls "off"
    # (its screensaver is off) — and an "off" target means the black face.
    # String equality here would spend reloads on pages that are fine.
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"screen_target": "awake"}
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "off",
    }
    agent.report()
    agent.report()
    assert agent.kiosk.reloaded == 0

    server.reply = {"screen_target": "off"}
    agent.kiosk.last_probe = {
        "available": True, "painting": True, "screensaver": "black",
    }
    agent.report()
    agent.report()
    assert agent.kiosk.reloaded == 0


def test_an_unprobeable_glass_never_spends_the_reload(tmp_path, sysfs) -> None:
    # No verdict is not divergence: reloading a page that may be fine on
    # missing evidence is how a healthy wall ends up flickering.
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"screen_target": "ambient"}
    agent.report()
    agent.report()
    assert agent.kiosk.reloaded == 0


# --- one scheduler: the server's, while it answers ----------------------------


def test_with_the_server_answering_its_target_is_the_agents(tmp_path, sysfs) -> None:
    """Two schedulers disagreed at every edge; the server's now decides."""
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={**KITCHEN_CONFIG, "screen_target": "off"},
    )
    agent.sync()
    assert agent.desired_state() == "off", "noon by the local schedule, off by the server's"


def test_offline_the_local_schedule_decides_again(tmp_path, sysfs) -> None:
    agent, server, _clock = build(
        tmp_path, sysfs, server_config={**KITCHEN_CONFIG, "screen_target": "off"},
    )
    agent.sync()
    server.unreachable_streak = 2
    assert agent.desired_state() == "awake"


def test_a_touch_still_wins_until_the_server_catches_up(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={**KITCHEN_CONFIG, "screen_target": "off"},
    )
    agent.sync()
    agent.on_touch()
    assert agent.desired_state() == "awake"


# --- the admin's remote view ---------------------------------------------------


def test_a_screenshot_directive_uploads_what_the_glass_shows(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "screenshot"})
    assert server.screenshots == [b"\xff\xd8jpeg"]


def test_a_remote_tap_reaches_the_page_and_a_bad_one_is_refused(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "remote_tap", "x": 100, "y": 200.5})
    agent.on_directive({"type": "remote_tap", "x": "left"})
    assert agent.kiosk.taps == [(100.0, 200.5)]


def test_a_screen_change_is_reported_without_waiting_for_the_poll(tmp_path, sysfs) -> None:
    """HA's screen switch read "on" for up to 30 s after the glass went dark:
    the state reached the server only on the next poll_seconds report. A screen
    directive now wakes the loop, and a state that differs from the last one
    reported counts as something to say."""
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.report()
    before = agent._last_reported_state
    agent._kick.clear()
    agent.on_directive({"type": "screen_power", "on": False})
    assert agent._kick.is_set(), "the loop is woken, not left to its 10 s wait"
    assert agent._reported_state() != before, "and the change reads as news"
    agent.report()
    assert server.reports[-1]["screen_state"] == agent._last_reported_state != before


def test_a_blank_browser_is_sent_home_before_the_watchdog_judges_it(tmp_path, sysfs) -> None:
    """A booted kiosk sits on about:blank, which never paints, so the watchdog
    never calls it alive. Homing used to wait for "alive": the desk sat blank
    while the watchdog restarted and rebooted it every ten minutes (2026-11-02).
    It is homed first, given time to load, and not re-homed every tick."""
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.sync()
    judged = []
    agent.kiosk.current_url = lambda: ""
    agent.kiosk.check = lambda **_k: judged.append(len(agent.kiosk.navigated)) or "waiting"
    agent.tick()
    assert len(agent.kiosk.navigated) == 1 and "/dashboards/kitchen" in agent.kiosk.navigated[0]
    assert judged == [1], "sent home before the watchdog ran"
    assert agent.kiosk.given_time == 1
    agent.tick()
    assert len(agent.kiosk.navigated) == 1, "a page still loading is not replaced"


def test_new_flags_from_a_heartbeat_wait_for_the_screen_to_rest(tmp_path, sysfs) -> None:
    """Flags now ride every report reply. A kiosk restart is a reboot on this
    fleet, so new flags are written at once and the restart waits for a
    screensaver face rather than blacking out a wall somebody is using."""
    agent, _server, _clock = build(tmp_path, sysfs)
    env = tmp_path / "kiosk.env"
    env.write_text('HADASH_KIOSK_FLAGS="--kiosk"\n')
    agent.config.kiosk_env = env
    agent.sync()                                     # boot: the first sync may restart
    agent.kiosk.restarts = 0
    agent._applied = "awake"
    agent._apply_server_config({"tuning": {"browser_flags": ["--kiosk", "--disable-renderer-accessibility"]}})
    assert "--disable-renderer-accessibility" in env.read_text()
    assert agent.kiosk.restarts == 0, "not while the wall is in use"
    agent.tick()
    assert agent.kiosk.restarts == 0
    agent._applied = "ambient"
    agent.tick()
    assert agent.kiosk.restarts == 1, "restarted once the screen rested"
    agent.tick()
    assert agent.kiosk.restarts == 1


# --- a pairing revoked in the admin --------------------------------------------


def _paired(tmp_path, sysfs):
    from hadash_agent.adopt import PAIRED_FILE, save_paired

    agent, server, _clock = build(tmp_path, sysfs)
    agent.config.pairing = True
    save_paired(tmp_path, {"device_token": "tok", "panel_id": "kitchen"})
    return agent, server, tmp_path / PAIRED_FILE


def test_a_pair_mode_screen_whose_key_keeps_being_refused_shows_a_code_again(tmp_path, sysfs) -> None:
    agent, server, paired = _paired(tmp_path, sysfs)
    server.rejected_streak = 4
    agent.report()
    assert paired.exists(), "a few refusals could be a server restoring a backup"
    server.rejected_streak = 5
    agent.report()
    assert not paired.exists()
    assert agent._stop.is_set(), "the agent restarts into showing a code"


def test_a_screen_with_its_key_in_the_config_file_is_left_alone(tmp_path, sysfs) -> None:
    agent, server, paired = _paired(tmp_path, sysfs)
    agent.config.pairing = False
    server.rejected_streak = 50
    agent.report()
    assert paired.exists() and not agent._stop.is_set()


# --- rotation (display.py) ----------------------------------------------------


class FakeRotation:
    def __init__(self):
        self.sets: list[str | None] = []
        self.checks: list[bool] = []

    def set(self, transform):
        self.sets.append(transform)
        return "turned"

    def check(self, *, force=False):
        self.checks.append(force)
        return "as-asked"

    def report(self):
        return {"display_transform": "90", "rotate_ok": True, "rotate_why_not": None,
                "touch_follows": None}


def test_the_screens_rotation_comes_with_the_config_and_is_reported(tmp_path, sysfs) -> None:
    agent, server, _clock = build(
        tmp_path, sysfs, server_config={**KITCHEN_CONFIG, "rotation": "flipped-90"}
    )
    agent.rotation = rotation = FakeRotation()
    agent.sync()
    assert rotation.sets == ["flipped-90"]
    agent.report()
    assert server.reports[-1]["display_transform"] == "90"
    assert server.reports[-1]["rotate_ok"] is True


def test_a_server_that_says_nothing_of_rotation_changes_nothing(tmp_path, sysfs) -> None:
    """An older server, and every reply without the key: absent is unchanged,
    never "back to normal"."""
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.rotation = rotation = FakeRotation()
    agent.sync()
    assert rotation.sets == []


def test_the_rotation_directive_turns_it_now(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.rotation = rotation = FakeRotation()
    agent.on_directive({"type": "rotation", "transform": "180"})
    assert rotation.sets == ["180"]


def test_waking_from_off_reads_the_rotation_back_at_once(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={"panel": {"id": "bedroom"}, "screen": BEDROOM_SCREEN},
        at="2026-07-26 23:30:00",
    )
    agent.rotation = rotation = FakeRotation()
    agent.sync()
    agent.tick()  # night: off
    assert rotation.checks == [False]
    agent.on_directive({"type": "screen_power", "on": True})
    agent.tick()
    assert rotation.checks[-1] is True
    agent.tick()
    assert rotation.checks[-1] is False


# --- restarts and the offline page (#134) -----------------------------------


def test_the_report_carries_the_restart_totals(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    agent.restarts._wifi_counter = None  # the host's own file is not this test's
    agent.restarts.note("kiosk", "the page stopped answering for 95 s")
    agent.report()
    sent = server.reports[-1]
    assert sent["restarts"] == {"kiosk": 1}
    assert sent["last_restart"]["kind"] == "kiosk"
    assert sent["last_restart"]["reason"] == "the page stopped answering for 95 s"
    assert isinstance(sent["last_restart"]["at"], int)


def test_a_run_that_stops_cleanly_is_not_an_agent_restart(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.restarts._boot = lambda: "boot-1"
    agent.sync = lambda: True
    agent.start_touch_watchers = lambda: 0
    real_tick = agent.tick

    def tick_once():
        real_tick()
        agent._stop.set()

    agent.tick = tick_once
    agent.run()
    assert not (tmp_path / "agent-running").exists()
    # A run that never got to stop leaves its marker; the next start in the
    # same boot counts it.
    (tmp_path / "agent-running").write_text("boot-1")
    again, _server, _clock = build(tmp_path, sysfs)
    again.restarts._boot = lambda: "boot-1"
    again.sync = lambda: True
    again.start_touch_watchers = lambda: 0
    again.tick = lambda: again._stop.set()
    again.run()
    assert again.restarts.counts.get("agent") == 1


def test_the_alarms_block_reaches_the_offline_page(tmp_path, sysfs) -> None:
    alarms = {"revision": 3, "upcoming": [{"id": "a", "at": 1_800_000_000_000,
                                           "label": "Wake"}], "ringing": []}
    agent, _server, _clock = build(
        tmp_path, sysfs, server_config={**KITCHEN_CONFIG, "alarms": alarms}
    )
    agent.sync()
    text = (tmp_path / "offline" / "offline-data.js").read_text()
    assert '"label": "Wake"' in text
    assert '"boardUrl": "https://homeframe.lan/dashboards/kitchen?token=tok"' in text
    assert (tmp_path / "offline" / "index.html").exists()


def test_a_server_down_at_boot_puts_the_offline_page_up(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    shown = []

    class Kiosk(type(agent.kiosk)):
        def current_url(self):
            return "about:blank"

        def show_local(self):
            shown.append(True)
            return True

    agent.kiosk = Kiosk()
    server.unreachable_streak = 1
    agent.tick()
    assert shown == [True]
    assert agent.kiosk.navigated == []


# --- running, but can it be seen (onscreen.py, #189) --------------------------


def test_the_report_says_when_the_kiosk_cannot_be_on_the_screen(tmp_path, sysfs) -> None:
    """A desktop session has the display: the browser answers, every other
    field is green, and the report carries the reason."""
    from hadash_agent.onscreen import Watch

    root = tmp_path / "pi"
    sessions = root / "run/systemd/sessions"
    sessions.mkdir(parents=True)
    (root / "run/seatd.sock").write_text("")
    (sessions / "2").write_text(
        "UID=1000\nUSER=sam\nSTATE=active\nSEAT=seat0\nTYPE=wayland\nCLASS=user\n"
    )
    agent, server, clock = build(tmp_path, sysfs)
    agent.onscreen = Watch(root=root, monotonic=clock.monotonic, uid=999, kiosk=True)
    agent.sync()
    agent.report()
    assert server.reports[-1]["screen_shown"] is True, "seen once is not said yet"
    clock.advance(31)
    agent.report()
    assert server.reports[-1]["screen_shown"] is False
    assert server.reports[-1]["screen_why_not"] == "desktop-session:user"
    # The desktop is gone (replaced, restarted): the report says so.
    (sessions / "2").unlink()
    clock.advance(31)
    agent.report()
    assert server.reports[-1]["screen_shown"] is True
    assert server.reports[-1]["screen_why_not"] is None


def test_nothing_is_said_about_the_screen_while_the_browser_is_down(tmp_path, sysfs) -> None:
    agent, server, _clock = build(tmp_path, sysfs)
    agent.kiosk.alive = False
    agent.sync()
    agent.report()
    assert "screen_shown" not in server.reports[-1]


# --- #189: straight to the board after adoption; a backlight that hangs --------


def test_a_just_adopted_screen_leaves_its_code_for_its_board_in_the_first_tick(
    tmp_path, sysfs
) -> None:
    """The code's page is on the server, so the homing check called it home:
    the admin said "paired" and the Pi kept its code up. The first tick after
    the adoption opens the board over DevTools; the kiosk is not restarted."""
    agent, _server, _clock = build(tmp_path, sysfs)
    agent.kiosk.current_url = lambda: "https://homeframe.lan/agent/code#AB12-CD34"
    agent.sync()
    agent.tick()
    assert agent.kiosk.navigated == ["https://homeframe.lan/dashboards/kitchen?token=tok"]
    assert getattr(agent.kiosk, "restarts", 0) == 0
    agent.backlight.close()


def test_a_backlight_write_that_hangs_does_not_stall_the_tick_or_the_report(
    tmp_path, sysfs
) -> None:
    """Every write to one display's brightness blocked for 35-40 s (#189), on
    the thread that reports, homes the browser and pets the watchdog. The
    tick and the report go on while the write is still in the driver."""
    import threading

    # Off as the agent starts, so its first "on" has something to write.
    (make_backlight_sysfs(sysfs) / "bl_power").write_text("4\n")
    release = threading.Event()

    def stuck(path, text):
        if path.name == "brightness":
            release.wait(30)
            raise TimeoutError(110, "Connection timed out")
        path.write_text(text)

    clock = Clock()
    config = AgentConfig(
        server_url="https://homeframe.lan", device_token="tok", cache_dir=tmp_path,
        touch_devices=["/dev/null"],
    )
    server = FakeServer(KITCHEN_CONFIG)
    agent = ScreenAgent(
        config, server=server, kiosk=FakeKiosk(), clock=clock.wall, monotonic=clock.monotonic,
        backlight=BacklightController(
            discover(sysfs), sysfs_write=stuck, write_deadline=0.05, retry_delays=(0.01,)
        ),
    )
    try:
        agent.sync()
        done = threading.Event()

        def work():
            agent.tick()
            agent.report()
            done.set()

        threading.Thread(target=work, daemon=True).start()
        assert done.wait(10), "the tick must not wait for the backlight's driver"
        assert server.reports and server.reports[-1]["screen_state"] == "on"
        assert agent.kiosk.navigated, "the browser was still sent to its board"
        # The display keeps refusing: said in the report, and the screen is
        # no longer switched off through it.
        release.set()
        import time

        end = time.monotonic() + 5
        while not agent.backlight.unreliable and time.monotonic() < end:
            time.sleep(0.01)
        agent.report()
        assert server.reports[-1]["power_ok"] is False
        assert server.reports[-1]["mechanism"] == "bl_power"
        # Meant to be on, and no write has gone through: sysfs would read
        # "on", and the report does not vouch for the screen.
        assert server.reports[-1]["screen_shown"] is False
        assert server.reports[-1]["screen_why_not"] == "backlight-write-failed"
        agent.on_directive({"type": "screen_power", "on": False})
        assert agent.backlight.is_on is True
    finally:
        release.set()
        agent.backlight.close()


def test_a_crash_looping_kiosk_is_reported_with_how_it_dies(tmp_path, sysfs) -> None:
    """No browser answers, so nothing vouched for the screen and nothing said
    why (#189). The report now carries the kiosk's crash loop and its signal."""
    agent, server, _clock = build(tmp_path, sysfs)
    agent.kiosk.alive = False
    agent.report()
    assert "screen_shown" not in server.reports[-1], "a missing browser alone says nothing"
    agent.kiosk.crash_loop = lambda: "kiosk-crashing:SIGSEGV"
    agent.report()
    assert server.reports[-1]["screen_shown"] is False
    assert server.reports[-1]["screen_why_not"] == "kiosk-crashing:SIGSEGV"
    agent.backlight.close()


def test_labwc_crashing_at_every_start_puts_the_kiosk_under_cage(
    tmp_path, sysfs, monkeypatch
) -> None:
    """The reports that find the crash loop are what count it (compositor.py)."""
    from hadash_agent import compositor

    dropin = tmp_path / "20-hadash-kiosk-labwc.conf"
    dropin.write_text(f"ExecStart=/bin/sh -c 'f=.../{compositor.MARKER}'\n")
    monkeypatch.setattr(compositor, "LABWC_DROPIN", dropin)
    agent, server, _clock = build(tmp_path, sysfs)
    agent.compositor = compositor.Fallback(tmp_path, dropin=dropin, labwc=tmp_path / "labwc")
    agent.kiosk.alive = False
    agent.kiosk.crash_loop = lambda: "kiosk-crashing:SIGSEGV"
    agent.kiosk.unit_exit = lambda: "killed by SIGSEGV"
    for _ in range(compositor.LOOKS):
        assert agent.compositor.active() is None
        agent.report()
    assert agent.compositor.active()["compositor"] == "cage"
    assert server.reports[-1]["screen_why_not"] == "kiosk-crashing:SIGSEGV"
    assert "under labwc, so it now runs under cage" in agent._kiosk_unit_exit()
    agent.backlight.close()
