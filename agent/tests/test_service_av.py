"""The agent's main loop and its microphone, speaker, camera and voice
satellite (service.py with av.py and voice.py, #232): what is served reaches
them, what they have to say rides the report once, and the admin's test is a
directive that never runs on the loop itself.
"""

from __future__ import annotations

from pathlib import Path

from hadash_agent import flags
from hadash_agent import service as service_module
from tests.test_kiosk import _PkillOkRunner, own_mode_controller
from tests.test_service import KITCHEN_CONFIG, build


class Av:
    def __init__(self):
        self.settings, self.tests, self.polls, self.refreshed = [], [], 0, 0
        self.fields = {"av": {"audio": {"ok": True}}}
        self.lost = 0

    def poll(self):
        self.polls += 1

    def refresh(self):
        self.refreshed += 1

    def apply_settings(self, served):
        self.settings.append(served)

    def report_fields(self, wanted=False):
        self.wanted = wanted
        fields, self.fields = self.fields, {}
        return fields

    def not_heard(self):
        self.lost += 1

    def test(self, directive):
        self.tests.append(directive)
        return True

    def duck(self, on):
        pass


class Voice:
    def __init__(self):
        self.settings, self.ensured, self.lost, self.stopped = [], 0, 0, False

    def apply_settings(self, served):
        self.settings.append(served)

    def ensure(self):
        self.ensured += 1

    def report_fields(self):
        return {}

    def not_heard(self):
        self.lost += 1

    def stop(self):
        self.stopped = True


def wired(tmp_path, sysfs, config=KITCHEN_CONFIG):
    agent, server, clock = build(tmp_path, sysfs, server_config=config)
    agent.av, agent.voice = Av(), Voice()
    return agent, server, clock


def test_served_choices_reach_the_devices_and_the_satellite(tmp_path, sysfs) -> None:
    served = {**KITCHEN_CONFIG, "av": {"speaker_volume": 60},
              "voice": {"enabled": True, "wake_word": "okay_nabu"}}
    agent, _server, _clock = wired(tmp_path, sysfs, served)
    agent.sync()
    assert agent.av.settings == [{"speaker_volume": 60}]
    assert agent.voice.settings == [{"enabled": True, "wake_word": "okay_nabu"}]


