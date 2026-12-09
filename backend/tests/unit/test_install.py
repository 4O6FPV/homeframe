"""Installing the agent onto a panel from the admin.

The probe answers what a machine is; this acts on those answers. Most of what
is protected here is that it acts on the *probe's* answers rather than on
defaults — the `--desktop-user` decision especially, which is what made the
kitchen panel unrecoverable twice — and that it refuses rather than starts a
job it cannot finish.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from homeframe.provision.install import (
    AGENT_DIR,
    InstallError,
    build_tarball,
    devtools_command,
    install_agent,
    install_command,
)


@pytest.fixture
def agent_source(tmp_path: Path) -> Path:
    source = tmp_path / "agent"
    (source / "hadash_agent").mkdir(parents=True)
    (source / "hadash_agent" / "__init__.py").write_text('__version__ = "9.9.9"\n')
    (source / "install.sh").write_text("#!/usr/bin/env bash\necho installed\n")
    # The things that make a source tree bigger than the thing it describes.
    (source / "hadash_agent" / "__pycache__").mkdir()
    (source / "hadash_agent" / "__pycache__" / "x.cpython-311.pyc").write_bytes(b"\x00" * 4096)
    (source / ".venv" / "lib").mkdir(parents=True)
    (source / ".venv" / "lib" / "big").write_bytes(b"\x00" * 200_000)
    return source


class FakeResult:
    def __init__(self, stdout: str = "", exit_status: int = 0) -> None:
        self.stdout = stdout
        self.stderr = ""
        self.exit_status = exit_status


class FakeSftpFile:
    def __init__(self, sink: dict) -> None:
        self._sink = sink

    async def write(self, payload):
        self._sink["payload"] = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


class FakeSftp:
    def __init__(self, sink: dict) -> None:
        self._sink = sink

    def open(self, path, _mode):
        self._sink["path"] = path
        return FakeSftpFile(self._sink)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


class FakeConnection:
    """Answers probe facts and records everything the installer runs."""

    def __init__(self, answers: dict[str, str], *, fails: str | None = None) -> None:
        self.answers = answers
        self.fails = fails
        self.commands: list[str] = []
        self.uploaded: dict = {}

    async def run(self, command, check=False):
        self.commands.append(command)
        if self.fails and self.fails in command:
            return FakeResult("boom\nsomething went wrong", exit_status=1)
        for needle, value in self.answers.items():
            if needle in command:
                return FakeResult(value)
        return FakeResult("")

    def start_sftp_client(self):
        return FakeSftp(self.uploaded)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def connector(connection):
    async def connect(_host, **_options):
        return connection

    return connect


def a_pi(**overrides) -> dict:
    answers = {
        "device-tree/model": "Raspberry Pi 5 Model B Rev 1.0",
        "sudo -n true": "yes",
        "list-unit-files": "no",
        "systemctl is-active hadash-agent": "active",
        "--remote-debugging-port": "no",
        # The installer runs detached and leaves its exit status in a file.
        # A fake that never writes one polls until the timeout, which is what
        # the real Pi 3 taught: the watcher and the work are separate now.
        "hadash-install.rc": "0",
        "hadash-install.log": "==> packages\n==> units\n",
    }
    answers.update(overrides)
    return answers


async def run_install(connection, agent_source, **kwargs):
    kwargs.setdefault("poll_seconds", 0)
    return await install_agent(
        "pi.lan",
        "pi",
        panel_id="bedroom",
        server_url="http://192.0.2.71:8080",
        source=agent_source,
        connect=connector(connection),
        **kwargs,
    )


# --- the tarball -----------------------------------------------------------


def test_it_does_not_ship_somebody_elses_virtualenv(agent_source: Path) -> None:
    """A `.venv` from the machine that built the image is tens of megabytes
    over SSH to a Pi Zero, and `__pycache__` compiled for the wrong
    architecture is worse than useless on the far end."""
    names = _names(build_tarball(agent_source))

    assert "agent/hadash_agent/__init__.py" in names
    assert "agent/install.sh" in names
    assert not [n for n in names if ".venv" in n]
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]


def test_the_tarball_is_owned_by_root_not_by_whoever_built_the_image(
    agent_source: Path,
) -> None:
    # A uid that does not exist on the Pi leaves files owned by a number, which
    # is the sort of thing somebody finds a year later and cannot explain.
    with tarfile.open(fileobj=io.BytesIO(build_tarball(agent_source))) as archive:
        assert {member.uname for member in archive.getmembers()} == {"root"}


def test_a_missing_agent_source_says_so_rather_than_shipping_nothing(
    tmp_path: Path,
) -> None:
    with pytest.raises(InstallError) as caught:
        build_tarball(tmp_path / "not-here")
    assert caught.value.code == "no_agent_source"


def test_the_default_source_is_not_the_working_directory() -> None:
    """`Path("") or fallback` resolves to `Path(".")`, which is truthy.

    Written that way first, it would have tarred up whatever directory the
    server happened to be started from and installed *that* onto a panel.
    """
    assert AGENT_DIR != Path()
    assert AGENT_DIR.name == "agent"


# --- the command it builds -------------------------------------------------


def test_a_desktop_machine_is_installed_as_its_own_user() -> None:
    """The decision that has cost this project the most.

    A Pi already running a desktop brings X's DPMS with it, and installing our
    own compositor beside it leaves two things fighting over one screen — the
    state the kitchen panel was in when a tap would not wake it.
    """
    command = install_command(
        panel_id="bedroom",
        server_url="http://s:8080",
        kiosk_url=None,
        desktop_user="piuser",
    )
    assert "--desktop-user piuser" in command


def test_a_bare_machine_gets_no_desktop_user_flag() -> None:
    command = install_command(
        panel_id="bedroom", server_url="http://s:8080", kiosk_url=None, desktop_user=""
    )
    assert "--desktop-user" not in command


def test_a_hostile_panel_id_cannot_smuggle_a_second_command() -> None:
    # The panel id reaches a root shell on the far end.
    command = install_command(
        panel_id="a; rm -rf /", server_url="http://s:8080", kiosk_url=None, desktop_user=""
    )
    assert "; rm -rf /" not in command.replace("'a; rm -rf /'", "")


def test_the_devtools_patch_does_not_apply_itself_twice() -> None:
    # This gets re-run. Adding the flag on every install would end with a
    # launcher carrying twenty copies of it.
    assert "grep -q -- --remote-debugging-port" in devtools_command()


# --- installing ------------------------------------------------------------


@pytest.mark.asyncio
async def test_it_installs_and_verifies(agent_source: Path) -> None:
    connection = FakeConnection(a_pi(loginctl="piuser"))
    result = await run_install(connection, agent_source)

    assert result.agent_active is True
    assert result.steps[:3] == ["uploaded", "unpacked", "installed"]
    assert any("install.sh" in c for c in connection.commands)
    assert connection.uploaded["payload"]


@pytest.mark.asyncio
async def test_a_wall_on_our_own_kiosk_is_not_reinstalled_as_a_desktop(
    agent_source: Path,
) -> None:
    # Console autologin on tty1 beside our kiosk (the desk, 2026-11-29): the
    # agent already runs as hadash, so the reinstall stays `own`.
    connection = FakeConnection(
        a_pi(loginctl="piuser", **{"-p User --value hadash-agent": "hadash"})
    )
    result = await run_install(connection, agent_source)

    installs = [c for c in connection.commands if "install.sh" in c]
    assert "--desktop-user" not in installs[0]
    assert result.kiosk_mode == "own"


@pytest.mark.asyncio
async def test_it_takes_the_desktop_user_from_the_probe_not_from_a_default(
    agent_source: Path,
) -> None:
    # The whole reason the probe exists: nobody is asked, and nobody guesses.
    connection = FakeConnection(a_pi(loginctl="piuser"))
    await run_install(connection, agent_source)

    installs = [c for c in connection.commands if "install.sh" in c]
    assert "--desktop-user piuser" in installs[0]


@pytest.mark.asyncio
async def test_a_bare_machine_is_installed_with_its_own_kiosk(
    agent_source: Path,
) -> None:
    connection = FakeConnection(a_pi())
    result = await run_install(connection, agent_source)

    installs = [c for c in connection.commands if "install.sh" in c]
    assert "--desktop-user" not in installs[0]
    assert result.kiosk_mode == "own"


@pytest.mark.asyncio
async def test_it_refuses_rather_than_stopping_halfway(agent_source: Path) -> None:
    """No passwordless sudo means the install cannot finish.

    Starting anyway leaves a panel in a state nobody chose, which is worse than
    not starting — and the person who would notice is not standing at it.
    """
    connection = FakeConnection(a_pi(**{"sudo -n true": "no"}))

    with pytest.raises(InstallError) as caught:
        await run_install(connection, agent_source)

    assert caught.value.code == "no_sudo"
    assert not any("install.sh" in c for c in connection.commands)


@pytest.mark.asyncio
async def test_a_failing_step_reports_what_the_panel_said(
    agent_source: Path,
) -> None:
    # The stages before the installer still fail through their exit status —
    # only the installer itself is detached, and its failures come back through
    # the status file instead (see below).
    connection = FakeConnection(a_pi(), fails="tar -xzf")

    with pytest.raises(InstallError) as caught:
        await run_install(connection, agent_source)

    assert "something went wrong" in str(caught.value)


@pytest.mark.asyncio
async def test_a_finished_script_is_not_a_running_service(agent_source: Path) -> None:
    """The installer exiting zero says nothing about the unit.

    An agent ordered after `graphical.target` but wanted by
    `multi-user.target` is a dependency cycle; systemd resolves it by deleting
    a job, and the unit ends up `enabled` and `inactive (dead)` with no journal
    entries at all. The script that produced that exits perfectly happily.
    """
    connection = FakeConnection(a_pi(**{"systemctl is-active hadash-agent": "inactive"}))
    result = await run_install(connection, agent_source)

    assert result.agent_active is False
    assert any("not active" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_it_opens_the_devtools_port_on_someone_elses_kiosk(
    agent_source: Path,
) -> None:
    # Ordered so the launcher patch is matched before the probe's own question
    # about the same flag — both commands mention `--remote-debugging-port`.
    connection = FakeConnection({
        "launch_chromium.sh": "added",
        **a_pi(loginctl="piuser"),
    })
    result = await run_install(connection, agent_source)

    assert "devtools-port-added" in result.steps


@pytest.mark.asyncio
async def test_it_leaves_no_copy_of_itself_in_tmp(agent_source: Path) -> None:
    # Otherwise every panel we ever touch keeps the agent source in a
    # world-readable /tmp.
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source)

    assert any(
        c.startswith("sudo -n rm -rf /tmp/hadash-agent-install")
        for c in connection.commands
    )


@pytest.mark.asyncio
async def test_it_says_what_it_is_doing_while_it_does_it(agent_source: Path) -> None:
    # Installing onto a Pi Zero from a slow card takes minutes. A browser
    # showing nothing for that long is a browser somebody reloads.
    seen: list[str] = []
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source, on_progress=seen.append)

    assert len(seen) >= 4
    assert any("agent" in message.lower() for message in seen)


def _names(payload: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
        return archive.getnames()


# --- surviving the client going away ---------------------------------------


@pytest.mark.asyncio
async def test_the_install_outlives_the_connection_that_started_it(
    agent_source: Path,
) -> None:
    """The first real install died halfway for exactly this reason.

    Run as a plain remote command, the installer's lifetime is the SSH
    channel's: when the client went away it took a SIGHUP with it, and a Pi 3
    was left with a venv, no config and no unit. A half-installed panel is the
    state `install.sh`'s sudo check exists to prevent, reached from a direction
    that check cannot see — and a closed browser tab or a restarted server
    would do the same.
    """
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source)

    started = [c for c in connection.commands if "install.sh" in c and "setsid" in c]
    assert started, "the installer must be detached from the session"
    assert "nohup" in started[0]
    assert "< /dev/null" in started[0], "stdin must not hold the channel open"


@pytest.mark.asyncio
async def test_it_reports_the_installers_own_steps_as_they_happen(
    agent_source: Path,
) -> None:
    # Detaching means the output goes to a file rather than back down the
    # channel, so progress has to be read from it — otherwise a fifteen-minute
    # apt on a slow card is a screen that has simply stopped.
    seen: list[str] = []
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source, on_progress=seen.append)

    assert "packages" in seen
    assert "units" in seen


@pytest.mark.asyncio
async def test_a_nonzero_exit_is_read_from_the_status_file(
    agent_source: Path,
) -> None:
    # The command that *starts* a detached process succeeds whatever the
    # process then does, so the installer's own exit code has to be read back
    # rather than inferred from the launch.
    connection = FakeConnection({
        **a_pi(),
        "hadash-install.rc": "2",
        "hadash-install.log": "==> packages\nE: Unable to locate package chromium\n",
    })

    with pytest.raises(InstallError) as caught:
        await run_install(connection, agent_source)

    assert "exited 2" in str(caught.value)
    assert "Unable to locate package" in str(caught.value)


@pytest.mark.asyncio
async def test_a_timeout_says_the_install_may_still_be_running(
    agent_source: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Because it is. That is the point of detaching it.

    Telling somebody it failed when it is still working would have them re-run
    it against a machine mid-install.
    """
    # The wait counts a poll of 0 as a millisecond, so the half hour it allows
    # was 1.8 million polls: 50 to 60 s of one worker, the slowest test in the
    # suite. Twenty polls time out the same way.
    from homeframe.provision import remote

    monkeypatch.setattr(remote, "INSTALL_TIMEOUT", 0.02)
    connection = FakeConnection({**a_pi(), "hadash-install.rc": ""})

    with pytest.raises(InstallError) as caught:
        await install_agent(
            "pi.lan", "pi", panel_id="bedroom", server_url="http://s:8080",
            source=agent_source, connect=connector(connection),
            poll_seconds=0,
        )

    assert caught.value.code == "timeout"
    assert "still" in str(caught.value)


