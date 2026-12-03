"""The guided Pi setup's server side, against fakes (no Pi, no network).

What it pins: progress is the installer's own markers and never goes back; a
Pi is found by `<name>.local` before its bare name, and a Pi that answers but
takes no SSH is told apart from one that is not there; this server's key is
made once and kept in the secret store; signing in leaves that key on the Pi,
proves it, and never puts the password on a command line; and the guide's
questions (rotation, time zone, a restart) reach install.sh only when asked.
"""

from __future__ import annotations

import socket
import struct
from pathlib import Path

import pytest

from homeframe.provision import find, stages
from homeframe.provision.install import install_agent, install_command
from homeframe.provision.probe import ProbeError
from homeframe.provision.serverkey import SERVER_KEY, authorize_command, public_line, server_key
from homeframe.provision.signin import grant_sudo_command, sign_in
from homeframe.storage.secrets import SecretStore

# --- progress -----------------------------------------------------------------


def test_progress_follows_the_markers_and_never_goes_back() -> None:
    at = None
    for marker in ["clock", "packages", "user", "recovery", "wifi", "journal", "agent"]:
        at = stages.advance(at, stages.MARKERS.get(marker))
    # `journal` is a recovery marker printed after `wifi`: not a step back.
    assert at == "agent"
    assert stages.advance(at, "not-a-step") == "agent"


def test_the_board_ticks_what_has_started_and_waits_on_the_rest() -> None:
    marks = {s["id"]: s["state"] for s in stages.board("wifi", "running", restart=False)}
    assert marks["prepare"] == marks["packages"] == marks["recovery"] == "done"
    assert marks["wifi"] == "running"
    assert marks["cursor"] == "waiting"
    # A re-run against a wall does not restart the Pi, so it is not listed.
    assert "restart" not in marks


def test_a_failure_lands_on_the_step_that_was_running() -> None:
    marks = {s["id"]: s["state"] for s in stages.board("packages", "failed", restart=True)}
    assert marks["prepare"] == "done"
    assert marks["packages"] == "failed"
    assert marks["restart"] == "waiting"


def test_an_agent_that_did_not_come_up_is_the_check_failing() -> None:
    board = stages.board("connect", "finished-with-warnings", restart=True)
    marks = {s["id"]: s["state"] for s in board}
    assert marks["display"] == "done"
    assert marks["connect"] == "failed"
    assert marks["restart"] == "waiting"


def test_every_marker_install_sh_prints_is_a_step_or_deliberately_not() -> None:
    script = (Path(__file__).resolve().parents[3] / "agent" / "install.sh").read_text()
    printed = {
        line.split('"==> ', 1)[1].split()[0].rstrip('"')
        for line in script.splitlines()
        if 'echo "==> ' in line
    }
    assert printed - set(stages.MARKERS) == set(), "a marker the guide would never tick"
    # Never a token on a marker: they are logged and shown.
    assert "==> kiosk enabled for" not in script


# --- finding ------------------------------------------------------------------


def test_a_name_is_asked_as_dot_local_first() -> None:
    assert find.candidates("kitchen-screen") == ["kitchen-screen.local", "kitchen-screen"]
    assert find.candidates("192.0.2.40") == ["192.0.2.40"]
    assert find.candidates("pi.lan") == ["pi.lan"]


def _answer(name: str, address: str) -> bytes:
    header = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0)
    labels = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    return header + labels + struct.pack(">HHIH", 1, 0x8001, 120, 4) + socket.inet_aton(address)


def test_an_mdns_answer_is_read_for_the_name_asked() -> None:
    answer = _answer("kitchen-screen.local", "192.0.2.40")
    assert find.parse_a(answer, "kitchen-screen.local") == "192.0.2.40"
    assert find.parse_a(_answer("other.local", "192.0.2.41"), "kitchen-screen.local") == ""
    assert find.parse_a(b"\x00", "x.local") == ""


