"""The agent's main loop and its microphone, speaker, camera and voice
satellite (service.py with av.py and voice.py, #232): what is served reaches
them, what they have to say rides the report once, and the admin's test is a
directive that never runs on the loop itself.
"""

from __future__ import annotations

from pathlib import Path

from hadash_agent import flags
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
