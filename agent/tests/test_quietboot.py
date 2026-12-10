"""lib/quietboot.sh, run for real against a scratch root (#249): a Raspberry
Pi set up with install.sh starts with the Homeframe splash and no boot text,
from the same pieces as the Pi image; it can be told no, and undone; and a
boot file that is not what it should be is never written."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
REPO = AGENT_DIR.parent
LIB = AGENT_DIR / "lib" / "quietboot.sh"
DESKTOP = AGENT_DIR / "lib" / "desktop.sh"
INSTALL = (AGENT_DIR / "install.sh").read_text()

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")

WORDS = ["quiet", "splash", "plymouth.ignore-serial-consoles", "logo.nologo", "vt.global_cursor_default=0"]
#: Raspberry Pi OS Lite, as written by Imager.
LITE = "console=serial0,115200 console=tty1 root=PARTUUID=bc619c0b-02 rootfstype=ext4 fsck.repair=yes rootwait"
#: Raspberry Pi OS with the desktop: three of the words are its own.
DESKTOP_LINE = LITE + " quiet splash plymouth.ignore-serial-consoles cfg80211.ieee80211_regdom=US"
CONFIG = "# For more options see http://rptl.io/configtxt\ndtparam=audio=on\ndtoverlay=vc4-kms-v3d\n\n[cm5]\ndtoverlay=dwc2,dr_mode=host\n\n[all]\n"
STATE = "var/backups/hadash-boot"
GETTY = "etc/systemd/system/getty@tty1.service"
DROPIN = "etc/systemd/system/hadash-kiosk.service.d/05-homeframe-splash.conf"
QUIT_DROPIN = "etc/systemd/system/plymouth-quit.service.d/10-homeframe-after-kiosk.conf"
THEME = "usr/share/plymouth/themes/homeframe"


def _pi(root: Path, line: str = LITE + "\n", *, boot: str = "boot/firmware", plymouth: bool = True,
        wordmark: bool = True, theme: str | None = "pix") -> Path:
    """A scratch Pi: its boot files, Plymouth (or not), and the wordmark
    already drawn (or not: drawing needs python3 and maybe apt, stubbed on
    PATH by the tests that want it)."""
    (root / boot).mkdir(parents=True)
    (root / boot / "cmdline.txt").write_text(line)
    (root / boot / "config.txt").write_text(CONFIG)
    if plymouth:
        (root / "usr/sbin").mkdir(parents=True)
        tool = root / "usr/sbin/plymouth-set-default-theme"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        module = root / "usr/lib/aarch64-linux-gnu/plymouth/script.so"
        module.parent.mkdir(parents=True)
        module.write_text("")
    if theme:
        (root / "etc/plymouth").mkdir(parents=True)
        (root / "etc/plymouth/plymouthd.conf").write_text(f"#[Daemon]\n#Theme=ceratopsian\n[Daemon]\nTheme={theme}\n")
        (root / "usr/share/plymouth/themes" / theme).mkdir(parents=True, exist_ok=True)
    if wordmark:
        (root / THEME).mkdir(parents=True, exist_ok=True)
        (root / THEME / "wordmark.png").write_bytes(b"\x89PNG")
    return root / boot


def _run(root: Path, call: str, *, env: dict[str, str] | None = None, lib: Path = LIB,
         strict: bool = True) -> subprocess.CompletedProcess:
    # As install.sh runs it: errexit, nounset, pipefail (desktop.sh's own
    # command, hadash-restore-desktop, is a plain bash script: strict=False).
    return subprocess.run(
        ["bash", *(["-euo", "pipefail"] if strict else []), "-c", f'. "{lib}" && {call}'],
        env={**os.environ, "HADASH_ROOT": str(root), **(env or {})},
        capture_output=True, text=True, check=False,
    )


def _setup(root: Path, choice: str = "on", **kwargs) -> subprocess.CompletedProcess:
    out = _run(root, f'hadash_quietboot_setup "{AGENT_DIR}" {choice}; echo "result=$HADASH_QUIETBOOT_RESULT"', **kwargs)
    assert out.returncode == 0, out.stderr
    return out


def _result(out: subprocess.CompletedProcess) -> str:
    return out.stdout.rsplit("result=", 1)[1].strip()


def _commands(root: Path) -> list[str]:
    log = root / "commands.log"
    return log.read_text().splitlines() if log.exists() else []


def test_a_fresh_pi_gets_the_words_the_line_the_theme_and_the_drop_in(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    out = _setup(tmp_path)
    assert _result(out) == "applied"
    assert (boot / "cmdline.txt").read_text() == LITE + " " + " ".join(WORDS) + "\n"
    config = (boot / "config.txt").read_text()
    assert config.startswith(CONFIG) and config.endswith("\n[all]\n# Homeframe: the boot splash replaces the firmware rainbow\ndisable_splash=1\n")
    # The first copies, kept.
    assert (tmp_path / STATE / "cmdline.txt").read_text() == LITE + "\n"
    assert (tmp_path / STATE / "config.txt").read_text() == CONFIG
    # The theme from the agent's own files, and Plymouth told to use it.
    for name in ("homeframe.plymouth", "homeframe.script"):
        assert (tmp_path / THEME / name).read_bytes() == (AGENT_DIR / "splash" / name).read_bytes()
    assert "/usr/sbin/plymouth-set-default-theme homeframe" in _commands(tmp_path)
    assert (tmp_path / DROPIN).read_bytes() == (AGENT_DIR / "splash" / "05-homeframe-splash.conf").read_bytes()
    assert (tmp_path / "etc/hadash-agent/quiet-boot").read_text().strip() == "on"
    assert "from the next restart" in out.stdout
    # No login prompt between the splash and the kiosk (#255): the screen's
    # own console is masked, and no other console is touched.
    assert os.readlink(tmp_path / GETTY) == "/dev/null"
    assert (tmp_path / STATE / "added-getty-mask").is_file()
    # The wordmark stays up until the kiosk has the display (#217): the
    # splash's own end waits for the kiosk, and that is noted for the way back.
    assert (tmp_path / QUIT_DROPIN).read_bytes() == (AGENT_DIR / "splash" / "10-homeframe-after-kiosk.conf").read_bytes()
    assert (tmp_path / STATE / "added-quit-order").is_file()
    assert sorted(p.name for p in (tmp_path / "etc/systemd/system").iterdir()) == [
        "getty@tty1.service", "hadash-kiosk.service.d", "plymouth-quit.service.d"]


def test_a_second_run_adds_nothing_and_keeps_the_first_copies(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    _setup(tmp_path)
    once = ((boot / "cmdline.txt").read_bytes(), (boot / "config.txt").read_bytes())
    for _ in range(3):
        assert _result(_setup(tmp_path, '"$(hadash_quietboot_choice "")"')) == "applied"
    assert ((boot / "cmdline.txt").read_bytes(), (boot / "config.txt").read_bytes()) == once
    line = (boot / "cmdline.txt").read_text()
    assert line.count("\n") == 1 and all(line.split().count(word) == 1 for word in WORDS)
    assert (boot / "config.txt").read_text().count("disable_splash=1") == 1
    # The copies are of the files as they were before the first run.
    assert (tmp_path / STATE / "cmdline.txt").read_text() == LITE + "\n"
    assert (tmp_path / STATE / "config.txt").read_text() == CONFIG
    assert (tmp_path / STATE / "added-words").read_text().split() == WORDS
    assert not list(boot.glob("*.hadash-new"))


def test_told_no_nothing_is_touched_and_it_is_remembered(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    out = _setup(tmp_path, "off")
    assert _result(out) == "off"
    assert (boot / "cmdline.txt").read_text() == LITE + "\n"
    assert (boot / "config.txt").read_text() == CONFIG
    assert not (tmp_path / DROPIN).exists() and not (tmp_path / STATE).exists()
    assert not (tmp_path / GETTY).is_symlink()
    assert _commands(tmp_path) == []
    # The next install, with no flag, and an update's re-run: still no.
    choice = _run(tmp_path, 'hadash_quietboot_choice ""')
    assert choice.stdout.strip() == "off"
    assert _result(_setup(tmp_path, '"$(hadash_quietboot_choice "")"')) == "off"
    assert (boot / "cmdline.txt").read_text() == LITE + "\n"


@pytest.mark.parametrize(("flag", "env", "kept", "choice"), [
    ("", None, None, "on"),             # the default
    ("off", None, "on", "off"),         # --no-quiet-boot
    ("", "0", "on", "off"),             # HADASH_QUIET_BOOT=0
    ("", "no", None, "off"),
    ("", None, "off", "off"),           # remembered
    ("on", None, "off", "on"),          # --quiet-boot after a no
    ("", "1", "off", "on"),
    ("on", "0", None, "on"),            # the flag wins
    ("", "", "off", "off"),
])
def test_the_choice(tmp_path: Path, flag: str, env: str | None, kept: str | None, choice: str) -> None:
    if kept is not None:
        (tmp_path / "etc/hadash-agent").mkdir(parents=True)
        (tmp_path / "etc/hadash-agent/quiet-boot").write_text(kept + "\n")
    environment = {key: value for key, value in os.environ.items() if key != "HADASH_QUIET_BOOT"}
    if env is not None:
        environment["HADASH_QUIET_BOOT"] = env
    out = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", f'. "{LIB}" && hadash_quietboot_choice "{flag}"'],
        env={**environment, "HADASH_ROOT": str(tmp_path)}, capture_output=True, text=True, check=False,
    )
    assert out.returncode == 0 and out.stdout.strip() == choice


def test_no_after_yes_puts_the_boot_back_and_keeps_what_changed_since(tmp_path: Path) -> None:
    boot = _pi(tmp_path, DESKTOP_LINE + "\n")
    _setup(tmp_path)
    # Only the two words this Pi lacked were added, after its own.
    assert (boot / "cmdline.txt").read_text() == DESKTOP_LINE + " logo.nologo vt.global_cursor_default=0\n"
    # Somebody changes both files afterwards.
    (boot / "cmdline.txt").write_text((boot / "cmdline.txt").read_text().replace("rootwait", "rootwait video=HDMI-A-1:1280x800"))
    (boot / "config.txt").write_text((boot / "config.txt").read_text() + "dtoverlay=vc4-kms-dsi-7inch\n")
    out = _setup(tmp_path, "off")
    assert _result(out) == "off"
    # The desktop's own quiet and splash stay: they were not added here.
    assert (boot / "cmdline.txt").read_text() == DESKTOP_LINE.replace("rootwait", "rootwait video=HDMI-A-1:1280x800") + "\n"
    # config.txt loses the two lines; the "[all]" they came with stays, because
    # the line added under it since relies on it.
    assert (boot / "config.txt").read_text() == CONFIG + "\n[all]\ndtoverlay=vc4-kms-dsi-7inch\n"
    assert not (tmp_path / DROPIN).exists()
    assert _commands(tmp_path)[-1] == "/usr/sbin/plymouth-set-default-theme pix"
    # The first copies are still there for a person; the bookkeeping is gone.
    assert sorted(p.name for p in (tmp_path / STATE).iterdir()) == ["cmdline.txt", "config.txt"]
    # ...and yes again sets it all once more.
    assert _result(_setup(tmp_path, "on")) == "applied"
    assert (boot / "cmdline.txt").read_text().split()[-2:] == ["logo.nologo", "vt.global_cursor_default=0"]


def test_restore_takes_away_the_theme_only_when_it_was_put_there(tmp_path: Path) -> None:
    boot = _pi(tmp_path, wordmark=False, theme=None)
    stubs = _stubs(tmp_path, pil=True)
    assert _result(_setup(tmp_path, env=stubs)) == "applied"
    assert (tmp_path / THEME / "wordmark.png").read_text() == "drawn\n"
    out = _run(tmp_path, "hadash_quietboot_restore")
    assert out.returncode == 0, out.stderr
    assert not (tmp_path / THEME).exists()
    assert (boot / "cmdline.txt").read_text() == LITE + "\n" and (boot / "config.txt").read_text() == CONFIG
    # No theme was set before: Plymouth goes back to its own default.
    assert _commands(tmp_path)[-1] == "/usr/sbin/plymouth-set-default-theme -r"
    # The choice is not restore's to change, and a second restore does nothing.
    assert (tmp_path / "etc/hadash-agent/quiet-boot").read_text().strip() == "on"
    again = _run(tmp_path, "hadash_quietboot_restore")
    assert again.returncode == 0 and again.stdout == ""


def test_an_image_screen_keeps_what_the_image_set(tmp_path: Path) -> None:
    """The Pi image has the words, the line, the theme and the drop-in from
    its build. install.sh on it adds nothing, so undoing takes nothing away."""
    line = LITE + " " + " ".join(WORDS) + "\n"
    boot = _pi(tmp_path, line, theme="homeframe")
    config = CONFIG + "\n[all]\n# Homeframe: the boot splash replaces the firmware rainbow\ndisable_splash=1\n"
    (boot / "config.txt").write_text(config)
    (tmp_path / DROPIN).parent.mkdir(parents=True)
    (tmp_path / DROPIN).write_bytes((AGENT_DIR / "splash" / "05-homeframe-splash.conf").read_bytes())
    (tmp_path / QUIT_DROPIN).parent.mkdir(parents=True)
    (tmp_path / QUIT_DROPIN).write_bytes((AGENT_DIR / "splash" / "10-homeframe-after-kiosk.conf").read_bytes())
    assert _result(_setup(tmp_path)) == "applied"
    assert not (tmp_path / STATE / "added-quit-order").exists()
    assert _run(tmp_path, "hadash_quietboot_restore").returncode == 0
    assert (boot / "cmdline.txt").read_text() == line and (boot / "config.txt").read_text() == config
    assert (tmp_path / DROPIN).exists() and (tmp_path / THEME / "wordmark.png").exists()
    assert (tmp_path / QUIT_DROPIN).exists()
    assert not any("plymouth-set-default-theme" in each for each in _commands(tmp_path))


@pytest.mark.parametrize(("line", "expected"), [
    # Has quiet already: not twice.
    (LITE + " quiet\n", LITE + " quiet splash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0\n"),
    # console=tty1 stays where it is (plymouth.ignore-serial-consoles is for the serial one).
    ("console=tty1 root=/dev/mmcblk0p2 rootwait\n", "console=tty1 root=/dev/mmcblk0p2 rootwait " + " ".join(WORDS) + "\n"),
    # No newline at the end of the line.
    (LITE, LITE + " " + " ".join(WORDS) + "\n"),
    # A DOS line end, and blank lines after the one line.
    (LITE + "\r\n\n\n", LITE + " " + " ".join(WORDS) + "\n"),
    # A word that only contains one of ours is not ours.
    ("root=/dev/sda2 loglevel.quiet=1 nosplash\n", "root=/dev/sda2 loglevel.quiet=1 nosplash " + " ".join(WORDS) + "\n"),
    # Tabs between the words.
    ("root=/dev/sda2\tquiet\tsplash\n", "root=/dev/sda2\tquiet\tsplash plymouth.ignore-serial-consoles logo.nologo vt.global_cursor_default=0\n"),
])
def test_odd_kernel_lines_stay_one_line_with_each_word_once(tmp_path: Path, line: str, expected: str) -> None:
    boot = _pi(tmp_path, line)
    assert _result(_setup(tmp_path)) == "applied"
    assert (boot / "cmdline.txt").read_text() == expected
    assert _result(_setup(tmp_path)) == "applied"
    assert (boot / "cmdline.txt").read_text() == expected


@pytest.mark.parametrize("text", [
    "",                                                   # empty
    "\n",
    LITE + "\nquiet\n",                                   # two lines
    "\n" + LITE + "\n",                                   # the line is not the first
    "console=tty1 rootwait\n",                            # no root=
    "# cmdline\n" + LITE + "\n",
])
def test_a_cmdline_that_is_not_one_kernel_line_is_never_written(tmp_path: Path, text: str) -> None:
    boot = _pi(tmp_path, text)
    out = _setup(tmp_path)
    assert _result(out) == "skipped"
    assert (boot / "cmdline.txt").read_text() == text
    assert (boot / "config.txt").read_text() == CONFIG
    assert not (tmp_path / DROPIN).exists() and _commands(tmp_path) == []
    assert "left alone" in out.stdout
    direct = _run(tmp_path, f'hadash_quietboot_cmdline_add "{boot / "cmdline.txt"}"')
    assert direct.returncode != 0 and (boot / "cmdline.txt").read_text() == text


def test_a_cmdline_that_is_a_link_is_not_followed(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    (boot / "real.txt").write_text(LITE + "\n")
    (boot / "cmdline.txt").unlink()
    (boot / "cmdline.txt").symlink_to(boot / "real.txt")
    assert _result(_setup(tmp_path)) == "not-a-pi"
    assert (boot / "real.txt").read_text() == LITE + "\n"


def test_the_older_layout_and_a_machine_with_no_boot_files(tmp_path: Path) -> None:
    old = tmp_path / "old"
    boot = _pi(old, boot="boot")
    assert _result(_setup(old)) == "applied"
    assert (boot / "cmdline.txt").read_text().split()[-len(WORDS):] == WORDS
    # A mini PC: no cmdline.txt anywhere. Nothing happens, without a word.
    pc = tmp_path / "pc"
    (pc / "boot/grub").mkdir(parents=True)
    out = _setup(pc)
    assert _result(out) == "not-a-pi"
    assert out.stdout.strip() == "result=not-a-pi"
    assert sorted(p.name for p in pc.iterdir()) == ["boot"]


def test_no_config_txt_the_kernel_line_is_still_set(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    (boot / "config.txt").unlink()
    assert _result(_setup(tmp_path)) == "applied"
    assert not (boot / "config.txt").exists()
    assert (boot / "cmdline.txt").read_text().split()[-len(WORDS):] == WORDS
    assert _run(tmp_path, "hadash_quietboot_restore").returncode == 0
    assert (boot / "cmdline.txt").read_text() == LITE + "\n" and not (boot / "config.txt").exists()


def test_no_plymouth_the_boot_is_left_alone_and_it_says_so(tmp_path: Path) -> None:
    boot = _pi(tmp_path, plymouth=False)
    out = _setup(tmp_path)
    assert _result(out) == "skipped"
    assert "Plymouth is not installed" in out.stdout and "Boot text stays" in out.stdout
    assert (boot / "cmdline.txt").read_text() == LITE + "\n" and (boot / "config.txt").read_text() == CONFIG
    assert not (tmp_path / DROPIN).exists() and not (tmp_path / STATE / "cmdline.txt").exists()


def _stubs(tmp_path: Path, *, pil: bool, apt: bool = True) -> dict[str, str]:
    """python3, apt-get and dpkg-query on PATH: `python3 X --check` answers
    whether Pillow "is installed" (a flag file apt-get's stub makes), and
    `python3 X OUT` "draws"."""
    bin_dir = tmp_path / "stubs"
    bin_dir.mkdir()
    flag = bin_dir / "pil-installed"
    if pil:
        flag.write_text("")
    log = bin_dir / "log"
    (bin_dir / "python3").write_text(
        f'#!/bin/sh\nif [ "$2" = --check ]; then [ -e "{flag}" ]; exit; fi\n'
        f'[ -e "{flag}" ] || exit 1\necho drawn > "$2"\n')
    (bin_dir / "apt-get").write_text(
        f'#!/bin/sh\necho "apt-get $*" >> "{log}"\n'
        + (f'case "$*" in *" install "*) : > "{flag}";; *" purge "*|purge*) rm -f "{flag}";; esac\n' if apt else "exit 100\n"))
    (bin_dir / "dpkg-query").write_text(
        f'#!/bin/sh\necho base-files\n[ -e "{flag}" ] && printf "fonts-dejavu-core\\npython3-pil\\n"\nexit 0\n')
    for tool in ("python3", "apt-get", "dpkg-query"):
        (bin_dir / tool).chmod(0o755)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def _apt_log(tmp_path: Path) -> list[str]:
    log = tmp_path / "stubs/log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_wordmark_is_drawn_with_what_is_there(tmp_path: Path) -> None:
    out_png = tmp_path / "wordmark.png"
    out = _run(tmp_path, f'hadash_quietboot_render_wordmark "{AGENT_DIR}/splash/render-wordmark.py" "{out_png}"',
               env=_stubs(tmp_path, pil=True))
    assert out.returncode == 0, out.stderr
    assert out_png.read_text() == "drawn\n" and _apt_log(tmp_path) == []


def test_the_wordmark_borrows_pillow_and_gives_it_back(tmp_path: Path) -> None:
    """The image build's case (Raspberry Pi OS Lite has neither Pillow nor the
    font): installed for the drawing, purged after, with what came along."""
    out_png = tmp_path / "wordmark.png"
    out = _run(tmp_path, f'hadash_quietboot_render_wordmark "{AGENT_DIR}/splash/render-wordmark.py" "{out_png}"',
               env=_stubs(tmp_path, pil=False))
    assert out.returncode == 0, out.stderr
    assert out_png.read_text() == "drawn\n"
    log = _apt_log(tmp_path)
    assert len(log) == 2
    assert "install -y --no-install-recommends python3-pil fonts-dejavu-core" in log[0] and "ForceIPv4=true" in log[0]
    assert log[1] == "apt-get purge -y fonts-dejavu-core python3-pil"
    assert not list(tmp_path.glob("*.new.png"))


def test_no_network_for_the_wordmark_no_splash_and_the_boot_is_left_alone(tmp_path: Path) -> None:
    boot = _pi(tmp_path, wordmark=False)
    out = _setup(tmp_path, env=_stubs(tmp_path, pil=False, apt=False))
    assert _result(out) == "skipped"
    assert "its picture could not be drawn" in out.stdout and "Boot text stays" in out.stdout
    assert (boot / "cmdline.txt").read_text() == LITE + "\n" and (boot / "config.txt").read_text() == CONFIG
    assert not (tmp_path / THEME / "wordmark.png").exists() and not (tmp_path / DROPIN).exists()
    assert not any("plymouth-set-default-theme" in each for each in _commands(tmp_path))
    # Network back: the same call finishes the job, and undoing removes the theme it made.
    (tmp_path / "stubs/pil-installed").write_text("")
    assert _result(_setup(tmp_path, env={"PATH": f"{tmp_path / 'stubs'}{os.pathsep}{os.environ['PATH']}"})) == "applied"
    assert _run(tmp_path, "hadash_quietboot_restore").returncode == 0
    assert not (tmp_path / THEME).exists() and (boot / "cmdline.txt").read_text() == LITE + "\n"


def test_the_early_splash_is_rebuilt_only_where_the_initramfs_carries_one(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    _pi(plain)
    _setup(plain)
    assert not any("update-initramfs" in each for each in _commands(plain))
    early = tmp_path / "early"
    _pi(early)
    (early / "etc/initramfs-tools/conf.d").mkdir(parents=True)
    (early / "etc/initramfs-tools/conf.d/splash").write_text("FRAMEBUFFER=y\n")
    _setup(early)
    assert _commands(early)[:2] == ["/usr/sbin/plymouth-set-default-theme homeframe", "update-initramfs -u"]
    _run(early, "hadash_quietboot_restore")
    assert _commands(early)[-2:] == ["/usr/sbin/plymouth-set-default-theme pix", "update-initramfs -u"]


def test_the_login_prompt_comes_back_with_off_and_goes_again_with_on(tmp_path: Path) -> None:
    """#255: `hadash-quiet-boot off` undoes the mask it made, a second "on"
    makes it again, and neither loses track of whose mask it is."""
    _pi(tmp_path)
    getty = tmp_path / GETTY
    for _ in range(2):
        _setup(tmp_path)
        assert os.readlink(getty) == "/dev/null"
        _setup(tmp_path)  # an install run again: still one mask, still ours
        assert os.readlink(getty) == "/dev/null" and (tmp_path / STATE / "added-getty-mask").is_file()
        _setup(tmp_path, "off")
        assert not getty.is_symlink() and not getty.exists()
        assert not (tmp_path / STATE / "added-getty-mask").exists()


@pytest.mark.parametrize("theirs", ["mask", "unit"])
def test_a_console_the_owner_set_up_is_never_changed(tmp_path: Path, theirs: str) -> None:
    """A mask or a unit of the owner's at that name was there first: it is
    not noted as ours, and "off" leaves it exactly as it was."""
    _pi(tmp_path)
    getty = tmp_path / GETTY
    getty.parent.mkdir(parents=True)
    if theirs == "mask":
        getty.symlink_to("/dev/null")
    else:
        getty.write_text("[Service]\nExecStart=/sbin/agetty --autologin pf tty1\n")
    assert _result(_setup(tmp_path)) == "applied"
    assert not (tmp_path / STATE / "added-getty-mask").exists()
    _setup(tmp_path, "off")
    if theirs == "mask":
        assert os.readlink(getty) == "/dev/null"
    else:
        assert "autologin" in getty.read_text()


def test_the_prompt_coming_back_never_removes_a_unit_file(tmp_path: Path) -> None:
    _pi(tmp_path)
    _setup(tmp_path)
    getty = tmp_path / GETTY
    getty.unlink()
    getty.write_text("[Service]\nExecStart=/sbin/agetty tty1\n")  # the owner's, since
    _setup(tmp_path, "off")
    assert "agetty" in getty.read_text()


def test_the_command_on_the_pi(tmp_path: Path) -> None:
    boot = _pi(tmp_path)
    on = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" on')
    assert on.returncode == 0 and "sudo reboot" in on.stdout
    status = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" status')
    assert "choice: on" in status.stdout and "vt.global_cursor_default=0" in status.stdout
    assert "login prompt on the screen: off (other consoles: Ctrl+Alt+F2)" in status.stdout
    off = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" off')
    assert off.returncode == 0 and (boot / "cmdline.txt").read_text() == LITE + "\n"
    status = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" status')
    assert "login prompt on the screen: on" in status.stdout
    assert _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" sideways').returncode == 2
    # "on" that cannot be done says so with its exit status.
    (tmp_path / "usr/sbin/plymouth-set-default-theme").unlink()
    assert _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" on').returncode == 1


def test_restore_desktop_puts_the_boot_text_back(tmp_path: Path) -> None:
    """`sudo hadash-restore-desktop`: desktop.sh finds quietboot.sh beside it
    (install.sh puts both in /usr/lib/hadash-agent) and undoes the boot too."""
    boot = _pi(tmp_path)
    (tmp_path / "home/pf").mkdir(parents=True)
    (tmp_path / "lightdm.enabled").write_text("")
    (tmp_path / "default.target").write_text("graphical.target")
    assert _run(tmp_path, "hadash_replace_desktop pf 20261210T000000", lib=DESKTOP, strict=False).returncode == 0
    _setup(tmp_path)
    assert (boot / "cmdline.txt").read_text() != LITE + "\n"
    out = _run(tmp_path, "hadash_restore_desktop", lib=DESKTOP, strict=False)
    assert out.returncode == 0, out.stderr
    assert (boot / "cmdline.txt").read_text() == LITE + "\n" and (boot / "config.txt").read_text() == CONFIG
    assert not (tmp_path / DROPIN).exists()
    # The console's login prompt too: a desktop that starts from it needs it.
    assert not (tmp_path / GETTY).is_symlink()
    assert "enable lightdm.service" in (tmp_path / "systemctl.log").read_text()


def test_install_sets_it_for_its_own_kiosk_on_a_running_pi_only() -> None:
    assert "--no-quiet-boot) QUIET_BOOT=off; shift ;;" in INSTALL
    assert "--quiet-boot) QUIET_BOOT=on; shift ;;" in INSTALL
    start = INSTALL.index('. "$SOURCE_DIR/lib/quietboot.sh"')
    block = INSTALL[start:INSTALL.index("# Paired by code: start now", start)]
    # Not an image build (the image's stage does it; a mini PC's image has its
    # own boot), not beside a desktop, and only where the kiosk starts at boot.
    assert '"$IMAGE" -eq 0 && "$KIOSK_MODE" != "desktop"' in block
    assert "systemctl is-enabled hadash-kiosk.service" in block
    assert 'hadash_quietboot_setup "$SOURCE_DIR" "$(hadash_quietboot_choice "${QUIET_BOOT:-}")" || true' in block
    # The way back is left on the Pi, and the older desktop.sh is replaced.
    assert "/usr/local/sbin/hadash-quiet-boot" in block
    assert 'install -m 0644 "$SOURCE_DIR/lib/desktop.sh" /usr/lib/hadash-agent/desktop.sh' in block
    # After the kiosk is turned on, before any of the ways the script ends.
    assert INSTALL.index('echo "==> kiosk enabled"') < start
    assert INSTALL.count('[[ -z "$QUIET_BOOT_SAYS" ]] ||') == 4
    assert "sudo hadash-quiet-boot off" in block
    # Nothing but the library writes the boot files or names the words.
    for needle in ("cmdline.txt", "disable_splash", "logo.nologo"):
        assert needle not in INSTALL, needle


def test_the_helper_never_touches_the_boot() -> None:
    """Over-the-air updates keep the choice by not looking: the root helper
    has no part in the splash or the boot files. Its one part in a quiet
    boot is the console's login prompt (#255), on a screen that already
    starts with the splash, and the lib that undoes it, where it is
    installed already, and the order of the splash's end and the kiosk
    (#217: two drop-ins of units, on a screen that already has the kiosk's),
    and the splash's ground (#217: the theme's script, only where it is still
    the one an earlier version installed) (agent/tests/test_root_helper.py)."""
    helper = (AGENT_DIR / "systemd" / "hadash-helper").read_text()
    for needle in ("cmdline.txt", "config.txt", "plymouth-set-default-theme", "plymouthd", "disable_splash",
                   "update-initramfs", "hadash_quietboot_", "/etc/hadash-agent/quiet-boot"):
        assert needle not in helper, needle
    # The one unit of the splash's it names is its end, for the order above.
    # ...and the one file of its theme is the script, by its whole path.
    assert set(re.findall(r"plymouth[\w.-]*", helper)) == {"plymouth-quit.service.d", "plymouth-quit.service",
                                                           "plymouth-quit-wait.service", "plymouth"}
    assert len(re.findall(r"plymouth(?![\w.-])", helper)) == 1
    assert '"/usr/share/plymouth/themes/homeframe"' in helper
    assert '_ONLY_WHERE_INSTALLED = ("quietboot.sh",)' in helper


def checks_text() -> str:
    return (REPO / "image" / "pi" / "stage-homeframe" / "99-checks" / "00-run.sh").read_text()


def _directives(name: str) -> list[str]:
    text = (AGENT_DIR / "splash" / name).read_text()
    return [line for line in text.splitlines() if line and not line.startswith("#")]


def _the_two_drop_ins_never_wait_for_each_other() -> None:
    kiosk = _directives("05-homeframe-splash.conf")
    assert kiosk[:2] == ["[Unit]", "After=plymouth-start.service"]
    assert not any("plymouth-quit" in line for line in kiosk)
    assert _directives("10-homeframe-after-kiosk.conf") == ["[Unit]", "After=hadash-kiosk.service"]


def test_the_kiosk_takes_the_display_with_the_splash_still_up() -> None:
    """#217, as the mini PC's image does it: the splash lets go of the display
    with its picture left up before the compositor starts, and is ended once
    the compositor has had time to draw. Root runs both ("+": the kiosk is
    its own user), neither can stop the kiosk ("-"), and with no splash
    running neither waits."""
    _the_two_drop_ins_never_wait_for_each_other()
    kiosk = _directives("05-homeframe-splash.conf")
    [pre] = [line for line in kiosk if line.startswith("ExecStartPre=")]
    [post] = [line for line in kiosk if line.startswith("ExecStartPost=")]
    assert pre.startswith("ExecStartPre=+-/bin/sh -c ") and pre.endswith("/usr/bin/plymouth --ping && /usr/bin/plymouth deactivate'")
    assert post.startswith("ExecStartPost=+-/bin/sh -c ")
    assert "if /usr/bin/plymouth --ping; then sleep 2; /usr/bin/plymouth quit --retain-splash; fi" in post
    pc = (REPO / "image" / "pc" / "live" / "files" / "40-homeframe-splash.conf").read_text()
    assert "plymouth deactivate" in pc and "plymouth quit --retain-splash" in pc


def test_the_way_back_takes_the_order_away_before_the_kiosks_drop_in(tmp_path: Path) -> None:
    _pi(tmp_path)
    _setup(tmp_path)
    status = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" status')
    assert "splash: stays on the screen until the kiosk has the display" in status.stdout
    assert _run(tmp_path, "hadash_quietboot_restore").returncode == 0
    assert not (tmp_path / QUIT_DROPIN).exists() and not (tmp_path / QUIT_DROPIN).parent.exists()
    assert not (tmp_path / DROPIN).exists()
    assert not (tmp_path / STATE / "added-quit-order").exists()
    status = _run(tmp_path, f'hadash_quietboot_command "{AGENT_DIR}" status')
    assert "splash: ends before the kiosk starts" in status.stdout
    lib = LIB.read_text()
    restore = lib[lib.index("hadash_quietboot_restore() {"):]
    assert restore.index("added-quit-order") < restore.index("added-dropin")
    on = lib[lib.index("hadash_quietboot_handoff_on() {"):lib.index("hadash_quietboot_handoff_off() {")]
    assert on.index("$HADASH_QUIETBOOT_DROPIN") < on.index("$HADASH_QUIETBOOT_QUIT_DROPIN")


def test_an_older_installs_drop_in_is_replaced_by_a_second_run(tmp_path: Path) -> None:
    """A Pi set up before 0.7.24: its kiosk waited for the splash's end. The
    next install.sh (or `hadash-quiet-boot on`) leaves the new pair."""
    _pi(tmp_path)
    (tmp_path / DROPIN).parent.mkdir(parents=True)
    (tmp_path / DROPIN).write_text("[Unit]\nAfter=plymouth-quit.service plymouth-quit-wait.service\n")
    (tmp_path / STATE).mkdir(parents=True)
    (tmp_path / STATE / "added-dropin").write_text("")
    assert _result(_setup(tmp_path)) == "applied"
    assert (tmp_path / DROPIN).read_bytes() == (AGENT_DIR / "splash" / "05-homeframe-splash.conf").read_bytes()
    assert (tmp_path / QUIT_DROPIN).is_file() and (tmp_path / STATE / "added-quit-order").is_file()


def test_the_image_and_the_installer_share_one_copy() -> None:
    stage = REPO / "image" / "pi" / "stage-homeframe" / "02-splash"
    script = (stage / "01-run.sh").read_text()
    assert not (stage / "files").exists()
    assert '. "${AGENT}/lib/quietboot.sh"' in script
    for call in ("hadash_quietboot_install_theme", "hadash_quietboot_render_wordmark",
                 "hadash_quietboot_cmdline_add", "hadash_quietboot_config_add",
                 "hadash_quietboot_console_off"):
        assert call in script, call
    for needle in ("logo.nologo", "disable_splash=1", "apt-get"):
        assert needle not in script, needle
    lib = LIB.read_text()
    assert f'HADASH_QUIETBOOT_WORDS="{" ".join(WORDS)}"' in lib
    assert "hadash_quietboot_handoff_on" in script
    _the_two_drop_ins_never_wait_for_each_other()
    for needle in ('ExecStartPre=+-', "plymouth deactivate", 'ExecStartPost=+-', "plymouth quit --retain-splash",
                   "plymouth-quit.service.d/10-homeframe-after-kiosk.conf", "After=hadash-kiosk.service"):
        assert needle in checks_text(), needle
    # ...and the image is held to the mask.
    checks = (REPO / "image" / "pi" / "stage-homeframe" / "99-checks" / "00-run.sh").read_text()
    assert 'readlink "$R/etc/systemd/system/getty@tty1.service"' in checks