@pytest.mark.asyncio
async def test_found_but_not_taking_ssh_is_its_own_answer(monkeypatch) -> None:
    async def resolve(name):
        return "192.0.2.40" if name == "kitchen-screen.local" else ""

    async def closed(_address, _port=22):
        return ""

    monkeypatch.setattr(find, "resolve", resolve)
    monkeypatch.setattr(find, "knock", closed)
    found = (await find.find_host("kitchen-screen")).to_public()
    assert found == {
        "name": "kitchen-screen.local", "found": True, "address": "192.0.2.40",
        "ssh": False, "banner": "",
    }


@pytest.mark.asyncio
async def test_not_there_is_an_answer_not_an_error(monkeypatch) -> None:
    async def nothing(_name):
        return ""

    monkeypatch.setattr(find, "resolve", nothing)
    found = (await find.find_host("kitchen-screen")).to_public()
    assert found["found"] is False and found["ssh"] is False


# --- this server's key --------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> SecretStore:
    return SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")


def test_the_server_key_is_made_once_and_kept_encrypted(store: SecretStore, tmp_path: Path) -> None:
    first = public_line(store)
    assert first.startswith("ssh-ed25519 ") and first.endswith(" hadash-server")
    assert public_line(store) == first
    assert store.has(SERVER_KEY)
    # Encrypted at rest: the private key's armor is not in the file.
    assert b"PRIVATE KEY" not in (tmp_path / "secrets.enc").read_bytes()


def test_authorizing_matches_on_the_key_not_the_comment() -> None:
    command = authorize_command("ssh-ed25519 AAAAkeybody hadash-server")
    assert "grep -qF AAAAkeybody" in command
    assert "chmod 600 ~/.ssh/authorized_keys" in command


# --- signing in ---------------------------------------------------------------


class Result:
    def __init__(self, stdout: str = "", exit_status: int = 0) -> None:
        self.stdout, self.stderr, self.exit_status = stdout, "", exit_status


class Pi:
    """A Pi that records what it is asked, and how it was signed in to."""

    def __init__(self, *, sudo: bool = True, refuse_key: bool = False) -> None:
        self.sudo = sudo
        self.refuse_key = refuse_key
        self.commands: list[str] = []
        self.inputs: list[str | None] = []
        self.logins: list[dict] = []

    async def connect(self, _host, **options):
        self.logins.append(options)
        if self.refuse_key and "password" not in options and "client_keys" in options:
            raise PermissionError("Permission denied (publickey)")
        return self

    async def run(self, command, check=False, input=None):  # noqa: A002 — asyncssh's name
        self.commands.append(command)
        self.inputs.append(input)
        if "authorized_keys" in command:
            return Result("authorized")
        if command == "sudo -n true":
            return Result(exit_status=0 if self.sudo else 1)
        if "sudo -S" in command:
            self.sudo = True
            return Result()
        return Result()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


@pytest.mark.asyncio
async def test_sign_in_leaves_the_key_and_proves_it(store: SecretStore) -> None:
    pi = Pi()
    done = await sign_in(
        "kitchen-screen.local", "alex", public_line=public_line(store),
        server_key=server_key(store), password="pw-not-logged", connect=pi.connect,
    )
    assert done.key_installed and done.can_sudo and not done.sudo_granted
    # The second sign-in carries no password: the key alone has to work.
    assert "password" in pi.logins[0]
    assert "password" not in pi.logins[1] and pi.logins[1]["client_keys"]


@pytest.mark.asyncio
async def test_a_missing_sudo_rule_is_granted_with_the_password_on_stdin(
    store: SecretStore,
) -> None:
    pi = Pi(sudo=False)
    done = await sign_in(
        "pi.lan", "alex", public_line=public_line(store), server_key=server_key(store),
        password="pw-not-logged", connect=pi.connect,
    )
    assert done.sudo_granted and done.can_sudo
    assert all("pw-not-logged" not in command for command in pi.commands)
    assert "pw-not-logged\n" in pi.inputs


@pytest.mark.asyncio
async def test_a_key_that_does_not_work_after_saving_says_so(store: SecretStore) -> None:
    pi = Pi(refuse_key=True)
    with pytest.raises(ProbeError) as caught:
        await sign_in(
            "pi.lan", "alex", public_line=public_line(store), server_key=server_key(store),
            password="pw-secret-x", connect=pi.connect,
        )
    assert caught.value.code == "key_refused"
    assert "pw-secret-x" not in str(caught.value)


