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


# --- what is here already, and what the installer does about it (#189) -------
#
# Each made-up Pi is a scratch root: who has an account, which display manager
# is enabled, the boot target, and what somebody's own kiosk would leave.

PASSWD_SYSTEM = (
    "root:x:0:0:root:/root:/bin/bash\n"
    "lightdm:x:110:115:Light Display Manager:/var/lib/lightdm:/bin/false\n"
    "nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"
)
LIGHTDM_AUTOLOGIN = "[LightDM]\n\n[Seat:*]\n#autologin-user=\nautologin-user=sam\nuser-session=rpd-labwc\n"
GREETD = (
    '[terminal]\nvt = 7\n\n[default_session]\ncommand = "agreety"\nuser = "_greetd"\n\n'
    '[initial_session]\ncommand = "labwc"\nuser = "sam"\n'
)


def _machine(
    root: Path, *, people: tuple[str, ...] = ("sam",), target: str = "multi-user.target",
    dm: str = "",
) -> None:
    (root / "etc").mkdir(parents=True, exist_ok=True)
    passwd = PASSWD_SYSTEM
    for index, name in enumerate(people):
        passwd += f"{name}:x:{1000 + index}:{1000 + index}:,,,:/home/{name}:/bin/bash\n"
        (root / "home" / name).mkdir(parents=True, exist_ok=True)
    (root / "etc/passwd").write_text(passwd)
    (root / "default.target").write_text(target + "\n")
    if dm:
        (root / f"{dm}.enabled").write_text("")


def _lite(root: Path) -> None:
    _machine(root)


def _desktop(root: Path, *, people: tuple[str, ...] = ("sam",), autologin: bool = True) -> None:
    _machine(root, people=people, target="graphical.target", dm="lightdm")
    if autologin:
        (root / "etc/lightdm").mkdir(parents=True)
        (root / "etc/lightdm/lightdm.conf").write_text(LIGHTDM_AUTOLOGIN)


def _greetd(root: Path) -> None:
    _machine(root, people=("sam", "alex"), target="graphical.target", dm="greetd")
    (root / "etc/greetd").mkdir(parents=True)
    (root / "etc/greetd/config.toml").write_text(GREETD)


def _somebodys_kiosk(root: Path) -> None:
    """A stock desktop whose owner starts their own browser in it."""
    _desktop(root)
    autostart = root / "home/sam/.config/autostart"
    autostart.mkdir(parents=True)
    (autostart / "wall.desktop").write_text(
        "[Desktop Entry]\nType=Application\nExec=chromium --kiosk http://dashboard.example/\n"
    )


def _decide(root: Path, *, pair: int, mode: str = "own", replace: str = "",
            enabling: int = 1, enabled: int = 0) -> str:
    out = _run(root, f'hadash_desktop_decide {pair} {mode} "{replace}" {enabling} {enabled}')
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_a_lite_pi_has_no_desktop_at_boot(tmp_path: Path) -> None:
    _lite(tmp_path)
    assert _run(tmp_path, "hadash_desktop_at_boot").returncode == 1
    assert _decide(tmp_path, pair=1) == "proceed"
    assert _decide(tmp_path, pair=0) == "proceed"


def test_a_desktop_is_a_display_manager_and_the_graphical_target(tmp_path: Path) -> None:
    _desktop(tmp_path)
    assert _run(tmp_path, "hadash_desktop_at_boot").returncode == 0
    assert _run(tmp_path, "hadash_display_managers").stdout.split() == ["lightdm"]
    assert _run(tmp_path, "hadash_desktop_user").stdout.strip() == "sam"


def test_neither_half_alone_is_a_desktop(tmp_path: Path) -> None:
    # Raspberry Pi OS set to boot to the console keeps lightdm enabled...
    console = tmp_path / "console"
    _machine(console, target="multi-user.target", dm="lightdm")
    assert _run(console, "hadash_desktop_at_boot").returncode == 1
    # ...and a Debian with no desktop still names the graphical target.
    bare = tmp_path / "bare"
    _machine(bare, target="graphical.target")
    assert _run(bare, "hadash_desktop_at_boot").returncode == 1
    assert _decide(console, pair=1) == "proceed" and _decide(bare, pair=1) == "proceed"


