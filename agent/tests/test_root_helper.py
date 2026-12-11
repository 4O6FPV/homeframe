"""The root helper (systemd/hadash-helper), run for real in a throwaway tree.

It runs as root on people's Pis, and everything the unprivileged agent (and the
kiosk browser, the same user) can write is input to it. So these tests are
mostly about what it must refuse:

- it writes only into its own root-owned directory, never through a symlink;
- it reads the agent's files without following links, without blocking on a
  FIFO, and parses them strictly: nothing the agent writes reaches a shell;
- it installs only a bundle signed by the key pinned at install time, and takes
  the version from inside the signed bundle, never from the request;
- a health beacon older than the switch does not count as healthy.

The tests run unprivileged, so the owner the helper insists on is this user
(HADASH_HELPER_OWNER_UID); on a Pi it is root.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
SCRIPT = AGENT_DIR / "systemd" / "hadash-helper"
REQUEST_ID = "0123456789abcdef0123456789abcdef"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(t) for t in ("openssl", "tar")),
    reason="needs openssl and tar",
)


def _openssl(*args: str) -> None:
    subprocess.run(["openssl", *args], check=True, capture_output=True)


def _tarball(version: str, extra: dict[str, bytes] | None = None) -> bytes:
    files = {
        "agent/hadash_agent/__init__.py": f'__version__ = "{version}"\n'.encode(),
        "agent/systemd/hadash-helper": SCRIPT.read_bytes(),
        "agent/lib/mesa.sh": b"hadash_ensure_mesa() { :; }\n",
        **(extra or {}),
    }
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class House:
    """A Pi's directories, a pinned key and a server that serves a bundle."""

    def __init__(self, root: Path, *, healthy: bool = True) -> None:
        self.root = root
        self.run = root / "run" / "hadash"  # the agent's
        self.agent_state = root / "var" / "lib" / "hadash-agent"  # the agent's
        self.state = root / "var" / "lib" / "hadash-update"  # root's
        self.trust = root / "etc" / "hadash-agent"  # root's
        self.prefix = root / "opt" / "hadash-agent"
        self.lib = root / "usr" / "lib" / "hadash-agent"
        self.units = root / "etc" / "systemd" / "system"
        self.served = root / "served"
        for d in (self.run, self.agent_state, self.trust, self.prefix / "venv",
                  self.lib, self.units, self.served):
            d.mkdir(parents=True)
        for d in (self.run, self.agent_state):
            d.chmod(0o700)
        (self.prefix / "venv" / "VERSION").write_text("0.3.2\n")
        self.key = root / "signing.pem"
        _openssl("genpkey", "-algorithm", "ed25519", "-out", str(self.key))
        _openssl("pkey", "-in", str(self.key), "-pubout",
                 "-out", str(self.trust / "update-key.pem"))
        (self.trust / "update.json").write_text(
            json.dumps({"server": "http://homeframe.local:8080"})
        )
        self.serve(_tarball("0.4.0"))
        bin_dir = root / "bin"
        bin_dir.mkdir()
        self.fetch = self._script(
            bin_dir / "fetch",
            # fetch URL: the bundle or its signature from `served`, to stdout;
            # an identity proof signed with the server's key (the server's
            # /agent/identity-proof: the nonce and the host asked on).
            'case "$1" in\n'
            '  */agent/identity-proof\\?nonce=*)\n'
            '    nonce="${1##*nonce=}"; rest="${1#*://}"; host="${rest%%/*}"; t="$(mktemp -d)"\n'
            '    printf \'homeframe-identity-v1\\0%s\\0%s\' "$nonce" "$host" > "$t/m"\n'
            f'    openssl pkeyutl -sign -inkey {self.key} -rawin -in "$t/m" -out "$t/s"\n'
            '    printf \'{"signature": "%s"}\' "$(od -An -v -tx1 "$t/s" | tr -d \' \\n\')"; rm -rf "$t" ;;\n'
            f'  *.sig) cat {self.served}/bundle.sig ;;\n'
            f'  *) cat {self.served}/bundle.tar.gz ;;\n'
            'esac',
        )
        # No mDNS in a test: a browse and a resolve find nothing, unless a
        # test writes what they print.
        self.browse = self._script(bin_dir / "browse", f'cat {root}/browse.txt 2>/dev/null; true')
        self.resolve = self._script(bin_dir / "resolve", f'cat {root}/resolve.txt 2>/dev/null; true')
        healthy_line = (
            f'v=$(cat {self.prefix}/venv/VERSION); printf %s "$v" > {self.run}/healthy'
            if healthy
            else "true"
        )
        self.restart = self._script(bin_dir / "restart", healthy_line)
        self.install = self._script(bin_dir / "install", 'mkdir -p "$1"')
        self.systemctl = self._script(bin_dir / "systemctl", f'echo "$@" >> {root}/systemctl.log')
        self.apt = self._script(bin_dir / "apt", f'echo "$@" >> {root}/apt.log')
        self.reboot = self._script(bin_dir / "reboot", f"touch {root}/rebooted")

    @staticmethod
    def _script(path: Path, body: str) -> Path:
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)
        return path

    def serve(self, data: bytes, *, sign: bool = True) -> None:
        bundle = self.served / "bundle.tar.gz"
        bundle.write_bytes(data)
        if sign:
            _openssl("pkeyutl", "-sign", "-inkey", str(self.key), "-rawin",
                     "-in", str(bundle), "-out", str(self.served / "bundle.sig"))

    def request(self, **body) -> None:
        payload = {"request": REQUEST_ID, "version": "0.4.0", **body}
        (self.run / "update-request").write_text(json.dumps(payload))

    def env(self, **extra: str) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HADASH_HELPER_OWNER_UID": str(os.getuid()),
            "HADASH_HELPER_RUN": str(self.run),
            "HADASH_HELPER_AGENT_STATE": str(self.agent_state),
            "HADASH_HELPER_STATE": str(self.state),
            "HADASH_HELPER_TRUST": str(self.trust),
            "HADASH_HELPER_PREFIX": str(self.prefix),
            "HADASH_HELPER_LIB": str(self.lib),
            "HADASH_HELPER_UNITS": str(self.units),
            "HADASH_HELPER_KIOSK_DIR": str(self.root / "no-kiosk"),
            # Never this machine's own kiosk either.
            "HADASH_HELPER_KIOSK_ENV": str(self.root / "etc" / "hadash-kiosk.env"),
            # ...nor its kiosk's ground.
            "HADASH_HELPER_SWAYBG": str(self.root / "usr" / "bin" / "swaybg"),
            # ...nor its boot splash.
            "HADASH_HELPER_SPLASH_THEME": str(self.root / "usr" / "share" / "plymouth" / "themes" / "homeframe"),
            "HADASH_HELPER_WAIT_S": "2",
            "HADASH_HELPER_RESTART": str(self.restart),
            "HADASH_HELPER_FETCH": str(self.fetch),
            "HADASH_HELPER_BROWSE": str(self.browse),
            "HADASH_HELPER_RESOLVE": str(self.resolve),
            "HADASH_HELPER_INSTALL": str(self.install),
            "HADASH_HELPER_SYSTEMCTL": str(self.systemctl),
            "HADASH_HELPER_APT": str(self.apt),
            "HADASH_HELPER_REBOOT": str(self.reboot),
            "HADASH_HELPER_REBOOT_REQUIRED": str(self.root / "reboot-required"),
            "HADASH_HELPER_SAFE_POLL_S": "0",
            # Never this machine's own: its voice satellite, its users' units,
            # its USB devices.
            "HADASH_HELPER_VOICE_ROOT": str(self.root / "opt" / "hadash-voice"),
            "HADASH_HELPER_USER_UNITS": str(self.root / "etc" / "systemd" / "user"),
            "HADASH_HELPER_SYS_USB": str(self.root / "no-usb"),
            # ...nor its /usr/local/sbin (`sudo hadash-doctor`).
            "HADASH_HELPER_SBIN": str(self.root / "no-sbin"),
            # ...nor what install.sh's quiet boot kept on it.
            "HADASH_HELPER_QUIETBOOT_STATE": str(self.root / "var" / "backups" / "hadash-boot"),
            **extra,
        }

    def helper(self, command: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), command],
            env=self.env(**extra),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def result(self) -> dict:
        return json.loads((self.state / "update-result.json").read_text())

    def link(self) -> str:
        return os.readlink(self.prefix / "venv")


@pytest.fixture
def house(tmp_path: Path) -> House:
    return House(tmp_path)


# --- updates -----------------------------------------------------------------------------


def test_a_signed_update_switches_slots_and_says_so(house: House) -> None:
    house.request()
    house.helper("update")
    assert house.link().endswith("slots/b/venv")
    assert (house.prefix / "slots" / "a" / "venv" / "VERSION").read_text().strip() == "0.3.2"
    result = house.result()
    assert result["ok"] is True and result["version"] == "0.4.0"
    # The request it answers, so a stale result never fails a retry.
    assert result["request"] == REQUEST_ID
    # Root's own directory, readable by the agent, writable only by root.
    assert (house.state.stat().st_mode & 0o777) == 0o755
    assert ((house.state / "update-result.json").stat().st_mode & 0o777) == 0o644