@pytest.mark.asyncio
async def test_it_can_clear_a_tree_the_last_run_left_owned_by_root(
    agent_source: Path,
) -> None:
    """The second install failed where the first could not.

    `install.sh` runs `pip install` as root inside the uploaded tree, which
    leaves `build/` and `*.egg-info/` owned by root. The re-run's unprivileged
    `rm -rf` cannot clear those, so unpack failed — and the first install had
    nothing to delete, so nothing showed it. Being re-runnable is the whole
    recovery story for a half-finished install.
    """
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source)

    unpack = [c for c in connection.commands if "tar -xzf" in c]
    assert unpack and unpack[0].startswith("sudo -n rm -rf")

    cleanup = [c for c in connection.commands if "rm -rf" in c and "tar -xzf" not in c]
    assert cleanup and all(c.startswith("sudo -n rm -rf") for c in cleanup)


# --- the token --------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_token_reaches_the_panel(agent_source: Path) -> None:
    """Without this, provisioning did not provision anything.

    The server minted a token, used it only to build the kiosk URL, and left
    `device_token = "CHANGE-ME"` in the agent's config — so every install still
    ended with somebody opening an SSH session to paste it in, which is the one
    thing this exists to delete. Found by installing onto a real desk Pi and
    reading the file it wrote.
    """
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source, device_token="s3cret-token")

    install = next(c for c in connection.commands if "install.sh" in c and "setsid" in c)
    assert "HADASH_DEVICE_TOKEN=" in install


