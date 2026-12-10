"""The house's time zone on a screen (housezone.py): the agent's own clock,
the browser's, and a request to root for the system's. A screen from an image
starts in UTC; the server says where the house is."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hadash_agent.housezone import (
    ZONE_EXPRESSION,
    ZONEINFO,
    HouseZone,
    page_on_zone,
    read_env_zone,
    system_zone,
    valid_zone,
)
from tests.test_service import build


@pytest.fixture
def zoneinfo(tmp_path: Path) -> Path:
    root = tmp_path / "zoneinfo"
    (root / "America").mkdir(parents=True)
    (root / "America" / "Los_Angeles").write_bytes(b"TZif")
    (root / "America" / "Chicago").write_bytes(b"TZif")
    (root / "UTC").write_bytes(b"TZif")
    return root


class Rig:
    def __init__(self, tmp_path: Path, zoneinfo: Path, *, system: str | None = "UTC", env: str | None = "URL=x\n"):
        self.env = tmp_path / "kiosk.env"
        if env is not None:
            self.env.write_text(env)
        self.request = tmp_path / "run" / "timezone-request"
        self.request.parent.mkdir()
        self.restarts = 0
        self.process: list[str] = []
        self.system = system
        self.zone = HouseZone(
            env_path=self.env, restart=self._restart, request=self.request, zoneinfo=zoneinfo,
            current=lambda: self.system, set_process=self.process.append,
        )

    def _restart(self) -> bool:
        self.restarts += 1
        return True

    def asked(self) -> dict | None:
        return json.loads(self.request.read_text()) if self.request.exists() else None


def test_a_screen_in_utc_takes_the_houses_zone_everywhere(tmp_path, zoneinfo) -> None:
    rig = Rig(tmp_path, zoneinfo, env='HADASH_PANEL_URL=http://192.0.2.20:8080/panel\nHADASH_KIOSK_FLAGS="--a --b"\n')
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert rig.process == ["America/Los_Angeles"]
    assert rig.env.read_text() == (
        'HADASH_PANEL_URL=http://192.0.2.20:8080/panel\nHADASH_KIOSK_FLAGS="--a --b"\nTZ=America/Los_Angeles\n'
    )
    assert rig.restarts == 1, "the browser reads its zone when it starts"
    assert rig.asked() == {"zone": "America/Los_Angeles"}


def test_the_same_zone_again_changes_nothing(tmp_path, zoneinfo) -> None:
    rig = Rig(tmp_path, zoneinfo)
    rig.zone.apply("America/Los_Angeles")
    rig.request.unlink()  # root took it
    rig.system = "America/Los_Angeles"
    before = rig.env.read_text()
    for _ in range(20):
        assert rig.zone.apply("America/Los_Angeles") == "unchanged"
    assert rig.restarts == 1 and rig.process == ["America/Los_Angeles"]
    assert rig.env.read_text() == before and not rig.request.exists()


def test_a_screen_already_right_is_not_restarted_or_asked(tmp_path, zoneinfo) -> None:
    rig = Rig(tmp_path, zoneinfo, system="America/Los_Angeles", env="TZ=America/Los_Angeles\n")
    assert rig.zone.apply("America/Los_Angeles") == "unchanged"
    assert rig.restarts == 0 and rig.asked() is None


def test_the_house_moving_is_followed(tmp_path, zoneinfo) -> None:
    rig = Rig(tmp_path, zoneinfo)
    rig.zone.apply("America/Los_Angeles")
    rig.system = "America/Los_Angeles"
    assert rig.zone.apply("America/Chicago") == "applied"
    assert rig.process == ["America/Los_Angeles", "America/Chicago"]
    assert read_env_zone(rig.env) == "America/Chicago"
    assert rig.env.read_text().count("TZ=") == 1
    assert rig.restarts == 2 and rig.asked() == {"zone": "America/Chicago"}


@pytest.mark.parametrize("zone", [
    "Mars/Olympus", "../../etc/passwd", "America/Los_Angeles\nHADASH_PANEL_URL=http://evil.example",
    'UTC" --no-sandbox', "America/../UTC", "", None, 7, "A" * 300,
])
def test_a_name_that_is_not_a_zone_here_changes_nothing(tmp_path, zoneinfo, zone) -> None:
    rig = Rig(tmp_path, zoneinfo)
    before = rig.env.read_text()
    assert rig.zone.apply(zone) == "invalid"
    assert rig.env.read_text() == before
    assert rig.process == [] and rig.restarts == 0 and rig.asked() is None


def test_no_env_file_and_no_root_helper_still_sets_this_process(tmp_path, zoneinfo) -> None:
    rig = Rig(tmp_path, zoneinfo, env=None)
    rig.request.parent.rmdir()
    assert rig.zone.apply("America/Los_Angeles") == "unchanged"
    assert rig.process == ["America/Los_Angeles"]
    assert not rig.env.exists() and rig.restarts == 0


def test_valid_zone_and_the_systems_zone(tmp_path, zoneinfo) -> None:
    assert valid_zone("America/Los_Angeles", zoneinfo) and valid_zone("UTC", zoneinfo)
    assert not valid_zone("America", zoneinfo)  # a directory
    link = tmp_path / "localtime"
    link.symlink_to(zoneinfo / "America" / "Chicago")
    assert system_zone(link, zoneinfo) == "America/Chicago"
    assert system_zone(tmp_path / "kiosk.env", zoneinfo) is None


# --- the agent --------------------------------------------------------------------


class SpyZone:
    def __init__(self):
        self.seen: list[object] = []

    def apply(self, zone):
        self.seen.append(zone)
        return "applied"


def test_the_agent_applies_the_zone_the_server_serves(tmp_path, sysfs) -> None:
    config = {"panel": {"id": "kitchen"}, "timezone": "America/Los_Angeles"}
    agent, _server, _clock = build(tmp_path, sysfs, server_config=config)
    agent.zone = spy = SpyZone()
    assert agent.sync()
    assert spy.seen == ["America/Los_Angeles"]
    # A reply without one (an older server, a house with no zone) is not "UTC".
    agent._apply_server_config({"screen": {}})
    agent._apply_server_config({"timezone": None})
    assert spy.seen == ["America/Los_Angeles"]
    agent._apply_server_config({"timezone": "America/Chicago"})
    assert spy.seen[-1] == "America/Chicago"


def test_a_zone_change_restarts_the_browser_at_once_only_at_the_agents_start(tmp_path, sysfs, zoneinfo) -> None:
    agent, _server, _clock = build(tmp_path, sysfs, server_config={"panel": {"id": "kitchen"}})
    env = tmp_path / "kiosk.env"
    env.write_text("HADASH_PANEL_URL=x\n")
    agent.zone = HouseZone(
        env_path=env, restart=agent._restart_for_flags, request=tmp_path / "none" / "request",
        zoneinfo=zoneinfo, current=lambda: "UTC", set_process=lambda _z: None,
    )
    agent._apply_server_config({"timezone": "America/Los_Angeles"})
    assert agent.kiosk.restarts == 1, "the agent has just started: now"
    assert agent.sync()
    agent.tick()  # the wall is lit and in use
    agent._apply_server_config({"timezone": "America/Chicago"})
    assert agent.kiosk.restarts == 1 and agent._flags_restart_pending, "waits for the screen to rest"
    assert read_env_zone(env) == "America/Chicago"


# --- the page is asked, not assumed (#231) ----------------------------------------
#
# On a mini PC from the setup stick, in a virtual PC: the browser follows the
# system's zone while it runs (no restart), keeps to a `TZ=` line once it was
# started with one, and nothing had ever looked at which of the two it showed.


class Glass(Rig):
    """A Rig with a page that can be asked, a root that may answer, and a
    browser that follows the system's zone unless it was started with a line."""

    def __init__(self, tmp_path, zoneinfo, *, root: bool = True, page: str | None = "UTC",
                 restart_ok: bool = True, **kwargs):
        super().__init__(tmp_path, zoneinfo, **kwargs)
        self.root, self.page, self.restart_ok = root, page, restart_ok
        self.pinned = bool(read_env_zone(self.env))
        self.now = 0.0
        self.slept = 0.0
        self.zone = HouseZone(
            env_path=self.env, restart=self._restart, request=self.request, zoneinfo=zoneinfo,
            current=lambda: self.system, set_process=self.process.append,
            on_zone=lambda zone: None if self.page is None else self.page == zone,
            sleep=self._sleep, clock=lambda: self.now,
        )

    def _sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.now += seconds
        # Root's unit takes the request about a second after it is left.
        if self.root and self.slept >= 1.0 and self.request.exists():
            self.system = json.loads(self.request.read_text())["zone"]
            self.request.unlink()
            if not self.pinned and self.page is not None:
                self.page = self.system

    def _restart(self) -> bool:
        self.restarts += 1
        if not self.restart_ok:
            return False
        # The browser starts again: on its line, else on the system's zone.
        line = read_env_zone(self.env)
        self.pinned = bool(line)
        self.page = line or self.system
        return True


