"""The house camera on a wall screen (camera.py): who has the camera, and the
agent's half of the stream.

Pinned:

- off by default: nothing is written, nothing is started, nothing is reported;
- on: the settings go to a file only this user can read, in the run directory,
  and the flag the unit starts on appears; off again, both are gone and the
  stream is told to end;
- "only when nobody is home" streams on the server's word alone: unknown is
  not empty, and an answer not heard again for three minutes is forgotten;
- one camera, one holder: while the stream has it, the who's-looking watch
  stands down, and the admin's camera test has the stream give the camera up
  for its one still and start again (the dot stays lit); something that ranks
  higher (a call) takes it from the stream, and is not interrupted by a test;
- what the admin is told: starting, live, in use, failed and why;
- the dot on the glass while the stream may have the camera open.

No camera and no systemd here: the unit is a folder, the stream's state a file.
"""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
from pathlib import Path

from hadash_agent import __version__, av, camera, looking
from hadash_agent.camera import (
    CAMERA_TEST,
    HOUSE_CAMERA,
    INTERCOM,
    CameraHold,
    CameraUse,
    HouseCamera,
)
from tests.test_av import Tools, manager
from tests.test_looking import CAMERA, Clock
from tests.test_looking import Camera as LookingCamera

SECRET = "s3cret-word"
URL = f"rtsp://cam:{SECRET}@192.0.2.10:8554/kitchen_screen"
ALWAYS = {"mode": "always", "url": URL, "resolution": "1280x720", "fps": 5,
          "bitrate_kbps": 1200, "rev": "r1"}
AWAY = {**ALWAYS, "mode": "away"}


class Rig:
    """A house camera with its unit, its run directory and its clock faked."""

    def __init__(self, tmp_path: Path, *, installed: bool = True) -> None:
        self.run_dir = tmp_path / "run"
        self.run_dir.mkdir()
        self.units = tmp_path / "units"
        self.units.mkdir()
        if installed:
            (self.units / camera.UNIT).write_text("[Unit]\n")
        self.clock = Clock()
        self.use = CameraUse()
        self.camera: dict | None = dict(CAMERA)
        self.pid = 0                      # the unit's MainPID; 0: not running
        self.killed: list[tuple[int, int]] = []
        self.drawn: list[str] = []
        self.resyncs = 0
        self.changes = 0
        self.controls: list[tuple[str, object, object]] = []
        self.house = HouseCamera(
            self.run_dir, use=self.use, camera=lambda: self.camera,
            emit=self.drawn.append, resync=self._resync, run=self._run,
            kill=lambda pid, sig: self.killed.append((pid, sig)), clock=self.clock,
            units_dir=self.units, proc_dir=tmp_path / "proc", on_change=self._changed,
            controls=self._controls,
        )

    def _controls(self, device, *, sharpness, power_line_hz) -> dict:
        self.controls.append((device, sharpness, power_line_hz))
        return {"sharpness": "set"}

    def _resync(self) -> None:
        self.resyncs += 1

    def _changed(self) -> None:
        self.changes += 1

    def _run(self, argv, **_kw):
        assert argv[:2] == ["systemctl", "show"] and argv[-1] == camera.UNIT
        return subprocess.CompletedProcess(argv, 0, f"{self.pid}\n".encode(), b"")

    @property
    def flag(self) -> Path:
        return self.run_dir / "camera-on"

    @property
    def file(self) -> Path:
        return self.run_dir / "camera.json"

    def stream_says(self, **said) -> None:
        """What the streamer wrote in its state file."""
        body = {"version": __version__, "pid": 4242, **said}
        (self.run_dir / "camera-state.json").write_text(json.dumps(body))

    def state(self) -> tuple[str, str | None]:
        return self.house.state, self.house.why


# --- who has the camera -------------------------------------------------------------------