@pytest.mark.asyncio
async def test_the_token_is_never_an_argument(agent_source: Path) -> None:
    # `/proc/<pid>/cmdline` is world-readable, so a token passed as an argument
    # is one any local user on the panel can read for as long as the install
    # runs. It goes through the environment instead.
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source, device_token="s3cret-token")

    install = next(c for c in connection.commands if "install.sh" in c and "setsid" in c)
    assert "--token" not in install
    assert "env HADASH_DEVICE_TOKEN=" in install


@pytest.mark.asyncio
async def test_the_discovery_secret_travels_in_the_environment(agent_source: Path) -> None:
    """security-3: the proof an agent demands from a discovered host is a
    per-install secret install.sh writes into the toml. It rides the same
    environment channel as the token — never argv, which is world-readable
    for as long as the install runs."""
    connection = FakeConnection(a_pi())
    await run_install(
        connection, agent_source, device_token="s3cret-token",
        discovery_secret="shared-discovery-secret",
    )

    install = next(c for c in connection.commands if "install.sh" in c and "setsid" in c)
    assert "HADASH_DISCOVERY_SECRET=shared-discovery-secret" in install
    assert "HADASH_DEVICE_TOKEN=s3cret-token" in install
    argv_part = install.split("install.sh", 1)[1]
    assert "shared-discovery-secret" not in argv_part, "never an argv token"