def test_a_running_browser_follows_root_and_is_left_alone(tmp_path, zoneinfo) -> None:
    """A screen from the image, just adopted: root sets the system, the
    browser that is up follows it. No line, no restart."""
    rig = Glass(tmp_path, zoneinfo)
    before = rig.env.read_text()
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert rig.system == "America/Los_Angeles" and rig.page == "America/Los_Angeles"
    assert rig.restarts == 0
    assert rig.env.read_text() == before, "a browser with no line keeps following the system"
    assert rig.slept <= HouseZone.FOLLOW_SECONDS
    # The house moves: followed the same way.
    assert rig.zone.apply("America/Chicago") == "applied"
    assert rig.page == "America/Chicago" and rig.restarts == 0 and rig.env.read_text() == before
    for _ in range(5):
        assert rig.zone.apply("America/Chicago") == "unchanged"
    assert rig.restarts == 0


def test_a_screen_whose_root_cannot_be_asked_gets_the_line_and_one_restart(tmp_path, zoneinfo) -> None:
    """Updated over the air: the unit that sets the system arrives at the
    next boot. The page still says UTC after root's moment, so the line is
    written and the browser restarted, once."""
    rig = Glass(tmp_path, zoneinfo, root=False)
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert read_env_zone(rig.env) == "America/Los_Angeles"
    assert rig.restarts == 1 and rig.page == "America/Los_Angeles"
    assert rig.slept == pytest.approx(HouseZone.FOLLOW_SECONDS, abs=0.5), "root's moment, once"
    for _ in range(5):
        assert rig.zone.apply("America/Los_Angeles") == "unchanged"
    assert rig.restarts == 1 and rig.slept == pytest.approx(HouseZone.FOLLOW_SECONDS, abs=0.5)


