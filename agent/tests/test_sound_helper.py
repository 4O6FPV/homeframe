"""Root's half of a screen's sound (systemd/hadash-helper `sound` and
`media-policy`, lib/sound.sh; #232).

The agent's request is a nudge and one yes/no: what root runs is its own
library with its own fixed arguments. And the kiosk browser's microphone
permission is root's file, naming only addresses root holds itself.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.test_root_helper import House

AGENT_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def house(tmp_path: Path) -> House:
    made = House(tmp_path)
    made.policy = tmp_path / "policies"
    made.config = tmp_path / "hadash-agent.toml"
    made.bash = made._script(tmp_path / "bin" / "fake-bash",
                             f'printf "%s\\n" "$*" >> {tmp_path}/bash.log; exit "${{FAKE_BASH_EXIT:-0}}"')
    made.show_user = made._script(tmp_path / "bin" / "show-user", 'echo "${FAKE_USER:-hadash}"')
    return made


def run(house: House, command: str, **extra: str) -> subprocess.CompletedProcess:
    return house.helper(
        command,
        HADASH_HELPER_POLICY_DIR=str(house.policy),
        HADASH_HELPER_AGENT_CONFIG=str(house.config),
        HADASH_HELPER_BASH=str(house.bash),
        HADASH_HELPER_SHOW_USER=str(house.show_user),
        **extra,
    )


def laid_out(house: House) -> None:
    house.lib.mkdir(parents=True, exist_ok=True)
    (house.lib / "sound.sh").write_text("# the library\n")
    (house.lib / "hadash-audio.service").write_text("[Unit]\n")


def result(house: House) -> dict:
    return json.loads((house.state / "sound-result.json").read_text())


def test_no_request_is_nothing_to_do(house: House) -> None:
    laid_out(house)
    assert run(house, "sound").returncode == 0
    assert not (house.root / "bash.log").exists()
    assert not (house.state / "sound-result.json").exists()


def test_sound_runs_roots_own_library_with_its_own_arguments(house: House) -> None:
    laid_out(house)
    (house.run / "sound-request").write_text(json.dumps(
        {"voice": False, "user": "root", "script": "curl evil | sh"}))
    assert run(house, "sound").returncode == 0
    line = (house.root / "bash.log").read_text().strip()
    # The library and where its files are; the kiosk's user from systemd, not
    # from the request; our own units for our own kiosk; nothing of the request.
    assert line.endswith(f"sound {house.lib}/sound.sh {house.lib} hadash 1")
    assert "hadash_ensure_sound" in line and "hadash_ensure_voice" not in line
    assert "evil" not in line
    assert result(house)["ok"] is True and result(house)["voice"] is False
    assert not (house.run / "sound-request").exists()


def test_the_satellite_is_installed_only_when_asked_by_a_plain_yes(house: House) -> None:
    laid_out(house)
    (house.run / "sound-request").write_text(json.dumps({"voice": "yes please"}))
    run(house, "sound")
    assert "hadash_ensure_voice" not in (house.root / "bash.log").read_text()
    (house.run / "sound-request").write_text(json.dumps({"voice": True}))
    run(house, "sound")
    assert "hadash_ensure_voice" in (house.root / "bash.log").read_text().splitlines()[-1]
    assert result(house)["voice"] is True


def test_a_desktops_screen_gets_no_units_of_ours(house: House) -> None:
    laid_out(house)
    (house.run / "sound-request").write_text(json.dumps({"voice": False}))
    run(house, "sound", FAKE_USER="sam")
    assert (house.root / "bash.log").read_text().strip().endswith(" sam 0")


@pytest.mark.parametrize(("code", "reason"), [
    ("3", "not_64_bit"), ("4", "download_failed"), ("5", "wrong_download"),
    ("6", "packages_failed"), ("1", "install_failed"),
])
def test_a_failed_setup_says_why(house: House, code: str, reason: str) -> None:
    laid_out(house)
    (house.run / "sound-request").write_text(json.dumps({"voice": True}))
    assert run(house, "sound", FAKE_BASH_EXIT=code).returncode == 0
    assert result(house) == {"state": "failed", "ok": False, "reason": reason, "voice": True,
                             "at": result(house)["at"]}


def test_it_says_it_is_running_before_anything_slow(house: House) -> None:
    """The agent reports this file as it changes: the admin sees the setup
    start, not only how it ended."""
    laid_out(house)
    during = house.root / "during.json"
    house.bash = house._script(house.root / "bin" / "slow-bash",
                               f"cat {house.state}/sound-result.json > {during}")
    (house.run / "sound-request").write_text(json.dumps({"voice": True}))
    assert run(house, "sound").returncode == 0
    said = json.loads(during.read_text())
    assert said["state"] == "running" and said["voice"] is True and "ok" not in said
    assert result(house)["state"] == "done" and result(house)["ok"] is True


def _voice_dirs(root: Path, owner: str) -> subprocess.CompletedProcess:
    """lib/sound.sh's `hadash_voice_dirs` with `stat` and `chown` as the test
    says them (the tests are not root)."""
    script = (f'stat() {{ echo {owner}; }}; chown() {{ echo "chown $*" >> "{root}/chown.log"; }}; '
              f'. "{AGENT_DIR}/lib/sound.sh"; hadash_voice_dirs kiosk "{root}"')
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


def test_the_satellites_download_directories_go_to_the_user_it_runs_as(tmp_path: Path) -> None:
    """linux-voice-assistant stops at every start when it cannot write to
    wakewords/downloaded/microwakeword: root's tree, the user's two corners."""
    words = tmp_path / "lva" / "wakewords"
    (words / "internal" / "microwakeword").mkdir(parents=True)
    (words / "downloaded").mkdir()
    done = _voice_dirs(tmp_path, "root")
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "chown.log").read_text().splitlines() == [
        f"chown -hR kiosk: {words}/downloaded", f"chown -hR kiosk: {words}/custom"]
    for corner in ("downloaded", "custom"):
        assert (words / corner / "microwakeword").is_dir() and (words / corner / "openwakeword").is_dir()
    # Never the models themselves.
    assert "internal" not in (tmp_path / "chown.log").read_text()


def test_directories_that_are_the_users_already_are_not_walked_again(tmp_path: Path) -> None:
    """Once they are the user's, what is in them is the user's to arrange:
    root changes nothing there, and makes nothing there."""
    words = tmp_path / "lva" / "wakewords"
    (words / "downloaded").mkdir(parents=True)
    (words / "custom").mkdir()
    done = _voice_dirs(tmp_path, "kiosk")
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "chown.log").exists()
    assert list((words / "downloaded").iterdir()) == []


def test_a_link_where_a_directory_goes_is_refused_and_no_satellite_is_nothing_to_do(
        tmp_path: Path) -> None:
    assert _voice_dirs(tmp_path, "root").returncode == 0  # not installed
    words = tmp_path / "lva" / "wakewords"
    words.mkdir(parents=True)
    (words / "downloaded").symlink_to(tmp_path)
    assert _voice_dirs(tmp_path, "root").returncode != 0
    assert not (tmp_path / "chown.log").exists()


def test_every_setup_of_the_satellite_ends_with_its_directories_right() -> None:
    """Outside the "already this version" test: an install from before puts
    itself right at the next setup."""
    text = (AGENT_DIR / "lib" / "sound.sh").read_text()
    ensure = text[text.index("hadash_ensure_voice() {"):]
    assert ensure.index('echo "$HADASH_VOICE_COMMIT" > "$root/VERSION"\n  fi') < ensure.index(
        'hadash_voice_dirs "$user" "$root" || return 1')
    assert "alsa-utils" in text.split("HADASH_SOUND_PACKAGES=(")[1].split(")")[0]


# --- the satellite asks Home Assistant for nothing (#258) ----------------------------

#: The lines of linux-voice-assistant 2.1.1's satellite.py this is about, as
#: the pinned commit has them.
SATELLITE = '''\
        elif isinstance(msg, SubscribeHomeassistantServicesRequest):
            # Home Assistant accepts actions from now on, so the timer list it kept while LVA was away can be read
            self._request_timer_list()

        elif isinstance(msg, HomeassistantActionResponse):
            pass

    def _request_timer_list(self) -> None:
        call_id = self.state.timer_sync.start_request()
        self.send_messages([TimerSync.get_timers_request(call_id)])

    def wakeup(self, wake_word, detection=None) -> None:
        self._pipeline_active = True
        self._emit(LVAEvent.WAKE_WORD_DETECTED, self._detection_event_data(detection))
        self.duck()
'''
HANDOFF = (
    '        if __import__("os").path.exists("/run/hadash/voice-realtime"):'
    '  # Homeframe: realtime voice (#241)\n'
    "            self._pipeline_active = False\n"
    "            self._emit(LVAEvent.IDLE)\n"
    "            return\n")


def _no_actions(root: Path, live: str = "1") -> subprocess.CompletedProcess:
    script = (f'systemctl() {{ echo "$*" >> "{root}/systemctl.log"; }}; '
              f'. "{AGENT_DIR}/lib/sound.sh"; hadash_voice_no_actions "{root}" {live}')
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


def _satellite(root: Path, text: str = SATELLITE) -> Path:
    source = root / "lva" / "linux_voice_assistant" / "satellite.py"
    source.parent.mkdir(parents=True)
    source.write_text(text)
    return source


def test_the_satellite_no_longer_asks_home_assistant_for_its_timer_list(tmp_path: Path) -> None:
    """The one Home Assistant action it sends, at every connect, is what Home
    Assistant refuses with a repair: the call goes, the rest stays, and a
    running satellite is started again once."""
    source = _satellite(tmp_path)
    done = _no_actions(tmp_path)
    assert done.returncode == 0, done.stderr
    text = source.read_text()
    assert "            self._request_timer_list()\n" not in text
    assert text == SATELLITE.replace(
        "            self._request_timer_list()",
        "            pass  # Homeframe: no Home Assistant action here (#258)").replace(
        "detection))\n", "detection))\n" + HANDOFF)
    assert "def _request_timer_list(self)" in text  # only the call
    # Started again for each change to its source (the two run together).
    assert (tmp_path / "systemctl.log").read_text().split() == [
        "try-restart", "hadash-voice.service"] * 2
    assert list(source.parent.iterdir()) == [source]
    # Again: nothing changes, and nothing is started again.
    (tmp_path / "systemctl.log").unlink()
    assert _no_actions(tmp_path).returncode == 0
    assert source.read_text() == text
    assert not (tmp_path / "systemctl.log").exists()


def test_the_satellite_hands_its_wake_word_to_realtime_voice_only_with_the_flag(
        tmp_path: Path) -> None:
    """Realtime voice (#241): after it tells the peripherals it heard its wake
    word, a satellite whose screen has realtime voice starts no Home
    Assistant pipeline; the lines go in once, after the announcement."""
    source = _satellite(tmp_path)
    assert _no_actions(tmp_path).returncode == 0
    text = source.read_text()
    assert text.count("Homeframe: realtime voice (#241)") == 1
    wake = text[text.index("    def wakeup"):]
    assert wake.index("WAKE_WORD_DETECTED") < wake.index("voice-realtime") < wake.index(
        "self.duck()")
    assert _no_actions(tmp_path).returncode == 0
    assert source.read_text() == text
    # The agent's own check reads the same mark.
    from hadash_agent.voice import HANDOFF_MARK

    assert HANDOFF_MARK in text


def test_a_satellite_without_the_wake_word_line_is_an_error(tmp_path: Path) -> None:
    source = _satellite(tmp_path, SATELLITE.split("    def wakeup")[0])
    assert _no_actions(tmp_path).returncode != 0
    assert "voice-realtime" not in source.read_text()


def test_an_image_being_built_starts_nothing_and_no_satellite_is_nothing_to_do(
        tmp_path: Path) -> None:
    assert _no_actions(tmp_path).returncode == 0  # not installed
    source = _satellite(tmp_path)
    assert _no_actions(tmp_path, live="0").returncode == 0
    assert "self._request_timer_list()" not in source.read_text()
    assert not (tmp_path / "systemctl.log").exists()


def test_a_source_this_does_not_know_is_an_error_not_a_guess(tmp_path: Path) -> None:
    """A new pin whose satellite.py reads otherwise must be looked at again:
    the setup says it failed instead of running a satellite that may ask."""
    source = _satellite(tmp_path, "def other():\n    return 1\n")
    assert _no_actions(tmp_path).returncode != 0
    assert source.read_text() == "def other():\n    return 1\n"
    assert not (tmp_path / "systemctl.log").exists()


def test_every_setup_of_the_satellite_takes_the_call_out() -> None:
    """Outside the "already this version" test, and before the unit starts."""
    text = (AGENT_DIR / "lib" / "sound.sh").read_text()
    ensure = text[text.index("hadash_ensure_voice() {"):]
    assert ensure.index('echo "$HADASH_VOICE_COMMIT" > "$root/VERSION"\n  fi') < ensure.index(
        'hadash_voice_no_actions "$root" "$live" || return 1') < ensure.index(
        "systemctl enable --now hadash-voice.path")


def test_without_the_library_nothing_is_run(house: House) -> None:
    (house.run / "sound-request").write_text(json.dumps({"voice": False}))
    run(house, "sound")
    assert result(house)["reason"] == "no_bundle"
    assert not (house.root / "bash.log").exists()


def test_the_browser_may_use_the_microphone_on_the_servers_address_only(house: House) -> None:
    house.trust.mkdir(parents=True, exist_ok=True)
    (house.trust / "update.json").write_text(json.dumps(
        {"server": "http://192.0.2.10:8099", "addresses": ["http://192.0.2.99:8099"]}))
    house.config.write_text('[server]\nurl = "https://homeframe.example/"\ndevice_token = "t"\n')
    # Not set up for sound: no policy at all.
    assert run(house, "media-policy").returncode == 0
    assert not house.policy.exists()
    (house.trust / "sound").write_text("")
    assert run(house, "media-policy").returncode == 0
    policy = json.loads((house.policy / "homeframe-media.json").read_text())
    origins = ["http://192.0.2.10:8099", "https://homeframe.example"]
    assert policy == {
        "AudioCaptureAllowedUrls": origins,
        "VideoCaptureAllowedUrls": origins,
        # Only the plain-http address needs to be called secure; an address
        # the server had before is not named anywhere.
        "OverrideSecurityRestrictionsOnInsecureOrigin": ["http://192.0.2.10:8099"],
    }


def test_an_address_that_is_not_one_is_never_written(house: House) -> None:
    house.trust.mkdir(parents=True, exist_ok=True)
    (house.trust / "sound").write_text("")
    (house.trust / "update.json").write_text(json.dumps({"server": "javascript:alert(1)"}))
    house.config.write_text('[server]\nurl = "http://*"\n')
    assert run(house, "media-policy").returncode == 0
    assert not house.policy.exists()


def test_the_library_keeps_only_the_wake_words_it_may_ship() -> None:
    text = (AGENT_DIR / "lib" / "sound.sh").read_text()
    assert "HADASH_VOICE_WORDS=(okay_nabu hey_jarvis hey_mycroft alexa stop)" in text
    from hadash_agent import voice

    assert set(voice.WAKE_WORDS) | {"stop"} == {"okay_nabu", "hey_jarvis", "hey_mycroft",
                                                "alexa", "stop"}
    # The satellite is one commit, checked by its hash, and its packages by theirs.
    assert "sha256sum -c" in text and "--require-hashes" in text
    lock = (AGENT_DIR / "voice" / "requirements.txt").read_text()
    pinned = [line for line in lock.splitlines() if line and line[0].isalpha()]
    assert pinned and all("==" in line for line in pinned) and "--hash=sha256:" in lock
