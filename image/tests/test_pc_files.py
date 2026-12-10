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
        "Name: homeframe/wifi_ssid\nTemplate: homeframe/wifi_ssid\nValue: Home\nOwners: d-i\n\n"
        f"Name: homeframe/wifi_pass\nTemplate: homeframe/wifi_pass\nValue: {SECRET}\nOwners: d-i\nFlags: seen\n\n"
        "Name: netcfg/x\nTemplate: netcfg/x\nValue: keep\nOwners: d-i\n\n")
    assert _lib(f'hf_blank_question "{q}" homeframe/wifi_pass', tmp_path).returncode == 0
    text = q.read_text()
    assert SECRET not in text
    assert "Name: homeframe/wifi_pass\nTemplate: homeframe/wifi_pass\nValue: \nOwners: d-i\nFlags: seen\n" in text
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


def _ssid(line: str) -> bytes:
    return bytes(int(b) for b in line.rstrip(";").split(";"))


def test_a_wifi_name_keeps_its_bytes_whatever_they_are(tmp_path: Path) -> None:
    # wpa_supplicant's escaped form: \" \\ and \xNN (a comma, a space and UTF-8 here).
    escaped = r"Caf\xc3\xa9 \"Net\", 5G \\ x"
    done = _lib(f"hf_ssid_bytes '{escaped}'", tmp_path)
    assert done.returncode == 0, done.stderr
    assert _ssid(done.stdout) == 'Café "Net", 5G \\ x'.encode()
    shown = subprocess.run(["sh", "-c", f". \"{LIB}\"; hf_ssid_show '{escaped}'"], capture_output=True, check=True)
    assert shown.stdout == 'Café "Net", 5G \\ x'.encode()
    # A typed name (a hidden network) takes the same road.
    typed = _lib(r"""hf_ssid_bytes "$(printf '%s' 'My "Home" \ net' | hf_ssid_escape)" """, tmp_path)
    assert _ssid(typed.stdout) == b'My "Home" \\ net'
    # Control characters are never put on the screen.
    assert _lib(r"hf_ssid_show 'bad\x07\e'", tmp_path).stdout == r"bad\x07\e"


SCAN = (
    "bssid / frequency / signal level / flags / ssid\n"
    "02:00:00:00:00:00\t2412\t-60\t[WPA2-PSK-CCMP][ESS]\tTest Net, 5G\n"
    "02:00:00:00:00:01\t2412\t-30\t[ESS]\tTest Open\n"
    "02:00:00:00:00:02\t5180\t-40\t[WPA2-PSK-CCMP][ESS]\tTest Net, 5G\n"
    "02:00:00:00:00:03\t2412\t-20\t[WPA2-EAP-CCMP][ESS]\tTest Work\n"
    "02:00:00:00:00:04\t2412\t-20\t[WPA2-PSK-CCMP][ESS]\t\n"
    "02:00:00:00:00:05\t2412\t-20\t[WPA2-PSK-CCMP][ESS]\t\\x00\\x00\\x00\n"
    "02:00:00:00:00:06\t5180\t-70\t[WPA2-SAE-CCMP][ESS]\tTest Three\n"
    "02:00:00:00:00:07\t5180\t-71\t[WPA2-PSK+SAE-CCMP][ESS]\tTest Mixed\n"
    "02:00:00:00:00:08\t2412\t-25\t[WEP][ESS]\tTest Old\n"
)


def test_the_wifi_list_is_strongest_first_one_line_per_name(tmp_path: Path) -> None:
    (tmp_path / "scan").write_text(SCAN)
    done = _lib("hf_wifi_list < scan", tmp_path)
    assert done.returncode == 0, done.stderr
    # No hidden names, no work sign-in or WEP network; the stronger of two with one name.
    assert done.stdout.splitlines() == [
        "open\tTest Open", "psk\tTest Net, 5G", "sae\tTest Three", "psk\tTest Mixed"]