def test_a_page_that_never_takes_the_zone_is_restarted_once_not_for_ever(tmp_path, zoneinfo) -> None:
    rig = Glass(tmp_path, zoneinfo, root=False)
    rig._restart = lambda: setattr(rig, "restarts", rig.restarts + 1) or True  # comes back on UTC
    rig.zone._restart = rig._restart
    rig.zone.apply("America/Los_Angeles")
    for _ in range(30):
        rig.now += 60
        rig.zone.apply("America/Los_Angeles")
    assert rig.restarts == 1 and rig.page == "UTC"


def test_a_restart_that_was_refused_is_asked_for_again_later(tmp_path, zoneinfo) -> None:
    """A screen under ten minutes old that has spent its one quick restart
    is refused the next one (kiosk.py): tried again after RETRY_SECONDS."""
    rig = Glass(tmp_path, zoneinfo, root=False, restart_ok=False)
    rig.zone.apply("America/Los_Angeles")
    assert rig.restarts == 1 and rig.page == "UTC"
    rig.now += 60
    rig.zone.apply("America/Los_Angeles")
    assert rig.restarts == 1, "not every report"
    rig.restart_ok = True
    rig.now += HouseZone.RETRY_SECONDS
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert rig.restarts == 2 and rig.page == "America/Los_Angeles"