def test_the_pairing_line_on_a_desktop_takes_the_reversible_route(tmp_path: Path) -> None:
    _desktop(tmp_path)
    assert _decide(tmp_path, pair=1) == "replace sam"
    # Run again on a Pi whose kiosk was already on and never seen: the same.
    assert _decide(tmp_path, pair=1, enabled=1) == "replace sam"


def test_a_desktop_with_a_console_autologin_too(tmp_path: Path) -> None:
    """Raspberry Pi OS's "desktop autologin" also logs the same person in on
    the console (tty1). That is no kiosk of anybody's: the pairing line still
    takes over, the console autologin is moved aside with the desktop, and
    restore puts both back."""
    _desktop(tmp_path)
    dropins = tmp_path / "etc/systemd/system/getty@tty1.service.d"
    dropins.mkdir(parents=True)
    (dropins / "autologin.conf").write_text(AUTOLOGIN.replace("pf", "sam"))
    assert _decide(tmp_path, pair=1) == "replace sam"
    out = _run(tmp_path, "hadash_replace_desktop sam 20261207T000000")
    assert out.returncode == 0, out.stderr
    assert "console autologin: moved aside" in out.stdout
    assert not (dropins / "autologin.conf").exists()
    log = (tmp_path / "systemctl.log").read_text()
    assert "disable lightdm.service" in log and "set-default multi-user.target" in log
    assert _run(tmp_path, "hadash_restore_desktop").returncode == 0
    assert (dropins / "autologin.conf").exists()
    assert "enable lightdm.service" in (tmp_path / "systemctl.log").read_text()


def test_a_desktop_already_replaced_is_left_alone(tmp_path: Path) -> None:
    _desktop(tmp_path)
    assert _run(tmp_path, "hadash_replace_desktop sam 20261207T000000").returncode == 0
    # What replacing did, as the real systemctl would have left it.
    (tmp_path / "lightdm.enabled").unlink()
    (tmp_path / "default.target").write_text("multi-user.target\n")
    assert _decide(tmp_path, pair=1) == "proceed"


def test_greetd_names_its_user_and_is_turned_off_and_back_on(tmp_path: Path) -> None:
    _greetd(tmp_path)
    # Two accounts: the one greetd logs in by itself, not its greeter's.
    assert _decide(tmp_path, pair=1) == "replace sam"
    assert _run(tmp_path, "hadash_replace_desktop sam 20261207T000000").returncode == 0
    assert "disable greetd.service" in (tmp_path / "systemctl.log").read_text()
    assert _run(tmp_path, "hadash_restore_desktop").returncode == 0
    log = (tmp_path / "systemctl.log").read_text()
    assert "enable greetd.service" in log and "set-default graphical.target" in log


def test_a_backup_from_an_older_install_still_restores_lightdm(tmp_path: Path) -> None:
    backup = tmp_path / "var/backups/hadash-desktop/old"
    backup.mkdir(parents=True)
    (backup / "restore.list").write_text("lightdm\n")
    (backup / "user").write_text("sam\n")
    (backup / "default.target").write_text("graphical.target\n")
    (tmp_path / "var/backups/hadash-desktop/latest").symlink_to(backup)
    assert _run(tmp_path, "hadash_restore_desktop").returncode == 0
    assert "enable lightdm.service" in (tmp_path / "systemctl.log").read_text()


def test_somebodys_own_kiosk_is_never_taken_over(tmp_path: Path) -> None:
    _somebodys_kiosk(tmp_path)
    assert _decide(tmp_path, pair=1) == "stop-kiosk"
    assert _decide(tmp_path, pair=0) == "stop-kiosk"
    signs = _run(tmp_path, "hadash_kiosk_signs")
    assert signs.returncode == 0 and "wall.desktop — autostart entry" in signs.stdout
    # Nothing was changed by deciding.
    assert not (tmp_path / "systemctl.log").exists()


def test_a_desktop_with_no_telling_whose_stops(tmp_path: Path) -> None:
    _desktop(tmp_path, people=("sam", "alex"), autologin=False)
    assert _run(tmp_path, "hadash_desktop_user").returncode == 1
    assert _decide(tmp_path, pair=1) == "stop-user"
    # One account and a login screen: it can only be theirs.
    only = tmp_path / "only"
    _desktop(only, autologin=False)
    assert _decide(only, pair=1) == "replace sam"