@pytest.mark.asyncio
async def test_it_starts_the_agent_once_there_is_nothing_left_to_fill_in(
    agent_source: Path,
) -> None:
    # `install.sh` stops short of starting, because historically the config
    # still needed a token by hand and an agent that cannot authenticate only
    # fills a journal. With the token written, a panel that needs one more
    # command is not provisioned.
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source, device_token="s3cret-token")

    assert any("systemctl restart hadash-agent" in c for c in connection.commands)


@pytest.mark.asyncio
async def test_it_does_not_start_an_agent_that_cannot_authenticate(
    agent_source: Path,
) -> None:
    # No token means the config still says CHANGE-ME. Starting then produces a
    # restart loop and a journal full of 401s, which looks like a broken panel
    # rather than an unfinished one.
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source)

    assert not any("systemctl restart hadash-agent" in c for c in connection.commands)


# --- the token switch and a failed reinstall --------------------------------


def _failing_at(log: str) -> FakeConnection:
    return FakeConnection({**a_pi(), "hadash-install.rc": "100", "hadash-install.log": log})


@pytest.mark.asyncio
async def test_a_failure_before_the_token_is_written_keeps_the_old_token(
    agent_source: Path,
) -> None:
    switched: list[int] = []
    connection = _failing_at("==> clock\n==> packages\nE: Unable to satisfy dependencies\n")
    with pytest.raises(InstallError):
        await run_install(connection, agent_source, on_token_written=lambda: switched.append(1))
    assert switched == []
    # The copy of the agent does not stay in /tmp either.
    assert any(
        c.startswith("sudo -n rm -rf /tmp/hadash-agent-install") for c in connection.commands
    )