# What the installer's own wpa_cli printed in the VM (image/pc/test-wifi.sh,
# the pretend access point of image/pc/test/hostapd.conf): Debian's
# wpasupplicant-udeb is built without WPA3, so a WPA3-only network has no
# kind of key it can name ("[WPA2--CCMP]"), and a WPA2/WPA3 one shows as WPA2.
SCAN_INSTALLER = (
    "bssid / frequency / signal level / flags / ssid\n"
    "02:00:00:00:00:00\t2412\t-30\t[WPA2-PSK-CCMP][ESS]\tTest Net, 5G\n"
    "02:00:00:00:00:03\t2412\t-30\t[WPA2-PSK-CCMP][ESS]\tTest WPA2 or 3\n"
    "02:00:00:00:00:04\t2412\t-30\t[WPA2--CCMP][ESS]\tTest WPA3 Only\n"
    "02:00:00:00:00:01\t2412\t-30\t[ESS]\tTest Open\n"
)


def test_a_wpa3_only_network_is_told_apart_in_the_installers_own_scan(tmp_path: Path) -> None:
    (tmp_path / "scan").write_text(SCAN_INSTALLER)
    done = _lib("hf_wifi_list < scan", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "psk\tTest Net, 5G", "open\tTest Open", "psk\tTest WPA2 or 3", "sae\tTest WPA3 Only"]
    # One name from a WPA3-only access point (the stronger) and a WPA2 one: WPA2 joins it.
    (tmp_path / "scan").write_text(
        "02:00:00:00:00:04\t2412\t-30\t[WPA2--CCMP][ESS]\tHome\n"
        "02:00:00:00:00:05\t2412\t-60\t[WPA2-PSK-CCMP][ESS]\tHome\n"
        "02:00:00:00:00:06\t2412\t-50\t[WPA2-EAP-CCMP][ESS]\tWork\n")
    assert _lib("hf_wifi_list < scan", tmp_path).stdout == "psk\tHome\n"


def test_a_wpa3_only_network_is_marked_and_never_joined() -> None:
    """Choosing it leads to homeframe/wifi_wpa3 (what to do instead) and back:
    wifi_pick never returns 0 with sec=sae, so no password is asked and no
    join is tried (the installer's wpa_supplicant refuses an SAE network)."""
    net = (FILES / "hf-net.sh").read_text()
    assert '[ "$s" = sae ] && label="$label (WPA3 only: cannot be joined here)"' in net
    branch = net.split('if [ "$sec" = sae ]; then', 1)[1].split("fi ;;", 1)[0]
    assert "ask homeframe/wifi_wpa3" in branch
    assert branch.rstrip().endswith("return 1") and "return 0" not in branch
    wpa3 = _templates()["homeframe/wifi_wpa3"]
    assert wpa3["Type"] == "select" and wpa3["Choices-C"] == "pick, cable" and wpa3["Default"] == "pick"
    text = (FILES / "hf.templates").read_text().split("Template: homeframe/wifi_wpa3", 1)[1].split("Template:", 1)[0]
    for words in ("WPA3", "network cable", "WPA2/WPA3", "own Wi-Fi setup"):
        assert words in " ".join(text.split())


def test_the_wpa_supplicant_network(tmp_path: Path) -> None:
    psk = _lib("hf_wpa_conf /run/c 'Test Net, 5G' psk", tmp_path).stdout
    assert "ctrl_interface=/run/c\n" in psk and '  ssid=P"Test Net, 5G"\n' in psk
    assert "key_mgmt=WPA-PSK\n" in psk and f'  psk="{SECRET}"\n' in psk and "scan_ssid=1" in psk
    raw = "0f" * 32  # 64 hex digits: not a password, the key itself (no quotes)
    assert f"  psk={raw}\n" in _lib("hf_wpa_conf /run/c Net psk", tmp_path, secret=raw).stdout
    opened = _lib("hf_wpa_conf /run/c 'Test Open' open", tmp_path, secret="").stdout
    assert "key_mgmt=NONE\n" in opened and "psk" not in opened
    sae = _lib("hf_wpa_conf /run/c Net sae", tmp_path).stdout
    assert "key_mgmt=SAE\n" in sae and f'  sae_password="{SECRET}"\n' in sae and "ieee80211w=2" in sae
    # Before a network is chosen: the control socket only.
    assert _lib("hf_wpa_conf /run/c", tmp_path).stdout == "ctrl_interface=/run/c\nupdate_config=0\n"


@pytest.mark.parametrize(("secret", "ok"), [
    ("short", False), ("eight ch", True), ("x" * 63, True), ("x" * 64, False), ("0f" * 32, True), ("", False)])
