"""Checks on the mini PC installer's scripts (image/pc/files), run for real
with a fake /sys and a stub debconf: no installer, no VM.

    python3 -m pytest image/tests
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = ROOT / "image" / "pc" / "files"
DISK = FILES / "hf-disk.sh"
LIB = FILES / "hf-lib.sh"

pytestmark = pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")

GB = 2097152  # 512-byte sectors

CONFMODULE = r"""
log() { echo "$*" >> "$HF_LOG"; }
db_input() { log "INPUT $2"; }
db_go() { :; }
db_subst() { log "SUBST $1 $2 $3"; }
db_set() { log "SET $1 $2"; }
db_fget() { RET=${HF_SEEN:-false}; }
db_get() {
  case "$1" in
    homeframe/erase) RET=${HF_ERASE:-false} ;;
    homeframe/erase_which) RET=${HF_WHICH:-} ;;
    *) RET="" ;;
  esac
}
"""


def _disk(root: Path, name: str, gb: int, *, path: str = "pci0000:00/0000:00:17.0/ata1/host0",
          model: str = "", removable: int = 0, holders: tuple[str, ...] = ()) -> None:
    real = root / "sys" / "devices" / path / "block" / name
    (real / "holders").mkdir(parents=True)
    (real / "device").mkdir()
    (real / "size").write_text(f"{gb * GB}\n")
    (real / "removable").write_text(f"{removable}\n")
    if model:
        (real / "device" / "model").write_text(model + "   \n")
    for h in holders:
        (real / "holders" / h).write_text("")
    (root / "sys" / "block").mkdir(parents=True, exist_ok=True)
    (root / "sys" / "block" / name).symlink_to(real)


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "r"
    conf = root / "usr" / "share" / "debconf"
    conf.mkdir(parents=True)
    (conf / "confmodule").write_text(CONFMODULE)
    (root / "proc").mkdir()
    (root / "proc" / "mounts").write_text("proc /proc proc rw 0 0\n")
    (root / "hf").mkdir()
    shutil.copy(FILES / "hf.templates", root / "hf" / "hf.templates")
    (root / "sys" / "class" / "block").mkdir(parents=True)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "debconf-loadtemplate").write_text("#!/bin/sh\nexit 0\n")
    (stubs / "poweroff").write_text('#!/bin/sh\necho POWEROFF >> "$HF_LOG"\n')
    for s in stubs.iterdir():
        s.chmod(0o755)
    return root


def _run(tmp_path: Path, root: Path, **env: str) -> list[str]:
    log = tmp_path / "log"
    log.write_text("")
    subprocess.run(
        ["sh", str(DISK)],
        env={**os.environ, "HF_ROOT": str(root), "HF_LOG": str(log),
             "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", **env},
        capture_output=True, text=True, timeout=30, check=False,
    )
    return log.read_text().splitlines()


def _chosen(lines: list[str]) -> str | None:
    for line in lines:
        if line.startswith("SET partman-auto/disk "):
            return line.split()[-1]
    return None


def test_one_disk_one_yes_no_question(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 256, model="CT250MX500SSD1")
    lines = _run(tmp_path, root, HF_ERASE="true")
    assert "INPUT homeframe/erase" in lines
    assert "SUBST homeframe/erase DISK CT250MX500SSD1 - 256 GB SATA - /dev/sda" in lines
    assert _chosen(lines) == "/dev/sda"
    assert "SET grub-installer/bootdev /dev/sda" in lines


def test_no_is_no(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 256)
    lines = _run(tmp_path, root, HF_ERASE="false")
    assert "POWEROFF" in lines
    assert _chosen(lines) is None


def test_the_only_nvme_is_the_obvious_disk(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 2000, model="WDC HDD")
    _disk(root, "nvme0n1", 500, path="pci0000:00/0000:00:1d.0/nvme/nvme0", model="Samsung SSD 980")
    lines = _run(tmp_path, root, HF_ERASE="true")
    assert "INPUT homeframe/erase" in lines
    assert not any("erase_which" in line for line in lines)
    assert _chosen(lines) == "/dev/nvme0n1"


def test_several_disks_are_listed_on_the_one_question(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 1000, model="Big, Disk")
    _disk(root, "sdb", 120, model="Small")
    pick = "Small - 120 GB SATA - /dev/sdb"
    lines = _run(tmp_path, root, HF_WHICH=pick)
    assert "INPUT homeframe/erase_which" in lines
    assert "INPUT homeframe/erase" not in lines
    subst = next(line for line in lines if line.startswith("SUBST homeframe/erase_which CHOICES "))
    choices = subst.split("CHOICES ", 1)[1].split(", ")
    # The largest first (and the default), commas out of the models, a way out last.
    assert choices == ["Big Disk - 1000 GB SATA - /dev/sda", pick, "Do not install: switch the PC off"]
    assert "SET homeframe/erase_which Big Disk - 1000 GB SATA - /dev/sda" in lines
    assert _chosen(lines) == "/dev/sdb"


def test_two_nvme_disks_list_nvme_first(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 4000, model="HDD")
    _disk(root, "nvme0n1", 250, path="pci0000:00/0000:00:1d.0/nvme/nvme0", model="A")
    _disk(root, "nvme1n1", 1000, path="pci0000:00/0000:00:1c.0/nvme/nvme1", model="B")
    lines = _run(tmp_path, root, HF_WHICH="B - 1000 GB NVMe - /dev/nvme1n1")
    subst = next(line for line in lines if "CHOICES" in line)
    assert subst.split("CHOICES ", 1)[1].split(", ")[:3] == [
        "B - 1000 GB NVMe - /dev/nvme1n1", "A - 250 GB NVMe - /dev/nvme0n1", "HDD - 4000 GB SATA - /dev/sda"]
    assert _chosen(lines) == "/dev/nvme1n1"


def test_the_way_out_switches_off(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 1000)
    _disk(root, "sdb", 120)
    lines = _run(tmp_path, root, HF_WHICH="Do not install: switch the PC off")
    assert "POWEROFF" in lines
    assert _chosen(lines) is None


def test_an_answer_naming_a_disk_not_on_the_list_switches_off(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 1000)
    _disk(root, "sdb", 120)
    lines = _run(tmp_path, root, HF_WHICH="x - 1 GB SATA - /dev/sdz")
    assert "POWEROFF" in lines and _chosen(lines) is None


def test_a_test_build_picks_the_preferred_disk_without_asking(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 1000)
    _disk(root, "nvme0n1", 250, path="pci0000:00/0000:00:1d.0/nvme/nvme0")
    _disk(root, "nvme1n1", 500, path="pci0000:00/0000:00:1c.0/nvme/nvme1")
    lines = _run(tmp_path, root, HF_SEEN="true", HF_ERASE="true")
    assert not any(line.startswith("INPUT") for line in lines)
    assert _chosen(lines) == "/dev/nvme1n1"


def test_usb_removable_small_and_held_disks_are_never_candidates(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 500, path="pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host1")
    _disk(root, "sdb", 64, removable=1)
    _disk(root, "sdc", 4)
    _disk(root, "sdd", 2000, holders=("md0",))
    _disk(root, "sde", 2000, holders=("dm-0",))
    _disk(root, "mmcblk0", 32, path="platform/mmc0/mmc_host/mmc0/mmc0:0001", model="")
    lines = _run(tmp_path, root, HF_ERASE="true")
    assert "INPUT homeframe/erase" in lines
    assert any("- 32 GB eMMC - /dev/mmcblk0" in line for line in lines)
    assert _chosen(lines) == "/dev/mmcblk0"


def test_the_installers_own_medium_is_skipped(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 500)
    _disk(root, "sdb", 64)
    (root / "sys" / "block" / "sdb").resolve().joinpath("sdb1").mkdir()
    (root / "sys" / "class" / "block" / "sdb1").symlink_to((root / "sys" / "block" / "sdb").resolve() / "sdb1")
    (root / "proc" / "mounts").write_text("/dev/sdb1 /cdrom iso9660 ro 0 0\n")
    lines = _run(tmp_path, root, HF_ERASE="true")
    assert "INPUT homeframe/erase" in lines
    assert _chosen(lines) == "/dev/sda"


def test_no_disk_says_so_and_switches_off(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _disk(root, "sda", 2000, holders=("md127",))
    lines = _run(tmp_path, root, HF_ERASE="true")
    assert "INPUT homeframe/nodisk" in lines and "POWEROFF" in lines
    assert _chosen(lines) is None


# --- the Wi-Fi passphrase: kept once (NetworkManager), nowhere else ---------------

SECRET = r"p4ss word\with;odd chars"


def _lib(script: str, cwd: Path, secret: str = SECRET) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sh", "-c", f'. "{LIB}"; {script}'], cwd=cwd,
                          env={**os.environ, "HF_SECRET": secret, "LC_ALL": "C"},
                          capture_output=True, text=True, timeout=30, check=False)


def test_redact_removes_every_copy_and_keeps_the_rest(tmp_path: Path) -> None:
    log = tmp_path / "syslog"
    log.write_text(f"a {SECRET} b {SECRET}\nnothing here\n.* [regex] {SECRET}$\n")
    log.chmod(0o600)
    done = _lib(f'hf_redact "{log}"', tmp_path)
    assert done.returncode == 0, done.stderr
    assert SECRET not in done.stdout + done.stderr
    assert log.read_text() == "a [redacted] b [redacted]\nnothing here\n.* [regex] [redacted]$\n"
    assert log.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob("*.hf-tmp"))


def test_redact_with_no_secret_changes_nothing(tmp_path: Path) -> None:
    log = tmp_path / "syslog"
    log.write_text("x y\n")
    assert _lib(f'hf_redact "{log}"', tmp_path, secret="").returncode == 0
    assert log.read_text() == "x y\n"


def test_the_debconf_value_is_emptied(tmp_path: Path) -> None:
    q = tmp_path / "questions.dat"
    q.write_text(
        "Name: netcfg/wireless_essid\nTemplate: netcfg/wireless_essid\nValue: Home\nOwners: d-i\n\n"
        f"Name: netcfg/wireless_wpa\nTemplate: netcfg/wireless_wpa\nValue: {SECRET}\nOwners: d-i\nFlags: seen\n\n"
        "Name: netcfg/x\nTemplate: netcfg/x\nValue: keep\nOwners: d-i\n\n")
    assert _lib(f'hf_blank_question "{q}" netcfg/wireless_wpa', tmp_path).returncode == 0
    text = q.read_text()
    assert SECRET not in text
    assert "Name: netcfg/wireless_wpa\nTemplate: netcfg/wireless_wpa\nValue: \nOwners: d-i\nFlags: seen\n" in text
    assert "Value: Home\n" in text and "Value: keep\n" in text


def test_the_networkmanager_keyfile(tmp_path: Path) -> None:
    f = tmp_path / "homeframe-wifi.nmconnection"
    done = _lib(f"hf_nm_wifi \"{f}\" \"My Wi-Fi\"", tmp_path)
    assert done.returncode == 0, done.stderr
    assert SECRET not in done.stdout + done.stderr
    text = f.read_text()
    assert f.stat().st_mode & 0o777 == 0o600
    ssid = next(line for line in text.splitlines() if line.startswith("ssid="))
    assert bytes(int(b) for b in ssid[5:].rstrip(";").split(";")) == b"My Wi-Fi"
    assert "key-mgmt=wpa-psk" in text
    psk = next(line for line in text.splitlines() if line.startswith("psk="))[4:]
    # GKeyFile string escapes: \\ is a backslash, \s a space.
    assert psk.replace("\\\\", "\0").replace("\\s", " ").replace("\0", "\\") == SECRET
    assert "type=wifi" in text and "method=auto" in text


def test_an_open_network_has_no_security_section(tmp_path: Path) -> None:
    f = tmp_path / "w.nmconnection"
    assert _lib(f'hf_nm_wifi "{f}" Cafe', tmp_path, secret="").returncode == 0
    assert "[wifi-security]" not in f.read_text()


def test_interfaces_keeps_only_loopback(tmp_path: Path) -> None:
    f = tmp_path / "interfaces"
    f.write_text(f"auto wlan0\niface wlan0 inet dhcp\n  wpa-psk {SECRET}\n")
    assert _lib(f'hf_loopback_only "{f}"', tmp_path).returncode == 0
    lines = [ln for ln in f.read_text().splitlines() if ln and not ln.startswith("#")]
    assert lines == ["auto lo", "iface lo inet loopback"]


def test_the_finish_step_is_after_netcfg_and_the_log_copy() -> None:
    build = (ROOT / "image" / "pc" / "build.sh").read_text()
    assert "finish-install.d/94zz-homeframe" in build
    # run-parts order: after 55netcfg-copy-config and 94save-logs, before 97release-dhcp-lease.
    assert sorted(["55netcfg-copy-config", "94save-logs", "94zz-homeframe", "97release-dhcp-lease"]) == [
        "55netcfg-copy-config", "94save-logs", "94zz-homeframe", "97release-dhcp-lease"]
    assert "hf-lib.sh" in build
    finish = (FILES / "hf-finish.sh").read_text()
    assert "set -x" not in finish and "echo \"$HF_SECRET" not in finish
    assert "network-manager" in (FILES / "preseed.cfg").read_text()


def test_the_preseed_names_the_image_hostname() -> None:
    preseed = (FILES / "preseed.cfg").read_text().splitlines()
    assert "d-i netcfg/get_hostname string homeframe" in preseed
    assert "d-i netcfg/hostname string homeframe" in preseed
