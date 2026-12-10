"""Root's half of "Look inside a screen" (systemd/hadash-helper `support-logs`,
`ssh`, `ssh-expire`; #235).

The device report's system messages are fixed commands and nothing the
request can choose. Remote access is the part that matters: the agent's user
can write the request file, so only a grant signed with the server's pinned
key turns SSH on, once, while it is fresh; it lets in one dedicated user by a
key or a password hash, never touches an SSH server that was there before,
and is undone at its deadline, after a restart too.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from tests.test_root_helper import House, _openssl

AGENT_DIR = Path(__file__).resolve().parents[1]
KEY = "ssh-ed25519 " + "AAAAC3NzaC1lZDI1NTE5AAAAI" + "B" * 43
HASH = "$6$saltsaltsaltsalt$" + "h" * 86
USER = "homeframe-support"


class Screen(House):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        bin_dir = root / "bin"
        self.users = root / "users"
        self.users.mkdir()
        self.dropins, self.keys, self.sudoers = root / "sshd_config.d", root / "ssh-keys", root / "sudoers.d"
        self.sshd, self.sudo = root / "sbin" / "sshd", root / "sbin" / "sudo"
        (root / "sbin").mkdir()
        self.log = root / "commands.log"
        logged = f'echo "$(basename "$0") $*" >> {self.log}'
        # getent passwd NAME: an account there is; getent group NAME: a group
        # this system has (video is a Raspberry Pi's and a PC's; a test may
        # take one away).
        self.groups = root / "groups"
        self.groups.mkdir()
        for group in ("adm", "systemd-journal", "video"):
            (self.groups / group).write_text("")
        self.profile = root / "profile.d"
        self.getent = self._script(
            bin_dir / "getent",
            f'case "$1" in group) test -e {self.groups}/"$2" ;; *) test -e {self.users}/"$2" ;; esac')
        self.useradd = self._script(bin_dir / "useradd", f'{logged}; touch {self.users}/"${{@: -1}}"')
        self.usermod = self._script(bin_dir / "usermod", logged)
        self.chpasswd = self._script(bin_dir / "chpasswd", f'{logged}; cat > {root}/chpasswd.stdin')
        self.keygen = self._script(bin_dir / "ssh-keygen", logged)
        self.loginctl = self._script(bin_dir / "loginctl", logged)
        self.pkill = self._script(bin_dir / "pkill", logged)
        # sshd -T: what it would read, as it prints it (lower-case keys).
        self.check = self._script(
            bin_dir / "sshd-check",
            f'test -e {root}/sshd-broken && exit 1; '
            f"cat {self.dropins}/*.conf 2>/dev/null | sed 's/^ *//' | tr 'A-Z' 'a-z'")
        # systemctl: logged; is-enabled/is-active answer for an SSH server
        # that was on before us.
        self.systemctl = self._script(
            bin_dir / "systemctl2",
            f'echo "$@" >> {root}/systemctl.log\n'
            f'case "$1" in is-enabled|is-active) test -e {root}/sshd-was-on; exit $? ;; esac')
        self.apt = self._script(
            bin_dir / "apt2",
            f'echo "$@" >> {root}/apt.log\n'
            f'test -e {root}/apt-broken && exit 100\n'
            f'case "$*" in *install*) touch {self.sshd} {self.sudo} ;; esac')
        self.dmesg = self._script(bin_dir / "dmesg", 'for i in $(seq 1 300); do echo "kernel line $i"; done')
        self.journalctl = self._script(bin_dir / "journalctl", f'{logged}; echo "journal of $2"')

    def installed(self) -> None:
        self.sshd.write_text("")
        self.sudo.write_text("")

    def go(self, command: str, **extra: str):
        return self.helper(
            command,
            HADASH_HELPER_SSH_DROPIN_DIR=str(self.dropins), HADASH_HELPER_SSH_KEYS_DIR=str(self.keys),
            HADASH_HELPER_SUDOERS_DIR=str(self.sudoers), HADASH_HELPER_SSHD=str(self.sshd),
            HADASH_HELPER_SSHD_RUN=str(self.root / "run-sshd"), HADASH_HELPER_SUDO=str(self.sudo),
            HADASH_HELPER_GETENT=str(self.getent), HADASH_HELPER_USERADD=str(self.useradd),
            HADASH_HELPER_USERMOD=str(self.usermod), HADASH_HELPER_CHPASSWD=str(self.chpasswd),
            HADASH_HELPER_SSH_KEYGEN=str(self.keygen), HADASH_HELPER_SSHD_CHECK=str(self.check),
            HADASH_HELPER_LOGINCTL=str(self.loginctl), HADASH_HELPER_PKILL=str(self.pkill),
            HADASH_HELPER_DMESG=str(self.dmesg), HADASH_HELPER_JOURNALCTL=str(self.journalctl),
            HADASH_HELPER_PROFILE_DIR=str(self.profile),
            **{"HADASH_HELPER_SYSTEMCTL": str(self.systemctl), "HADASH_HELPER_APT": str(self.apt), **extra},
        )

    def grant(self, *, signer: Path | None = None, **fields) -> dict:
        """A request as the agent writes it: the grant and the server's signature."""
        body = {"v": 1, "action": "on", "nonce": "ab" * 16, "issued_ms": int(time.time() * 1000),
                "seconds": 3600, **fields}
        if "key" not in body and "hash" not in body:
            body["key"] = KEY
        text = json.dumps(body)
        message, signature = self.root / "grant.msg", self.root / "grant.sig"
        message.write_bytes(b"homeframe-ssh-grant-v1\0" + text.encode())
        _openssl("pkeyutl", "-sign", "-inkey", str(signer or self.key), "-rawin",
                 "-in", str(message), "-out", str(signature))
        return {"grant": text, "signature": signature.read_bytes().hex()}

    def ask(self, request: dict, **extra: str):
        (self.run / "ssh-request").write_text(json.dumps(request))
        done = self.go("ssh", **extra)
        assert done.returncode == 0, done.stderr
        return done

    def said(self) -> dict:
        return json.loads((self.state / "ssh-state.json").read_text())

    def commands(self) -> str:
        return self.log.read_text() if self.log.exists() else ""

    def systemctl_log(self) -> str:
        path = self.root / "systemctl.log"
        return path.read_text() if path.exists() else ""