def test_one_holder_and_moments_that_are_told_who_has_it() -> None:
    changes: list[int] = []
    use = CameraUse(on_change=lambda: changes.append(1))
    assert use.holder() is None
    with use.moment("test") as holder:
        assert holder is None                       # free: take the picture
        with use.moment("looking") as other:
            assert other == "busy"                  # another moment is in the way
        # A holder that arrives meanwhile has the claim, and waits for the moment.
        assert use.claim(HOUSE_CAMERA) is True
        assert not use.free_for(HOUSE_CAMERA)
    assert use.free_for(HOUSE_CAMERA)
    with use.moment("test", wait=True) as holder:
        assert holder == HOUSE_CAMERA               # held: no second opening
    # A call ranks above the house camera, whoever claimed first.
    assert use.claim(INTERCOM) is True
    assert use.holder() == INTERCOM and use.claim(HOUSE_CAMERA) is False
    use.release(INTERCOM)
    assert use.holder() == HOUSE_CAMERA
    use.release(HOUSE_CAMERA)
    use.release(HOUSE_CAMERA)                       # twice is nothing
    assert use.holder() is None
    # Listeners heard each change of claim, and only those.
    assert len(changes) == 4


# --- off, on, off --------------------------------------------------------------------------


def test_off_by_default_nothing_is_written_started_or_said(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.ensure()
    rig.house.apply_settings(None)                  # an older server: no `camera` at all
    rig.house.apply_settings({"mode": "off", "url": None})
    assert rig.state() == ("off", None)
    assert list(rig.run_dir.iterdir()) == []
    assert rig.killed == [] and rig.drawn == []
    assert rig.use.holder() is None
    assert rig.house.report_fields() == {}
    assert not rig.house.wanted and not rig.house.has_camera


def test_on_writes_the_settings_where_only_this_user_reads_them(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    assert rig.flag.exists() and rig.state() == ("starting", None)
    assert stat.S_IMODE(rig.file.stat().st_mode) == 0o600
    written = json.loads(rig.file.read_text())
    assert written == {"url": URL, "device": "/dev/video0", "resolution": "1280x720",
                       "fps": 5, "bitrate_kbps": 1200, "upside_down": False,
                       "power_line_hz": None, "sharpness": None}
    # Nothing else in the run directory holds it, and no temporary copy is left.
    assert sorted(p.name for p in rig.run_dir.iterdir()) == ["camera-on", "camera.json"]
    assert SECRET not in rig.flag.read_text()
    assert rig.use.holder() == HOUSE_CAMERA and rig.house.has_camera
    # Said once, when it changed; codes only.
    assert rig.house.report_fields() == {"house_camera": {"state": "starting", "why": None}}
    assert rig.house.report_fields() == {}
    rig.house.not_heard()
    assert rig.house.report_fields()["house_camera"]["state"] == "starting"
    # A steady tick rewrites nothing and restarts nothing.
    before = rig.file.stat().st_mtime_ns
    rig.house.ensure()
    assert rig.file.stat().st_mtime_ns == before and rig.killed == []


def test_live_then_off_ends_the_stream_and_removes_the_address(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    rig.stream_says(state="live", encoder="libx264", size="1280x720")
    rig.house.ensure()
    assert rig.state() == ("live", None)
    rig.house.report_fields()
    assert rig.house._sent == {"state": "live", "why": None, "encoder": "libx264",
                               "size": "1280x720"}
    rig.house.apply_settings({**ALWAYS, "mode": "off"})
    assert rig.state() == ("off", None)
    assert list(rig.run_dir.iterdir()) == []        # the flag, the URL and the state: gone
    assert rig.killed == [(4242, signal.SIGTERM)]
    assert rig.use.holder() is None
    assert rig.house.report_fields() == {"house_camera": {"state": "off", "why": None}}


def test_picture_settings_changed_while_the_stream_is_off_reach_the_camera(tmp_path) -> None:
    """Sharpness and the mains frequency are the camera's own, so a call's
    picture and the admin's test have them too: with the house camera off
    they are given to the camera at the change, once (#242)."""
    rig = Rig(tmp_path)
    rig.house.apply_settings({"mode": "off", "url": None})
    assert rig.controls == []                       # nothing chosen: nothing run
    rig.house.apply_settings({"mode": "off", "url": None, "sharpness": 4, "mains_hz": 50})
    assert rig.controls == [("/dev/video0", 4, 50)]
    for _ in range(3):                              # every tick after: not again
        rig.clock.t += 120
        rig.house.ensure()
    assert len(rig.controls) == 1
    rig.house.apply_settings({"mode": "off", "url": None, "sharpness": 7, "mains_hz": 50})
    assert rig.controls[-1] == ("/dev/video0", 7, 50)
    # No admin's choice of frequency: the house's region, by its time zone.
    rig.house.set_zone("America/Chicago")
    rig.house.apply_settings({"mode": "off", "url": None, "sharpness": 7})
    assert rig.controls[-1] == ("/dev/video0", 7, 60)
    # A camera unplugged forgets: told again when it is back, at a later look.
    told = len(rig.controls)
    rig.camera = None
    rig.clock.t += 120
    rig.house.ensure()
    rig.camera = dict(CAMERA)
    rig.house.ensure()                              # looked a moment ago: not yet
    assert len(rig.controls) == told
    rig.clock.t += 120
    rig.house.ensure()
    assert len(rig.controls) == told + 1
    assert list(rig.run_dir.iterdir()) == []        # and the stream is still off


def test_a_running_stream_sets_its_own_picture(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings({**ALWAYS, "sharpness": 4, "mains_hz": 50})
    assert rig.flag.exists()
    assert rig.controls == []
    assert json.loads(rig.file.read_text())["power_line_hz"] == 50


def test_a_changed_setting_restarts_the_stream_on_the_new_one(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    rig.house.apply_settings({**ALWAYS, "fps": 10})
    assert json.loads(rig.file.read_text())["fps"] == 10
    assert rig.killed == [(4242, signal.SIGTERM)]
    # The camera moved to another node (unplugged and plugged in again).
    rig.camera = {**CAMERA, "node": "video2"}
    rig.house.ensure()
    assert json.loads(rig.file.read_text())["device"] == "/dev/video2"
    assert len(rig.killed) == 2


def test_a_stream_left_by_an_agent_that_died_is_ended_at_the_first_look(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.flag.write_text("1")
    rig.file.write_text(json.dumps({"url": URL}))
    rig.pid = 777
    rig.house.ensure()                              # no settings yet: off
    assert list(rig.run_dir.iterdir()) == [] and rig.killed == [(777, signal.SIGTERM)]
    rig.house.ensure()
    assert len(rig.killed) == 1                     # once
    # A unit that runs with no flag at all is ended at the first look, too.
    (tmp_path / "second").mkdir()
    other = Rig(tmp_path / "second")
    other.pid = 888
    other.house.ensure()
    other.house.ensure()
    assert other.killed == [(888, signal.SIGTERM)]


def test_settings_that_cannot_be_run_start_nothing(tmp_path) -> None:
    rig = Rig(tmp_path)
    # A mode from a newer server is off: never stream on a guess.
    rig.house.apply_settings({**ALWAYS, "mode": "sometimes"})
    assert rig.state() == ("off", None) and not rig.flag.exists()
    rig.house.apply_settings({**ALWAYS, "url": "http://192.0.2.10/x"})
    assert rig.state() == ("failed", "bad_settings") and not rig.flag.exists()
    rig.house.apply_settings({**ALWAYS, "url": None})
    assert rig.state() == ("failed", "bad_settings") and not rig.flag.exists()
    # No camera on the screen.
    rig.camera = None
    rig.house.apply_settings(ALWAYS)
    assert rig.state() == ("failed", "no_camera") and not rig.flag.exists()
    assert rig.use.holder() is None


def test_a_screen_without_the_unit_says_so_and_asks_root_for_nothing(tmp_path) -> None:
    rig = Rig(tmp_path, installed=False)
    rig.house.apply_settings(ALWAYS)
    assert rig.state() == ("failed", "not_installed")
    assert list(rig.run_dir.iterdir()) == [] and rig.killed == []


# --- only when nobody is home ----------------------------------------------------------------


def test_away_streams_only_on_the_servers_word_that_the_house_is_empty(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(AWAY)                  # no word yet
    assert rig.state() == ("waiting", "presence_unknown") and not rig.flag.exists()
    assert rig.use.holder() is None                 # the camera is free for others
    rig.house.presence(False)
    assert rig.state() == ("waiting", "someone_home") and not rig.flag.exists()
    rig.house.presence(None)
    assert rig.state() == ("waiting", "presence_unknown")
    rig.house.presence(True)
    assert rig.flag.exists() and rig.state() == ("starting", None)
    # Somebody came home: off at once.
    rig.pid = 4242
    rig.house.presence(False)
    assert not rig.flag.exists() and not rig.file.exists()
    assert rig.killed == [(4242, signal.SIGTERM)]


def test_an_answer_not_heard_again_is_forgotten(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings({**AWAY, "house_empty": True})   # the config carries it too
    assert rig.flag.exists()
    rig.clock.t += camera.PRESENCE_MAX_AGE - 1
    rig.house.ensure()
    assert rig.flag.exists()
    # Every report's reply says it again.
    rig.house.heard_reply({"camera_presence": {"house_empty": True}, "camera_rev": "r1"})
    rig.clock.t += camera.PRESENCE_MAX_AGE - 1
    rig.house.ensure()
    assert rig.flag.exists()
    # Cut off from the server: it cannot know somebody came home, so it stops.
    rig.clock.t += 2
    rig.house.ensure()
    assert not rig.flag.exists() and rig.state() == ("waiting", "presence_unknown")


def test_a_setting_changed_while_the_socket_was_down_asks_for_the_config_once(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)                # rev r1
    rig.house.heard_reply({"camera_rev": "r1"})
    rig.house.heard_reply({})
    rig.house.heard_reply(None)
    assert rig.resyncs == 0
    rig.house.heard_reply({"camera_rev": "r2"})
    rig.house.heard_reply({"camera_rev": "r2"})     # until the config arrives: asked once
    assert rig.resyncs == 1
    rig.house.apply_settings({**ALWAYS, "rev": "r2"})
    rig.house.heard_reply({"camera_rev": "r2"})
    assert rig.resyncs == 1


# --- what the stream says ----------------------------------------------------------------------


def test_what_the_stream_says_is_what_the_admin_is_told(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.stream_says(state="starting")
    rig.house.ensure()
    assert rig.state() == ("starting", None)
    rig.stream_says(state="failed", why="refused")
    rig.house.ensure()
    assert rig.state() == ("failed", "refused")
    # Something outside this agent has the camera (the browser).
    rig.stream_says(state="failed", why="camera_busy")
    rig.house.ensure()
    assert rig.state() == ("in_use", "camera_busy")
    rig.stream_says(state="live", encoder="camera", size="1920x1080")
    rig.house.ensure()
    assert rig.state() == ("live", None)
    assert rig.house.detail == {"encoder": "camera", "size": "1920x1080"}
    assert rig.changes >= 4


def test_a_stream_that_never_says_anything_is_not_running(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.clock.t += camera.START_GRACE - 1
    rig.house.ensure()
    assert rig.state() == ("starting", None)
    rig.clock.t += 2
    rig.house.ensure()
    assert rig.state() == ("failed", "not_running")


def test_a_stream_from_before_an_update_starts_again_on_the_new_code(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    rig.stream_says(state="live", version="0.0.1")
    rig.house.ensure()
    assert rig.killed == [(4242, signal.SIGTERM)]
    assert not (rig.run_dir / "camera-state.json").exists() and rig.flag.exists()


# --- sharing the camera --------------------------------------------------------------------------


def test_a_call_takes_the_camera_from_the_stream_and_gives_it_back(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    rig.use.claim(INTERCOM)
    rig.house.ensure()
    assert rig.state() == ("in_use", INTERCOM)
    assert not rig.flag.exists() and not rig.file.exists()
    assert rig.killed == [(4242, signal.SIGTERM)]
    rig.use.release(INTERCOM)
    rig.house.ensure()
    assert rig.flag.exists() and rig.state() == ("starting", None)


def test_the_page_holds_the_camera_for_a_call_and_the_stream_comes_back(tmp_path) -> None:
    """#242: the server's `camera_hold` while a call shows this screen's
    camera. The stream stands down for it, and starts again when the server
    says the call is over, or stops saying it is on."""
    rig = Rig(tmp_path)
    rig.use.listen(rig.house.ensure)
    hold = CameraHold(rig.use, clock=rig.clock)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    assert rig.flag.exists()

    assert hold.hold("intercom", 45) is True and hold.held
    assert rig.state() == ("in_use", INTERCOM)
    assert not rig.flag.exists() and rig.killed == [(4242, signal.SIGTERM)]
    # Told again while the call goes on: it runs from then.
    rig.clock.t += 30
    hold.hold("intercom", 45)
    rig.clock.t += 30
    hold.expire()
    assert rig.use.holder() == INTERCOM
    # The call is over.
    hold.hold("intercom", 0)
    assert not hold.held and rig.flag.exists() and rig.state() == ("starting", None)

    # A call whose end is never heard of: the hold runs out by itself.
    hold.hold("intercom", 45)
    assert rig.state() == ("in_use", INTERCOM)
    rig.clock.t += 46
    hold.expire()
    assert rig.use.holder() == HOUSE_CAMERA and rig.flag.exists()

    # Never longer than two minutes on one telling, whatever is asked; and
    # nobody but a call holds the camera this way.
    hold.hold("intercom", 86_400)
    rig.clock.t += camera.HOLD_MAX + 1
    hold.expire()
    assert not hold.held
    for owner, seconds in (("someone", 45), (None, 45), ("intercom", "45"), ("intercom", True)):
        assert hold.hold(owner, seconds) is False
        assert rig.use.holder() == HOUSE_CAMERA


def test_a_hold_with_the_house_camera_off_starts_nothing(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.use.listen(rig.house.ensure)
    hold = CameraHold(rig.use, clock=rig.clock)
    assert hold.hold("intercom", 45) is True
    assert rig.state() == ("off", None) and not rig.flag.exists() and rig.killed == []
    hold.release()
    assert rig.use.holder() is None and rig.state() == ("off", None)


def test_the_agent_keeps_the_camera_for_a_call_on_the_servers_word(tmp_path, sysfs) -> None:
    from tests.test_service import build

    agent, _server, _clock = build(tmp_path, sysfs)
    agent.on_directive({"type": "camera_hold", "owner": "intercom", "seconds": 45})
    assert agent.camera_use.holder() == INTERCOM
    agent.tick()
    assert agent.camera_use.holder() == INTERCOM
    agent.on_directive({"type": "camera_hold", "owner": "intercom", "seconds": 0})
    assert agent.camera_use.holder() is None
    agent.on_directive({"type": "camera_hold", "owner": "intercom", "seconds": 45})
    agent.stop()
    assert agent.camera_use.holder() is None


def test_the_stream_waits_for_a_still_that_is_being_taken(tmp_path) -> None:
    rig = Rig(tmp_path)
    with rig.use.moment("test") as holder:
        assert holder is None
        rig.house.apply_settings(ALWAYS)
        assert not rig.flag.exists() and rig.state() == ("starting", None)
    rig.house.ensure()
    assert rig.flag.exists()


class Streaming:
    """A live house camera stream and the admin's tests, on one arbiter, as
    the agent wires them (service.py)."""

    def __init__(self, tmp_path) -> None:
        self.answers: list[dict] = []
        self.stills: list[tuple[str, bytes]] = []
        self.tools = Tools()
        self.tools.frame = b"\xff\xd8\xff\xc4\x00\x02\xff\xda\x00\x02x\xff\xd9"
        self.m = manager(tmp_path, self.tools, cameras=lambda: [dict(CAMERA)],
                         post_result=self.answers.append,
                         post_still=lambda rid, image: self.stills.append((rid, image)) or True)
        self.m.poll()
        self.rig = Rig(tmp_path)
        self.rig.house._use = self.m.camera_use
        self.m.camera_use.listen(self.rig.house.ensure)
        self.rig.house.apply_settings(ALWAYS)
        self.rig.pid = 4242
        self.rig.stream_says(state="live")
        self.rig.house.ensure()
        assert self.rig.state() == ("live", None)


def test_the_stream_gives_the_camera_up_for_the_tests_one_still_and_starts_again(tmp_path) -> None:
    s = Streaming(tmp_path)
    seen: list[tuple] = []

    def run(argv, **kwargs):
        if argv[0] == "v4l2-ctl":
            # As the still is taken: the stream is told to end, its flag and
            # its settings (the URL) are gone, and the test has the camera.
            seen.append((s.rig.flag.exists(), s.rig.file.exists(), list(s.rig.killed),
                         s.m.camera_use.holder()))
        return s.tools(argv, **kwargs)

    s.m._run = run
    assert s.m.test({"type": "av_test", "test": "camera", "id": "t1"}) is True
    assert seen == [(False, False, [(4242, signal.SIGTERM)], CAMERA_TEST)]
    assert s.answers[-1]["result"] == "ok" and len(s.stills) == 1
    # The test let go: the stream is on again, and the camera is its own.
    assert s.rig.flag.exists() and s.rig.file.exists()
    assert s.m.camera_use.holder() == HOUSE_CAMERA and s.rig.state() == ("starting", None)
    # The dot never left the glass: the camera was in use all the while.
    assert s.rig.drawn and not any(".remove()" in script for script in s.rig.drawn)


def test_a_stream_that_never_lets_go_is_said_and_no_picture_is_taken(tmp_path) -> None:
    s = Streaming(tmp_path)
    s.tools.said = b"VIDIOC_STREAMON returned -1 (Device or resource busy)"
    assert s.m.test({"type": "av_test", "test": "camera", "id": "t1"}) is True
    assert s.answers[-1] == {"id": "t1", "test": "camera", "ok": False, "result": "house_camera"}
    assert s.stills == [] and len(s.tools.ran("v4l2-ctl")) == av.STREAM_LETS_GO_TRIES
    assert s.m.camera_use.holder() == HOUSE_CAMERA and s.rig.flag.exists()


def test_a_camera_test_does_not_interrupt_a_call(tmp_path) -> None:
    s = Streaming(tmp_path)
    s.m.camera_use.claim(INTERCOM)
    assert s.rig.state() == ("in_use", INTERCOM)
    assert s.m.test({"type": "av_test", "test": "camera", "id": "t1"}) is True
    assert s.answers[-1] == {"id": "t1", "test": "camera", "ok": False, "result": "busy"}
    assert s.stills == [] and s.tools.ran("v4l2-ctl") == []      # the camera was not opened
    assert s.m.camera_use.holder() == INTERCOM


def test_the_whos_looking_watch_skips_a_round_while_the_test_borrows_the_camera() -> None:
    tool = LookingCamera()
    use = CameraUse()
    watch = looking.LookingWatch(camera=lambda: CAMERA, post=lambda _image: None, run=tool,
                                 clock=Clock(), camera_use=use, threaded=False)
    watch.apply_settings({"own_camera": True, "interval": 3})
    assert watch.step() == 3 and len(tool.calls) == 1
    use.claim(HOUSE_CAMERA)
    use.claim(CAMERA_TEST)
    assert watch.step() == 3 and len(tool.calls) == 1               # not opened, nothing said
    assert watch.state == "watching"


def test_the_whos_looking_watch_stands_down_while_the_stream_has_the_camera() -> None:
    tool = LookingCamera()
    use = CameraUse()
    watch = looking.LookingWatch(camera=lambda: CAMERA, post=lambda _image: None, run=tool,
                                 clock=Clock(), camera_use=use, threaded=False)
    watch.apply_settings({"own_camera": True, "interval": 3})
    assert watch.step() == 3 and watch.state == "watching" and len(tool.calls) == 1
    use.claim(HOUSE_CAMERA)
    assert watch.step() == looking.WAIT_BUSY
    assert watch.state == "house_camera" and len(tool.calls) == 1   # not opened
    assert watch.report_fields() == {"looking": {"state": "house_camera"}}
    use.release(HOUSE_CAMERA)
    assert watch.step() == 3 and watch.state == "watching" and len(tool.calls) == 2


def test_the_manager_and_the_watch_share_one_arbiter(tmp_path) -> None:
    assert isinstance(manager(tmp_path, Tools()).camera_use, CameraUse)


# --- the dot on the glass ---------------------------------------------------------------------------


def test_the_dot_is_drawn_while_the_stream_may_have_the_camera_and_removed_after(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    assert len(rig.drawn) == 1 and camera.DOT_ID in rig.drawn[0]
    assert "createElement" in rig.drawn[0] and "pointer-events:none" in rig.drawn[0]
    # Not on every tick; again after a while, for a page that reloaded.
    rig.house.ensure()
    assert len(rig.drawn) == 1
    rig.clock.t += camera.DOT_EVERY + 1
    rig.house.ensure()
    assert len(rig.drawn) == 2 and rig.drawn[1] == rig.drawn[0]
    rig.house.apply_settings({**ALWAYS, "mode": "off"})
    assert len(rig.drawn) == 3 and ".remove()" in rig.drawn[2]
    # Drawing twice changes nothing: the script looks for its own dot first.
    assert camera.dot_script(True).index("getElementById") < camera.dot_script(True).index(
        "createElement")
    assert SECRET not in "".join(rig.drawn)


def test_a_page_that_cannot_be_drawn_on_does_not_stop_the_stream(tmp_path) -> None:
    rig = Rig(tmp_path)

    def no_page(_script: str) -> None:
        raise RuntimeError("no page")

    rig.house._emit = no_page
    rig.house.apply_settings(ALWAYS)
    assert rig.flag.exists() and rig.state() == ("starting", None)


# --- the end ------------------------------------------------------------------------------------------


def test_stopping_the_agent_stops_the_stream(tmp_path) -> None:
    rig = Rig(tmp_path)
    rig.house.apply_settings(ALWAYS)
    rig.pid = 4242
    rig.house.stop()
    assert list(rig.run_dir.iterdir()) == []
    assert rig.killed == [(4242, signal.SIGTERM)] and rig.use.holder() is None


# --- the agent ----------------------------------------------------------------------------------------


class FakeHouse:
    """The house camera as the agent drives it."""

    def __init__(self) -> None:
        self.settings: list = []
        self.replies: list = []
        self.presences: list = []
        self.ensured = self.lost = 0
        self.stopped = False
        self.zones: list = []
        self.fields: dict = {}

    def set_zone(self, zone) -> None:
        self.zones.append(zone)

    def apply_settings(self, served) -> None:
        self.settings.append(served)

    def heard_reply(self, reply) -> None:
        self.replies.append(reply)

    def presence(self, house_empty) -> None:
        self.presences.append(house_empty)

    def ensure(self) -> None:
        self.ensured += 1

    def report_fields(self) -> dict:
        fields, self.fields = self.fields, {}
        return fields

    def not_heard(self) -> None:
        self.lost += 1

    def stop(self) -> None:
        self.stopped = True


def test_the_agent_serves_reports_and_stops_the_house_camera(tmp_path, sysfs) -> None:
    from tests.test_service import KITCHEN_CONFIG, build

    agent, server, _clock = build(tmp_path, sysfs,
                                  server_config={**KITCHEN_CONFIG, "camera": ALWAYS})
    # One arbiter for the test, the watch and the stream.
    assert agent.camera_use is agent.av.camera_use
    agent.house_camera = house = FakeHouse()
    agent.sync()
    assert house.settings == [ALWAYS]
    # The house's presence arrives as a directive and in every reply.
    agent.on_directive({"type": "camera_presence", "house_empty": True})
    assert house.presences == [True]
    house.fields = {"house_camera": {"state": "live", "why": None}}
    server.reply = {"ok": True, "camera_presence": {"house_empty": False}}
    agent.report()
    assert server.reports[-1]["house_camera"] == {"state": "live", "why": None}
    assert house.replies[-1] == server.reply
    # A reply never carries the settings: what is held is left alone.
    assert house.settings[-1] is None
    # Said when it changes, and again when the report that carried it was lost.
    house.fields = {"house_camera": {"state": "failed", "why": "refused"}}
    server.reachable = False
    agent.report()
    assert house.lost == 1
    server.reachable = True
    # "Read your config again" (a changed setting): at the next tick, off the reply.
    server.config = {**KITCHEN_CONFIG, "camera": {**ALWAYS, "mode": "off"}}
    agent.on_directive({"type": "agent_config"})
    before = len(house.settings)
    agent.tick()
    assert house.settings[before]["mode"] == "off" and house.ensured == 1
    agent.tick()
    assert len(house.settings) == before + 1        # asked once
    agent.stop()
    assert house.stopped


def test_an_agent_built_plain_starts_no_stream_and_says_nothing_of_one(tmp_path, sysfs) -> None:
    """The real house camera under the tests' pins (conftest): no unit here."""
    from tests.test_service import build

    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.sync()
    agent.tick()
    agent.report()
    assert "house_camera" not in server.reports[-1]
    assert agent.house_camera.state == "off" and agent.camera_use.holder() is None


def test_the_houses_mains_frequency_goes_to_the_stream(tmp_path) -> None:
    """#242: the zone says 50 or 60 Hz; the stream sets the camera's control."""
    rig = Rig(tmp_path)
    rig.house.set_zone("America/Los_Angeles")
    rig.house.apply_settings(ALWAYS)
    assert json.loads(rig.file.read_text())["power_line_hz"] == 60
    rig.house.set_zone("Europe/Berlin")
    rig.house.ensure()
    assert json.loads(rig.file.read_text())["power_line_hz"] == 50


def test_picture_settings_reach_the_stream_and_a_manual_frequency_wins(tmp_path) -> None:
    """#242: sharpness rides the settings file; the admin's (or Japan's) 50 or
    60 Hz beats the region's by time zone."""
    rig = Rig(tmp_path)
    rig.house.set_zone("Asia/Tokyo")
    rig.house.apply_settings({**ALWAYS, "sharpness": 4})
    written = json.loads(rig.file.read_text())
    assert written["sharpness"] == 4 and written["power_line_hz"] == 50
    rig.house.apply_settings({**ALWAYS, "sharpness": 4, "mains_hz": 60})
    rig.house.ensure()
    assert json.loads(rig.file.read_text())["power_line_hz"] == 60


def test_a_stream_that_is_not_ours_yet_is_not_signaled(tmp_path) -> None:
    """#242: after an agent restart the unit's main process can still be
    systemd's own (root, before the unit's user applies); that is not an error."""
    rig = Rig(tmp_path)
    rig.pid = 4242
    proc = tmp_path / "proc" / "4242"
    proc.mkdir(parents=True)
    (proc / "status").write_text("Name:\tpython\nUid:\t0\t0\t0\t0\n")
    rig.house.apply_settings(ALWAYS)
    rig.house._signal()
    assert rig.killed == []
    (proc / "status").write_text(f"Uid:\t{os.getuid()}\t0\t0\t0\n")
    rig.house._signal()
    assert rig.killed == [(4242, signal.SIGTERM)]