def test_an_autologin_name_that_is_no_account_is_not_believed(tmp_path: Path) -> None:
    _desktop(tmp_path, people=("alex", "robin"))  # lightdm.conf still says sam
    assert _decide(tmp_path, pair=1) == "stop-user"


def test_not_pairing_the_person_picks_a_flag(tmp_path: Path) -> None:
    _desktop(tmp_path)
    assert _decide(tmp_path, pair=0) == "stop-flags"
    # A flag is an answer already...
    assert _decide(tmp_path, pair=0, replace="sam") == "proceed"
    assert _decide(tmp_path, pair=0, mode="desktop") == "proceed"
    # ...a run that does not turn the kiosk on has nothing to decide...
    assert _decide(tmp_path, pair=0, enabling=0) == "proceed"
    # ...and a reinstall of a screen that was set up before changes nothing.
    assert _decide(tmp_path, pair=0, enabled=1) == "warn"


def test_a_pi_set_up_beside_its_desktop_is_not_switched_by_the_pairing_line(
    tmp_path: Path,
) -> None:
    _desktop(tmp_path)
    units = tmp_path / "etc/systemd/system"
    units.mkdir(parents=True)
    (units / "hadash-agent.service").write_text("[Service]\nUser=sam\nGroup=sam\n")
    assert _decide(tmp_path, pair=1) == "stop-beside sam"
    (units / "hadash-agent.service").write_text("[Service]\nUser=hadash\n")
    assert _decide(tmp_path, pair=1) == "replace sam"


def test_install_decides_before_it_changes_anything() -> None:
    """The decision is read before the first package is installed, a stop
    changes nothing, and the pairing path restarts a Pi whose desktop it just
    turned off (the desktop is still running until then)."""
    install = (AGENT_DIR / "install.sh").read_text()
    decided = install.index('DESKTOP_DECISION="$(hadash_desktop_decide')
    assert decided < install.index('echo "==> clock"') < install.index('echo "==> packages"')
    stop = install[decided:install.index('echo "==> clock"')]
    assert "exit 4" in stop
    assert "--replace-desktop <user>" in stop and "--desktop-user <user>" in stop
    assert "sudo hadash-restore-desktop" in stop
    assert '"$FRESH" -eq 1 || "$DESKTOP_TAKEN" -eq 1' in install
    # The kiosk is only ever enabled after it.
    assert decided < install.index("systemctl enable hadash-kiosk.service")


def test_install_ships_the_doctor() -> None:
    install = (AGENT_DIR / "install.sh").read_text()
    assert 'install -m 0755 "$SOURCE_DIR/kiosk/hadash-doctor" /usr/local/sbin/hadash-doctor' in install
    wrapper = (AGENT_DIR / "kiosk" / "hadash-doctor").read_text()
    assert "exec /opt/hadash-agent/venv/bin/python -m hadash_agent.doctor" in wrapper


def test_a_desktop_still_running_is_seen(tmp_path: Path) -> None:
    """Turned off at boot is not stopped: the session keeps the display until
    the Pi restarts."""
    (tmp_path / "home").mkdir()
    assert _run(tmp_path, "hadash_desktop_running").returncode == 1
    (tmp_path / "lightdm.active").write_text("")
    assert _run(tmp_path, "hadash_desktop_running").returncode == 0


def test_replace_desktop_by_hand_restarts_the_pi_too() -> None:
    """#189: --replace-desktop given by hand skipped the restart the pairing
    line's own takeover gets, so the kiosk was started beside the live desktop
    and the two took the screen in turns until a second restart."""
    install = (AGENT_DIR / "install.sh").read_text()
    taken = install.index("if hadash_desktop_at_boot || hadash_desktop_running; then")
    replaced = install.index('hadash_replace_desktop "$REPLACE_DESKTOP"')
    assert taken < replaced, "read before the desktop is turned off at boot"
    assert "DESKTOP_TAKEN=1" in install[taken:replaced]
    assert replaced < install.index('"$FRESH" -eq 1 || "$DESKTOP_TAKEN" -eq 1')
