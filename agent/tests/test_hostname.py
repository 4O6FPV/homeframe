"""systemd/hadash-hostname.sh, run for real against a fake /sys and /etc.

An image screen renames itself homeframe-<last 4 hex of a real MAC> once, and
only while its name is still the image's "homeframe": a name typed into
Raspberry Pi Imager, or set by hand, is never touched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
SCRIPT = AGENT_DIR / "systemd" / "hadash-hostname.sh"
UNIT = AGENT_DIR / "systemd" / "hadash-hostname.service"

pytestmark = pytest.mark.skipif(not shutil.which("sh"), reason="needs sh")


def _nic(root: Path, name: str, mac: str, *, wireless: bool = False, assign: int = 0,
         usb: bool = False, virtual: bool = False) -> None:
    dev = root / "sys" / "class" / "net" / name
    dev.mkdir(parents=True)
    (dev / "address").write_text(mac + "\n")
    (dev / "addr_assign_type").write_text(f"{assign}\n")
    if wireless:
        (dev / "wireless").mkdir()
    if not virtual:
        bus = "usb1/1-1/1-1:1.0" if usb else "pci0000:00/0000:00:1f.6"
        real = root / "sys" / "devices" / bus / name
        real.mkdir(parents=True)
        (dev / "device").symlink_to(real)


def _root(tmp_path: Path, hostname: str = "homeframe") -> Path:
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "sys" / "class" / "net").mkdir(parents=True)
    (root / "etc" / "hostname").write_text(hostname + "\n")
    (root / "etc" / "hosts").write_text(
        f"127.0.0.1\tlocalhost\n::1\t\tlocalhost ip6-localhost\n127.0.1.1\t{hostname}\n")
    return root


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sh", str(SCRIPT)], env={**os.environ, "HADASH_ROOT": str(root)},
                          capture_output=True, text=True, timeout=30, check=False)


def _suffix(root: Path) -> str:
    done = subprocess.run(
        ["sh", "-c", f'. "{SCRIPT}"; mac_suffix'],
        env={**os.environ, "HADASH_ROOT": str(root), "HADASH_HOSTNAME_LIB": "1"},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


# --- the MAC -> name function ---------------------------------------------------


def test_the_name_is_the_last_four_hex_of_the_wired_mac(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "wlan0", "B8:27:EB:11:22:33", wireless=True)
    _nic(root, "eth0", "D8:3A:DD:4C:3F:2A")
    assert _suffix(root) == "3f2a"


def test_wireless_counts_when_there_is_no_wired(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "wlp2s0", "9c:b6:d0:01:ab:cd", wireless=True)
    assert _suffix(root) == "abcd"


def test_virtual_random_usb_and_local_macs_never_name_a_screen(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "docker0", "02:42:ac:11:00:02", virtual=True)
    _nic(root, "enx001122334455", "00:11:22:33:44:55", usb=True)
    _nic(root, "eth1", "00:11:22:33:66:77", assign=1)      # randomized
    _nic(root, "eth2", "06:11:22:33:88:99")                # locally administered
    _nic(root, "wlan0", "dc:a6:32:00:12:34", wireless=True)
    assert _suffix(root) == "1234"


def test_the_choice_is_the_same_whatever_order_the_kernel_lists(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "enp3s0", "00:e0:4c:00:00:03")
    _nic(root, "enp1s0", "00:e0:4c:00:00:01")
    assert _suffix(root) == "0001"
    assert _suffix(root) == "0001"


def test_no_real_mac_falls_back_to_the_machine_id(tmp_path: Path) -> None:
    root = _root(tmp_path)
    (root / "etc" / "machine-id").write_text("5e1f00aa" + "0" * 24 + "\n")
    assert _suffix(root) == "5e1f"


# --- the "only while it is the image's name" rule --------------------------------


def test_the_image_name_becomes_the_screens_own_once(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    done = _run(root)
    assert done.returncode == 0, done.stderr
    assert (root / "etc" / "hostname").read_text() == "homeframe-3f2a\n"
    hosts = (root / "etc" / "hosts").read_text().splitlines()
    assert "127.0.1.1\thomeframe-3f2a" in hosts
    assert sum(line.startswith("127.0.1.1") for line in hosts) == 1
    assert "127.0.0.1\tlocalhost" in hosts
    assert (root / "etc" / "hadash-agent" / "hostname-set").exists()


def test_a_hosts_file_without_the_line_gets_one(tmp_path: Path) -> None:
    root = _root(tmp_path)
    (root / "etc" / "hosts").write_text("127.0.0.1\tlocalhost\n")
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    assert _run(root).returncode == 0
    assert (root / "etc" / "hosts").read_text().splitlines()[-1] == "127.0.1.1\thomeframe-3f2a"


@pytest.mark.parametrize("name", ["kitchen", "homeframe-3f2a", "homeframe2"])
def test_a_name_that_is_not_the_image_default_is_left_alone(tmp_path: Path, name: str) -> None:
    root = _root(tmp_path, name)
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    hosts = (root / "etc" / "hosts").read_text()
    assert _run(root).returncode == 0
    assert (root / "etc" / "hostname").read_text() == name + "\n"
    assert (root / "etc" / "hosts").read_text() == hosts
    assert (root / "etc" / "hadash-agent" / "hostname-set").exists()


def test_a_name_given_to_raspberry_pi_imager_wins(tmp_path: Path) -> None:
    # Imager's hostname arrives in cloud-init's user-data; cloud-init sets it
    # later in this same boot, so renaming first would only flap the name.
    root = _root(tmp_path)
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    boot = root / "boot" / "firmware"
    boot.mkdir(parents=True)
    (boot / "user-data").write_text("#cloud-config\nhostname: livingroom\nmanage_etc_hosts: true\n")
    assert _run(root).returncode == 0
    assert (root / "etc" / "hostname").read_text() == "homeframe\n"


def test_imagers_user_data_without_a_hostname_still_renames(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    boot = root / "boot" / "firmware"
    boot.mkdir(parents=True)
    (boot / "user-data").write_text("#cloud-config\n# hostname: example\nusers: []\n")
    (boot / "meta-data").write_text("instance-id: rpios-image\n")
    assert _run(root).returncode == 0
    assert (root / "etc" / "hostname").read_text() == "homeframe-3f2a\n"


def test_never_again_after_the_first_start(tmp_path: Path) -> None:
    root = _root(tmp_path)
    _nic(root, "eth0", "d8:3a:dd:4c:3f:2a")
    assert _run(root).returncode == 0
    # The person renames it back to "homeframe": the unit's condition (the
    # marker) keeps it from ever running again.
    assert "ConditionPathExists=!/etc/hadash-agent/hostname-set" in UNIT.read_text().splitlines()
    assert (root / "etc" / "hadash-agent" / "hostname-set").exists()


# --- wiring -----------------------------------------------------------------------


def test_the_unit_runs_before_the_network_and_avahi_as_root() -> None:
    lines = {line.strip() for line in UNIT.read_text().splitlines()
             if line.strip() and not line.startswith("#")}
    assert "Type=oneshot" in lines
    assert "ExecStart=/usr/lib/hadash-agent/hadash-hostname" in lines
    assert not any(line.startswith("User=") for line in lines)
    before = next(line for line in lines if line.startswith("Before="))
    for unit in ("network-pre.target", "avahi-daemon.service", "hadash-agent.service"):
        assert unit in before.split("=", 1)[1].split()


def test_install_sh_installs_it_in_image_mode_only() -> None:
    script = (AGENT_DIR / "install.sh").read_text()
    start = script.index("# --- image screens: their own hostname")
    block = script[start:script.index("# --- end image hostname", start)]
    assert 'if [[ "$IMAGE" -eq 1 ]]; then' in block
    assert "/usr/lib/hadash-agent/hadash-hostname" in block
    assert "systemctl enable hadash-hostname.service" in block
    assert block.count("hadash-hostname") >= 3
    assert script.index("# --- end image hostname") < script.index("image ready:")