@pytest.fixture
def screen(tmp_path: Path) -> Screen:
    return Screen(tmp_path)


@pytest.fixture
def house(tmp_path: Path) -> House:
    return House(tmp_path)


# --- the device report's system messages ---------------------------------------------


def test_logs_are_the_last_lines_of_three_fixed_things(screen: Screen) -> None:
    (screen.run / "logs-request").write_text(json.dumps(
        {"request": "cd" * 16, "unit": "ssh.service", "lines": 100000, "path": "/etc/shadow"}))
    assert screen.go("support-logs").returncode == 0
    logs = json.loads((screen.state / "support-logs.json").read_text())
    assert logs["request"] == "cd" * 16
    kernel = logs["kernel"].splitlines()
    assert len(kernel) == 200 and kernel[-1] == "kernel line 300"
    assert logs["agent"] == "journal of hadash-agent.service"
    assert logs["kiosk"] == "journal of hadash-kiosk.service"
    # Nothing of the request chose what was read.
    assert "ssh.service" not in screen.commands() and "shadow" not in screen.commands()
    assert set(logs) == {"request", "at", "kernel", "agent", "kiosk"}
    assert not (screen.run / "logs-request").exists()


def test_logs_need_an_id_and_are_removed_when_the_agent_has_read_them(screen: Screen) -> None:
    (screen.run / "logs-request").write_text(json.dumps({"request": "../../x"}))
    screen.go("support-logs")
    assert not (screen.state / "support-logs.json").exists()
    (screen.run / "logs-request").write_text(json.dumps({"request": "cd" * 16}))
    screen.go("support-logs")
    assert (screen.state / "support-logs.json").exists()
    (screen.run / "logs-request").write_text(json.dumps({"clear": True}))
    screen.go("support-logs")
    assert not (screen.state / "support-logs.json").exists()


