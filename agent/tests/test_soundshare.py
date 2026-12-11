"""This screen's sound in other rooms, the agent's half (soundshare.py).

Pinned:

- off by default: nothing is written, nothing is started, nothing is reported
  by a screen that cannot do it;
- a screen says it can only when the stream's unit, ffmpeg, pactl and the
  sound server are all there, with its own address and never a token;
- on: the settings go to a file only this user can read, and the flag the
  unit starts on appears; off again, both are gone and the stream is told to
  end;
- never on its own word: a session the server stops confirming runs out;
- a session that changed while the socket was down is read again, once.

No sound and no systemd here: the unit is a folder, the stream's state a file.
"""

from __future__ import annotations

import json
import signal
import stat
import subprocess
from pathlib import Path

from hadash_agent import __version__, soundshare
from hadash_agent.soundshare import LEASE, ScreenSound, lan_address
from tests.test_looking import Clock

TOKEN = "t" * 32  # made up, and plainly so
ON = {"on": True, "token": TOKEN, "port": 8797, "mute": False, "rev": "r1"}
OFF = {"on": False, "rev": ""}


class Rig:
    def __init__(self, tmp_path: Path, *, installed: bool = True, tools: bool = True,
                 sound: bool = True) -> None:
        self.run_dir = tmp_path / "run"
        self.run_dir.mkdir()
        self.units = tmp_path / "units"
        self.units.mkdir()
        if installed:
            (self.units / soundshare.UNIT).write_text("[Unit]\n")
        self.clock = Clock()
        self.sound = sound
        self.tools = tools
        self.pid = 0
        self.killed: list[tuple[int, int]] = []
        self.resyncs = 0
        self.changes = 0
        self.share = ScreenSound(
            self.run_dir, sound_server=lambda: self.sound, address=lambda: "192.0.2.21",
            resync=self._resync, run=self._run,
            kill=lambda pid, sig: self.killed.append((pid, sig)), clock=self.clock,
            which=lambda name: f"/usr/bin/{name}" if self.tools else None,
            units_dir=self.units, on_change=self._changed,
        )

    def _resync(self) -> None:
        self.resyncs += 1

    def _changed(self) -> None:
        self.changes += 1

    def _run(self, argv, **_kw):
        assert argv[:2] == ["systemctl", "show"] and argv[-1] == soundshare.UNIT
        return subprocess.CompletedProcess(argv, 0, f"{self.pid}\n".encode(), b"")

    @property
    def flag(self) -> Path:
        return self.run_dir / "screensound-on"

    @property
    def file(self) -> Path:
        return self.run_dir / "screensound.json"

    def stream_says(self, **said) -> None:
        body = {"version": __version__, "pid": 4242, **said}
        (self.run_dir / "screensound-state.json").write_text(json.dumps(body))


def test_off_by_default_nothing_is_written_started_or_said(tmp_path) -> None:
    rig = Rig(tmp_path, installed=False)
    rig.share.ensure()
    assert list(rig.run_dir.iterdir()) == []
    assert rig.killed == []
    assert rig.share.state == "off"
    # A screen that cannot do it, and never did, says nothing at all.
    assert rig.share.report_fields() == {}


def test_a_screen_says_it_can_only_with_everything_there(tmp_path) -> None:
    for missing in ("installed", "tools", "sound"):
        (tmp_path / missing).mkdir()
        rig = Rig(tmp_path / missing, **{missing: False})
        assert rig.share.capable() is False, missing
    (tmp_path / "all").mkdir()
    rig = Rig(tmp_path / "all")
    assert rig.share.capable() is True
    said = rig.share.report_fields()["screen_sound"]
    assert said == {"capable": True, "state": "off", "why": None,
                    "address": "192.0.2.21", "port": 8797}
    # Said when it changes, not on every report.
    assert rig.share.report_fields() == {}
    rig.share.not_heard()
    assert "screen_sound" in rig.share.report_fields()


