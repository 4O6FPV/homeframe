"""lib/desktop.sh, run for real against a scratch root: a Pi that starts a
desktop at boot is made a Homeframe screen only, everything changed is copied
first, and --restore-desktop puts it all back."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
LIB = AGENT_DIR / "lib" / "desktop.sh"

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")

PROFILE = '[[ -z $DISPLAY && $XDG_VTNR -eq 1 ]] && startx\nexport EDITOR=nano\n'
AUTOLOGIN = "[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin pf --noclear %I $TERM\n"


def _pi(root: Path) -> None:
    (root / "home/pf").mkdir(parents=True)
    (root / "home/pf/.bash_profile").write_text(PROFILE)
    dropins = root / "etc/systemd/system/getty@tty1.service.d"
    dropins.mkdir(parents=True)
    (dropins / "autologin.conf").write_text(AUTOLOGIN)
    (root / "lightdm.enabled").write_text("")
    (root / "default.target").write_text("graphical.target")


def _run(root: Path, call: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", f'. "{LIB}" && {call}'],
        env={**os.environ, "HADASH_ROOT": str(root)},
        capture_output=True, text=True, check=False,
    )


def test_the_desktop_is_turned_off_at_boot_and_kept(tmp_path: Path) -> None:
    _pi(tmp_path)
    out = _run(tmp_path, "hadash_replace_desktop pf 20261202T000000")
    assert out.returncode == 0, out.stderr
    profile = (tmp_path / "home/pf/.bash_profile").read_text()
    assert "\n" + "export EDITOR=nano" in "\n" + profile
    assert all(line.startswith("#") for line in profile.splitlines() if "startx" in line)
    assert not (tmp_path / "etc/systemd/system/getty@tty1.service.d/autologin.conf").exists()
    log = (tmp_path / "systemctl.log").read_text()
    assert "disable lightdm.service" in log and "set-default multi-user.target" in log
    backup = tmp_path / "var/backups/hadash-desktop/20261202T000000"
    assert (backup / "home/.bash_profile").read_text() == PROFILE
    assert (backup / "getty/autologin.conf").read_text() == AUTOLOGIN
    assert (backup / "default.target").read_text().strip() == "graphical.target"


def test_restore_puts_everything_back(tmp_path: Path) -> None:
    _pi(tmp_path)
    assert _run(tmp_path, "hadash_replace_desktop pf 20261202T000000").returncode == 0
    out = _run(tmp_path, "hadash_restore_desktop")
    assert out.returncode == 0, out.stderr
    assert (tmp_path / "home/pf/.bash_profile").read_text() == PROFILE
    restored = tmp_path / "etc/systemd/system/getty@tty1.service.d/autologin.conf"
    assert restored.read_text() == AUTOLOGIN
    log = (tmp_path / "systemctl.log").read_text()
    assert "enable lightdm.service" in log
    assert "set-default graphical.target" in log
    assert "disable hadash-kiosk.service" in log


def test_restore_with_nothing_to_restore_says_so(tmp_path: Path) -> None:
    out = _run(tmp_path, "hadash_restore_desktop")
    assert out.returncode == 1 and "No desktop" in out.stderr


def test_a_pi_without_a_desktop_at_boot_changes_nothing_but_the_target(tmp_path: Path) -> None:
    (tmp_path / "home/pf").mkdir(parents=True)
    (tmp_path / "default.target").write_text("multi-user.target")
    assert _run(tmp_path, "hadash_replace_desktop pf s").returncode == 0
    assert not (tmp_path / "systemctl.log").exists()


def test_install_offers_both_ways() -> None:
    install = (AGENT_DIR / "install.sh").read_text()
    assert "--replace-desktop) REPLACE_DESKTOP" in install
    assert "hadash_restore_desktop" in install and "hadash_replace_desktop" in install