def test_a_version_that_never_starts_is_rolled_back(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    house.request()
    house.helper("update")
    assert house.link().endswith("slots/a/venv")
    result = house.result()
    assert result["ok"] is False and result["kept"] == "0.3.2"
    assert result["reason"] == "the new version did not start"


def test_a_tampered_bundle_is_not_installed(house: House) -> None:
    house.serve(_tarball("0.4.0"))
    # A man in the middle swaps the bytes and keeps the server's signature.
    tampered = _tarball("0.4.0", {"agent/evil.sh": b"rm -rf /\n"})
    (house.served / "bundle.tar.gz").write_bytes(tampered)
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["reason"] == "the download was not signed by your Homeframe server"


def test_a_bundle_signed_by_another_key_is_not_installed(house: House) -> None:
    other = house.root / "other.pem"
    _openssl("genpkey", "-algorithm", "ed25519", "-out", str(other))
    bundle = house.served / "bundle.tar.gz"
    _openssl("pkeyutl", "-sign", "-inkey", str(other), "-rawin",
             "-in", str(bundle), "-out", str(house.served / "bundle.sig"))
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["ok"] is False


def test_a_download_past_the_cap_is_cut_off_while_it_arrives(house: House) -> None:
    # curl before 8.4 ignores --max-filesize on a chunked reply with no length:
    # the helper counts the bytes itself and stops at the cap.
    house.request()
    endless = house.root / "endless"
    endless.write_text("#!/bin/sh\nexec yes\n")
    endless.chmod(0o755)
    done = house.helper(
        "update", HADASH_HELPER_FETCH=str(endless), HADASH_HELPER_MAX_DOWNLOAD="200000"
    )
    assert done.returncode in (0, 1)
    assert house.result()["ok"] is False
    assert "download" in house.result()["reason"]


def test_a_bundle_bigger_than_the_cap_is_not_installed(house: House) -> None:
    house.request()
    house.helper("update", HADASH_HELPER_MAX_DOWNLOAD="1000")
    assert house.result()["ok"] is False


def test_no_pinned_key_means_no_update(house: House) -> None:
    (house.trust / "update-key.pem").unlink()
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert "reinstall" in house.result()["reason"]


def test_a_trust_file_others_can_write_is_not_trusted(house: House) -> None:
    (house.trust / "update.json").chmod(0o666)
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["ok"] is False


def test_the_version_comes_from_the_signed_bundle_not_the_request(house: House) -> None:
    house.serve(_tarball("0.4.1"))
    house.request(version="9.9.9")
    house.helper("update")
    assert house.result()["version"] == "0.4.1"
    assert (house.prefix / "slots" / "b" / "venv" / "VERSION").read_text().strip() == "0.4.1"


def test_an_older_signed_bundle_is_refused(house: House) -> None:
    # A replayed old bundle is still signed: a downgrade needs a reinstall.
    house.serve(_tarball("0.3.1"))
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["reason"] == "it is older than the version this screen runs"


def test_a_request_without_a_request_id_is_ignored(house: House) -> None:
    (house.run / "update-request").write_text(json.dumps({"version": "0.4.0"}))
    house.helper("update")
    assert not (house.prefix / "slots").exists() or not (house.prefix / "slots" / "b").exists()
    assert not (house.state / "update-result.json").exists()
    assert not (house.run / "update-request").exists()


def test_a_symlinked_request_is_not_followed(house: House) -> None:
    secret = house.root / "shadow"
    secret.write_text(json.dumps({"request": REQUEST_ID, "version": "0.4.0"}))
    (house.run / "update-request").symlink_to(secret)
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert secret.exists()  # the link went, its target stayed
    assert not (house.run / "update-request").is_symlink()


def test_a_fifo_request_does_not_hang_the_helper(house: House) -> None:
    os.mkfifo(house.run / "update-request")
    done = house.helper("update")  # the 60 s timeout fails the test if it blocks
    assert done.returncode == 0
    assert not (house.prefix / "slots" / "b").exists()


def test_a_symlink_planted_at_the_result_is_replaced_not_followed(house: House) -> None:
    house.state.mkdir(mode=0o755)
    victim = house.root / "victim"
    victim.write_text("keep me")
    (house.state / "update-result.json").symlink_to(victim)
    (house.state / ".update-result.json.tmp").symlink_to(victim)
    house.request()
    house.helper("update")
    assert victim.read_text() == "keep me"
    assert not (house.state / "update-result.json").is_symlink()
    assert house.result()["ok"] is True


def test_a_state_directory_others_can_write_is_refused(house: House) -> None:
    house.state.mkdir()
    house.state.chmod(0o777)
    house.request()
    done = house.helper("update")
    assert done.returncode != 0
    assert not (house.state / "update-result.json").exists()


def test_a_state_directory_that_is_a_symlink_is_refused(house: House) -> None:
    elsewhere = house.root / "elsewhere"
    elsewhere.mkdir(mode=0o755)
    house.state.symlink_to(elsewhere)
    house.request()
    done = house.helper("update")
    assert done.returncode != 0
    assert not (elsewhere / "update-result.json").exists()


def test_a_stale_health_beacon_does_not_count(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    # The new version's name, but written before the switch.
    beacon = house.run / "healthy"
    beacon.write_text("0.4.0")
    old = time.time() - 600
    os.utime(beacon, (old, old))
    house.request()
    house.helper("update")
    assert house.result()["ok"] is False
    assert house.link().endswith("slots/a/venv")


def test_a_symlinked_health_beacon_does_not_count(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    fake = tmp_path / "fake-healthy"
    fake.write_text("0.4.0")
    house.request()
    # Planted after the switch would be the realistic race; a link is refused
    # whenever it is there.
    (house.run / "healthy").symlink_to(fake)
    house.helper("update")
    assert house.result()["ok"] is False


def test_after_a_healthy_update_the_helpers_update_themselves(house: House) -> None:
    (house.lib / "hadash-helper").write_text("old\n")
    house.request()
    house.helper("update")
    installed = house.lib / "hadash-helper"
    assert installed.read_bytes() == SCRIPT.read_bytes()
    assert (installed.stat().st_mode & 0o777) == 0o755
    assert (house.lib / "mesa.sh").exists()


def test_a_pre_ab_install_becomes_slot_a(house: House) -> None:
    house.request()
    house.helper("update")
    assert (house.prefix / "venv").is_symlink()
    assert (house.prefix / "slots" / "a" / "venv").is_dir()


# --- OS updates --------------------------------------------------------------------------


def _policy(house: House, text: str) -> None:
    (house.agent_state / "os-policy.json").write_text(text)


def _at(hour: int) -> str:
    return datetime.now().replace(hour=hour, minute=30).isoformat()


def test_os_updates_are_counted_into_roots_directory(house: House) -> None:
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'; echo 'Inst b'")
    counted = json.loads((house.state / "os-updates.json").read_text())
    assert counted["count"] == 2
    # Never into the agent's directory.
    assert not (house.agent_state / "os-updates.json").exists()


def test_the_policy_is_parsed_not_evaluated(house: House) -> None:
    pwned = house.root / "pwned"
    _policy(house, json.dumps({"enabled": True, "at": f"$(touch {pwned})"}))
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_NOW=_at(3))
    assert not pwned.exists()
    assert not (house.root / "apt.log").exists() or "upgrade" not in (
        house.root / "apt.log"
    ).read_text()


@pytest.mark.parametrize(
    "policy",
    [
        '{"enabled": "yes", "at": "03:30"}',
        '{"enabled": 1, "at": "03:30"}',
        '{"enabled": true, "at": "3:30"}',
        '{"enabled": true, "at": "03:30; reboot"}',
        "not json",
        "[]",
    ],
)
def test_a_malformed_policy_means_off(house: House, policy: str) -> None:
    _policy(house, policy)
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at(3))
    log = house.root / "apt.log"
    assert not log.exists() or " upgrade" not in log.read_text()


def test_a_symlinked_policy_is_not_followed(house: House) -> None:
    real = house.root / "real-policy"
    real.write_text('{"enabled": true, "at": "03:30"}')
    (house.agent_state / "os-policy.json").symlink_to(real)
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at(3))
    log = house.root / "apt.log"
    assert not log.exists() or " upgrade" not in log.read_text()


def test_at_the_hour_it_upgrades_and_restarts_when_safe(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    (house.root / "reboot-required").touch()
    # The safe beacon's contents are ignored; only its age counts.
    (house.run / "safe-to-restart").write_text("$(touch /nonexistent/pwned) 99999999999")
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at(3))
    assert "-y upgrade" in (house.root / "apt.log").read_text()
    assert (house.root / "rebooted").exists()
    # Once a day: the stamp is root's.
    assert (house.state / "os-updated-on").exists()