def test_a_wifi_password_has_8_to_63_characters(tmp_path: Path, secret: str, ok: bool) -> None:
    assert (_lib("hf_wifi_pass_ok", tmp_path, secret=secret).returncode == 0) is ok


def test_a_hidden_network_is_joined_as_wpa2() -> None:
    """The installer's own wpa_supplicant (Debian's wpasupplicant-udeb 2.10) is
    built without WPA3: it refuses a network block that names SAE ("invalid
    key_mgmt 'SAE'"), and then joins nothing. A typed (hidden) name is
    therefore joined as WPA2 and nothing else (#233: tried, failed in the VM)."""
    net = (FILES / "hf-net.sh").read_text()
    code = "\n".join(line for line in net.splitlines() if not line.lstrip().startswith("#"))
    assert code.count("sec=psk; hidden=1") == 1 and "sec=any" not in code and "sec=sae" not in code


def test_a_wpa3_only_network_keeps_its_kind(tmp_path: Path) -> None:
    f = tmp_path / "w.nmconnection"
    assert _lib(f'hf_nm_wifi "{f}" "Test Three" sae', tmp_path).returncode == 0
    assert "key-mgmt=sae\n" in f.read_text()


def _templates() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for block in (FILES / "hf.templates").read_text().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(" "))
        out[fields["Template"]] = fields
    return out


def test_every_question_the_network_step_asks_has_a_template() -> None:
    import re
    net = (FILES / "hf-net.sh").read_text()
    names = set(re.findall(r"\b(homeframe/[a-z_]+|debian-installer/homeframe-net/title)\b", net))
    templates = _templates()
    assert names and names <= set(templates), names - set(templates)
    for name, t in templates.items():
        if "Choices-C" in t and "${" not in t["Choices-C"]:
            assert len(t["Choices-C"].split(", ")) == len(t["Choices"].split(", ")), name
    # The password is a password: the installer keeps it out of its questions file.
    assert templates["homeframe/wifi_pass"]["Type"] == "password"
    assert templates["homeframe/wifi_pass_hidden"]["Type"] == "password"
    assert "set -x" not in net and 'log "$HF_SECRET' not in net


def test_the_network_step_is_in_the_installers_menu_before_netcfg() -> None:
    status = (FILES / "status.d" / "homeframe-net").read_text()
    # ethdetect is 1700 and netcfg 1800 (Debian 13).
    assert "Installer-Menu-Item: 1750\n" in status and "Status: install ok unpacked\n" in status
    build = (ROOT / "image" / "pc" / "build.sh").read_text()
    for part in ("hf-early.sh", "hf-net.sh", "status.d/homeframe-net", "homeframe-net.postinst", "hf/wpa_cli"):
        assert part in build, part
    # netcfg deletes /etc/resolv.conf as it starts: a second step, after it, puts it back.
    done = (FILES / "status.d" / "homeframe-resolv").read_text()
    assert "Installer-Menu-Item: 1850\n" in done and "hf-net.sh done" in build
    # The installer's menu finds a step by its title: no two alike.
    titles = [t["Description"] for name, t in _templates().items() if name.startswith("debian-installer/")]
    assert len(titles) == 2 and len(set(titles)) == 2
    preseed = (FILES / "preseed.cfg").read_text()
    assert "d-i preseed/early_command string sh /hf/hf-early.sh\n" in preseed
    # netcfg's own Wi-Fi questions are not answered for the person (issue 226).
    assert "netcfg/wireless" not in preseed
    # The test-only access point never rides in a build that could be a release.
    assert 'HF_TEST_WIFI:-}" && "$NAME" != *TEST*' in build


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
    assert "network-manager wpasupplicant" in (FILES / "preseed.cfg").read_text()


def test_the_preseed_names_the_image_hostname() -> None:
    preseed = (FILES / "preseed.cfg").read_text().splitlines()
    assert "d-i netcfg/get_hostname string homeframe" in preseed
    assert "d-i netcfg/hostname string homeframe" in preseed


def test_the_mini_pc_starts_its_browser_on_the_dark_page_too() -> None:
    """#254: both PC images install with `install.sh --image --pair`, the one
    path that names the kiosk's starting page; nothing here writes an address
    of its own, least of all about:blank."""
    pc = ROOT / "image" / "pc"
    assert "install.sh --image --pair" in (pc / "files" / "hf-late.sh").read_text()
    assert "install.sh --image --pair" in (pc / "live" / "build-in-container.sh").read_text()
    install = (ROOT / "agent" / "install.sh").read_text()
    assert 'PANEL_URL="file:///usr/lib/hadash-kiosk/starting.html"' in install
    for script in [*pc.rglob("*.sh"), *pc.rglob("*.py")]:
        text = script.read_text()
        assert "about:blank" not in text and "HADASH_PANEL_URL=" not in text, script