def test_a_browser_started_with_another_zones_line_is_restarted(tmp_path, zoneinfo) -> None:
    """Started with a line, the browser no longer follows the system: the
    house moving needs the line and a restart."""
    rig = Glass(tmp_path, zoneinfo, system="America/Los_Angeles", page="America/Los_Angeles",
                env="URL=x\nTZ=America/Los_Angeles\n")
    assert rig.zone.apply("America/Los_Angeles") == "unchanged" and rig.restarts == 0
    assert rig.zone.apply("America/Chicago") == "applied"
    assert rig.system == "America/Chicago", "root still sets the system"
    assert read_env_zone(rig.env) == "America/Chicago" and rig.env.read_text().count("TZ=") == 1
    assert rig.restarts == 1 and rig.page == "America/Chicago"


def test_the_line_is_there_and_the_page_still_wrong_one_restart(tmp_path, zoneinfo) -> None:
    """The restart that waited for the screen to rest was lost (the agent
    restarted first): the line says the house's zone, the page does not."""
    rig = Glass(tmp_path, zoneinfo, system="America/Los_Angeles", page="UTC",
                env="URL=x\nTZ=America/Los_Angeles\n")
    rig.pinned = True
    before = rig.env.read_text()
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert rig.restarts == 1 and rig.page == "America/Los_Angeles" and rig.env.read_text() == before
    assert rig.asked() is None


def test_no_page_to_ask_and_the_system_right_writes_nothing(tmp_path, zoneinfo) -> None:
    """The browser is restarting for new flags in the same reply (a screen
    just adopted): it starts on the system's zone, which root has set."""
    rig = Glass(tmp_path, zoneinfo, page=None)
    before = rig.env.read_text()
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert rig.system == "America/Los_Angeles"
    assert rig.env.read_text() == before and rig.restarts == 0
    assert rig.slept < HouseZone.FOLLOW_SECONDS, "no waiting for a browser that is not up"


def test_no_page_to_ask_and_no_root_is_the_first_rule(tmp_path, zoneinfo) -> None:
    rig = Glass(tmp_path, zoneinfo, page=None, root=False)
    assert rig.zone.apply("America/Los_Angeles") == "applied"
    assert read_env_zone(rig.env) == "America/Los_Angeles" and rig.restarts == 1


def test_a_slow_page_cannot_stretch_roots_moment(tmp_path, zoneinfo) -> None:
    rig = Glass(tmp_path, zoneinfo, root=False)
    asked = []

    def slow(zone: str) -> bool:
        asked.append(zone)
        rig.now += 5.0  # each question takes five seconds to fail
        return False

    rig.zone._on_zone = slow
    rig.zone.apply("America/Los_Angeles")
    assert len(asked) <= 3


def _real(zone: str) -> bool:
    return (ZONEINFO / zone).is_file()


@pytest.mark.skipif(not (_real("America/Los_Angeles") and _real("America/Denver") and _real("Asia/Kolkata")),
                    reason="needs the system's time zone data")
def test_the_page_is_compared_by_its_clock_not_only_its_name() -> None:
    """A browser answers the canonical name: `America/Los_Angeles` for a
    house on `US/Pacific`. Told apart by name, that screen would restart its
    browser at every start."""
    pacific = {"zone": "America/Los_Angeles", "year": 2026, "jan": -480, "jul": -420}
    assert page_on_zone(pacific, "America/Los_Angeles") is True
    if _real("US/Pacific"):  # Debian keeps the old names in tzdata-legacy
        assert page_on_zone(pacific, "US/Pacific") is True
    assert page_on_zone(pacific, "America/Chicago") is False
    utc = {"zone": "UTC", "year": 2026, "jan": 0, "jul": 0}
    assert page_on_zone(utc, "America/Los_Angeles") is False
    if _real("Etc/UTC"):
        assert page_on_zone(utc, "Etc/UTC") is True
    assert page_on_zone({"zone": "Asia/Calcutta", "year": 2026, "jan": 330, "jul": 330}, "Asia/Kolkata") is True
    # In January alone Phoenix and Denver agree; July tells them apart.
    assert page_on_zone({"zone": "America/Phoenix", "year": 2026, "jan": -420, "jul": -420}, "America/Denver") is False