def test_it_does_not_restart_on_a_stale_safe_beacon(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    (house.root / "reboot-required").touch()
    beacon = house.run / "safe-to-restart"
    beacon.write_text("")
    old = time.time() - 3600
    os.utime(beacon, (old, old))
    house.helper(
        "os-update",
        HADASH_HELPER_APT_COUNT="true",
        HADASH_HELPER_NOW=_at(3),
        HADASH_HELPER_SAFE_TRIES="2",
    )
    assert not (house.root / "rebooted").exists()


def test_it_does_not_restart_on_a_symlinked_safe_beacon(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    (house.root / "reboot-required").touch()
    fresh = house.root / "fresh"
    fresh.write_text("")
    (house.run / "safe-to-restart").symlink_to(fresh)
    house.helper(
        "os-update",
        HADASH_HELPER_APT_COUNT="true",
        HADASH_HELPER_NOW=_at(3),
        HADASH_HELPER_SAFE_TRIES="2",
    )
    assert not (house.root / "rebooted").exists()


def test_outside_the_hour_nothing_is_installed(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at(14))
    log = house.root / "apt.log"
    assert not log.exists() or " upgrade" not in log.read_text()


def _at_time(hour: int, minute: int) -> str:
    return datetime.now().replace(hour=hour, minute=minute).isoformat()


@pytest.mark.parametrize(
    ("hour", "minute", "installs"),
    [(3, 10, False), (3, 29, False), (3, 30, True), (3, 45, True), (5, 25, True), (5, 31, False),
     (2, 59, False)],
)
def test_it_installs_from_the_minute_chosen_for_two_hours(
    house: House, hour: int, minute: int, installs: bool
) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    house.helper(
        "os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at_time(hour, minute)
    )
    log = house.root / "apt.log"
    assert (log.exists() and "-y upgrade" in log.read_text()) is installs


def test_a_window_that_crosses_midnight_still_counts(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "23:30"}')
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst a'", HADASH_HELPER_NOW=_at_time(0, 40))
    assert "-y upgrade" in (house.root / "apt.log").read_text()


def test_the_timer_runs_often_enough_for_the_minutes_to_count() -> None:
    timer = (SCRIPT.parent / "hadash-os-update.timer").read_text()
    assert "OnCalendar=*:0/15" in timer
    assert "RandomizedDelaySec=3min" in timer


def test_a_planted_stamp_symlink_is_not_followed(house: House) -> None:
    house.state.mkdir(mode=0o755)
    victim = house.root / "victim"
    victim.write_text("keep me")
    (house.state / "lists-refreshed").symlink_to(victim)
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    assert victim.read_text() == "keep me"


def test_a_new_kernel_needs_a_restart_even_without_reboot_required(house: House) -> None:
    """Raspberry Pi OS has no update-notifier: /var/run/reboot-required may
    never appear, so a kernel in the upgrade is the signal too."""
    _policy(house, '{"enabled": true, "at": "03:30"}')
    (house.run / "safe-to-restart").write_text("")
    house.helper(
        "os-update",
        HADASH_HELPER_APT_COUNT="echo 'Inst linux-image-rpi-2712 [6.6.51] (6.6.62 Raspberry Pi)'",
        HADASH_HELPER_NOW=_at(3),
    )
    assert (house.root / "rebooted").exists()


def test_no_kernel_and_no_flag_means_no_restart(house: House) -> None:
    _policy(house, '{"enabled": true, "at": "03:30"}')
    (house.run / "safe-to-restart").write_text("")
    house.helper("os-update", HADASH_HELPER_APT_COUNT="echo 'Inst curl [1] (2)'", HADASH_HELPER_NOW=_at(3))
    assert not (house.root / "rebooted").exists()


# --- the review of 443b638c ------------------------------------------------------------


def test_the_version_it_already_runs_is_not_an_update(house: House) -> None:
    """A replayed current bundle (or a stale server) must not read as done."""
    house.serve(_tarball("0.3.2"))
    house.request()
    house.helper("update")
    result = house.result()
    assert result["ok"] is False
    assert result["reason"] == "the server sent the version this screen already runs"


def test_a_request_already_answered_is_not_run_again(house: House) -> None:
    house.state.mkdir(mode=0o755)
    (house.state / "update-result.json").write_text(json.dumps(
        {"request": REQUEST_ID, "version": "0.4.0", "ok": False, "kept": "0.3.2",
         "reason": "the new version did not start", "at": "2026-11-29T00:00:00+00:00"}))
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["reason"] == "the new version did not start", "left as it was"


def test_on_rollback_the_result_is_written_before_the_old_agent_restarts(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    # The restart records whether the result was already there.
    house.restart.write_text(
        f"#!/bin/bash\n[ -f {house.state}/update-result.json ] && echo seen >> {tmp_path}/restarts"
        f" || echo unseen >> {tmp_path}/restarts\n")
    house.request()
    house.helper("update")
    assert (tmp_path / "restarts").read_text().split() == ["unseen", "seen"]


def test_an_update_cut_short_is_finished_or_rolled_back_on_the_next_start(tmp_path: Path) -> None:
    """Power lost (or the unit timed out) after the switch: the record left
    before it lets the next start finish the job."""
    house = House(tmp_path, healthy=False)
    house.request()
    # Kill it while it waits for the beacon.
    house.helper("update", HADASH_HELPER_DIE_AFTER_FLIP="1")
    assert house.link().endswith("slots/b/venv")
    assert (house.state / "pending.json").exists()
    house.helper("recover")
    assert house.link().endswith("slots/a/venv"), "never came up healthy: back"
    assert house.result()["ok"] is False and house.result()["request"] == REQUEST_ID
    assert not (house.state / "pending.json").exists()


def test_a_cut_short_update_that_came_up_healthy_is_kept(house: House) -> None:
    house.request()
    house.helper("update", HADASH_HELPER_DIE_AFTER_FLIP="1")
    # The new agent came up after the restart and said so.
    (house.run / "healthy").write_text("0.4.0")
    house.helper("recover")
    assert house.link().endswith("slots/b/venv")
    assert house.result()["ok"] is True


def test_the_default_install_needs_no_network_and_no_pip(house: House) -> None:
    """Nothing from PyPI runs as root: the signed source is copied into a new venv."""
    house.request()
    house.helper("update", HADASH_HELPER_INSTALL="", PATH="/usr/local/bin:/usr/bin:/bin")
    venv = house.prefix / "slots" / "b" / "venv"
    done = subprocess.run([str(venv / "bin" / "python"), "-c", "import hadash_agent; print(hadash_agent.__version__)"],
                          capture_output=True, text=True, check=False)
    # The source the bundle carries is this checkout's.
    from hadash_agent import __version__

    assert done.stdout.strip() == __version__, done.stderr
    assert not list(venv.glob("lib/python*/site-packages/pip"))


def test_a_screen_whose_version_cannot_be_read_is_not_downgraded(house: House) -> None:
    (house.prefix / "venv" / "VERSION").unlink()
    house.serve(_tarball("0.1.0"))
    house.request()
    house.helper("update")
    assert not (house.prefix / "slots" / "b").exists()
    assert house.result()["ok"] is False


def test_a_migration_cut_short_is_finished_not_deleted(house: House) -> None:
    # The venv was renamed to slot a; the link that replaces it was not.
    slot_a = house.prefix / "slots" / "a"
    slot_a.mkdir(parents=True)
    (house.prefix / "venv").rename(slot_a / "venv")
    (house.prefix / "venv.new").symlink_to(slot_a / "venv")
    house.request()
    house.helper("update")
    assert (slot_a / "venv" / "VERSION").read_text().strip() == "0.3.2", "the only good venv stays"
    assert house.link().endswith("slots/b/venv")


def test_the_units_it_copies_have_nothing_to_render() -> None:
    for name in ("hadash-update.path", "hadash-update.service", "hadash-os-update.service",
                 "hadash-os-update.timer", "hadash-update-recover.service",
                 "hadash-locate.path", "hadash-locate.service",
                 "hadash-timezone.path", "hadash-timezone.service"):
        assert "__" not in (AGENT_DIR / "systemd" / name).read_text(), name


def test_after_a_reboot_the_beacon_counts_whatever_the_clock_says(house: House) -> None:
    """No clock battery: after the restart the Pi's time can read earlier than
    the switch. /run is new after a boot, so its beacon is this boot's."""
    boot = house.root / "boot_id"
    boot.write_text("first-boot")
    house.request()
    house.helper("update", HADASH_HELPER_DIE_AFTER_FLIP="1", HADASH_HELPER_BOOT_ID=str(boot))
    boot.write_text("second-boot")
    beacon = house.run / "healthy"
    beacon.write_text("0.4.0")
    early = time.time() - 3600
    os.utime(beacon, (early, early))
    house.helper("recover", HADASH_HELPER_BOOT_ID=str(boot))
    assert house.result()["ok"] is True
    assert house.link().endswith("slots/b/venv")


# --- the re-review of 204448d4 -----------------------------------------------------------


ALWAYS_THERE = {"/opt/hadash-agent", "/usr/lib/hadash-agent", "/etc/systemd/system", "/var/lib/hadash-update",
                # lib/updates.sh makes it on every install that has the helper
                "/etc/hadash-agent"}


@pytest.mark.parametrize("unit", ["hadash-update.service", "hadash-update-recover.service",
                                  "hadash-locate.service", "hadash-timezone.service"])
def test_every_writable_path_exists_on_every_pi_or_is_optional(unit: str) -> None:
    """A missing ReadWritePaths= entry fails the unit (226/NAMESPACE): cage and
    desktop Pis have no /usr/lib/hadash-kiosk, and /run/hadash may not exist yet."""
    for line in (AGENT_DIR / "systemd" / unit).read_text().splitlines():
        if line.startswith("ReadWritePaths="):
            for path in line.split("=", 1)[1].split():
                assert path.startswith("-") or path in ALWAYS_THERE, (unit, path)


def test_recovery_never_holds_up_the_boot_or_waits_on_the_agent() -> None:
    """After=hadash-agent with WantedBy=multi-user is a cycle in desktop mode
    (the agent is After=graphical.target); a oneshot would hold the targets."""
    text = (AGENT_DIR / "systemd" / "hadash-update-recover.service").read_text()
    assert "After=hadash-agent" not in text
    assert "Type=exec" in text
    assert "ProtectSystem=strict" in text


def test_an_update_waits_for_a_recovery_already_running(house: House) -> None:
    import fcntl

    house.state.mkdir(mode=0o755)
    fd = os.open(house.state, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    house.request()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            subprocess.run([sys.executable, "-I", str(SCRIPT), "update"], env=house.env(),
                           capture_output=True, timeout=3, check=False)
    finally:
        os.close(fd)


def test_a_failure_on_the_way_is_reported_not_lost(house: House) -> None:
    kiosk = house.root / "kiosk"
    kiosk.mkdir()
    kiosk.chmod(0o777)  # not root's alone: the launcher swap refuses it
    (kiosk / "hadash-browser").write_text("old\n")
    house.serve(_tarball("0.4.0", {"agent/kiosk/hadash-browser": b"#!/bin/sh\n"}))
    house.request()
    done = house.helper("update", HADASH_HELPER_KIOSK_DIR=str(kiosk))
    assert done.returncode == 0, done.stderr
    result = house.result()
    assert result["ok"] is False and result["request"] == REQUEST_ID and result["reason"]
    assert house.link().endswith("slots/a/venv")


def test_a_rollback_takes_away_a_launcher_that_was_not_there_before(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    kiosk = tmp_path / "kiosk"
    kiosk.mkdir(mode=0o755)
    house.serve(_tarball("0.4.0", {"agent/kiosk/hadash-browser": b"#!/bin/sh\n"}))
    house.request()
    house.helper("update", HADASH_HELPER_KIOSK_DIR=str(kiosk))
    assert house.result()["reason"] == "the new version did not start"
    assert not (kiosk / "hadash-browser").exists()


def test_a_helper_update_switches_the_boot_recovery_on(house: House) -> None:
    unit = (AGENT_DIR / "systemd" / "hadash-update-recover.service").read_bytes()
    house.serve(_tarball("0.4.0", {"agent/systemd/hadash-update-recover.service": unit}))
    house.request()
    house.helper("update")
    log = (house.root / "systemctl.log").read_text()
    assert "daemon-reload" in log and "enable hadash-update-recover.service" in log


# --- a new kiosk launcher proves itself on the next start ----------------------------------
#
# The running browser was started by the old launcher, so the health wait after
# an update says nothing about the new one. The new launcher first runs at the
# next boot (the nightly restart); the boot recovery waits for the screen to
# paint then, and puts the old launcher back (and restarts) if it never does.


def _launcher_house(tmp_path: Path, old: bytes = b"#!/bin/sh\nold\n") -> tuple[House, Path, Path]:
    house = House(tmp_path)
    kiosk = tmp_path / "kiosk"
    kiosk.mkdir(mode=0o755)
    (kiosk / "hadash-browser").write_bytes(old)
    boot = tmp_path / "boot_id"
    boot.write_text("first-boot")
    house.serve(_tarball("0.4.0", {"agent/kiosk/hadash-browser": b"#!/bin/sh\nnew\n"}))
    house.request()
    house.helper("update", HADASH_HELPER_KIOSK_DIR=str(kiosk), HADASH_HELPER_BOOT_ID=str(boot))
    assert house.result()["ok"] is True
    return house, kiosk, boot


def test_a_changed_launcher_is_checked_at_the_next_start(tmp_path: Path) -> None:
    house, _kiosk, _boot = _launcher_house(tmp_path)
    assert (house.state / "launcher-check.json").exists()
    assert (house.prefix / "slots" / "kiosk-before" / "hadash-browser").read_bytes().endswith(b"old\n")


def test_an_unchanged_launcher_needs_no_check(tmp_path: Path) -> None:
    house, _kiosk, _boot = _launcher_house(tmp_path, old=b"#!/bin/sh\nnew\n")
    assert not (house.state / "launcher-check.json").exists()


def test_the_check_waits_for_the_next_boot(tmp_path: Path) -> None:
    house, kiosk, boot = _launcher_house(tmp_path)
    (house.run / "healthy").unlink(missing_ok=True)
    house.helper("recover", HADASH_HELPER_KIOSK_DIR=str(kiosk), HADASH_HELPER_BOOT_ID=str(boot))
    assert (house.state / "launcher-check.json").exists()
    assert (kiosk / "hadash-browser").read_bytes().endswith(b"new\n")
    assert not (house.root / "rebooted").exists()


def test_a_launcher_that_paints_after_the_boot_is_kept(tmp_path: Path) -> None:
    house, kiosk, boot = _launcher_house(tmp_path)
    boot.write_text("second-boot")
    (house.run / "healthy").write_text("0.4.0")
    house.helper("recover", HADASH_HELPER_KIOSK_DIR=str(kiosk), HADASH_HELPER_BOOT_ID=str(boot))
    assert not (house.state / "launcher-check.json").exists()
    assert (kiosk / "hadash-browser").read_bytes().endswith(b"new\n")
    assert not (house.root / "rebooted").exists()


def test_a_launcher_that_never_paints_is_put_back_once(tmp_path: Path) -> None:
    house, kiosk, boot = _launcher_house(tmp_path)
    boot.write_text("second-boot")
    (house.run / "healthy").unlink(missing_ok=True)
    house.helper("recover", HADASH_HELPER_KIOSK_DIR=str(kiosk), HADASH_HELPER_BOOT_ID=str(boot))
    assert (kiosk / "hadash-browser").read_bytes().endswith(b"old\n")
    assert (house.root / "rebooted").exists()
    # Gone before the restart: a launcher put back never loops the Pi.
    assert not (house.state / "launcher-check.json").exists()


# --- pin: an image's screen pins its server's key once, when it is adopted ------


def _discover_house(house: House) -> str:
    """A screen from an image: nothing pinned yet, the image's marker in place."""
    pem = (house.trust / "update-key.pem").read_text()
    (house.trust / "update-key.pem").unlink()
    (house.trust / "update.json").unlink()
    (house.trust / "discover").write_text("")
    return pem


def _pin_request(house: House, **body) -> None:
    (house.run / "pin-request").write_text(json.dumps(body))


def test_an_adopted_image_pins_the_key_and_server_once(house: House) -> None:
    pem = _discover_house(house)
    _pin_request(house, server="http://homeframe.local:8080", update_key=pem)
    done = house.helper("pin")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (house.trust / "update-key.pem").read_text() == pem
    assert json.loads((house.trust / "update.json").read_text()) == {
        "server": "http://homeframe.local:8080"
    }
    assert not (house.trust / "discover").exists()
    assert not (house.run / "pin-request").exists()
    # A second request (another server, or the agent turned hostile) changes nothing.
    other = house.root / "other.pem"
    _openssl("genpkey", "-algorithm", "ed25519", "-out", str(other))
    out = subprocess.run(["openssl", "pkey", "-in", str(other), "-pubout"],
                         capture_output=True, text=True, check=True).stdout
    _pin_request(house, server="http://rogue.local", update_key=out)
    house.helper("pin")
    assert (house.trust / "update-key.pem").read_text() == pem
    assert "homeframe.local" in (house.trust / "update.json").read_text()


def test_a_screen_installed_by_the_one_line_is_never_pinned_by_the_agent(house: House) -> None:
    # Its key came with the install; no marker, so a request is refused.
    pinned = (house.trust / "update-key.pem").read_text()
    (house.trust / "update-key.pem").unlink()  # even with no key (an older server)
    _pin_request(house, server="http://rogue.local", update_key=pinned)
    house.helper("pin")
    assert not (house.trust / "update-key.pem").exists()


@pytest.mark.parametrize(
    "body",
    [
        {"server": "file:///etc/shadow", "update_key": "PEM"},
        {"server": "http://ok.local", "update_key": "-----BEGIN PUBLIC KEY-----\nnope\n-----END PUBLIC KEY-----\n"},
        {"server": "http://ok.local; rm -rf /", "update_key": "PEM"},
        {"server": 5, "update_key": None},
    ],
)
def test_a_malformed_pin_request_is_refused(house: House, body: dict) -> None:
    pem = _discover_house(house)
    if body.get("update_key") == "PEM":
        body = {**body, "update_key": pem}
    _pin_request(house, **body)
    house.helper("pin")
    assert not (house.trust / "update-key.pem").exists()
    # Single use: a refused request disarms the marker too.
    assert not (house.trust / "discover").exists()


def test_a_pin_request_through_a_symlink_is_not_read(house: House) -> None:
    pem = _discover_house(house)
    real = house.root / "elsewhere.json"
    real.write_text(json.dumps({"server": "http://homeframe.local", "update_key": pem}))
    (house.run / "pin-request").symlink_to(real)
    house.helper("pin")
    assert not (house.trust / "update-key.pem").exists()


# --- wifi ------------------------------------------------------------------------------------


def _wifi_house(house: House, *, online: bool = False, joins: bool = True) -> dict[str, str]:
    nm = house.root / "etc" / "NetworkManager" / "system-connections"
    nm.mkdir(parents=True)
    nm.chmod(0o700)
    routes = house.root / "route"
    rows = ["Iface\tDestination\tGateway"]
    if online:
        rows.append("eth0\t00000000\t0102A8C0")
    rows.append("eth0\t0002A8C0\t00000000")
    routes.write_text("\n".join(rows) + "\n")
    nmcli = House._script(
        house.root / "bin" / "nmcli",
        f'echo "$@" >> {house.root}/nmcli.log; ' + ("exit 0" if joins else 'case "$*" in *up*) exit 4;; esac'),
    )
    return {"HADASH_HELPER_NM_DIR": str(nm), "HADASH_HELPER_ROUTES": str(routes),
            "HADASH_HELPER_NMCLI": str(nmcli)}


def _wifi_request(house: House, **body) -> None:
    (house.run / "wifi-request").write_text(json.dumps(body))


def _wifi_result(house: House) -> dict:
    return json.loads((house.state / "wifi-result.json").read_text())


def test_a_screen_with_no_network_joins_the_wifi_picked_on_it(house: House) -> None:
    env = _wifi_house(house)
    _wifi_request(house, ssid="Home; rm -rf / $(x)", psk=" pa\\ss;word#1")
    done = house.helper("wifi", **env)
    assert done.returncode == 0, done.stdout + done.stderr
    keyfile = house.root / "etc" / "NetworkManager" / "system-connections" / "homeframe-wifi.nmconnection"
    assert keyfile.stat().st_mode & 0o777 == 0o600
    text = keyfile.read_text()
    # The name as bytes, the password escaped for GKeyFile: neither can break a line.
    assert "ssid=" + "".join(f"{b};" for b in b"Home; rm -rf / $(x)") in text
    assert "psk=\\s" + "pa\\\\ss;word#1" in text
    assert "key-mgmt=wpa-psk" in text
    log = (house.root / "nmcli.log").read_text()
    assert "connection reload" in log and "connection up id homeframe-wifi" in log
    assert "word" not in log  # never on a command line
    assert _wifi_result(house)["ok"] is True
    assert "word" not in done.stdout
    assert not (house.run / "wifi-request").exists()


def test_a_network_typed_by_name_is_joined_as_a_hidden_one(house: House) -> None:
    """ "My network is not listed" on the screen (#233): NetworkManager asks
    for the network by name. Only the word true counts."""
    env = _wifi_house(house)
    keyfile = house.root / "etc" / "NetworkManager" / "system-connections" / "homeframe-wifi.nmconnection"
    _wifi_request(house, ssid="Quiet Net", psk="password1", hidden=True)
    done = house.helper("wifi", **env)
    assert done.returncode == 0, done.stdout + done.stderr
    text = keyfile.read_text()
    assert "ssid=" + "".join(f"{b};" for b in b"Quiet Net") + "\nhidden=true\n\n[wifi-security]" in text
    assert keyfile.stat().st_mode & 0o777 == 0o600
    assert _wifi_result(house) | {"at": ""} == {"ssid": "Quiet Net", "ok": True, "reason": None, "at": ""}
    assert "typed by name" in done.stdout + done.stderr
    for not_true in ("true", 1, False):
        _wifi_request(house, ssid="Home", psk="password1", hidden=not_true)
        house.helper("wifi", **env)
        assert "hidden" not in keyfile.read_text(), not_true


def test_a_screen_with_its_wifi_switched_off_has_it_turned_on(house: House) -> None:
    """A card written without Imager's settings starts with Wi-Fi off (no
    country set): the screen's own Wi-Fi setup asks root to turn it on."""
    env = _wifi_house(house)
    rfkill = House._script(house.root / "bin" / "rfkill", f'echo "rfkill $@" >> {house.root}/nmcli.log')
    _wifi_request(house, radio="on", id="x")
    done = house.helper("wifi", **env, HADASH_HELPER_RFKILL=str(rfkill))
    assert done.returncode == 0, done.stderr
    log = (house.root / "nmcli.log").read_text()
    assert "rfkill unblock wlan" in log and "radio wifi on" in log
    assert "connection up" not in log
    assert not (house.run / "wifi-request").exists()
    assert not (house.state / "wifi-result.json").exists()


def test_an_adopted_screen_online_keeps_its_radio_as_it_is(house: House) -> None:
    env = _wifi_house(house, online=True)  # no discover marker: adopted
    _wifi_request(house, radio="on", id="x")
    done = house.helper("wifi", **env)
    assert done.returncode == 0, done.stderr
    assert not (house.root / "nmcli.log").exists()


def test_an_open_network_has_no_security_section(house: House) -> None:
    env = _wifi_house(house)
    _wifi_request(house, ssid="Cafe", psk="")
    house.helper("wifi", **env)
    text = (house.root / "etc" / "NetworkManager" / "system-connections"
            / "homeframe-wifi.nmconnection").read_text()
    assert "[wifi-security]" not in text


def test_an_adopted_screen_that_is_online_cannot_be_moved_to_another_network(house: House) -> None:
    env = _wifi_house(house, online=True)  # no discover marker: adopted
    _wifi_request(house, ssid="Evil", psk="password1")
    house.helper("wifi", **env)
    assert not (house.root / "etc" / "NetworkManager" / "system-connections"
                / "homeframe-wifi.nmconnection").exists()
    assert _wifi_result(house) | {"at": None} == {"ssid": "Evil", "ok": False, "reason": "online", "at": None}


def test_a_screen_not_adopted_yet_may_change_its_wifi_while_online(house: House) -> None:
    _discover_house(house)
    env = _wifi_house(house, online=True)
    _wifi_request(house, ssid="Home", psk="password1")
    house.helper("wifi", **env)
    assert _wifi_result(house)["ok"] is True


# --- the Wi-Fi country, from what the networks announce (#254) ------------------

SCAN = """BSS 02:00:00:00:00:01(on wlan0)
\tfreq: 2412
\tSSID: Home
\tCountry: US\tEnvironment: Indoor/Outdoor
\t\tChannels [1 - 11] @ 30 dBm
BSS 02:00:00:00:00:02(on wlan0)
\tSSID: Neighbor One
\tCountry: DE\tEnvironment: Indoor/Outdoor
BSS 02:00:00:00:00:03(on wlan0)
\tSSID: Neighbor Two
\tCountry: DE\tEnvironment: Indoor only
BSS 02:00:00:00:00:04(on wlan0)
\tSSID: Says Nothing
BSS 02:00:00:00:00:05(on wlan0)
\tSSID: Odd
\tCountry: X2\tEnvironment: bogus
"""


def _iw_house(house: House, *, reg: str = "00", scan: str = SCAN, sets: bool = True) -> dict[str, str]:
    """An `iw` that answers `reg get`, `dev`, `dev wlan0 scan dump` and logs `reg set`."""
    (house.root / "scan.txt").write_text(scan)
    (house.root / "etc" / "modprobe.d").mkdir(parents=True, exist_ok=True)
    (house.root / "iso3166.tab").write_text("# codes\nDE\tGermany\nUS\tUnited States\nGB\tBritain (UK)\n")
    iw = House._script(
        house.root / "bin" / "iw",
        f'echo "iw $*" >> {house.root}/iw.log\n'
        'case "$*" in\n'
        f'  "reg get") printf "global\\ncountry {reg}: DFS-UNSET\\n\\t(2402 - 2472 @ 40)\\n" ;;\n'
        '  "dev") printf "phy#0\\n\\tInterface wlan0\\n\\t\\ttype managed\\n" ;;\n'
        f'  "dev wlan0 scan dump") cat {house.root}/scan.txt ;;\n'
        f'  "reg set "*) {"exit 0" if sets else "exit 1"} ;;\n'
        '  *) exit 2 ;;\n'
        'esac',
    )
    return {"HADASH_HELPER_IW": str(iw), "HADASH_HELPER_MODPROBE_DIR": str(house.root / "etc" / "modprobe.d"),
            "HADASH_HELPER_ISO3166": str(house.root / "iso3166.tab")}


def _join(house: House, ssid: str = "Home", **iw) -> subprocess.CompletedProcess:
    env = {**_wifi_house(house), **_iw_house(house, **iw)}
    _wifi_request(house, ssid=ssid, psk="password1")
    done = house.helper("wifi", **env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _wifi_result(house)["ok"] is True, "the country is never in the way of joining"
    return done


def _iw_log(house: House) -> list[str]:
    log = house.root / "iw.log"
    return log.read_text().splitlines() if log.exists() else []


def _country_file(house: House) -> Path:
    return house.root / "etc" / "modprobe.d" / "hadash-wifi-country.conf"


def test_a_screen_with_no_wifi_country_takes_the_picked_networks(house: House) -> None:
    """A card written without Imager's settings has no Wi-Fi country, and
    nobody is asked for one: the network picked on the screen announces it.
    Its own word wins over the neighbors', it is set before the join, and it
    is kept for the next start."""
    done = _join(house)
    assert "iw reg set US" in _iw_log(house)
    kept = _country_file(house).read_text()
    assert kept.splitlines()[-1] == "options cfg80211 ieee80211_regdom=US"
    assert _country_file(house).stat().st_mode & 0o777 == 0o644
    assert "country set to US" in done.stdout
    # Before the connection is brought up.
    assert (house.root / "iw.log").stat().st_mtime_ns <= (house.root / "nmcli.log").stat().st_mtime_ns


def test_a_network_that_announces_none_takes_what_most_networks_here_say(house: House) -> None:
    _join(house, ssid="Says Nothing")
    assert "iw reg set DE" in _iw_log(house)
    assert "ieee80211_regdom=DE" in _country_file(house).read_text()


@pytest.mark.parametrize("reg", ["US", "GB"])
def test_a_country_that_is_set_is_never_changed(house: House, reg: str) -> None:
    """Imager's settings or raspi-config set it: not this helper's to change."""
    _join(house, reg=reg)
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not any("scan" in line for line in _iw_log(house))
    assert not _country_file(house).exists()


@pytest.mark.parametrize("scan", [
    "",
    "BSS 02:00:00:00:00:04(on wlan0)\n\tSSID: Home\n",
    # A tie between the neighbors, and the picked network says nothing.
    "BSS 1(on wlan0)\n\tSSID: A\n\tCountry: US\tEnvironment: x\nBSS 2(on wlan0)\n\tSSID: B\n\tCountry: DE\tEnvironment: x\n",
    # Not a country: never an argument to anything.
    "BSS 1(on wlan0)\n\tSSID: Home\n\tCountry: X2\tEnvironment: x\n",
    "BSS 1(on wlan0)\n\tSSID: Home\n\tCountry: $(reboot)\tEnvironment: x\n",
    "BSS 1(on wlan0)\n\tSSID: Home\n\tCountry: us\tEnvironment: x\n",
    "BSS 1(on wlan0)\n\tSSID: Home\n\tCountry: ZZ\tEnvironment: x\n",
    # The picked network's own access points disagree, and so do the rest.
    "BSS 1(on wlan0)\n\tSSID: Home\n\tCountry: US\tEnvironment: x\nBSS 2(on wlan0)\n\tSSID: Home\n\tCountry: DE\tEnvironment: x\n",
])
def test_with_no_clear_country_nothing_is_set_and_the_join_goes_on(house: House, scan: str) -> None:
    done = _join(house, scan=scan)
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not _country_file(house).exists()
    assert "no country set" in done.stdout


def test_a_country_that_could_not_be_set_is_not_kept(house: House) -> None:
    done = _join(house, sets=False)
    assert not _country_file(house).exists()
    assert "could not be set" in done.stdout


def test_a_country_kept_by_an_earlier_run_is_not_asked_for_again(house: House) -> None:
    _join(house)
    (house.root / "iw.log").unlink()
    (house.state / "wifi-result.json").unlink()
    _wifi_request(house, ssid="Neighbor One", psk="password1")
    env = {"HADASH_HELPER_NM_DIR": str(house.root / "etc" / "NetworkManager" / "system-connections"),
           "HADASH_HELPER_ROUTES": str(house.root / "route"),
           "HADASH_HELPER_NMCLI": str(house.root / "bin" / "nmcli"),
           "HADASH_HELPER_IW": str(house.root / "bin" / "iw"),
           "HADASH_HELPER_MODPROBE_DIR": str(house.root / "etc" / "modprobe.d"),
           "HADASH_HELPER_ISO3166": str(house.root / "iso3166.tab")}
    assert house.helper("wifi", **env).returncode == 0
    assert _iw_log(house) == ["iw reg get"]
    assert "ieee80211_regdom=US" in _country_file(house).read_text()


def test_a_network_name_is_matched_as_iw_prints_it(house: House) -> None:
    """Spaces at the ends and bytes outside ASCII are escaped in iw's list."""
    scan = ("BSS 1(on wlan0)\n\tSSID: Caf\\xc3\\xa9 5G\\x20\n\tCountry: GB\tEnvironment: x\n"
            "BSS 2(on wlan0)\n\tSSID: A\n\tCountry: DE\tEnvironment: x\n"
            "BSS 3(on wlan0)\n\tSSID: B\n\tCountry: DE\tEnvironment: x\n")
    _join(house, ssid="Café 5G ", scan=scan)
    assert "iw reg set GB" in _iw_log(house)


def test_without_iw_the_join_is_as_before(house: House) -> None:
    env = {**_wifi_house(house), "HADASH_HELPER_IW": str(house.root / "bin" / "no-such-iw"),
           "HADASH_HELPER_MODPROBE_DIR": str(house.root / "etc" / "modprobe.d")}
    _wifi_request(house, ssid="Home", psk="password1")
    assert house.helper("wifi", **env).returncode == 0
    assert _wifi_result(house)["ok"] is True
    assert not _country_file(house).exists()


# --- the Wi-Fi country, picked on the screen (#254) -------------------------------


def _country_ask(house: House, country: str = "", *, ask_id: str = "ab12", online: bool = False,
                 **iw) -> subprocess.CompletedProcess:
    env = {**_wifi_house(house, online=online), **_iw_house(house, **iw)}
    _wifi_request(house, country=country, id=ask_id)
    done = house.helper("wifi", **env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (house.run / "wifi-request").exists()
    return done


def _country_told(house: House) -> dict:
    told = json.loads((house.state / "wifi-country.json").read_text())
    assert told.pop("at")
    return told


NO_COUNTRY_SCAN = "BSS 02:00:00:00:00:04(on wlan0)\n\tSSID: Home\n"


def test_the_screen_is_told_there_is_no_country_and_none_announced(house: House) -> None:
    """The agent may not ask the kernel itself: root says what the country is
    and whether the networks in range announce one. Nothing is set by asking."""
    _country_ask(house, scan=NO_COUNTRY_SCAN)
    assert _country_told(house) == {"id": "ab12", "known": True, "country": "", "ours": False, "heard": ""}
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not _country_file(house).exists()
    assert not (house.root / "nmcli.log").exists()


def test_the_screen_is_told_what_the_networks_announce(house: House) -> None:
    _country_ask(house)  # SCAN: two say DE, one says US
    assert _country_told(house) == {"id": "ab12", "known": True, "country": "", "ours": False, "heard": "DE"}
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))


def test_a_country_set_elsewhere_is_told_and_is_not_ours(house: House) -> None:
    _country_ask(house, reg="GB")
    assert _country_told(house) == {"id": "ab12", "known": True, "country": "GB", "ours": False, "heard": ""}


def test_the_country_picked_on_the_screen_is_set_the_way_an_announced_one_is(house: House) -> None:
    """One mechanism: `iw reg set`, the same file for the next start, and the
    radio looks again at once."""
    done = _country_ask(house, "US", scan=NO_COUNTRY_SCAN)
    assert "iw reg set US" in _iw_log(house)
    kept = _country_file(house).read_text()
    assert kept.splitlines()[-1] == "options cfg80211 ieee80211_regdom=US"
    assert _country_file(house).stat().st_mode & 0o777 == 0o644
    assert "country set to US, as chosen on the screen" in done.stdout
    assert "device wifi rescan" in (house.root / "nmcli.log").read_text()
    assert _country_told(house) == {"id": "ab12", "known": True, "country": "US", "ours": True, "heard": ""}
    # A join after it leaves the person's choice alone, whatever is announced.
    (house.root / "iw.log").unlink()
    (house.root / "scan.txt").write_text(SCAN)
    _wifi_request(house, ssid="Neighbor One", psk="password1")
    env = {"HADASH_HELPER_NM_DIR": str(house.root / "etc" / "NetworkManager" / "system-connections"),
           "HADASH_HELPER_ROUTES": str(house.root / "route"),
           "HADASH_HELPER_NMCLI": str(house.root / "bin" / "nmcli"),
           "HADASH_HELPER_IW": str(house.root / "bin" / "iw"),
           "HADASH_HELPER_MODPROBE_DIR": str(house.root / "etc" / "modprobe.d"),
           "HADASH_HELPER_ISO3166": str(house.root / "iso3166.tab")}
    assert house.helper("wifi", **env).returncode == 0
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert "ieee80211_regdom=US" in _country_file(house).read_text()


def test_a_country_picked_here_can_be_picked_again(house: House) -> None:
    """The file is this helper's own, so the country in force is its to change."""
    _country_ask(house, "US", scan=NO_COUNTRY_SCAN)
    _wifi_request(house, country="DE", id="cd34")
    env = {"HADASH_HELPER_ROUTES": str(house.root / "route"),
           "HADASH_HELPER_NMCLI": str(house.root / "bin" / "nmcli"),
           **_iw_house(house, reg="US", scan=NO_COUNTRY_SCAN)}
    assert house.helper("wifi", **env).returncode == 0
    assert "iw reg set DE" in _iw_log(house)
    assert "ieee80211_regdom=DE" in _country_file(house).read_text()
    # (This iw goes on answering US: the answer is read back from the radio.)
    assert _country_told(house) == {"id": "cd34", "known": True, "country": "US", "ours": True, "heard": ""}


def test_a_country_set_by_imager_is_not_changed_from_the_screen(house: House) -> None:
    done = _country_ask(house, "US", reg="GB")
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not _country_file(house).exists()
    assert "it was not set here" in done.stdout
    assert _country_told(house)["country"] == "GB" and _country_told(house)["ours"] is False


@pytest.mark.parametrize("country", ["us", "USA", "ZZ", "U$", "$(reboot)", "00", 5, ["US"]])
def test_what_is_not_a_country_is_never_set(house: House, country: object) -> None:
    """Two capital letters tzdata lists, or nothing reaches `iw`."""
    _country_ask(house, country, scan=NO_COUNTRY_SCAN)  # type: ignore[arg-type]
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not _country_file(house).exists()
    assert _country_told(house)["country"] == ""


def test_an_adopted_screen_online_keeps_its_country(house: House) -> None:
    done = _country_ask(house, "US", online=True, scan=NO_COUNTRY_SCAN)  # no discover marker: adopted
    assert not any(line.startswith("iw reg set") for line in _iw_log(house))
    assert not _country_file(house).exists()
    assert "adopted and online" in done.stdout


def test_a_country_the_radio_would_not_take_is_not_kept(house: House) -> None:
    _country_ask(house, "US", scan=NO_COUNTRY_SCAN, sets=False)
    assert not _country_file(house).exists()
    assert _country_told(house) == {"id": "ab12", "known": True, "country": "", "ours": False, "heard": ""}


def test_without_iw_the_screen_is_told_the_country_cannot_be_known(house: House) -> None:
    env = {**_wifi_house(house), "HADASH_HELPER_IW": str(house.root / "bin" / "no-such-iw"),
           "HADASH_HELPER_MODPROBE_DIR": str(house.root / "etc" / "modprobe.d")}
    _wifi_request(house, country="US", id="ab12")
    assert house.helper("wifi", **env).returncode == 0
    assert _country_told(house)["known"] is False
    assert not _country_file(house).exists()


@pytest.mark.parametrize(
    "body",
    [
        {"ssid": "", "psk": "password1"},
        {"ssid": "x" * 33, "psk": "password1"},
        {"ssid": "Home\nid=evil", "psk": "password1"},
        {"ssid": "Home", "psk": "short"},
        {"ssid": "Home", "psk": "line\nbreak1"},
        {"ssid": "Home", "psk": "x" * 64},
        {"ssid": 5, "psk": None},
    ],
)
def test_a_malformed_wifi_request_is_refused(house: House, body: dict) -> None:
    env = _wifi_house(house)
    _wifi_request(house, **body)
    house.helper("wifi", **env)
    assert not (house.root / "etc" / "NetworkManager" / "system-connections"
                / "homeframe-wifi.nmconnection").exists()
    assert _wifi_result(house)["ok"] is False
    assert not (house.root / "nmcli.log").exists()


def test_a_failed_join_is_reported(house: House) -> None:
    env = _wifi_house(house, joins=False)
    _wifi_request(house, ssid="Home", psk="password1")
    house.helper("wifi", **env)
    assert _wifi_result(house)["ok"] is False and _wifi_result(house)["reason"] == "join"


def test_a_wifi_request_through_a_symlink_is_not_read(house: House) -> None:
    env = _wifi_house(house)
    real = house.root / "elsewhere.json"
    real.write_text(json.dumps({"ssid": "Home", "psk": "password1"}))
    (house.run / "wifi-request").symlink_to(real)
    house.helper("wifi", **env)
    assert not (house.state / "wifi-result.json").exists()


# --- the house's time zone (agent housezone.py) ------------------------------------------------


def _zone_rig(house: House, now: str = "Etc/UTC") -> dict[str, str]:
    zoneinfo = house.root / "zoneinfo"
    (zoneinfo / "America").mkdir(parents=True, exist_ok=True)
    (zoneinfo / "America" / "Los_Angeles").write_bytes(b"TZif")
    (zoneinfo / "UTC").write_bytes(b"TZif")
    tool = house._script(
        house.root / "bin" / "timedatectl",
        f'if [ "$1" = show ]; then echo {now}; else echo "$@" >> {house.root}/timedatectl.log; fi',
    )
    return {"HADASH_HELPER_TIMEDATECTL": str(tool), "HADASH_HELPER_ZONEINFO": str(zoneinfo)}


def _zone_log(house: House) -> list[str]:
    log = house.root / "timedatectl.log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_houses_time_zone_is_set_and_the_request_is_spent(house: House) -> None:
    (house.run / "timezone-request").write_text(json.dumps({"zone": "America/Los_Angeles"}))
    done = house.helper("timezone", **_zone_rig(house))
    assert done.returncode == 0, done.stderr
    assert _zone_log(house) == ["set-timezone America/Los_Angeles"]
    assert not (house.run / "timezone-request").exists()


def test_a_screen_already_on_the_houses_zone_is_left_alone(house: House) -> None:
    (house.run / "timezone-request").write_text(json.dumps({"zone": "America/Los_Angeles"}))
    house.helper("timezone", **_zone_rig(house, now="America/Los_Angeles"))
    assert _zone_log(house) == []


@pytest.mark.parametrize("zone", [
    "Mars/Olympus", "../../etc/passwd", "America/Los_Angeles; reboot", "-h", "America/../UTC",
    "", 7, None, ["UTC"], "A" * 200,
])
def test_a_zone_this_screen_does_not_have_is_refused(house: House, zone: object) -> None:
    (house.run / "timezone-request").write_text(json.dumps({"zone": zone}))
    done = house.helper("timezone", **_zone_rig(house))
    assert done.returncode == 0
    assert _zone_log(house) == []
    assert not (house.run / "timezone-request").exists()


def test_a_zone_request_through_a_symlink_is_not_read(house: House) -> None:
    real = house.root / "elsewhere.json"
    real.write_text(json.dumps({"zone": "America/Los_Angeles"}))
    (house.run / "timezone-request").symlink_to(real)
    house.helper("timezone", **_zone_rig(house))
    assert _zone_log(house) == []
    assert real.exists()


def _updated_by_an_older_helper(house: House) -> None:
    """The running version's bundle has the time zone units; the unit
    directory does not (the helper that installed it did not know them)."""
    slot = house.prefix / "slots" / "b"
    (slot / "venv").mkdir(parents=True)
    (slot / "venv" / "VERSION").write_text("0.7.1\n")
    (slot / "bundle" / "systemd").mkdir(parents=True)
    for name in ("hadash-timezone.path", "hadash-timezone.service"):
        (slot / "bundle" / "systemd" / name).write_bytes((AGENT_DIR / "systemd" / name).read_bytes())
    venv = house.prefix / "venv"
    (house.prefix / "slots" / "a").mkdir(parents=True)
    venv.rename(house.prefix / "slots" / "a" / "venv")
    venv.symlink_to(slot / "venv")


def test_the_time_zone_units_arrive_with_the_next_look_for_os_updates(house: House) -> None:
    """#231: a mini PC is not restarted for months. The job that looks for OS
    updates every 15 minutes adds the units, and the path unit, started,
    takes the request the agent left at its start."""
    _updated_by_an_older_helper(house)
    done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    assert done.returncode == 0, done.stderr
    assert (house.units / "hadash-timezone.service").is_file()
    assert "enable --now hadash-timezone.path" in (house.root / "systemctl.log").read_text()
    # Once: the next look finds them there.
    (house.root / "systemctl.log").write_text("")
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    assert "hadash-timezone" not in (house.root / "systemctl.log").read_text()


def _hdmi_house(house: House, **over: str) -> dict[str, str]:
    """A screen with the agent's unit, no backlight device, no ddcutil yet,
    and an apt that installs it (#59)."""
    (house.units / "hadash-agent.service").write_text("[Service]\nUser=kiosk\n")
    tool = house.root / "usr" / "bin" / "ddcutil"
    tool.parent.mkdir(parents=True)
    modules = house.root / "etc" / "modules-load.d"
    modules.mkdir(parents=True)
    log = house.root / "ddc.log"
    apt = house._script(house.root / "bin" / "apt-ddc",
                        f'echo "$@" >> {house.root}/apt.log\n'
                        f'case "$*" in *install*ddcutil*) touch {tool} ;; esac')
    return {
        "HADASH_HELPER_APT_COUNT": "true",
        "HADASH_HELPER_APT": str(apt),
        "HADASH_HELPER_DDCUTIL": str(tool),
        "HADASH_HELPER_BACKLIGHTS": str(house.root / "no-backlights"),
        "HADASH_HELPER_MODULES_LOAD": str(modules),
        "HADASH_HELPER_SHOW_USER": "echo kiosk",
        "HADASH_HELPER_GETENT": "true",
        "HADASH_HELPER_GROUPS_OF": "echo kiosk video input",
        "HADASH_HELPER_MODPROBE": f"sh -c 'echo modprobe >> {log}'",
        "HADASH_HELPER_USERMOD": f"sh -c 'echo usermod \"$@\" >> {log}' usermod",
        **over,
    }


def test_a_screen_on_a_monitor_gets_ddcutil_with_the_next_look_for_os_updates(house: House) -> None:
    """#59: the tool, i2c-dev at every start, the agent in the i2c group, and
    one restart of the agent, which is how it gets the group."""
    env = _hdmi_house(house)
    done = house.helper("os-update", **env)
    assert done.returncode == 0, done.stderr
    assert "install -y --no-install-recommends ddcutil i2c-tools" in (house.root / "apt.log").read_text()
    assert (house.root / "etc" / "modules-load.d" / "hadash-i2c.conf").read_text() == "i2c-dev\n"
    assert (house.root / "ddc.log").read_text().splitlines() == ["modprobe", "usermod -aG i2c kiosk"]
    assert "try-restart hadash-agent.service" in (house.root / "systemctl.log").read_text()
    # The next look finds it all there: nothing installed, nobody restarted.
    (house.root / "apt.log").write_text("")
    (house.root / "systemctl.log").write_text("")
    (house.root / "ddc.log").write_text("")
    house.helper("os-update", **{**env, "HADASH_HELPER_GROUPS_OF": "echo kiosk video i2c"})
    assert "ddcutil" not in (house.root / "apt.log").read_text()
    assert "try-restart" not in (house.root / "systemctl.log").read_text()
    assert (house.root / "ddc.log").read_text() == ""


def test_ddcutil_that_will_not_install_is_tried_once_a_day_and_fails_nothing(house: House) -> None:
    env = _hdmi_house(house, HADASH_HELPER_APT=str(house.apt))
    assert house.helper("os-update", **env).returncode == 0
    assert "ddcutil" in (house.root / "apt.log").read_text()
    assert not (house.root / "ddc.log").exists()
    (house.root / "apt.log").write_text("")
    assert house.helper("os-update", **env).returncode == 0
    assert "ddcutil" not in (house.root / "apt.log").read_text()


def test_a_display_with_its_own_backlight_gets_no_ddcutil(house: House) -> None:
    backlights = house.root / "backlights"
    (backlights / "10-0045").mkdir(parents=True)
    env = _hdmi_house(house, HADASH_HELPER_BACKLIGHTS=str(backlights))
    assert house.helper("os-update", **env).returncode == 0
    apt = house.root / "apt.log"
    assert not apt.exists() or "ddcutil" not in apt.read_text()


def _labwc_house(house: House, *, labwc: bool = True, installs: bool = True) -> dict[str, str]:
    """A screen whose kiosk runs under labwc (its drop-in), no swaybg yet,
    and an apt that installs it or does not (#217)."""
    if labwc:
        dropins = house.units / "hadash-kiosk.service.d"
        dropins.mkdir(exist_ok=True)
        (dropins / "20-hadash-kiosk-labwc.conf").write_text("[Service]\nExecStart=\n")
    tool = house.root / "usr" / "bin" / "swaybg"
    tool.parent.mkdir(parents=True, exist_ok=True)
    apt = house._script(house.root / "bin" / "apt-ground",
                        f'echo "$@" >> {house.root}/apt.log\n'
                        + (f'case "$*" in *install*swaybg*) touch {tool} ;; esac' if installs else "true"))
    return {"HADASH_HELPER_APT_COUNT": "true", "HADASH_HELPER_APT": str(apt)}


def test_a_screen_under_labwc_gets_swaybg_with_the_next_look_for_os_updates(house: House) -> None:
    """#217: what paints the kiosk's ground before the first page. Nothing is
    restarted for it, and the next look finds it there."""
    env = _labwc_house(house)
    done = house.helper("os-update", **env)
    assert done.returncode == 0, done.stderr
    assert "install -y --no-install-recommends swaybg" in (house.root / "apt.log").read_text()
    log = house.root / "systemctl.log"
    assert not log.exists() or not re.search(r"restart.*kiosk", log.read_text())
    (house.root / "apt.log").write_text("")
    assert house.helper("os-update", **env).returncode == 0
    assert "swaybg" not in (house.root / "apt.log").read_text()


def test_swaybg_that_will_not_install_is_tried_once_a_day_and_fails_nothing(house: House) -> None:
    env = _labwc_house(house, installs=False)
    assert house.helper("os-update", **env).returncode == 0
    assert "swaybg" in (house.root / "apt.log").read_text()
    (house.root / "apt.log").write_text("")
    assert house.helper("os-update", **env).returncode == 0
    assert "swaybg" not in (house.root / "apt.log").read_text()


def test_a_screen_under_cage_gets_no_swaybg(house: House) -> None:
    env = _labwc_house(house, labwc=False)
    assert house.helper("os-update", **env).returncode == 0
    apt = house.root / "apt.log"
    assert not apt.exists() or "swaybg" not in apt.read_text()


def _doctor_house(house: House, mode: int = 0o755) -> Path:
    """A screen updated over the air: its bundle has `hadash-doctor`, its
    /usr/local/sbin does not."""
    _updated_by_an_older_helper(house)
    kiosk = house.prefix / "slots" / "b" / "bundle" / "kiosk"
    kiosk.mkdir()
    (kiosk / "hadash-doctor").write_bytes((AGENT_DIR / "kiosk" / "hadash-doctor").read_bytes())
    sbin = house.root / "usr" / "local" / "sbin"
    sbin.mkdir(parents=True)
    sbin.chmod(mode)
    return sbin


def test_a_screen_updated_over_the_air_gets_hadash_doctor(house: House) -> None:
    """#196/#217: the installer puts `sudo hadash-doctor` in place, so a Pi
    that only ever updated over the air was told to run a command it did not
    have. The 15-minute job adds it, from the running version's bundle."""
    sbin = _doctor_house(house)
    done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_SBIN=str(sbin))
    assert done.returncode == 0, done.stderr
    doctor = sbin / "hadash-doctor"
    assert doctor.read_bytes() == (AGENT_DIR / "kiosk" / "hadash-doctor").read_bytes()
    assert (doctor.stat().st_mode & 0o777) == 0o755
    # The units still arrive with it.
    assert (house.units / "hadash-timezone.service").is_file()


def test_an_update_over_the_air_brings_hadash_doctor_with_the_next_look(house: House) -> None:
    """#217, the whole way: a screen that has never seen the installer's
    /usr/local/sbin/hadash-doctor updates over the air to a bundle that
    carries it. The update's own unit may not write /usr (ProtectSystem), so
    the update leaves it; the 15-minute job, run by the helper the update
    just put in place and reading the slot that is live now, adds it. On a
    house Pi it arrived 15 minutes after the update (the timer's turn during
    the update found the state directory held), so the update now starts
    that job itself when it is done."""
    doctor_source = (AGENT_DIR / "kiosk" / "hadash-doctor").read_bytes()
    units = {f"agent/systemd/{name}": (AGENT_DIR / "systemd" / name).read_bytes()
             for name in ("hadash-timezone.path", "hadash-timezone.service")}
    house.serve(_tarball("0.4.0", {"agent/kiosk/hadash-doctor": doctor_source, **units}))
    sbin = house.root / "usr" / "local" / "sbin"
    sbin.mkdir(parents=True)
    # The update's unit sees /usr read-only.
    sbin.chmod(0o555)
    house.request()
    try:
        done = house.helper("update", HADASH_HELPER_SBIN=str(sbin))
    finally:
        sbin.chmod(0o755)
    assert done.returncode == 0, done.stderr
    assert house.result()["ok"] is True and house.link().endswith("slots/b/venv")
    assert (house.prefix / "slots" / "b" / "bundle" / "kiosk" / "hadash-doctor").is_file()
    assert (house.lib / "hadash-helper").read_bytes() == SCRIPT.read_bytes()
    if os.geteuid() != 0:
        assert not (sbin / "hadash-doctor").exists()
    # The new helper asks for that job at once: not at the timer's next turn.
    assert "start --no-block hadash-os-update.service" in (house.root / "systemctl.log").read_text()
    # The job, as the installed helper.
    job = subprocess.run(
        [sys.executable, "-I", str(house.lib / "hadash-helper"), "os-update"],
        env=house.env(HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_SBIN=str(sbin)),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert job.returncode == 0, job.stderr
    assert "hadash-doctor installed" in job.stdout
    assert (sbin / "hadash-doctor").read_bytes() == doctor_source
    assert ((sbin / "hadash-doctor").stat().st_mode & 0o777) == 0o755


def test_a_hadash_doctor_that_is_there_is_left_alone(house: House) -> None:
    sbin = _doctor_house(house)
    (sbin / "hadash-doctor").write_text("the installer's\n")
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_SBIN=str(sbin))
    assert (sbin / "hadash-doctor").read_text() == "the installer's\n"
    # A symlink planted at the name is not written through either.
    (sbin / "hadash-doctor").unlink()
    target = house.root / "elsewhere"
    (sbin / "hadash-doctor").symlink_to(target)
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_SBIN=str(sbin))
    assert not target.exists()


@pytest.mark.parametrize("mode", [0o775, 0o555])
def test_hadash_doctor_is_not_written_where_root_is_not_alone_or_may_not_write(
    house: House, mode: int
) -> None:
    """A directory others can write is not root's alone; one that cannot be
    written (the update's own units see /usr read-only) is left for the
    15-minute job. Either way the units are still added, and nothing fails."""
    if mode == 0o555 and os.geteuid() == 0:
        pytest.skip("root writes into a read-only directory")
    sbin = _doctor_house(house, mode)
    try:
        done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_SBIN=str(sbin))
    finally:
        sbin.chmod(0o755)
    assert done.returncode == 0, done.stderr
    assert not (sbin / "hadash-doctor").exists()
    assert (house.units / "hadash-timezone.service").is_file()


def test_the_bundle_carries_hadash_doctor() -> None:
    """What `_add_missing_doctor` copies is in every bundle (the whole agent
    directory), and is the wrapper install.sh puts in /usr/local/sbin."""
    assert (AGENT_DIR / "kiosk" / "hadash-doctor").is_file()
    assert 'install -m 0755 "$SOURCE_DIR/kiosk/hadash-doctor" /usr/local/sbin/hadash-doctor' in (
        AGENT_DIR / "install.sh").read_text()


def test_units_are_not_added_beside_an_update(house: House) -> None:
    """A version on trial holds root's state directory: its units wait."""
    import fcntl

    _updated_by_an_older_helper(house)
    house.state.mkdir(parents=True, exist_ok=True)
    held = os.open(house.state, os.O_RDONLY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    finally:
        os.close(held)
    assert done.returncode == 0, done.stderr
    assert not (house.units / "hadash-timezone.service").exists()


def test_a_screen_updated_by_an_older_helper_gets_the_time_zone_units_at_boot(house: House) -> None:
    slot = house.prefix / "slots" / "b"
    (slot / "venv").mkdir(parents=True)
    (slot / "venv" / "VERSION").write_text("0.6.4\n")
    (slot / "bundle" / "systemd").mkdir(parents=True)
    for name in ("hadash-timezone.path", "hadash-timezone.service"):
        (slot / "bundle" / "systemd" / name).write_bytes((AGENT_DIR / "systemd" / name).read_bytes())
    venv = house.prefix / "venv"
    (house.prefix / "slots" / "a").mkdir(parents=True)
    venv.rename(house.prefix / "slots" / "a" / "venv")
    venv.symlink_to(slot / "venv")
    done = house.helper("recover")
    assert done.returncode == 0, done.stderr
    assert "ExecStart=/usr/lib/hadash-agent/hadash-helper timezone" in (
        house.units / "hadash-timezone.service").read_text()
    assert "enable --now hadash-timezone.path" in (house.root / "systemctl.log").read_text()


# --- an update carried out by an older helper ------------------------------------------------
#
# The helper that carries an update out is the one from before it, and it
# copies only the files its own list names. A file new in the version it
# installed (lib/sound.sh once, the sound unit templates) stayed behind, and
# the job that needed it said `no_bundle` until the update after. The new
# helper brings the rest of its own list itself, the first time it runs.

NEW_FILES = {
    "agent/lib/sound.sh": (AGENT_DIR / "lib" / "sound.sh").read_bytes(),
    "agent/voice/requirements.txt": b"# the lock file\n",
    **{f"agent/systemd/{name}": (AGENT_DIR / "systemd" / name).read_bytes()
       for name in ("hadash-audio.service", "hadash-audio-session.service",
                    "hadash-audio-pulse.service", "hadash-voice.service", "hadash-voice.path",
                    "hadash-camera.service", "hadash-camera.path",
                    "hadash-screensound.service", "hadash-screensound.path",
                    "hadash-audio-quirks.path", "hadash-audio-quirks.service")},
}


def _older_helper(house: House) -> Path:
    """This helper as it was before it knew the sound files or how to bring
    its own list: what carried out the update on a screen in the field."""
    text = SCRIPT.read_text()
    for line in ('    ("lib/sound.sh", "lib", "sound.sh", 0o644),\n',
                 '    ("systemd/hadash-audio.service", "lib", "hadash-audio.service", 0o644),\n',
                 '    ("systemd/hadash-audio-quirks.path", "units", "hadash-audio-quirks.path", 0o644),\n',
                 "            _UPDATED = True\n"):
        assert line in text, line
        text = text.replace(line, "")
    older = house.root / "older-helper"
    older.write_text(text)
    return older


def _updated_by(house: House, helper: Path) -> None:
    house.serve(_tarball("0.4.0", NEW_FILES))
    house.request()
    done = subprocess.run([sys.executable, "-I", str(helper), "update"], env=house.env(),
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert house.result()["ok"] is True


def test_what_an_older_helper_left_behind_arrives_with_the_new_helpers_first_run(
        house: House) -> None:
    _updated_by(house, _older_helper(house))
    # The gap, as it was in the field: the new helper is there, its files are not.
    assert (house.lib / "hadash-helper").read_bytes() == SCRIPT.read_bytes()
    assert not (house.lib / "sound.sh").exists()
    assert not (house.lib / "hadash-audio.service").exists()
    assert not (house.units / "hadash-audio-quirks.path").exists()
    (house.root / "systemctl.log").write_text("")
    # The look for OS updates, every 15 minutes, is the new helper's first run.
    done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    assert done.returncode == 0, done.stderr
    assert (house.lib / "sound.sh").read_bytes() == NEW_FILES["agent/lib/sound.sh"]
    assert (house.lib / "hadash-audio.service").is_file()
    assert (house.units / "hadash-audio-quirks.path").is_file()
    log = (house.root / "systemctl.log").read_text()
    assert "daemon-reload" in log and "enable --now hadash-audio-quirks.path" in log
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"
    # Once per version: the next run finds it done.
    (house.root / "systemctl.log").write_text("")
    (house.lib / "sound.sh").unlink()
    house.helper("os-update", HADASH_HELPER_APT_COUNT="true")
    assert not (house.lib / "sound.sh").exists()
    assert (house.root / "systemctl.log").read_text() == ""


def test_the_new_helper_is_started_after_an_update_to_bring_its_own_list(house: House) -> None:
    """From this version on the wait is over at once: the helper that carried
    the update out starts the one it put in place."""
    _updated_by(house, SCRIPT)
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"
    assert (house.lib / "sound.sh").is_file()


def test_sound_setup_brings_its_library_instead_of_saying_no_bundle(house: House) -> None:
    _updated_by(house, _older_helper(house))
    bash = house._script(house.root / "bin" / "fake-bash", f'echo "$*" >> {house.root}/bash.log')
    user = house._script(house.root / "bin" / "show-user", "echo hadash")
    (house.run / "sound-request").write_text(json.dumps({"voice": False}))
    done = house.helper("sound", HADASH_HELPER_BASH=str(bash), HADASH_HELPER_SHOW_USER=str(user),
                        HADASH_HELPER_POLICY_DIR=str(house.root / "policies"),
                        HADASH_HELPER_AGENT_CONFIG=str(house.root / "agent.toml"))
    assert done.returncode == 0, done.stderr
    said = json.loads((house.state / "sound-result.json").read_text())
    assert said["state"] == "done" and said["ok"] is True, said
    assert "hadash_ensure_sound" in (house.root / "bash.log").read_text()


def test_a_slot_rolled_back_to_never_overwrites_the_newer_helpers_files(house: House) -> None:
    """The running bundle's helper is not this file: its files are not this
    helper's to copy (they are older)."""
    _updated_by(house, _older_helper(house))
    bundle = house.prefix / "slots" / "b" / "bundle"
    (bundle / "systemd" / "hadash-helper").write_text("#!/usr/bin/python3\n# another version\n")
    done = house.helper("sync")
    assert done.returncode == 0, done.stderr
    assert not (house.lib / "sound.sh").exists()
    assert not (house.state / "helper-synced").exists()


def test_nothing_is_brought_beside_a_version_on_trial(house: House) -> None:
    _updated_by(house, _older_helper(house))
    (house.state / "pending.json").write_text("{}")
    house.helper("sync")
    assert not (house.lib / "sound.sh").exists()


def test_the_new_helper_puts_right_what_earlier_versions_left_wrong(house: House) -> None:
    """With its files, once: the voice satellite's download directories go to
    the user it runs as, and a support account from before gets no sound
    session of its own."""
    _updated_by(house, _older_helper(house))
    voice = house.root / "opt" / "hadash-voice" / "lva" / "wakewords"
    voice.mkdir(parents=True)
    (house.state / "ssh-user").write_text("made by hadash-helper ssh\n")
    bash = house._script(house.root / "bin" / "fake-bash", f'echo "$*" >> {house.root}/bash.log')
    user = house._script(house.root / "bin" / "show-user", "echo hadash")
    done = house.helper("sync", HADASH_HELPER_BASH=str(bash), HADASH_HELPER_SHOW_USER=str(user))
    assert done.returncode == 0, done.stderr
    line, quiet = (house.root / "bash.log").read_text().strip().splitlines()
    assert 'hadash_voice_dirs "$2" "$3"' in line
    assert line.endswith(f"sound {house.lib}/sound.sh hadash {house.root}/opt/hadash-voice")
    # And the satellite stops asking Home Assistant for its timer list (#258).
    assert 'hadash_voice_no_actions "$2" 1' in quiet
    assert quiet.endswith(f"sound {house.lib}/sound.sh {house.root}/opt/hadash-voice")
    dropin = house.root / "etc" / "systemd" / "user" / "pipewire.socket.d" / "10-homeframe-support.conf"
    assert "ConditionUser=!homeframe-support" in dropin.read_text()


# --- a browser that started on about:blank starts on the dark page (#254) -------------

STARTING = (AGENT_DIR / "kiosk" / "starting.html").read_bytes()
BLANK_ENV = 'HADASH_PANEL_URL=about:blank\nHADASH_KIOSK_FLAGS="--kiosk --a"\nPULSE_SERVER=unix:/run/x\n'


def _update_with_the_page(house: House, env_text: str | None, *, kiosk: bool = True) -> Path:
    """An update to this version on a screen whose kiosk env is `env_text`."""
    kiosk_dir = house.root / "usr" / "lib" / "hadash-kiosk"
    if kiosk:
        kiosk_dir.mkdir(parents=True)
    env = house.root / "etc" / "hadash-kiosk.env"
    if env_text is not None:
        env.write_text(env_text)
        env.chmod(0o600)
    house.serve(_tarball("0.4.0", {**NEW_FILES, "agent/kiosk/starting.html": STARTING}))
    house.request()
    done = house.helper("update", HADASH_HELPER_KIOSK_DIR=str(kiosk_dir))
    assert done.returncode == 0, done.stderr
    assert house.result()["ok"] is True
    return env


def test_an_update_gives_a_blank_start_the_dark_starting_page(house: House) -> None:
    """Screens adopted by a code before 0.7.18 start their browser on
    about:blank at every boot. The update brings the page and names it in
    that one line; the flags and the sound line, the mode and the owner stay."""
    env = _update_with_the_page(house, BLANK_ENV)
    page = house.root / "usr" / "lib" / "hadash-kiosk" / "starting.html"
    assert page.read_bytes() == STARTING
    assert env.read_text() == BLANK_ENV.replace("about:blank", f"file://{page}")
    assert env.stat().st_mode & 0o777 == 0o600 and env.stat().st_uid == os.getuid()
    assert not env.is_symlink()
    # Nothing was restarted for it.
    log = house.root / "systemctl.log"
    assert "hadash-kiosk" not in (log.read_text() if log.exists() else "")
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


@pytest.mark.parametrize("text", [
    "HADASH_PANEL_URL=http://192.0.2.7:8080/panel?token=t\nHADASH_KIOSK_FLAGS=\n",
    "HADASH_PANEL_URL=file:///var/lib/hadash-agent/offline/index.html\nHADASH_KIOSK_FLAGS=\n",
    # Not that line, exactly: an address that only starts or ends like it.
    "HADASH_PANEL_URL=about:blank#x\nHADASH_KIOSK_FLAGS=\n",
    "HADASH_PANEL_URL=http://h/?next=about:blank\nHADASH_KIOSK_FLAGS=\n",
    "# HADASH_PANEL_URL=about:blank\nHADASH_PANEL_URL=https://h/panel\n",
    " HADASH_PANEL_URL=about:blank\n",
])
def test_an_address_somebody_gave_the_kiosk_is_never_touched(house: House, text: str) -> None:
    env = _update_with_the_page(house, text)
    assert env.read_text() == text
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


def test_no_kiosk_env_and_no_kiosk_are_nothing_to_do(house: House) -> None:
    env = _update_with_the_page(house, None, kiosk=False)
    assert not env.exists()
    assert not (house.root / "usr" / "lib" / "hadash-kiosk").exists()
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


def test_a_blank_start_waits_for_the_page(house: House) -> None:
    """No page to name (a screen without the kiosk's directory): the line
    stays, and the step is tried again once the page is there."""
    env = _update_with_the_page(house, BLANK_ENV, kiosk=False)
    assert env.read_text() == BLANK_ENV
    assert not (house.state / "helper-synced").exists()
    kiosk_dir = house.root / "usr" / "lib" / "hadash-kiosk"
    kiosk_dir.mkdir(parents=True)
    done = house.helper("os-update", HADASH_HELPER_APT_COUNT="true", HADASH_HELPER_KIOSK_DIR=str(kiosk_dir))
    assert done.returncode == 0, done.stderr
    assert f"HADASH_PANEL_URL=file://{kiosk_dir}/starting.html\n" in env.read_text()
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


def test_a_kiosk_env_that_is_a_link_is_left_alone(house: House) -> None:
    elsewhere = house.root / "elsewhere"
    elsewhere.write_text(BLANK_ENV)
    (house.root / "etc" / "hadash-kiosk.env").symlink_to(elsewhere)
    _update_with_the_page(house, None)
    assert elsewhere.read_text() == BLANK_ENV
    assert (house.root / "etc" / "hadash-kiosk.env").is_symlink()


def test_the_dark_start_is_done_once_and_a_second_run_changes_nothing(house: House) -> None:
    env = _update_with_the_page(house, BLANK_ENV)
    first = env.read_text()
    before = env.stat().st_ino
    (house.state / "helper-synced").unlink()
    done = house.helper("sync", HADASH_HELPER_KIOSK_DIR=str(house.root / "usr" / "lib" / "hadash-kiosk"))
    assert done.returncode == 0, done.stderr
    assert env.read_text() == first and env.stat().st_ino == before


QUIETBOOT = (AGENT_DIR / "lib" / "quietboot.sh").read_bytes()


SPLASH = {f"agent/splash/{name}": (AGENT_DIR / "splash" / name).read_bytes()
          for name in ("05-homeframe-splash.conf", "10-homeframe-after-kiosk.conf")}
#: The kiosk's drop-in as every version before 0.7.24 wrote it.
SPLASH_ENDS_FIRST = (
    "# Installed with the Homeframe boot splash (agent/lib/quietboot.sh: the Pi\n"
    "# image, and install.sh on a Raspberry Pi).\n"
    "[Unit]\nAfter=plymouth-quit.service plymouth-quit-wait.service\n")


def _update_on_a_quiet_boot(house: House, *, splash: bool = True, installed: bool = True,
                            dropin: str = "[Unit]\nAfter=plymouth-quit.service\n",
                            files: dict[str, bytes] | None = None) -> Path:
    """An update to this version on a screen that starts with the splash
    (its drop-in of the kiosk's unit), set up by install.sh (`installed`:
    what it changed is kept, and its way back is on the Pi) or from the
    image. The console's getty, masked or not, is what comes back."""
    if splash:
        dropins = house.units / "hadash-kiosk.service.d"
        dropins.mkdir(exist_ok=True)
        (dropins / "05-homeframe-splash.conf").write_text(dropin)
    if installed:
        kept = house.root / "var" / "backups" / "hadash-boot"
        kept.mkdir(parents=True)
        kept.chmod(0o700)  # as lib/quietboot.sh makes it
        (house.lib / "quietboot.sh").write_text("# as 0.7.20 installed it\n")
    house.serve(_tarball("0.4.0", {**NEW_FILES, "agent/lib/quietboot.sh": QUIETBOOT, **(files or {})}))
    house.request()
    done = house.helper("update")
    assert done.returncode == 0, done.stderr
    assert house.result()["ok"] is True
    return house.units / "getty@tty1.service"


def _splash_dropins(house: House) -> tuple[Path, Path]:
    return (house.units / "hadash-kiosk.service.d" / "05-homeframe-splash.conf",
            house.units / "plymouth-quit.service.d" / "10-homeframe-after-kiosk.conf")


def test_an_update_keeps_the_splash_up_until_the_kiosk_has_the_display(house: House) -> None:
    """#217: the screen was black between the splash and the kiosk. The
    kiosk's drop-in becomes this version's, the splash's end waits for the
    kiosk, and the note is where `hadash-quiet-boot off` looks."""
    _update_on_a_quiet_boot(house, dropin=SPLASH_ENDS_FIRST, files=SPLASH)
    kiosk, quit_ = _splash_dropins(house)
    assert kiosk.read_bytes() == SPLASH["agent/splash/05-homeframe-splash.conf"]
    assert quit_.read_bytes() == SPLASH["agent/splash/10-homeframe-after-kiosk.conf"]
    # Never the two units waiting for each other.
    assert "plymouth-quit" not in "".join(
        line for line in kiosk.read_text().splitlines() if not line.startswith("#"))
    assert (house.root / "var" / "backups" / "hadash-boot" / "added-quit-order").is_file()
    # Nothing is stopped or restarted for it: the next start shows it.
    log = (house.root / "systemctl.log").read_text()
    assert "daemon-reload" in log
    assert not re.search(r"restart.*(kiosk|plymouth)|stop.*(kiosk|plymouth)", log)
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"
    # A second look changes nothing and says nothing.
    (house.state / "helper-synced").unlink()
    before = (kiosk.stat().st_ino, quit_.stat().st_ino)
    again = house.helper("sync")
    assert again.returncode == 0, again.stderr
    assert (kiosk.stat().st_ino, quit_.stat().st_ino) == before
    assert "splash" not in again.stdout + again.stderr
    # What install.sh's own way back then does with it: the splash's end is
    # its own again, and the kiosk's drop-in (not install.sh's here) stays.
    done = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'. "{house.lib}/quietboot.sh" && hadash_quietboot_restore'],
        env={**os.environ, "HADASH_ROOT": str(house.root)}, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert not quit_.exists() and not quit_.parent.exists()
    assert kiosk.is_file()


#: The splash's script as every version before 0.7.25 installed it.
# (Spelled in two pieces: the file is kept byte for byte, and the spelling check reads this one.)
SPLASH_SCRIPT_BEFORE = ('# Homeframe boot splash: the wordmark, cent' + 'red, on the screen\'s dark ground.\nWindow.SetBackgroundTopColor(0.078, 0.094, 0.114);\nWindow.SetBackgroundBottomColor(0.078, 0.094, 0.114);\n\nmark = Image("wordmark.png");\n# At most 60% of the screen\'s width, never enlarged.\nscale = Math.Min(1, (Window.GetWidth() * 0.6) / mark.GetWidth());\nmark = mark.Scale(mark.GetWidth() * scale, mark.GetHeight() * scale);\nsprite = Sprite(mark);\nsprite.SetX(Window.GetX() + (Window.GetWidth() - mark.GetWidth()) / 2);\nsprite.SetY(Window.GetY() + (Window.GetHeight() - mark.GetHeight()) / 2);\n')
SPLASH_SCRIPT = {"agent/splash/homeframe.script": (AGENT_DIR / "splash" / "homeframe.script").read_bytes()}


def _splash_theme(house: House, script: str) -> Path:
    theme = house.root / "usr" / "share" / "plymouth" / "themes" / "homeframe"
    theme.mkdir(parents=True)
    (theme / "homeframe.script").write_text(script)
    return theme / "homeframe.script"


def test_an_update_puts_the_splash_on_the_first_pages_ground(house: House) -> None:
    """#217: the wordmark was on #14181d and the browser's first page on
    #0b0e13. The theme's script becomes this version's; nothing is rebuilt
    or restarted for it."""
    script = _splash_theme(house, SPLASH_SCRIPT_BEFORE)
    _update_on_a_quiet_boot(house, files={**SPLASH, **SPLASH_SCRIPT})
    assert script.read_bytes() == SPLASH_SCRIPT["agent/splash/homeframe.script"]
    assert "0.043, 0.055, 0.075" in script.read_text() and "0.078" not in script.read_text()
    log = (house.root / "systemctl.log").read_text()
    assert not re.search(r"restart.*(kiosk|plymouth)|stop.*(kiosk|plymouth)", log)
    # A second look changes nothing and says nothing.
    (house.state / "helper-synced").unlink()
    before = script.stat().st_ino
    again = house.helper("sync")
    assert again.returncode == 0, again.stderr
    assert script.stat().st_ino == before
    assert "splash" not in again.stdout + again.stderr


def test_a_splash_somebody_changed_keeps_its_own_ground(house: House) -> None:
    theirs = SPLASH_SCRIPT_BEFORE.replace("0.078, 0.094, 0.114", "0.2, 0.0, 0.0")
    script = _splash_theme(house, theirs)
    _update_on_a_quiet_boot(house, files={**SPLASH, **SPLASH_SCRIPT})
    assert script.read_text() == theirs


def _splash_kept(house: House, script: str) -> Path:
    """The pieces install.sh keeps for `sudo hadash-quiet-boot on`."""
    kept = house.lib / "splash"
    kept.mkdir(parents=True, exist_ok=True)
    (kept / "homeframe.script").write_text(script)
    return kept / "homeframe.script"


def test_an_update_puts_the_kept_splash_on_the_first_pages_ground_too(house: House) -> None:
    """#217: `sudo hadash-quiet-boot off`, then `on`, installed the theme
    again from the copy install.sh kept, which no update had touched: the old
    #14181d came back until the next look. The kept copy follows the same
    rule as the theme's."""
    theme = _splash_theme(house, SPLASH_SCRIPT_BEFORE)
    kept = _splash_kept(house, SPLASH_SCRIPT_BEFORE)
    _update_on_a_quiet_boot(house, files={**SPLASH, **SPLASH_SCRIPT})
    assert kept.read_bytes() == theme.read_bytes() == SPLASH_SCRIPT["agent/splash/homeframe.script"]
    (house.state / "helper-synced").unlink()
    before = kept.stat().st_ino
    again = house.helper("sync")
    assert again.returncode == 0, again.stderr
    assert kept.stat().st_ino == before
    assert "splash" not in again.stdout + again.stderr


def test_the_kept_splash_is_put_right_with_the_splash_turned_off(house: House) -> None:
    """Off now, on later: there is no theme to put right, only the copy the
    next `on` installs."""
    kept = _splash_kept(house, SPLASH_SCRIPT_BEFORE)
    _update_on_a_quiet_boot(house, splash=False, files={**SPLASH, **SPLASH_SCRIPT})
    assert kept.read_bytes() == SPLASH_SCRIPT["agent/splash/homeframe.script"]
    assert not (house.root / "usr" / "share" / "plymouth").exists()


def test_a_kept_splash_somebody_changed_keeps_its_own_ground(house: House) -> None:
    theirs = SPLASH_SCRIPT_BEFORE.replace("0.078, 0.094, 0.114", "0.2, 0.0, 0.0")
    kept = _splash_kept(house, theirs)
    _update_on_a_quiet_boot(house, files={**SPLASH, **SPLASH_SCRIPT})
    assert kept.read_text() == theirs


def test_a_screen_with_no_splash_gets_no_theme_from_an_update(house: House) -> None:
    _update_on_a_quiet_boot(house, splash=False, installed=False, files={**SPLASH, **SPLASH_SCRIPT})
    assert not (house.root / "usr" / "share" / "plymouth").exists()


def test_the_splash_script_before_is_the_one_the_helper_knows() -> None:
    """The helper replaces only that exact file: its sum is of these bytes."""
    import hashlib

    helper = (AGENT_DIR / "systemd" / "hadash-helper").read_text()
    assert hashlib.sha256(SPLASH_SCRIPT_BEFORE.encode()).hexdigest() in helper


def test_a_screen_from_the_image_keeps_its_splash_up_too(house: House) -> None:
    _update_on_a_quiet_boot(house, installed=False, dropin=SPLASH_ENDS_FIRST, files=SPLASH)
    kiosk, quit_ = _splash_dropins(house)
    assert kiosk.read_bytes() == SPLASH["agent/splash/05-homeframe-splash.conf"]
    assert quit_.is_file()
    assert not (house.root / "var" / "backups" / "hadash-boot").exists()


def test_a_kiosk_drop_in_somebody_changed_is_left_as_it_is(house: House) -> None:
    mine = "[Unit]\nAfter=plymouth-quit.service my-own.service\n"
    _update_on_a_quiet_boot(house, dropin=mine, files=SPLASH)
    kiosk, quit_ = _splash_dropins(house)
    assert kiosk.read_text() == mine
    assert not quit_.exists()
    assert not (house.root / "var" / "backups" / "hadash-boot" / "added-quit-order").exists()


def test_a_screen_with_boot_text_gets_no_splash_drop_ins(house: House) -> None:
    _update_on_a_quiet_boot(house, splash=False, files=SPLASH)
    kiosk, quit_ = _splash_dropins(house)
    assert not kiosk.exists() and not quit_.exists()


def test_the_end_of_the_splash_already_waiting_never_leaves_the_two_waiting_for_each_other(
        house: House) -> None:
    """A run cut off, or a drop-in put there by hand: the kiosk's old
    drop-in beside the new order would be two units waiting for each other.
    The kiosk's is replaced, and what is at the other name stays."""
    waits = house.units / "plymouth-quit.service.d"
    waits.mkdir()
    (waits / "10-homeframe-after-kiosk.conf").write_text("[Unit]\nAfter=hadash-kiosk.service\n")
    _update_on_a_quiet_boot(house, dropin=SPLASH_ENDS_FIRST, files=SPLASH)
    kiosk, quit_ = _splash_dropins(house)
    assert kiosk.read_bytes() == SPLASH["agent/splash/05-homeframe-splash.conf"]
    assert quit_.read_text() == "[Unit]\nAfter=hadash-kiosk.service\n"
    assert not (house.root / "var" / "backups" / "hadash-boot" / "added-quit-order").exists()


def test_a_step_that_may_not_write_here_waits_without_a_word(house: House) -> None:
    """The update's own unit sees /opt/hadash-voice read-only: on a screen
    updating to 0.7.23 the voice satellite's patch tried there, failed with
    "mktemp: ... Read-only file system" in the journal, and was done a second
    later by the job that can write. Now the first job does not try: nothing
    is run, nothing is said, and the next job does it."""
    _updated_by(house, _older_helper(house))
    source = house.root / "opt" / "hadash-voice" / "lva" / "linux_voice_assistant"
    source.mkdir(parents=True)
    calls = house.root / "bash-calls"
    recording = house._script(house.root / "bin" / "fake-bash", f'echo "$2" >> "{calls}"')
    source.chmod(0o555)
    try:
        confined = house.helper("sync", HADASH_HELPER_BASH=str(recording))
    finally:
        source.chmod(0o755)
    assert confined.returncode == 0, confined.stderr
    assert not calls.exists(), "the patch was tried where it cannot write"
    assert "voice" not in confined.stdout + confined.stderr
    assert "Read-only" not in confined.stdout + confined.stderr
    assert not (house.state / "helper-synced").exists(), "left for the job that can"
    free = house.helper("sync", HADASH_HELPER_BASH=str(recording))
    assert free.returncode == 0, free.stderr
    assert 'hadash_voice_no_actions "$2" 1' in calls.read_text()
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


def test_an_update_takes_the_login_prompt_off_a_screen_that_starts_with_the_splash(
        house: House) -> None:
    """#255: the prompt flashed between the splash and the kiosk. Masked, and
    noted where `hadash-quiet-boot off` looks, by a lib that knows the note."""
    getty = _update_on_a_quiet_boot(house)
    assert getty.is_symlink() and os.readlink(getty) == "/dev/null"
    assert (house.root / "var" / "backups" / "hadash-boot" / "added-getty-mask").is_file()
    assert (house.lib / "quietboot.sh").read_bytes() == QUIETBOOT
    # No other console is touched, and nothing is stopped or restarted for it.
    assert sorted(p.name for p in house.units.glob("*getty*")) == ["getty@tty1.service"]
    log = house.root / "systemctl.log"
    assert "getty" not in (log.read_text() if log.exists() else "")
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"
    # What install.sh's own way back then does with it: the prompt returns.
    root = house.root
    done = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'. "{house.lib}/quietboot.sh" && hadash_quietboot_restore'],
        env={**os.environ, "HADASH_ROOT": str(root)}, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert not getty.is_symlink() and not getty.exists()


def test_a_screen_from_the_image_loses_the_prompt_and_gets_no_lib(house: House) -> None:
    getty = _update_on_a_quiet_boot(house, installed=False)
    assert os.readlink(getty) == "/dev/null"
    assert not (house.root / "var" / "backups" / "hadash-boot").exists()
    assert not (house.lib / "quietboot.sh").exists()


def test_a_screen_with_boot_text_keeps_its_login_prompt(house: House) -> None:
    """No splash (a mini PC, a Pi told --no-quiet-boot or on its own desktop):
    the console is its owner's."""
    getty = _update_on_a_quiet_boot(house, splash=False)
    assert not getty.is_symlink() and not getty.exists()
    assert not (house.root / "var" / "backups" / "hadash-boot" / "added-getty-mask").exists()
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"


def test_a_getty_unit_of_the_owners_is_left_as_it_is(house: House) -> None:
    (house.units / "getty@tty1.service").write_text("[Service]\nExecStart=/sbin/agetty tty1\n")
    getty = _update_on_a_quiet_boot(house)
    assert not getty.is_symlink() and "agetty" in getty.read_text()
    assert not (house.root / "var" / "backups" / "hadash-boot" / "added-getty-mask").exists()


def test_a_step_that_could_not_run_is_tried_again(house: House) -> None:
    """The update's own units may write only a few directories: what they
    could not put right is left for the next job that can."""
    _updated_by(house, _older_helper(house))
    (house.root / "opt" / "hadash-voice" / "lva" / "wakewords").mkdir(parents=True)
    failing = house._script(house.root / "bin" / "fake-bash", "exit 1")
    user = house._script(house.root / "bin" / "show-user", "echo hadash")
    house.helper("sync", HADASH_HELPER_BASH=str(failing), HADASH_HELPER_SHOW_USER=str(user))
    assert (house.lib / "sound.sh").is_file()
    assert not (house.state / "helper-synced").exists()
    working = house._script(house.root / "bin" / "fake-bash", "exit 0")
    house.helper("sync", HADASH_HELPER_BASH=str(working), HADASH_HELPER_SHOW_USER=str(user))
    assert (house.state / "helper-synced").read_text().strip() == "0.4.0"