# --- the network step (hf-net.sh), run with pretend tools --------------------------
NET = FILES / "hf-net.sh"

#: A stub debconf for hf-net.sh. Every question asked takes the next line of
#: $HF_ANSWERS ("question answer"); a question nobody answered stops the
#: script (exit 97) rather than letting it ask for ever.
NET_CONFMODULE = r"""
note() { echo "$*" >> "$HF_LOG"; }
db_capb() { :; }
db_settitle() { :; }
db_fset() { :; }
db_go() { :; }
db_progress() { :; }
db_input() { note "INPUT $2"; }
db_subst() { note "SUBST $1 $2 $3"; }
db_set() { note "SET $1 $2"; }
db_get() {
  RET=""
  case "$1" in mirror/*) return 10 ;; esac
  line=$(head -n 1 "$HF_ANSWERS")
  if [ "${line%% *}" != "$1" ]; then note "NOANSWER $1"; exit 97; fi
  RET=${line#* }
  sed -i 1d "$HF_ANSWERS"
}
"""

#: next FILE: prints the first word of FILE and drops it, keeping the last.
NET_TOOLS = {
    "next": r"""#!/bin/sh
set -- $(cat "$1" 2>/dev/null) "$1"
[ $# -gt 1 ] || exit 0
echo "$1"
eval "f=\${$#}"
[ $# -gt 2 ] && { shift; rest=""; while [ $# -gt 1 ]; do rest="$rest $1"; shift; done; echo "$rest" > "$f"; }
exit 0
""",
    "logger": '#!/bin/sh\nshift 2\necho "LOG $*" >> "$HF_LOG"\n',
    # A second is a fifth of one: the waits are counted, not skipped.
    "sleep": "#!/bin/sh\nexec /bin/sleep 0.2\n",
    "poweroff": '#!/bin/sh\necho POWEROFF >> "$HF_LOG"\n',
    "ip": r"""#!/bin/sh
case "$*" in
  "-4 route") [ -f "$HF_ROOT/state/lease" ] && echo "default via 192.0.2.1 dev $(cat "$HF_ROOT/state/lease")" ;;
  "-4 addr flush dev "*) echo "FLUSH $5" >> "$HF_LOG"; rm -f "$HF_ROOT/state/lease" "$HF_ROOT/etc/resolv.conf" ;;
esac
exit 0
""",
    "udhcpc": r"""#!/bin/sh
while [ $# -gt 0 ]; do
  case "$1" in -i) card=$2; shift ;; -p) pidfile=$2; shift ;; esac
  shift
done
how=$(next "$HF_ROOT/state/dhcp")
echo "DHCP $card $how" >> "$HF_LOG"
[ "$how" = ok ] || exit 1
echo "$card" > "$HF_ROOT/state/lease"
echo "nameserver 192.0.2.1" > "$HF_ROOT/etc/resolv.conf"
echo 999999999 > "$pidfile"
""",
    "wget": r"""#!/bin/sh
[ "$1 $2" = "-q -O" ] || exit 2
how=$(next "$HF_ROOT/state/web")
echo "WGET $4 $how" >> "$HF_LOG"
case "$how" in
  ok) echo "-----BEGIN PGP SIGNATURE-----" > "$3" ;;
  portal) echo "<html>Sign in to this network</html>" > "$3" ;;
  hang) exec /bin/sleep 60 ;;
  *) exit 4 ;;
esac
""",
    "wpa_supplicant": r"""#!/bin/sh
while [ $# -gt 0 ]; do case "$1" in -P) echo 999999999 > "$2"; shift ;; esac; shift; done
echo "WPA start" >> "$HF_LOG"
""",
}

WPA_CLI = r"""#!/bin/sh
shift 4
case "$1" in
  ping) echo PONG ;;
  scan_results)
    printf 'bssid / frequency / signal level / flags / ssid\n'
    printf '02:00:00:00:00:01\t2437\t-40\t[WPA2-PSK-CCMP][ESS]\tExample Home\n' ;;
  status) echo "wpa_state=COMPLETED" ;;
  *) echo OK ;;
esac
"""