def test_the_sudo_rule_refuses_a_user_name_that_is_more_than_a_name() -> None:
    with pytest.raises(ProbeError):
        grant_sudo_command("pi; rm -rf /")
    command = grant_sudo_command("alex")
    assert "visudo -cf" in command and "/etc/sudoers.d/010-hadash-alex" in command


# --- the guide's questions reach install.sh -----------------------------------


def test_rotation_and_time_zone_are_passed_only_when_asked() -> None:
    plain = install_command(panel_id="k", server_url="http://s", kiosk_url=None, desktop_user="")
    assert "--rotate" not in plain and "--timezone" not in plain
    asked = install_command(
        panel_id="k", server_url="http://s", kiosk_url=None, desktop_user="",
        rotate=90, timezone="Europe/London",
    )
    assert "--rotate 90" in asked and "--timezone Europe/London" in asked
    # 0 is an answer ("not turned"), not an absence.
    assert "--rotate 0" in install_command(
        panel_id="k", server_url="http://s", kiosk_url=None, desktop_user="", rotate=0
    )
    # Mirrored: the transform's own name, which install.sh takes as it is.
    assert "--rotate flipped-90" in install_command(
        panel_id="k", server_url="http://s", kiosk_url=None, desktop_user="", rotate="flipped-90"
    )


class Installing(Pi):
    def __init__(self, log: str) -> None:
        super().__init__()
        self.log = log
        self.uploaded: dict = {}

    async def run(self, command, check=False, input=None):  # noqa: A002
        self.commands.append(command)
        answers = {
            "device-tree/model": "Raspberry Pi 4 Model B",
            "sudo -n true": "yes",
            "list-unit-files": "no",
            "systemctl is-active hadash-agent": "active",
            "hadash-install.rc": "0",
            "hadash-install.log": self.log,
        }
        for needle, value in answers.items():
            if needle in command:
                return Result(value)
        return Result()

    def start_sftp_client(self):
        sink = self.uploaded

        class File:
            async def write(self, payload):
                sink["payload"] = payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_e):
                return False

        class Sftp:
            def open(self, _path, _mode):
                return File()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_e):
                return False

        return Sftp()


@pytest.fixture
def agent_source(tmp_path: Path) -> Path:
    source = tmp_path / "agent"
    source.mkdir()
    (source / "install.sh").write_text("#!/usr/bin/env bash\n")
    return source


@pytest.mark.asyncio
async def test_a_new_pi_is_restarted_once_and_says_each_step(agent_source: Path) -> None:
    pi = Installing("==> clock\n==> packages\n==> wifi\n==> units\n==> cursor\n==> display\n")
    reached: list[str] = []
    result = await install_agent(
        "pi.lan", "alex", panel_id="kitchen", server_url="http://s", device_token="t",
        source=agent_source, connect=pi.connect, poll_seconds=0,
        on_stage=reached.append, reboot=True, rotate=90,
    )
    assert reached[0] == "prepare"
    assert {"packages", "wifi", "boot", "cursor", "display", "connect", "restart"} <= set(reached)
    assert result.rebooted
    assert any("systemctl reboot" in c for c in pi.commands)
    # Restarting the Pi is the kiosk's start, so it is not also restarted by hand.
    assert not any("restart hadash-kiosk" in c for c in pi.commands)
    assert any("--rotate 90" in c for c in pi.commands)


@pytest.mark.asyncio
async def test_a_re_run_restarts_the_screen_and_never_the_pi(agent_source: Path) -> None:
    pi = Installing("==> packages\n")
    result = await install_agent(
        "pi.lan", "alex", panel_id="kitchen", server_url="http://s", device_token="t",
        source=agent_source, connect=pi.connect, poll_seconds=0,
    )
    assert not result.rebooted
    assert not any("systemctl reboot" in c for c in pi.commands)
    assert any("systemctl restart hadash-kiosk" in c for c in pi.commands)