@pytest.mark.asyncio
async def test_a_failure_after_the_token_is_written_still_switches(agent_source: Path) -> None:
    switched: list[int] = []
    connection = _failing_at("==> packages\n==> config\n==> units\n==> cursor\nboom\n")
    with pytest.raises(InstallError):
        await run_install(connection, agent_source, on_token_written=lambda: switched.append(1))
    assert switched == [1]


@pytest.mark.asyncio
async def test_a_finished_install_switches_once(agent_source: Path) -> None:
    switched: list[int] = []
    await run_install(
        FakeConnection(a_pi()), agent_source, on_token_written=lambda: switched.append(1)
    )
    assert switched == [1]


@pytest.mark.asyncio
async def test_a_finished_install_leaves_no_log_in_tmp(agent_source: Path) -> None:
    connection = FakeConnection(a_pi())
    await run_install(connection, agent_source)
    cleanup = [c for c in connection.commands if c.startswith("sudo -n rm -rf /tmp/hadash-agent")]
    assert cleanup and "/tmp/hadash-install.log" in cleanup[-1]


@pytest.mark.asyncio
async def test_a_failed_install_keeps_its_log(agent_source: Path) -> None:
    connection = _failing_at("==> packages\nE: boom\n")
    with pytest.raises(InstallError):
        await run_install(connection, agent_source)
    cleanup = [c for c in connection.commands if c.startswith("sudo -n rm -rf /tmp/hadash-agent")]
    assert cleanup and "/tmp/hadash-install.log" not in cleanup[-1]


def test_a_desktop_pi_made_a_screen_only_is_told_so() -> None:
    command = install_command(
        panel_id="frame", server_url="http://s:8080", kiosk_url=None, desktop_user="",
        replace_desktop="piuser",
    )
    assert "--replace-desktop piuser" in command and "--desktop-user" not in command
    # Running beside a desktop wins if both were somehow asked.
    both = install_command(
        panel_id="frame", server_url="http://s:8080", kiosk_url=None, desktop_user="piuser",
        replace_desktop="piuser",
    )
    assert "--replace-desktop" not in both