def _net(tmp_path: Path, *, cards: dict[str, str], dhcp: str = "ok", web: str = "ok", answers: tuple[str, ...] = (),
         args: tuple[str, ...] = ()) -> tuple[int, list[str], Path]:
    """Runs the network step. `cards`: name -> "cable", "nocable" or "wifi".
    `dhcp` and `web`: what each try gets, in order (the last one repeats)."""
    root = tmp_path / "r"
    if not root.exists():
        for d in ("usr/share/debconf", "hf", "sys/class/net", "etc", "tmp", "var/run", "state"):
            (root / d).mkdir(parents=True)
        (root / "usr/share/debconf/confmodule").write_text(NET_CONFMODULE)
        shutil.copy(LIB, root / "hf" / "hf-lib.sh")
        shutil.copy(FILES / "hf.templates", root / "hf" / "hf.templates")
        (root / "hf" / "wpa_cli").write_text(WPA_CLI)
        (root / "hf" / "wpa_cli").chmod(0o755)
        for name, kind in cards.items():
            card = root / "sys/class/net" / name
            card.mkdir()
            (card / "type").write_text("1\n")
            (card / "carrier").write_text("1\n" if kind == "cable" else "0\n")
            if kind == "wifi":
                (card / "phy80211").mkdir()
        stubs = tmp_path / "bin"
        stubs.mkdir()
        (stubs / "debconf-loadtemplate").write_text("#!/bin/sh\nexit 0\n")
        for name, text in NET_TOOLS.items():
            (stubs / name).write_text(text)
        for s in stubs.iterdir():
            s.chmod(0o755)
        (root / "state/dhcp").write_text(dhcp + "\n")
        (root / "state/web").write_text(web + "\n")
        (tmp_path / "answers").write_text("".join(a + "\n" for a in answers))
        (tmp_path / "log").write_text("")
    done = subprocess.run(
        ["sh", str(NET), *args],
        env={**os.environ, "HF_ROOT": str(root), "HF_LOG": str(tmp_path / "log"), "HF_ANSWERS": str(tmp_path / "answers"),
             "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=60, check=False,
    )
    return done.returncode, (tmp_path / "log").read_text().splitlines(), root


def _asked(lines: list[str]) -> list[str]:
    return [line.split()[1] for line in lines if line.startswith("INPUT ")]


def test_a_cable_with_an_address_and_the_internet_asks_nothing(tmp_path: Path) -> None:
    code, lines, root = _net(tmp_path, cards={"eth0": "cable"})
    assert code == 0 and _asked(lines) == []
    assert "DHCP eth0 ok" in lines
    assert "WGET http://deb.debian.org/debian/dists/trixie/Release.gpg ok" in lines
    # Debian's network setup is told the network is done: it shows no screen of its own.
    assert "SET netcfg/enable false" in lines
    # netcfg deletes the name servers; the step after it puts them back.
    (root / "etc/resolv.conf").unlink()
    assert _net(tmp_path, cards={}, args=("done",))[0] == 0
    assert (root / "etc/resolv.conf").read_text() == "nameserver 192.0.2.1\n"


def test_no_address_on_the_cable_says_so_and_tries_again_cleanly(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "cable"}, dhcp="none ok", answers=("homeframe/net_noaddress again",))
    assert code == 0 and _asked(lines) == ["homeframe/net_noaddress"]
    # No Wi-Fi card: Wi-Fi is not offered. Debian's own questions are, for fixed addresses.
    assert "SUBST homeframe/net_noaddress KEYS again, debian, off" in lines
    assert "SUBST homeframe/net_noaddress CHOICES Try again, Type the network settings by hand, Switch the PC off" in lines
    # Nothing of the failed try is left before the next one starts.
    first, second = lines.index("DHCP eth0 none"), lines.index("DHCP eth0 ok")
    assert "FLUSH eth0" in lines[first:second]
    assert lines.index("INPUT homeframe/net_noaddress") < second
    assert "SET netcfg/enable false" in lines[second:]