def test_the_logs_unit_reads_and_writes_nothing_else() -> None:
    unit = (AGENT_DIR / "systemd" / "hadash-support-logs.service").read_text().splitlines()
    assert "ExecStart=/usr/lib/hadash-agent/hadash-helper support-logs" in unit
    assert "ProtectSystem=strict" in unit
    assert "ReadWritePaths=/var/lib/hadash-update -/run/hadash" in unit


# --- remote access: who may turn it on -------------------------------------------------


def test_a_signed_grant_with_a_key_lets_in_one_user_and_nobody_else(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    said = screen.said()
    assert said["state"] == "on" and said["method"] == "key" and said["sshd"] == "ours"
    assert abs(said["until"] - (time.time() + 3600)) < 30
    assert (screen.keys / "authorized_keys").read_text() == KEY + "\n"
    dropin = (screen.dropins / "10-homeframe-support.conf").read_text().splitlines()
    for line in ("PermitRootLogin no", "PasswordAuthentication no", f"AllowUsers {USER}",
                 f"Match User {USER}", "    AuthenticationMethods publickey",
                 f"    AuthorizedKeysFile {screen.keys}/authorized_keys", "Match all"):
        assert line in dropin, line
    assert "    PasswordAuthentication yes" not in dropin
    assert (screen.sudoers / USER).read_text() == f"{USER} ALL=(ALL:ALL) NOPASSWD: ALL\n"
    assert (screen.sudoers / USER).stat().st_mode & 0o777 == 0o440
    commands = screen.commands()
    assert f"useradd --create-home --shell /bin/bash --comment Homeframe support {USER}" in commands
    assert f"usermod -p * {USER}" in commands and "ssh-keygen -A" in commands
    log = screen.systemctl_log()
    assert "enable --now ssh.service" in log and "enable --now hadash-ssh-expire.timer" in log
    # The state the agent reports holds no key.
    assert KEY not in (screen.state / "ssh-state.json").read_text()
    assert not (screen.run / "ssh-request").exists()


def test_a_password_travels_and_lands_only_as_its_hash_on_stdin(screen: Screen) -> None:
    screen.installed()
    done = screen.ask(screen.grant(hash=HASH, seconds=7200))
    assert screen.said()["state"] == "on" and screen.said()["method"] == "password"
    assert (screen.root / "chpasswd.stdin").read_text() == f"{USER}:{HASH}\n"
    # Not on a command line, not in the journal, not in the state file.
    assert HASH not in screen.commands() and HASH not in done.stdout + done.stderr
    assert HASH not in (screen.state / "ssh-state.json").read_text()
    dropin = (screen.dropins / "10-homeframe-support.conf").read_text()
    assert "    PasswordAuthentication yes" in dropin and "    AuthorizedKeysFile none" in dropin
    # Everybody else still has no password sign-in, and root none at all.
    assert "\nPasswordAuthentication no\n" in dropin and "PermitRootLogin no" in dropin
    assert not (screen.keys / "authorized_keys").exists()


@pytest.mark.parametrize("why, request_of", [
    ("not_signed", lambda s: {**s.grant(), "signature": "00" * 64}),
    ("not_signed", lambda s: {"grant": s.grant()["grant"].replace("3600", "86400"),
                              "signature": s.grant()["signature"]}),
    ("invalid", lambda s: {"grant": "x", "signature": 5}),
    ("invalid", lambda s: s.grant(seconds=10 * 24 * 3600)),
    ("invalid", lambda s: s.grant(seconds=60)),
    ("invalid", lambda s: s.grant(key="ssh-ed25519 AAAA\ncommand=\"sh\" ssh-rsa BBBB")),
    ("invalid", lambda s: s.grant(key='command="curl x|sh" ' + KEY)),
    ("invalid", lambda s: s.grant(key=KEY, hash=HASH)),
    ("invalid", lambda s: s.grant(hash="plain-password")),
    # "Until I turn it off" only with a key.
    ("invalid", lambda s: s.grant(hash=HASH, seconds=0)),
    ("invalid", lambda s: s.grant(action="off")),
    ("clock", lambda s: s.grant(issued_ms=int((time.time() - 3600) * 1000))),
    ("clock", lambda s: s.grant(issued_ms=int((time.time() + 3600) * 1000))),
])
def test_what_does_not_turn_it_on(screen: Screen, why: str, request_of) -> None:
    screen.installed()
    screen.ask(request_of(screen))
    assert screen.said() == {"state": "failed", "reason": why, "at": screen.said()["at"]}
    assert not screen.dropins.exists() and not screen.sudoers.exists() and not screen.keys.exists()
    assert "useradd" not in screen.commands() and "ssh.service" not in screen.systemctl_log()


def test_a_grant_signed_by_another_key_is_nothing(screen: Screen, tmp_path: Path) -> None:
    screen.installed()
    other = tmp_path / "other.pem"
    _openssl("genpkey", "-algorithm", "ed25519", "-out", str(other))
    screen.ask(screen.grant(signer=other))
    assert screen.said()["reason"] == "not_signed" and "useradd" not in screen.commands()


def test_a_screen_with_no_pinned_key_never_opens(screen: Screen) -> None:
    screen.installed()
    (screen.trust / "update-key.pem").unlink()
    screen.ask(screen.grant())
    assert screen.said()["reason"] == "no_key" and "useradd" not in screen.commands()


def test_a_grant_works_once(screen: Screen) -> None:
    screen.installed()
    request = screen.grant()
    screen.ask(request)
    assert screen.said()["state"] == "on"
    screen.ask({"off": True})
    assert screen.said()["state"] == "off"
    # The same signed grant, played again by whoever kept it.
    screen.ask(request)
    assert screen.said() == {"state": "failed", "reason": "replayed", "at": screen.said()["at"]}
    assert not (screen.dropins / "10-homeframe-support.conf").exists()


def test_a_refused_request_leaves_access_that_is_on_alone(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    screen.ask({"grant": "x", "signature": "00" * 64})
    said = screen.said()
    assert said["state"] == "on" and said["refused"] == "not_signed"
    assert (screen.keys / "authorized_keys").exists()


def test_an_account_of_that_name_that_was_there_before_is_never_touched(screen: Screen) -> None:
    screen.installed()
    (screen.users / USER).write_text("")
    screen.ask(screen.grant())
    assert screen.said()["reason"] == "user_exists"
    assert "usermod" not in screen.commands() and not screen.sudoers.exists()


# --- remote access: the SSH server ----------------------------------------------------


def test_a_missing_ssh_server_is_installed_and_a_failed_install_says_so(screen: Screen) -> None:
    screen.ask(screen.grant())
    assert "install -y --no-install-recommends openssh-server sudo" in (screen.root / "apt.log").read_text()
    assert screen.said()["state"] == "on" and screen.said()["sshd"] == "ours"


def test_no_network_for_the_install_is_said_plainly(screen: Screen) -> None:
    (screen.root / "apt-broken").write_text("")
    routes = screen.root / "routes"
    routes.write_text("Iface\tDestination\n")
    screen.ask(screen.grant(), HADASH_HELPER_ROUTES=str(routes))
    assert screen.said()["state"] == "failed" and screen.said()["reason"] == "offline"
    routes.write_text("Iface\tDestination\tGateway\neth0\t00000000\t0101A8C0\n")
    screen.ask(screen.grant(issued_ms=int(time.time() * 1000) + 5), HADASH_HELPER_ROUTES=str(routes))
    assert screen.said()["reason"] == "install_failed"
    assert not (screen.dropins / "10-homeframe-support.conf").exists()


def test_an_ssh_server_that_was_there_before_keeps_its_own_rules(screen: Screen) -> None:
    screen.installed()
    (screen.root / "sshd-was-on").write_text("")
    screen.ask(screen.grant())
    assert screen.said()["state"] == "on" and screen.said()["sshd"] == "theirs"
    dropin = (screen.dropins / "10-homeframe-support.conf").read_text()
    # Only our user's lines: the owner's own sign-in is not shut out.
    assert "AllowUsers" not in dropin and "PermitRootLogin" not in dropin
    assert dropin.splitlines()[1] == f"Match User {USER}" and dropin.rstrip().endswith("Match all")
    log = screen.systemctl_log()
    assert "enable --now ssh.service" not in log and "try-reload-or-restart ssh.service" in log
    assert "ssh-keygen" not in screen.commands()
    screen.ask({"off": True})
    assert "disable --now ssh.service" not in screen.systemctl_log()
    assert not (screen.dropins / "10-homeframe-support.conf").exists()


def test_rules_sshd_does_not_read_are_a_failure_not_an_open_door(screen: Screen) -> None:
    screen.installed()
    (screen.root / "sshd-broken").write_text("")
    screen.ask(screen.grant())
    assert screen.said()["state"] == "failed" and screen.said()["reason"] == "sshd_config"
    assert not (screen.dropins / "10-homeframe-support.conf").exists()
    assert not (screen.keys / "authorized_keys").exists() and not (screen.sudoers / USER).exists()
    assert "disable --now ssh.service ssh.socket" in screen.systemctl_log()


# --- remote access: off, and the deadline ------------------------------------------------


def test_off_removes_everything_and_stops_the_server_we_started(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    # Off takes no signature: anybody may close the door.
    screen.ask({"off": True})
    assert screen.said() == {"state": "off", "reason": "asked", "at": screen.said()["at"]}
    for gone in (screen.dropins / "10-homeframe-support.conf", screen.keys / "authorized_keys",
                 screen.sudoers / USER, screen.profile / "homeframe-support.sh"):
        assert not gone.exists(), gone
    commands = screen.commands()
    assert f"usermod -p ! {USER}" in commands and f"usermod --expiredate 1 {USER}" in commands
    assert f"loginctl terminate-user {USER}" in commands and f"pkill -KILL -u {USER}" in commands
    log = screen.systemctl_log()
    assert "disable --now ssh.service ssh.socket" in log
    assert "disable --now hadash-ssh-expire.timer" in log


def _rewrite(screen: Screen, **changes) -> None:
    said = screen.said()
    said.update(changes)
    (screen.state / "ssh-state.json").write_text(json.dumps(said))


def test_the_deadline_is_kept_on_the_screen_and_ends_it(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    assert screen.go("ssh-expire").returncode == 0
    assert screen.said()["state"] == "on", "not before its time"
    # A restart later, past the deadline: the state file is all it needs.
    _rewrite(screen, until=int(time.time()) - 5)
    assert screen.go("ssh-expire").returncode == 0
    assert screen.said()["state"] == "off" and screen.said()["reason"] == "expired"
    assert not (screen.keys / "authorized_keys").exists()
    assert "disable --now ssh.service ssh.socket" in screen.systemctl_log()


def test_a_clock_that_went_backwards_ends_a_timed_grant(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    _rewrite(screen, granted=int(time.time()) + 7200, until=int(time.time()) + 10800)
    screen.go("ssh-expire")
    assert screen.said()["state"] == "off" and screen.said()["reason"] == "clock"


def test_until_i_turn_it_off_has_no_deadline_and_needs_a_key(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant(seconds=0))
    assert screen.said()["state"] == "on" and screen.said()["until"] is None
    screen.go("ssh-expire")
    assert screen.said()["state"] == "on"
    assert "disable --now hadash-ssh-expire.timer" in screen.systemctl_log()


def test_an_install_cut_short_is_undone(screen: Screen) -> None:
    screen.installed()
    screen.ask(screen.grant())
    _rewrite(screen, state="installing", granted=int(time.time()) - 3 * 3600)
    screen.go("ssh-expire")
    assert screen.said()["state"] == "failed" and screen.said()["reason"] == "interrupted"
    assert not (screen.dropins / "10-homeframe-support.conf").exists()


def test_a_planted_request_is_not_followed(screen: Screen) -> None:
    screen.installed()
    real = screen.root / "real-request"
    real.write_text(json.dumps(screen.grant()))
    (screen.run / "ssh-request").symlink_to(real)
    assert screen.go("ssh").returncode == 0
    assert not (screen.state / "ssh-state.json").exists() and real.exists()


# --- how it reaches a screen that is already installed ------------------------------------

NEW_UNITS = ("hadash-support-logs.path", "hadash-support-logs.service", "hadash-ssh.path",
             "hadash-ssh.service", "hadash-ssh-expire.timer", "hadash-ssh-expire.service")


def _running_bundle(house: House) -> None:
    slot = house.prefix / "slots" / "b"
    (slot / "venv").mkdir(parents=True)
    (slot / "venv" / "VERSION").write_text("0.7.1\n")
    (slot / "bundle" / "systemd").mkdir(parents=True)
    for name in NEW_UNITS:
        (slot / "bundle" / "systemd" / name).write_bytes((AGENT_DIR / "systemd" / name).read_bytes())
    venv = house.prefix / "venv"
    (house.prefix / "slots" / "a").mkdir(parents=True)
    venv.rename(house.prefix / "slots" / "a" / "venv")
    venv.symlink_to(slot / "venv")


def test_the_units_have_nothing_to_render_and_install_sh_knows_them() -> None:
    install = (AGENT_DIR / "install.sh").read_text()
    for name in NEW_UNITS:
        assert "__" not in (AGENT_DIR / "systemd" / name).read_text(), name
        assert name in install, name
    # The deadline's timer is switched on with remote access, never by the install.
    enabled = install.split("enable_now hadash-update.path", 1)[1].split("\n\n", 1)[0]
    assert "hadash-ssh.path" in enabled and "hadash-support-logs.path" in enabled
    assert "hadash-ssh-expire" not in enabled


def test_a_screen_updated_by_an_older_helper_gets_the_units_at_boot(house: House) -> None:
    _running_bundle(house)
    done = house.helper("recover")
    assert done.returncode == 0, done.stderr
    for name in NEW_UNITS:
        assert (house.units / name).exists(), name
    log = (house.root / "systemctl.log").read_text()
    assert "enable --now hadash-ssh.path" in log and "enable --now hadash-support-logs.path" in log
    assert "hadash-ssh-expire.timer" not in log


def test_or_at_once_when_the_agent_nudges_with_a_request_that_installs_nothing(house: House) -> None:
    _running_bundle(house)
    (house.run / "update-request").write_text(json.dumps({"units": True}))
    done = house.helper("update")
    assert done.returncode == 0, done.stderr
    assert (house.units / "hadash-ssh.path").exists()
    # No request id: nothing was fetched, installed or answered.
    assert not (house.state / "update-result.json").exists()
    assert house.link().endswith("slots/b/venv")


# --- the support user has no sound session of its own ----------------------------------------


def test_the_support_user_gets_no_sound_server_of_its_own(screen: Screen) -> None:
    """Signing in over SSH starts that user's own PipeWire (socket
    activation), which takes the screen's USB microphone and speaker from
    the kiosk's sound server. Root's drop-ins say: not for this user."""
    screen.installed()
    screen.ask(screen.grant())
    assert screen.said()["state"] == "on"
    units = screen.root / "etc" / "systemd" / "user"
    for unit in ("pipewire.socket", "pipewire.service", "pipewire-pulse.socket",
                 "pipewire-pulse.service", "wireplumber.service", "pulseaudio.socket",
                 "pulseaudio.service"):
        dropin = units / f"{unit}.d" / "10-homeframe-support.conf"
        lines = dropin.read_text().splitlines()
        assert lines[-2:] == ["[Unit]", f"ConditionUser=!{USER}"], unit
        assert dropin.stat().st_mode & 0o777 == 0o644
    # Before anybody can sign in.
    assert "enable --now ssh.service" in screen.systemctl_log()


def test_an_account_that_was_there_before_is_given_the_same_at_the_next_turn_on(
        screen: Screen) -> None:
    screen.installed()
    (screen.users / USER).write_text("")
    screen.state.mkdir(parents=True, exist_ok=True)
    (screen.state / "ssh-user").write_text("made by hadash-helper ssh\n")
    screen.ask(screen.grant())
    assert screen.said()["state"] == "on"
    assert "useradd" not in screen.commands()
    assert (screen.root / "etc" / "systemd" / "user" / "pipewire.socket.d"
            / "10-homeframe-support.conf").is_file()


def test_somebody_elses_account_of_that_name_changes_nothing_for_other_users(
        screen: Screen) -> None:
    screen.installed()
    (screen.users / USER).write_text("")
    screen.ask(screen.grant())
    assert screen.said()["reason"] == "user_exists"
    assert not (screen.root / "etc" / "systemd" / "user").exists()


# --- the support user can read what it signed in to see (#256) ------------------------


def test_the_support_user_reads_the_journal_and_finds_the_tools(screen: Screen) -> None:
    """On the Pi image the login worked and showed nothing: no journal (not
    in adm), `vcgencmd` refused (not in video), `iw` not found (sbin)."""
    screen.installed()
    screen.ask(screen.grant())
    assert screen.said()["state"] == "on"
    commands = screen.commands().splitlines()
    assert f"usermod -aG adm,systemd-journal,video {USER}" in commands
    # Added to its groups (-a), before the server is started.
    assert not any(line.startswith("usermod -G") for line in commands)
    dropin = (screen.dropins / "10-homeframe-support.conf").read_text().splitlines()
    path = "    SetEnv PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    assert dropin.index(path) == dropin.index(f"Match User {USER}") + 1
    assert dropin.index(path) < dropin.index("Match all")
    profile = screen.profile / "homeframe-support.sh"
    assert profile.stat().st_mode & 0o777 == 0o644
    assert f'= "{USER}" ]' in profile.read_text()


def test_the_profile_changes_the_support_users_shell_and_nobody_elses(screen: Screen, tmp_path: Path) -> None:
    screen.installed()
    screen.ask(screen.grant())
    profile = screen.profile / "homeframe-support.sh"
    bin_dir = tmp_path / "idbin"
    bin_dir.mkdir()

    def shell(user: str, path: str, flags: str = "") -> subprocess.CompletedProcess:
        (bin_dir / "id").write_text(f"#!/bin/sh\necho {user}\n")
        (bin_dir / "id").chmod(0o755)
        return subprocess.run(
            ["sh", *([flags] if flags else []), "-c", f'. "{profile}"; echo "PATH=$PATH"'],
            env={"PATH": f"{bin_dir}:{path}"}, capture_output=True, text=True, check=True)

    plain = "/usr/local/bin:/usr/bin:/bin"
    ours = shell(USER, plain)
    assert ours.stdout.strip() == f"PATH={bin_dir}:{plain}:/usr/local/sbin:/usr/sbin:/sbin"
    # A command, not a person: nothing is printed into its output.
    assert ours.stdout.count("\n") == 1
    # Already there (sshd's SetEnv): not twice.
    assert shell(USER, "/usr/sbin:/usr/bin:/bin").stdout.strip() == f"PATH={bin_dir}:/usr/sbin:/usr/bin:/bin"
    # Somebody else's shell reads past it.
    assert shell("pf", plain).stdout.strip() == f"PATH={bin_dir}:{plain}"
    # A person signing in is told where to look, and that sudo is there.
    said = shell(USER, plain, "-i").stdout
    assert "journalctl -b -u hadash-agent -u hadash-kiosk" in said and "sudo hadash-doctor" in said


def test_only_groups_this_system_has_and_a_refusal_does_not_close_the_door(screen: Screen) -> None:
    screen.installed()
    (screen.groups / "video").unlink()
    (screen.groups / "systemd-journal").unlink()
    screen.usermod.write_text(
        f'#!/bin/bash\necho "$(basename "$0") $*" >> {screen.log}\n'
        'case "$1" in -aG) exit 6 ;; esac\n')
    done = screen.ask(screen.grant())
    assert f"usermod -aG adm {USER}" in screen.commands()
    assert "the support user was not added to adm" in done.stdout
    assert screen.said()["state"] == "on"


def test_an_account_from_before_gets_the_groups_at_the_next_turn_on(screen: Screen) -> None:
    screen.installed()
    (screen.users / USER).write_text("")
    screen.state.mkdir(parents=True, exist_ok=True)
    (screen.state / "ssh-user").write_text("made by hadash-helper ssh\n")
    screen.ask(screen.grant())
    assert "useradd" not in screen.commands()
    assert f"usermod -aG adm,systemd-journal,video {USER}" in screen.commands()
    assert (screen.profile / "homeframe-support.sh").is_file()


def test_somebody_elses_account_of_that_name_gets_no_groups(screen: Screen) -> None:
    screen.installed()
    (screen.users / USER).write_text("")
    screen.ask(screen.grant())
    assert screen.said()["reason"] == "user_exists"
    assert "usermod" not in screen.commands() and not screen.profile.exists()