@pytest.mark.parametrize("said", [None, "UTC", [], {}, {"zone": "UTC"}, {"zone": "UTC", "year": "x", "jan": 0, "jul": 0},
                                  {"zone": 7, "year": 2026, "jan": None, "jul": 0}])
def test_an_answer_that_says_nothing_is_cannot_tell(said, zoneinfo) -> None:
    assert page_on_zone(said, "America/Los_Angeles", zoneinfo) is None


def test_a_zone_with_no_rules_here_is_cannot_tell_by_clock_but_right_by_name(zoneinfo) -> None:
    said = {"zone": "UTC", "year": 2026, "jan": 0, "jul": 0}
    assert page_on_zone(said, "America/Los_Angeles", zoneinfo) is None  # the fixture's file is no TZif
    assert page_on_zone({**said, "zone": "America/Los_Angeles"}, "America/Los_Angeles", zoneinfo) is True


def test_the_agent_asks_the_page_that_is_up(tmp_path, sysfs) -> None:
    agent, _server, _clock = build(tmp_path, sysfs)
    assert agent._page_on_zone("UTC") is None, "a kiosk that cannot be asked"
    asked = []
    agent.kiosk.ask_page = lambda expression: asked.append(expression) or {"zone": "Europe/Berlin", "year": 2026, "jan": 60, "jul": 120}
    assert agent._page_on_zone("Europe/Berlin") is True
    assert asked == [ZONE_EXPRESSION]
    agent.kiosk.ask_page = lambda _e: (_ for _ in ()).throw(OSError("gone"))
    assert agent._page_on_zone("Europe/Berlin") is None


def test_new_flags_and_a_new_zone_in_one_reply_are_one_restart(tmp_path, sysfs, zoneinfo) -> None:
    """A screen just adopted gets its tier's flags and the house's zone in
    the same config. Two restarts spent the young screen's one quick restart
    on the first and asked for a reboot with the second."""
    agent, _server, _clock = build(tmp_path, sysfs, server_config={"panel": {"id": "kitchen"}})
    env = tmp_path / "kiosk.env"
    env.write_text('HADASH_PANEL_URL=x\nHADASH_KIOSK_FLAGS="--kiosk"\n')
    agent.config.kiosk_env = env
    agent.zone = HouseZone(
        env_path=env, restart=agent._restart_for_flags, request=tmp_path / "none" / "request",
        zoneinfo=zoneinfo, current=lambda: "UTC", set_process=lambda _z: None,
    )
    agent._apply_server_config({
        "tuning": {"browser_flags": ["--kiosk", "--disable-renderer-accessibility"]},
        "timezone": "America/Los_Angeles",
    })
    assert "--disable-renderer-accessibility" in env.read_text()
    assert read_env_zone(env) == "America/Los_Angeles"
    assert agent.kiosk.restarts == 1
    # The next reply is its own: a change there is a restart again.
    agent._apply_server_config({"timezone": "America/Chicago"})
    assert agent.kiosk.restarts == 2


def test_the_mains_frequency_follows_the_region() -> None:
    from hadash_agent.housezone import mains_hz

    assert mains_hz("America/Los_Angeles") == 60
    assert mains_hz("America/Toronto") == 60
    assert mains_hz("America/Argentina/Cordoba") == 50
    assert mains_hz("America/Santiago") == 50
    assert mains_hz("Asia/Seoul") == 60
    assert mains_hz("Europe/Berlin") == 50
    assert mains_hz("UTC") == 50
    assert mains_hz("") is None and mains_hz(None) is None