def test_no_internet_on_the_cable_says_so_and_tries_again(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "cable"}, web="no no no ok", answers=("homeframe/net_offline again",))
    assert code == 0 and _asked(lines) == ["homeframe/net_offline"]
    # Three tries before the message; the message names where the install downloads from.
    assert sum(line.startswith("WGET ") for line in lines[:lines.index("INPUT homeframe/net_offline")]) == 3
    assert "SUBST homeframe/net_offline HOST deb.debian.org" in lines
    assert "SUBST homeframe/net_offline KEYS again, off" in lines
    # "Try again" is the whole step again: the address is given back and asked for anew.
    assert [line for line in lines if line.startswith("DHCP ")] == ["DHCP eth0 ok", "DHCP eth0 ok"]
    assert lines[-1].startswith("LOG the network is up on eth0") and "SET netcfg/enable false" in lines


def test_a_sign_in_page_is_not_the_internet_and_off_switches_off(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "cable"}, web="portal", answers=("homeframe/net_offline off",))
    assert code == 1 and "POWEROFF" in lines
    assert "SET netcfg/enable false" not in lines


def test_a_download_that_never_answers_is_stopped(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "cable"}, web="hang ok")
    assert code == 0 and _asked(lines) == []
    assert sum(line.startswith("WGET ") for line in lines) == 2


def test_fixed_addresses_are_left_to_debians_own_questions(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "cable"}, dhcp="none", answers=("homeframe/net_noaddress debian",))
    assert code == 0 and "SET netcfg/enable false" not in lines
    assert "FLUSH eth0" in lines
    # Debian's step goes straight to its address questions: it does not wait
    # for DHCP again and say "Network autoconfiguration failed" first.
    assert "SET netcfg/disable_autoconfig true" in lines


def test_with_a_wifi_card_a_dead_cable_offers_wifi(tmp_path: Path) -> None:
    code, lines, _ = _net(
        tmp_path, cards={"eth0": "cable", "wlan0": "wifi"}, dhcp="none ok",
        answers=("homeframe/net_noaddress wifi", "homeframe/wifi_pick n1", "homeframe/wifi_pass not-a-real-password"))
    assert code == 0
    assert "SUBST homeframe/net_noaddress KEYS again, wifi, debian, off" in lines
    assert _asked(lines) == ["homeframe/net_noaddress", "homeframe/wifi_pick", "homeframe/wifi_pass"]
    assert "DHCP wlan0 ok" in lines and "SET homeframe/wifi_ssid Example Home" in lines
    assert "SET netcfg/enable false" in lines and lines[-1] == "LOG Wi-Fi is up on wlan0"


def test_wifi_without_internet_says_so(tmp_path: Path) -> None:
    code, lines, _ = _net(
        tmp_path, cards={"wlan0": "wifi"}, web="no no no ok",
        answers=("homeframe/wifi_pick n1", "homeframe/wifi_pass not-a-real-password", "homeframe/wifi_offline again"))
    assert code == 0
    assert _asked(lines) == ["homeframe/wifi_pick", "homeframe/wifi_pass", "homeframe/wifi_offline"]
    assert "SUBST homeframe/wifi_offline SSID Example Home" in lines
    # The same network, checked again: not joined a second time.
    assert [line for line in lines if line.startswith("DHCP ")] == ["DHCP wlan0 ok"]
    assert lines[-1] == "LOG Wi-Fi is up on wlan0"


def test_no_cable_and_no_wifi_card_still_asks_for_a_cable(tmp_path: Path) -> None:
    code, lines, _ = _net(tmp_path, cards={"eth0": "nocable"}, answers=("homeframe/net_none off",))
    assert code == 1 and _asked(lines) == ["homeframe/net_none"] and "POWEROFF" in lines


def test_the_network_messages_are_plain_and_say_what_to_do() -> None:
    templates = (FILES / "hf.templates").read_text()
    for name in ("homeframe/net_noaddress", "homeframe/net_offline", "homeframe/wifi_offline"):
        block = templates.split(f"Template: {name}\n")[1].split("\n\nTemplate: ")[0]
        assert "Type: select" in block and "router" in block and "Nothing on the PC's" in block, name
        for line in block.splitlines():
            assert len(line) <= 76, line
    # Debian's own failure screens are not where a home network's trouble ends up.
    net = NET.read_text()
    assert net.index("wired_setup\n") < net.index("exit 0 ;;")
    assert "Debian's network setup takes over" in net and net.count("net_done\n") == 2
