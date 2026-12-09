"""The house's time zone on a screen (housezone.py): the agent's own clock,
the browser's, and a request to root for the system's. A screen from an image
starts in UTC; the server says where the house is."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hadash_agent.housezone import HouseZone, read_env_zone, system_zone, valid_zone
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