def test_on_writes_private_settings_and_the_flag_and_off_removes_both(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings(ON)
    assert rig.flag.exists()
    assert json.loads(rig.file.read_text()) == {"token": TOKEN, "port": 8797, "mute": False}
    assert stat.S_IMODE(rig.file.stat().st_mode) == 0o600
    assert rig.share.state == "starting"
    rig.stream_says(state="ready", port=8797)
    rig.share.ensure()
    assert rig.share.state == "ready"
    said = rig.share.report_fields()["screen_sound"]
    assert said["state"] == "ready" and said["rev"] == "r1"
    # The token is in the settings file and nowhere a report can carry it.
    assert TOKEN not in json.dumps(said)
    rig.stream_says(state="live", port=8797)
    rig.share.ensure()
    assert rig.share.state == "live"

    rig.pid = 4242
    rig.share.apply_settings(OFF)
    assert not rig.flag.exists() and not rig.file.exists()
    assert rig.killed == [(4242, signal.SIGTERM)]
    assert rig.share.state == "off"


def test_the_screens_own_speaker_choice_reaches_the_stream(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings({**ON, "mute": True})
    assert json.loads(rig.file.read_text())["mute"] is True


def test_a_new_session_restarts_the_stream_on_its_new_token(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings(ON)
    rig.stream_says(state="live")
    rig.pid = 4242
    rig.share.apply_settings({**ON, "token": "another-token-0123456789", "rev": "r2"})
    assert json.loads(rig.file.read_text())["token"] == "another-token-0123456789"
    assert rig.killed == [(4242, signal.SIGTERM)]
    assert rig.share.state == "starting"


def test_a_screen_that_cannot_is_not_started(tmp_path) -> None:
    rig = Rig(tmp_path, installed=False)
    rig.share.apply_settings(ON)
    assert not rig.flag.exists()
    assert (rig.share.state, rig.share.why) == ("failed", "not_capable")


def test_settings_that_are_not_a_token_and_a_port_start_nothing(tmp_path) -> None:
    rig = Rig(tmp_path)
    for bad in ({**ON, "token": "short"}, {**ON, "token": None}, {**ON, "port": 80},
                {**ON, "token": "has spaces and/slashes in it"}):
        rig.share.apply_settings(bad)
        assert not rig.flag.exists()
        assert (rig.share.state, rig.share.why) == ("failed", "bad_settings")


def test_a_session_the_server_stops_confirming_runs_out(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings(ON)
    rig.stream_says(state="live")
    rig.clock.t += LEASE - 10
    rig.share.heard_reply({"screen_sound_rev": "r1"})  # confirmed: the lease starts again
    rig.clock.t += LEASE - 10
    rig.share.ensure()
    assert rig.flag.exists()
    rig.clock.t += 20
    rig.share.ensure()
    assert not rig.flag.exists() and not rig.file.exists()
    assert (rig.share.state, rig.share.why) == ("failed", "server_silent")


def test_a_reply_about_another_session_reads_the_config_again_once(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings(ON)
    rig.share.heard_reply({"screen_sound_rev": ""})  # the server ended it
    rig.share.heard_reply({"screen_sound_rev": ""})
    assert rig.resyncs == 1
    # A reply that says nothing about it (an older server) changes nothing.
    rig.share.heard_reply({"camera_rev": "x"})
    rig.share.apply_settings(None)
    assert rig.flag.exists() and rig.resyncs == 1


def test_stopping_the_agent_stops_the_stream(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.share.apply_settings(ON)
    rig.pid = 4242
    rig.share.stop()
    assert not rig.flag.exists() and rig.killed == [(4242, signal.SIGTERM)]


def test_the_screens_address_is_the_one_on_the_way_to_the_server() -> None:
    assert lan_address("http://homeframe.example:8080",
                       connect=lambda host: "192.0.2.21") == "192.0.2.21"
    assert lan_address("not a url") is None

    def refused(host: str) -> str:
        raise OSError("no route")

    assert lan_address("http://homeframe.example", connect=refused) is None