def test_the_device_list_rides_one_report_and_goes_again_when_lost(tmp_path, sysfs) -> None:
    agent, server, _clock = wired(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.report()
    assert server.reports[-1]["av"] == {"audio": {"ok": True}}
    agent.report()
    assert "av" not in server.reports[-1]
    # The server has no list (it restarted): it asks, and the next report is told.
    server.reply = {"ok": True, "av_wanted": True}
    agent.report()
    agent.report()
    assert agent.av.wanted is True
    # A report that never arrived: what it carried is sent again.
    agent.av.fields = {"av": {"audio": {"ok": True}}}
    server.reachable = False
    agent.report()
    assert agent.av.lost == 1 and agent.voice.lost == 1


def test_the_admins_test_and_changes_are_directives(tmp_path, sysfs) -> None:
    agent, _server, _clock = wired(tmp_path, sysfs)
    agent.on_directive({"type": "av_test", "test": "microphone", "id": "r1"})
    agent.on_directive({"type": "av", "settings": {"microphone": "usb-mic"}})
    agent.on_directive({"type": "voice", "settings": {"enabled": False}})
    assert agent.av.tests == [{"type": "av_test", "test": "microphone", "id": "r1"}]
    assert agent.av.settings == [{"microphone": "usb-mic"}]
    assert agent.voice.settings == [{"enabled": False}]


def test_every_tick_looks_for_devices_and_holds_the_satellite(tmp_path, sysfs) -> None:
    agent, _server, _clock = wired(tmp_path, sysfs)
    agent.tick()
    agent.tick()
    assert agent.av.polls == 2 and agent.voice.ensured == 2
    agent.stop()
    assert agent.voice.stopped


def test_an_agent_built_plain_reports_no_sound_tools_and_starts_nothing(tmp_path, sysfs) -> None:
    """The real manager under the tests' pins (conftest): no thread, no tool."""
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.tick()
    agent.report()
    said = server.reports[-1]["av"]
    assert said["audio"] == {"ok": False, "inputs": [], "outputs": [], "why": "no_tools",
                             "hardware": []}
    assert said["cameras"] == [] and "voice" not in server.reports[-1]


def test_the_sound_servers_line_is_kept_in_the_kiosks_env(tmp_path: Path) -> None:
    env = tmp_path / "kiosk.env"
    assert flags.ensure_line(env, "PULSE_SERVER", "unix:/run/x") == "no-env-file"
    env.write_text('HADASH_PANEL_URL=http://server/panel\nHADASH_KIOSK_FLAGS="--a --b"\n')
    assert flags.ensure_line(env, "PULSE_SERVER", "unix:/run/x") == "written"
    assert env.read_text() == ('HADASH_PANEL_URL=http://server/panel\n'
                               'HADASH_KIOSK_FLAGS="--a --b"\nPULSE_SERVER=unix:/run/x\n')
    assert flags.ensure_line(env, "PULSE_SERVER", "unix:/run/x") == "unchanged"
    # Another value replaces the line; the flags line is not this one's to touch.
    assert flags.ensure_line(env, "PULSE_SERVER", "unix:/run/y") == "written"
    assert env.read_text().count("PULSE_SERVER=") == 1 and '"--a --b"' in env.read_text()
    assert flags.read_flags(env) == "--a --b"


# --- a screen paired a minute ago does not reboot at the ten-minute mark (#248) ---

FIRST_FLAGS = ["--kiosk", "--enable-gpu"]
#: What the server serves once the screen's first report has named its hardware.
HARDWARE_FLAGS = ["--kiosk", "--disable-gpu"]
OWN_KIOSK = {"service": "hadash-kiosk.service", "user_service": False, "restart": "unit"}
FLAGS_CONFIG = {**KITCHEN_CONFIG, "kiosk": OWN_KIOSK, "tuning": {"browser_flags": FIRST_FLAGS}}


def just_adopted(tmp_path, sysfs, monkeypatch, *, uptime=120.0, sound=True):
    """A Pi adopted a minute ago, on the fleet's topology: a kiosk the agent
    cannot restart as a unit (that request is a reboot, held below ten minutes
    of uptime) and learns of from the server's reply, an env file from the
    installer, and the sound server the installer set up. Lit and in use."""
    agent, _server, _clock = build(tmp_path, sysfs, server_config=FLAGS_CONFIG)
    up = {"time": uptime, "resting": False}
    kiosk, _runner, _kclock, request = own_mode_controller(tmp_path, uptime=lambda: up["time"])
    # As the agent starts: it has not heard which unit the kiosk is.
    kiosk._service, kiosk._user_service = "kiosk.service", True
    kiosk._runner = runner = _PkillOkRunner()
    agent.kiosk = kiosk
    agent.av, agent.voice = Av(), Voice()
    monkeypatch.setattr(agent, "_resting", lambda: up["resting"])
    env = tmp_path / "kiosk.env"
    env.write_text("HADASH_PANEL_URL=http://server/panel\n")
    agent.config.kiosk_env = env
    runtime = tmp_path / "hadash-audio"
    monkeypatch.setattr(service_module, "AUDIO_RUNTIME", runtime)
    if sound:
        (runtime / "pulse" / "native").mkdir(parents=True)
    return agent, kiosk, runner, request, env, runtime, up


def pkills(runner) -> int:
    return sum(1 for call in runner.calls if call[0] == "pkill")


def rests(agent, up) -> None:
    """The screen rests: what `tick` does with a restart that was waiting."""
    up["resting"] = True
    if agent._flags_restart_pending:
        agent._flags_restart_pending = False
        agent.kiosk.restart_for_flags()


def test_a_screen_just_adopted_never_owes_a_reboot(tmp_path, sysfs, monkeypatch) -> None:
    """Seen in the Pi lab. The first reply serves flags and the sound server
    is up: one restart of the browser covers the flags and the sound server's
    line (the line used to be written a tick later and ask again). The first
    report then names the hardware and its reply serves other flags: that
    restart waits for the screen to rest and is the browser's again. It used
    to be a reboot, held until ten minutes of uptime: the Pi restarted under
    whoever had just paired it."""
    agent, kiosk, runner, request, env, _runtime, up = just_adopted(tmp_path, sysfs, monkeypatch)
    assert agent.sync()
    text = env.read_text()
    assert 'HADASH_KIOSK_FLAGS="--kiosk --enable-gpu"' in text and "PULSE_SERVER=unix:" in text
    assert pkills(runner) == 1, "one restart for the line and the flags"
    assert [call for call in runner.calls if call[0] == "systemctl"] == [], (
        "asked only once the reply had said which unit the kiosk is"
    )
    agent._follow_sound_server()  # the tick that used to write the line
    assert pkills(runner) == 1 and not agent._flags_restart_pending
    agent._apply_server_config({"tuning": {"browser_flags": HARDWARE_FLAGS}})
    assert pkills(runner) == 1 and agent._flags_restart_pending, "in use: waits for the screen to rest"
    rests(agent, up)
    assert pkills(runner) == 2
    up["time"] = 601.0
    kiosk._retouch_deferred()
    assert kiosk._deferred is None and kiosk.last_outcome is None
    assert not request.exists(), "no reboot was asked for"


def test_a_screen_just_adopted_restarts_its_browser_once(tmp_path, sysfs, monkeypatch) -> None:
    """The config request names the hardware (#251), so a server that reads
    it serves the machine's flags in the first reply and the report's reply
    serves the same ones: one restart, nothing waiting for the screen to
    rest, and so nothing left to become a reboot past ten minutes of uptime
    on a screen in constant use."""
    agent, kiosk, runner, request, _env, _runtime, up = just_adopted(tmp_path, sysfs, monkeypatch)
    server = agent.server
    server.config = {**FLAGS_CONFIG, "tuning": {"browser_flags": HARDWARE_FLAGS}}
    assert agent.sync()
    said = server.config_hardware
    assert said and set(agent._hardware) <= set(said) and "cpu_cores" in said
    assert pkills(runner) == 1
    assert agent._hardware_facts() == said, "the report names the same machine"
    agent._apply_server_config({"ok": True, "tuning": {"browser_flags": HARDWARE_FLAGS}})
    agent._follow_sound_server()
    assert pkills(runner) == 1 and not agent._flags_restart_pending
    # In use the whole time, then past the floor: still nothing owed.
    up["time"] = 3600.0
    rests(agent, up)
    kiosk._retouch_deferred()
    assert pkills(runner) == 1 and kiosk._deferred is None and not request.exists()


def test_a_sound_server_that_answers_later_is_a_browser_restart_too(
    tmp_path, sysfs, monkeypatch
) -> None:
    """The sound server not up yet at the first reply: its line is written
    when it answers, and on a young screen that restart is the browser's."""
    agent, kiosk, runner, request, env, runtime, up = just_adopted(
        tmp_path, sysfs, monkeypatch, sound=False
    )
    assert agent.sync()
    assert pkills(runner) == 1 and "PULSE_SERVER" not in env.read_text()
    (runtime / "pulse" / "native").mkdir(parents=True)
    agent._follow_sound_server()
    assert "PULSE_SERVER=unix:" in env.read_text()
    assert pkills(runner) == 1 and agent._flags_restart_pending
    rests(agent, up)
    assert pkills(runner) == 2
    assert kiosk._deferred is None and not request.exists()


def test_a_screen_long_up_still_takes_the_ordinary_restart(tmp_path, sysfs, monkeypatch) -> None:
    """Past ten minutes of uptime nothing changes: new flags, or sound set up
    from the admin, restart the kiosk the fleet's way (the request file, a
    reboot) once the screen rests."""
    agent, _kiosk, runner, request, _env, runtime, up = just_adopted(
        tmp_path, sysfs, monkeypatch, uptime=7200.0, sound=False
    )
    assert agent.sync()
    assert request.exists(), "the flags, past the floor: the ordinary restart"
    request.unlink()
    (runtime / "pulse" / "native").mkdir(parents=True)
    agent._follow_sound_server()
    assert agent._flags_restart_pending and not request.exists()
    rests(agent, up)
    assert request.exists() and pkills(runner) == 0


def test_sound_setup_that_cannot_be_asked_for_is_said_not_swallowed(tmp_path, sysfs,
                                                                    monkeypatch) -> None:
    """The admin pressed "Set up sound" on a screen with no helper to ask:
    the report says so (root's own result rides the same field)."""
    from hadash_agent import service

    asked: list[bool] = []
    monkeypatch.setattr(service, "request_sound", lambda *_a, **k: asked.append(k["voice"]) or False)
    agent, server, _clock = build(tmp_path, sysfs)
    server.reply = {"ok": True}
    agent.on_directive({"type": "sound_setup"})
    agent.report()
    assert asked == [False]
    said = server.reports[-1]["sound_setup"]
    assert (said["state"], said["reason"]) == ("failed", "no_helper")
    agent.report()
    assert "sound_setup" not in server.reports[-1]
