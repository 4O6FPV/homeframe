"""Checks on the mini PC setup stick's own program (image/pc/live), with a
fake /sys and a stub nmcli: no build, no VM.

    python3 -m pytest image/tests
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "image" / "pc" / "live"
SETUP = LIVE / "setup"
sys.path.insert(0, str(SETUP))

import hf_disks  # noqa: E402
import hf_locale  # noqa: E402
import hf_net  # noqa: E402
import hf_setup  # noqa: E402

GB = 2097152  # 512-byte sectors
SATA = "pci0000:00/0000:00:17.0/ata1/host0/target0:0:0/0:0:0:0"
USB = "pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host4/target4:0:0/4:0:0:0"
NVME = "pci0000:00/0000:00:1d.0/0000:03:00.0/nvme/nvme0"


def _disk(root: Path, name: str, gb: int, path: str = SATA, *, model: str = "", removable: int = 0,
          holders: tuple[str, ...] = (), parts: tuple[str, ...] = (), part_holders: tuple[str, ...] = ()) -> None:
    real = root / "sys" / "devices" / path / "block" / name
    (real / "holders").mkdir(parents=True)
    (real / "device").mkdir()
    (real / "size").write_text(f"{gb * GB}\n")
    (real / "removable").write_text(f"{removable}\n")
    if model:
        (real / "device" / "model").write_text(model + "   \n")
    for h in holders:
        (real / "holders" / h).write_text("")
    block = root / "sys" / "block"
    block.mkdir(parents=True, exist_ok=True)
    (block / name).symlink_to(real)
    cls = root / "sys" / "class" / "block"
    cls.mkdir(parents=True, exist_ok=True)
    (cls / name).symlink_to(real)
    for p in parts:
        (real / p / "holders").mkdir(parents=True)
        (real / p / "partition").write_text("1\n")
        for h in part_holders:
            (real / p / "holders" / h).write_text("")
        (cls / p).symlink_to(real / p)
    (root / "proc").mkdir(exist_ok=True)
    mounts = root / "proc" / "mounts"
    if not mounts.exists():
        mounts.write_text("")


def _names(root: Path) -> list[str]:
    return [d["name"] for d in hf_disks.candidates(str(root))]


# --- the disk rules (never weaker than hf-disk.sh) ---------------------------------

def test_internal_disks_nvme_first_then_largest(tmp_path: Path) -> None:
    _disk(tmp_path, "sda", 500, model="Big SATA")
    _disk(tmp_path, "sdb", 120)
    _disk(tmp_path, "nvme0n1", 250, NVME, model="Fast NVMe", parts=("nvme0n1p1", "nvme0n1p2"))
    found = hf_disks.candidates(str(tmp_path))
    assert [d["name"] for d in found] == ["nvme0n1", "sda", "sdb"]
    assert found[0]["preferred"] and not found[1]["preferred"]
    assert found[0]["partitions"] == 2 and found[0]["bus"] == "NVMe" and found[0]["size_gb"] == 250
    assert hf_disks.describe(found[1]) == "Big SATA - 500 GB SATA - /dev/sda"


def test_never_usb_removable_small_or_odd(tmp_path: Path) -> None:
    _disk(tmp_path, "sda", 64)
    _disk(tmp_path, "sdb", 1000, USB, model="Backup drive")
    _disk(tmp_path, "sdc", 64, removable=1)
    _disk(tmp_path, "sdd", 7)
    _disk(tmp_path, "loop0", 64)
    _disk(tmp_path, "sr0", 64)
    _disk(tmp_path, "mmcblk0boot0", 64)
    assert _names(tmp_path) == ["sda"]


def test_never_a_raid_or_lvm_member(tmp_path: Path) -> None:
    _disk(tmp_path, "sda", 64, holders=("md0",))
    _disk(tmp_path, "sdb", 64, parts=("sdb1",), part_holders=("dm-0",))
    _disk(tmp_path, "sdc", 64)
    assert _names(tmp_path) == ["sdc"]


def test_never_the_stick_itself_or_a_mounted_disk(tmp_path: Path) -> None:
    # The stick as a SATA-looking disk (an ISO on an internal drive): still not offered.
    _disk(tmp_path, "sda", 64, parts=("sda1",))
    _disk(tmp_path, "sdb", 64, parts=("sdb1",))
    _disk(tmp_path, "sdc", 64)
    (tmp_path / "proc" / "mounts").write_text(
        "/dev/sda1 /run/live/medium iso9660 ro 0 0\n/dev/sdb1 /mnt ext4 rw 0 0\ntmpfs /run tmpfs rw 0 0\n")
    assert hf_disks.medium_disk(str(tmp_path)) == "sda"
    assert _names(tmp_path) == ["sdc"]


def test_no_disk_is_an_empty_list(tmp_path: Path) -> None:
    _disk(tmp_path, "sda", 4)
    assert hf_disks.candidates(str(tmp_path)) == []


def test_every_disk_kept_out_says_why(tmp_path: Path) -> None:
    """The "No disk to install on" screen's list: each disk the computer
    shows, with the first rule that keeps it out."""
    _disk(tmp_path, "sda", 64, parts=("sda1",), model="Example Flash Drive")   # the stick
    _disk(tmp_path, "sdb", 500, USB, model="Sample Portable SSD")
    _disk(tmp_path, "sdc", 64, removable=1)
    _disk(tmp_path, "sdd", 2000, holders=("md0",))
    _disk(tmp_path, "sde", 2000, parts=("sde1",), part_holders=("dm-0",))
    _disk(tmp_path, "sdf", 4)
    _disk(tmp_path, "sdg", 64, parts=("sdg1",))                                # mounted
    _disk(tmp_path, "sdh", 0, removable=1)                                     # an empty card reader slot
    _disk(tmp_path, "sdi", 64)
    (tmp_path / "sys" / "block" / "sdi").resolve().joinpath("size").write_text("not a number\n")
    _disk(tmp_path, "loop0", 64)
    (tmp_path / "proc" / "mounts").write_text(
        "/dev/sda1 /run/live/medium iso9660 ro 0 0\n/dev/sdg1 /mnt ext4 rw 0 0\n")
    root = str(tmp_path)
    assert hf_disks.candidates(root) == []
    refused = hf_disks.refused(root)
    assert {d["name"]: d["why"] for d in refused} == {
        "sda": "medium", "sdb": "usb", "sdc": "removable", "sdd": "raid_lvm", "sde": "raid_lvm",
        "sdf": "small", "sdg": "mounted", "sdi": "unreadable"}
    assert all(d["why"] in hf_disks.WHY for d in refused)
    assert refused[0] == {"name": "sda", "model": "Example Flash Drive", "size_bytes": 64 * GB * 512, "why": "medium"}
    # A USB disk that is also the stick, removable and small: never anything but kept out.
    _disk(tmp_path, "sdj", 4, USB, removable=1)
    assert hf_disks.candidates(root) == [] and len(hf_disks.refused(root)) == 9


def test_the_survey_and_the_candidates_are_one_set_of_rules(tmp_path: Path) -> None:
    """A disk is offered exactly when the survey has no reason against it."""
    _disk(tmp_path, "nvme0n1", 250, NVME)
    _disk(tmp_path, "sda", 1000)
    _disk(tmp_path, "sdb", 500, USB)
    _disk(tmp_path, "sdc", 4)
    root = str(tmp_path)
    survey = hf_disks.survey(root)
    assert sorted(d["name"] for d in survey if not d["why"]) == sorted(_names(tmp_path)) == ["nvme0n1", "sda"]
    assert [d["name"] for d in hf_disks.refused(root)] == ["sdb", "sdc"]
    # What a candidate looks like has not changed (hf-install.sh and the screens read it).
    assert set(hf_disks.candidates(root)[0]) == {
        "name", "path", "model", "bus", "size_bytes", "size_gb", "partitions", "preferred"}


# --- Wi-Fi -------------------------------------------------------------------------

def _helper():
    path = ROOT / "agent" / "systemd" / "hadash-helper"
    loader = importlib.machinery.SourceFileLoader("hadash_helper_for_test", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.mark.parametrize(("ssid", "psk"), [
    ("Example Net", "correct horse"), ("café 5G", "p\\ss w0rd!"), ("open-net", ""), ("x", " leading space")])
def test_keyfile_is_the_screens_own(ssid: str, psk: str) -> None:
    """The same file the screen's own Wi-Fi setup writes (hadash-helper wifi)."""
    helper = _helper()
    uid = "00000000-0000-4000-8000-000000000000"
    assert hf_net.wifi_keyfile(ssid, psk, uid) == helper.wifi_keyfile(ssid, psk, uid)
    assert hf_net.WIFI_ID == helper.WIFI_ID
    for value in ("", "short", "exactly8", "x" * 63, "x" * 64, "a" * 64, "bad\x00byte", 7):
        assert hf_net.valid_psk(value) == helper._valid_psk(value), value
    for value in ("", "ok", "x" * 33, "tab\there", None):
        assert hf_net.valid_ssid(value) == helper._valid_ssid(value), value


def test_hidden_network_keyfile() -> None:
    text = hf_net.wifi_keyfile("quiet", "password1", "u", hidden=True).decode()
    assert "hidden=true\n" in text and "psk=password1" in text
    # The screen's own Wi-Fi setup writes the same file for a typed name (#233).
    assert hf_net.wifi_keyfile("quiet", "password1", "u", hidden=True) == _helper().wifi_keyfile(
        "quiet", "password1", "u", hidden=True)


def test_networks_parsed_strongest_first_one_per_name() -> None:
    text = ("*:Home:82:WPA2\n :Home:40:WPA2\n :Cafe\\: Guest:55:\n ::70:WPA2\n"
            " :Work:60:WPA2 802.1X\n :Old:30:WPA1 WPA2\n :Open:20:--\n")
    nets = hf_net.parse_networks(text)
    assert [n["ssid"] for n in nets] == ["Home", "Work", "Cafe: Guest", "Old", "Open"]
    home, work, cafe = nets[0], nets[1], nets[2]
    assert home["signal"] == 82 and home["secure"] and home["in_use"]
    assert work["enterprise"] and not cafe["secure"] and not nets[4]["secure"]


def test_failures_have_a_word_each() -> None:
    assert hf_net.classify_failure(4, "Error: Connection activation failed: Secrets were required, but not provided.") == "wrong_password"
    assert hf_net.classify_failure(10, "Error: No network with SSID 'x' found.") == "not_found"
    assert hf_net.classify_failure(3, "Error: Timeout expired (45 seconds)") == "timeout"
    assert hf_net.classify_failure(4, "IP configuration could not be reserved") == "no_address"
    assert hf_net.classify_failure(1, "something else") == "failed"


class _Nmcli:
    """A stub nmcli: `connection up` answers with `up`; argv is kept."""

    def __init__(self, up: int, text: str = "") -> None:
        self.up, self.text, self.calls = up, text, []

    def __call__(self, argv, **_kw):
        self.calls.append(list(argv))
        if argv[1:3] == ["--wait", "45"]:
            return SimpleNamespace(returncode=self.up, stdout="", stderr=self.text)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def test_join_keeps_only_a_connection_that_came_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hf_net, "NM_DIR", tmp_path)
    monkeypatch.setattr(hf_net, "KEYFILE", tmp_path / "homeframe-wifi.nmconnection")
    secret = "s3cret-passphrase"
    bad = _Nmcli(4, "Error: Secrets were required")
    net = hf_net.Net(str(tmp_path), run=bad)
    net.join("Example Net", secret)
    assert net.wifi == {"state": "failed", "ssid": "Example Net", "error": "wrong_password"}
    assert list(tmp_path.iterdir()) == [] and net.keyfile() == ""
    # The passphrase is never an argument to anything.
    assert not any(secret in arg for call in bad.calls for arg in call)

    good = _Nmcli(0)
    net = hf_net.Net(str(tmp_path), run=good)
    net.join("Example Net", secret)
    assert net.wifi["state"] == "connected"
    kept = Path(net.keyfile())
    assert kept.stat().st_mode & 0o777 == 0o600 and f"psk={secret}" in kept.read_text()
    assert not any(secret in arg for call in good.calls for arg in call)
    net.forget()
    assert net.keyfile() == "" and not kept.exists()


def test_cable_and_wifi_card_from_sys(tmp_path: Path) -> None:
    net_dir = tmp_path / "sys" / "class" / "net"
    for name, wireless, carrier in (("lo", False, None), ("enp1s0", False, "0"), ("wlan0", True, "0")):
        d = net_dir / name
        d.mkdir(parents=True)
        if name != "lo":
            (d / "device").mkdir()
        if wireless:
            (d / "wireless").mkdir()
        if carrier is not None:
            (d / "carrier").write_text(carrier + "\n")
    net = hf_net.Net(str(tmp_path))
    assert net.has_wifi() and net.has_wired() and not net.cable() and not net.online()
    (net_dir / "enp1s0" / "carrier").write_text("1\n")
    (tmp_path / "proc" / "net").mkdir(parents=True)
    (tmp_path / "proc" / "net" / "route").write_text("Iface\tDestination\tGateway\nenp1s0\t00000000\t0102A8C0\n")
    assert net.cable() and net.online()


# --- the screens' contract (image/brand/setup-ui/API.md) -----------------------------

def test_install_needs_an_allowed_disk_and_erase_true(monkeypatch: pytest.MonkeyPatch) -> None:
    disk = {"name": "nvme0n1", "path": "/dev/nvme0n1", "model": "X", "bus": "NVMe", "size_gb": 250,
            "size_bytes": 250 * 2**30}
    monkeypatch.setattr(hf_disks, "candidates", lambda root="": [disk])
    app = hf_setup.App()
    started = []
    monkeypatch.setattr(app.install, "start", lambda d: started.append(d) or True)
    assert app.start_install({"disk": "sdb", "erase": True}) == (400, {"error": "not_a_disk"})
    assert app.start_install({"disk": "nvme0n1"}) == (400, {"error": "not_confirmed"})
    for not_true in (False, "true", 1, "yes"):
        assert app.start_install({"disk": "nvme0n1", "erase": not_true}) == (400, {"error": "not_confirmed"})
    assert started == []
    assert app.start_install({"disk": "nvme0n1", "erase": True})[0] == 202
    assert started == [disk]


def test_state_is_the_screens_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    disk = {"name": "sda", "path": "/dev/sda", "model": "Example SSD", "bus": "SATA", "size_gb": 238,
            "size_bytes": 256060514304}
    monkeypatch.setattr(hf_disks, "candidates", lambda root="": [disk])
    monkeypatch.setattr(hf_disks, "holds", lambda name: ["windows", "files"])
    app = hf_setup.App()
    app.net.networks = [{"ssid": "Example Home", "signal": 88, "secure": True, "enterprise": False, "in_use": False},
                        {"ssid": "Office", "signal": 70, "secure": True, "enterprise": True, "in_use": False}]
    state = app.state()
    assert state["phase"] == "setup"
    assert state["disks"] == [{"id": "sda", "name": "Example SSD", "size_bytes": 256060514304,
                               "holds": ["windows", "files"]}]
    wifi = state["network"]["wifi"]
    # WPA-Enterprise cannot be joined here, so it is not offered.
    assert wifi["networks"] == [{"ssid": "Example Home", "signal": 88, "secure": True}]
    assert wifi["connecting"] is None and wifi["connected"] is None and wifi["error"] is None
    assert state["install"]["steps"] == ["erase", "copy", "settings", "finish"]
    assert state["done"] == {"restart_in": None} and "failure" not in state
    # The language and keyboard lists, and the one chosen of each (US English until chosen).
    locale = state["locale"]
    assert locale["language"] == "en" and locale["keyboard"] == "us"
    assert {"id": "en", "name": "English"} in locale["languages"]
    assert locale["keyboards"][0] == {"id": "us", "name": "English (US)"}
    # A disk to offer: the list of disks kept out is not sent.
    assert "disks_seen" not in state

    # No disk to offer: what the computer does show, each with why (never its path).
    monkeypatch.setattr(hf_disks, "candidates", lambda root="": [])
    monkeypatch.setattr(hf_disks, "refused", lambda root="": [
        {"name": "sdb", "model": "Example Flash Drive", "size_bytes": 30943995904, "why": "medium"}])
    none = app.state()
    assert none["disks"] == [] and none["disks_seen"] == [
        {"name": "Example Flash Drive", "size_bytes": 30943995904, "why": "medium"}]
    monkeypatch.setattr(hf_disks, "refused", lambda root="": [])
    assert app.state()["disks_seen"] == []
    monkeypatch.setattr(hf_disks, "candidates", lambda root="": [disk])

    app.net.wifi = {"state": "failed", "ssid": "Example Home", "error": "wrong_password"}
    assert app.state()["network"]["wifi"]["error"] == {"ssid": "Example Home", "reason": "wrong_password"}
    app.net.wifi = {"state": "failed", "ssid": "Example Home", "error": "timeout"}
    assert app.state()["network"]["wifi"]["error"]["reason"] == "failed"
    app.net.wifi = {"state": "connecting", "ssid": "Example Home", "error": ""}
    assert app.state()["network"]["wifi"]["connecting"] == "Example Home"

    inst = app.install
    inst.state = "running"
    for line in ("@step copy", "@pct 41"):
        inst._marker(line)
    state = app.state()
    assert state["phase"] == "installing" and state["disks"] == []
    assert state["install"]["step"] == "copy" and state["install"]["percent"] == 41
    inst._marker("@step bootloader")
    assert app.state()["install"]["step"] == "settings"
    inst._marker("@failed bootloader")
    inst.state, inst.lines = "failed", [f"line {n}" for n in range(12)]
    failure = app.state()["failure"]
    assert failure["disk_changed"] is True and failure["step"] == "settings" and len(failure["log"]) == 8
    # Stopped at the check, before anything was wiped: certain the disk is as it was.
    inst.failed_step = "check"
    assert app.state()["failure"]["disk_changed"] is False
    assert inst.reset() and app.state()["phase"] == "setup" and not inst.reset()


def test_what_a_disk_holds() -> None:
    disk = {"name": "sda", "type": "disk", "fstype": None, "parttypename": None}
    efi = {"name": "sda1", "fstype": "vfat", "parttypename": "EFI System"}
    assert hf_disks.holds_from([disk]) == ["empty"]
    assert hf_disks.holds_from([disk, efi, {"name": "sda2", "fstype": None, "parttypename": "Microsoft reserved"},
                                {"name": "sda3", "fstype": "ntfs", "parttypename": "Microsoft basic data"}]) == ["windows"]
    assert hf_disks.holds_from([disk, efi, {"name": "sda2", "fstype": "ext4", "parttypename": "Linux filesystem"},
                                {"name": "sda3", "fstype": "exfat", "parttypename": "Microsoft basic data"}]) == ["linux", "files"]
    assert hf_disks.holds_from([disk, {"name": "sda1", "fstype": "exfat", "parttypename": None}]) == ["files"]
    assert hf_disks.holds_from([disk, {"name": "sda1", "fstype": "apfs", "parttypename": "Apple APFS"}]) == ["macos"]
    # Never "empty" when there is anything it cannot name.
    assert hf_disks.holds_from([disk, efi]) == ["unknown"]
    assert hf_disks.holds_from([disk, {"name": "sda1", "fstype": "weirdfs", "parttypename": "unknown"}]) == ["unknown"]
    assert hf_disks.holds_from([{"name": "sda", "fstype": "ext4", "parttypename": None}]) == ["linux"]


def test_install_markers_become_progress() -> None:
    inst = hf_setup.Install(hf_net.Net())
    for line in ("@step copy", "@pct 40", "@pct 12", "@step nonsense", "@pct 250", "@failed copy"):
        inst._marker(line)
    snap = inst.snapshot()
    assert snap["step"] == "copy" and snap["percent"] == 100 and snap["failed_step"] == "copy"
    assert set(hf_setup.SHOWN) == set(hf_setup.STEPS) and set(hf_setup.SHOWN.values()) == set(hf_setup.SHOWN_STEPS)


def test_install_script_guards() -> None:
    text = (SETUP / "hf-install.sh").read_text()
    # The rules are asked again by the script itself, before anything is wiped.
    assert text.index('hf_disks.py" check') < text.index("wipefs")
    assert "--force-extra-removable" in text and "--uefi-secure-boot" in text and "--target=i386-pc" in text
    assert "install -m 600 -o root -g root \"$HF_WIFI_KEYFILE\"" in text
    assert "/etc/machine-id" in text and "ssh-keygen -A" in text and "UUID=$ROOT_UUID" in text
    # Nothing of the setup program stays on the installed screen.
    for left in ("usr/lib/homeframe-setup", "homeframe-setup-generator", "homeframe-setup.service"):
        assert left in text.split("rm -rf", 2)[1].split("\n\n")[0] or left in text
    # The keyfile is copied, never read or printed.
    assert "cat \"$HF_WIFI_KEYFILE\"" not in text and "psk" not in text.lower().replace("passphrase", "")
    # It never signals process group 0 (that is the setup program too), and a
    # failed install overwrites the keyfile before it lets go of the disk.
    assert "kill 0" not in text and "METER:-0" not in text
    assert "shred -u" in text and "trap on_exit EXIT" in text
    assert subprocess.run(["bash", "-n", str(SETUP / "hf-install.sh")], check=False).returncode == 0


def test_generator_turns_the_installed_screen_off_on_the_stick(tmp_path: Path) -> None:
    text = (LIVE / "files" / "homeframe-setup-generator").read_text()
    for unit in ("hadash-agent.service", "hadash-kiosk.service", "hadash-hostname.service", "hadash-os-update.timer"):
        assert unit in text
    assert "homeframe\\.setup" in text


# --- the build ---------------------------------------------------------------------

def test_a_test_build_cannot_be_named_like_a_release() -> None:
    env = dict(os.environ, HF_TEST="1")
    env.pop("NAME", None)
    done = subprocess.run(["bash", str(ROOT / "image/pc/build-live.sh")], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "NAME must contain TEST" in done.stderr
    env = dict(os.environ, NAME="x-TEST.iso")
    env.pop("HF_TEST", None)
    done = subprocess.run(["bash", str(ROOT / "image/pc/build-live.sh")], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 2


def test_a_release_is_built_from_a_pinned_day_of_debians_archive() -> None:
    """The same commit builds the same packages: snapshot.debian.org at the
    time in image/pc/live/snapshot, unless a build says otherwise."""
    lines = [line.split("#")[0].strip() for line in (LIVE / "snapshot").read_text().splitlines()]
    pinned = [line for line in lines if line]
    assert len(pinned) == 1 and re.fullmatch(r"20\d{6}T\d{6}Z", pinned[0]), pinned
    start = (ROOT / "image/pc/build-live.sh").read_text()
    assert "image/pc/live/snapshot" in start and '-e HF_SNAPSHOT="$HF_SNAPSHOT"' in start
    build = (LIVE / "build-in-container.sh").read_text()
    assert "snapshot.debian.org/archive/debian/$HF_SNAPSHOT" in build
    assert "snapshot.debian.org/archive/debian-security/$HF_SNAPSHOT" in build
    # The agent's own install step sees only that day, and the system that
    # ships keeps Debian's archive, never the build's snapshot.
    pin = build.index('printf \'%s\\n\' "${MIRRORS[@]}" > "$R/etc/apt/sources.list"')
    back = build.index('mv "$W/sources.list" "$R/etc/apt/sources.list"')
    assert pin < build.index("install.sh --image --pair >") < back
    assert "the build's snapshot is in the system's apt sources" in build
    # A time that is not one is refused before anything is built.
    env = dict(os.environ, HF_SNAPSHOT="yesterday")
    env.pop("HF_TEST", None)
    env.pop("NAME", None)
    script = str(ROOT / "image/pc/build-live.sh")
    done = subprocess.run(["bash", script], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "HF_SNAPSHOT" in done.stderr


def test_the_image_carries_firmware_and_lists_its_packages() -> None:
    wanted = {line.split("#")[0].strip() for line in (LIVE / "packages.txt").read_text().splitlines()} - {""}
    for pkg in ("firmware-linux-nonfree", "firmware-linux-free", "firmware-iwlwifi", "firmware-realtek",
                "firmware-mediatek", "firmware-amd-graphics", "firmware-intel-graphics", "intel-media-va-driver",
                "network-manager", "chromium", "grub-efi-amd64-signed", "shim-signed", "grub-pc-bin"):
        assert pkg in wanted, pkg
    build = (LIVE / "build-in-container.sh").read_text()
    # The manifest is read from the system itself (docs/SOURCE-OFFER.md).
    assert "dpkg-query -W -f '${Package} ${Version}\\n'" in build and '"/out/$MANIFEST"' in build
    # As the preseed: no root password, a locked user, the agent in image mode, no key.
    assert "usermod -p '!' root" in build and "usermod -p '!' homeframe" in build
    assert "install.sh --image --pair" in build and "update-key.pem" in build
    # The SSH server is carried switched off, with no host keys (#235).
    assert "openssh-server" in wanted
    assert "systemctl disable ssh.service ssh.socket" in build
    assert "the SSH server is switched on" in build and "an SSH host key is in the image" in build
    assert build.index("systemctl disable ssh.service") < build.index("the SSH server is switched on")
    # Only a TEST build has the serial root shell.
    assert build.index('if [[ "$HF_TEST" == 1 ]]; then') < build.index("--autologin root")


def test_api_needs_the_token_and_a_loopback_host() -> None:
    """Over a real socket: static files are served, the API only with the token."""
    import http.client
    import threading
    from http.server import ThreadingHTTPServer

    app = hf_setup.App()
    hf_setup.UI = ROOT / "image" / "brand" / "setup-ui"  # where the build takes the screens from
    server = ThreadingHTTPServer(("127.0.0.1", 0), hf_setup.make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def get(path: str, headers: dict) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers=headers)
        status = conn.getresponse().status
        conn.close()
        return status

    try:
        assert get("/index.html", {}) == 200
        assert get("/../../pc/live/setup/hf_setup.py", {}) == 404
        assert get("/api/log", {}) == 403
        assert get("/api/log", {"X-Setup-Token": "wrong"}) == 403
        assert get("/api/log", {"X-Setup-Token": app.token, "Host": "evil.example"}) == 403
        assert get("/api/log", {"X-Setup-Token": app.token}) == 200
    finally:
        server.shutdown()


# --- language and keyboard -----------------------------------------------------------
UI = ROOT / "image" / "brand" / "setup-ui"


def _locale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[hf_locale.Locale, list[str]]:
    told: list[str] = []
    monkeypatch.setattr(hf_locale, "reconfigure_labwc", lambda: told.append("reconfigure"))
    return hf_locale.Locale(UI, tmp_path / "run", tmp_path / "environment"), told


def test_the_languages_are_the_catalogs_the_screens_carry(tmp_path: Path) -> None:
    assert hf_locale.languages(UI) == [{"id": "en", "name": "English"}, {"id": "ar", "name": "العربية"}]
    # A catalog with no name of its own, a file that is not a catalog and a
    # name that is no language tag are not offered; English always is.
    (tmp_path / "strings.de.json").write_text('{"_name": "Deutsch"}')
    (tmp_path / "strings.xx.json").write_text('{"common.back": "Back"}')
    (tmp_path / "strings.fr.json").write_text("not json")
    (tmp_path / "strings.a b.json").write_text('{"_name": "Odd"}')
    assert hf_locale.languages(tmp_path) == [{"id": "en", "name": "English"}, {"id": "de", "name": "Deutsch"}]
    assert hf_locale.languages(tmp_path / "missing") == [{"id": "en", "name": "English"}]


def test_every_keyboard_is_one_the_install_script_accepts() -> None:
    import re
    script = (SETUP / "hf-install.sh").read_text()
    layout = re.search(r'"\$KB" =~ \^(\S+)\$ \]\]', script)
    variant = re.search(r'"\$KV" =~ \^(\S+)\$ \]\]', script)
    assert layout and variant
    ids = [k[0] for k in hf_locale.KEYBOARDS]
    assert ids[0] == "us" and len(ids) == len(set(ids)) and 10 <= len(ids) <= 30
    for _id, xkb_layout, xkb_variant, name in hf_locale.KEYBOARDS:
        assert re.fullmatch(layout.group(1), xkb_layout), xkb_layout
        assert re.fullmatch(variant.group(1), xkb_variant) is not None, xkb_variant
        assert name.strip() == name and name
    # Each language's usual layout is on the list.
    assert set(hf_locale.LANGUAGE_KEYBOARD.values()) <= set(ids)
    assert hf_locale.keyboard_for("de") == "de" and hf_locale.keyboard_for("pt-BR") == "br"
    assert hf_locale.keyboard_for("de-AT") == "de" and hf_locale.keyboard_for("ar") == "us"


def test_choosing_a_keyboard_sets_the_setup_screens_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locale, told = _locale(tmp_path, monkeypatch)
    assert locale.choose({"keyboard": "ch-fr"}) == (200, {"ok": True})
    assert (tmp_path / "environment").read_text() == "XKB_DEFAULT_LAYOUT=ch\nXKB_DEFAULT_VARIANT=fr\n"
    assert told == ["reconfigure"]
    assert locale.env() == {"HF_KEYBOARD_LAYOUT": "ch", "HF_KEYBOARD_VARIANT": "fr", "HF_LANGUAGE": "en"}
    # The same one again changes nothing; one that is not on the list is refused.
    assert locale.choose({"keyboard": "ch-fr"})[0] == 200 and told == ["reconfigure"]
    for bad in ({"keyboard": "us; reboot"}, {"keyboard": 7}, {"language": "xx"}, {"language": ["en"]}, {}):
        assert locale.choose(bad)[0] == 400, bad
    assert locale.state()["keyboard"] == "ch-fr"
    # Kept while the stick runs: a restarted setup program has it, and gives
    # it to the screen before the screen starts.
    again, told = _locale(tmp_path, monkeypatch)
    assert again.keyboard == "ch-fr" and again.keyboard_chosen
    (tmp_path / "environment").unlink()
    again.apply_keyboard(reconfigure=False)
    assert "XKB_DEFAULT_LAYOUT=ch" in (tmp_path / "environment").read_text() and told == []


def test_a_language_brings_its_keyboard_until_one_is_chosen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(hf_locale.LANGUAGE_KEYBOARD, "ar", "fr")
    locale, told = _locale(tmp_path, monkeypatch)
    assert locale.choose({"language": "ar"})[0] == 200
    assert (locale.language, locale.keyboard, told) == ("ar", "fr", ["reconfigure"])
    assert locale.choose({"keyboard": "de"})[0] == 200
    assert locale.choose({"language": "en"})[0] == 200
    assert (locale.language, locale.keyboard) == ("en", "de")
    assert locale.env()["HF_LANGUAGE"] == "en"


def test_the_locale_is_not_changed_during_an_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = hf_setup.App()
    app.locale, _ = _locale(tmp_path, monkeypatch)
    app.install.locale = app.locale
    app.install.state = "running"
    assert app.choose_locale({"keyboard": "de"}) == (409, {"error": "installing"})
    app.install.state = "idle"
    assert app.choose_locale({"keyboard": "de"})[0] == 200 and app.state()["locale"]["keyboard"] == "de"


def _carry(tmp_path: Path, **env: str) -> tuple[str, Path]:
    """Runs the install script's own lines that carry the choice to the disk."""
    script = (SETUP / "hf-install.sh").read_text()
    start = script.index("# The keyboard and the language chosen on the first screen")
    block = script[start:script.index("# A server named on the stick's command line")]
    target = tmp_path / "target"
    (target / "etc" / "default").mkdir(parents=True, exist_ok=True)
    done = subprocess.run(["bash", "-euo", "pipefail", "-c", block], env={**os.environ, "T": str(target), **env},
                          capture_output=True, text=True, check=True)
    return done.stdout, target


def test_the_choice_is_carried_to_the_installed_screen(tmp_path: Path) -> None:
    out, target = _carry(tmp_path, HF_KEYBOARD_LAYOUT="ch", HF_KEYBOARD_VARIANT="fr", HF_LANGUAGE="ar")
    dropin = (target / "etc/systemd/system/hadash-kiosk.service.d/30-homeframe-setup.conf").read_text()
    assert dropin.splitlines()[1:] == ["[Service]", "Environment=XKB_DEFAULT_LAYOUT=ch",
                                       "Environment=XKB_DEFAULT_VARIANT=fr", "Environment=LANGUAGE=ar"]
    keyboard = (target / "etc/default/keyboard").read_text()
    assert 'XKBLAYOUT="ch"\n' in keyboard and 'XKBVARIANT="fr"\n' in keyboard and 'XKBMODEL="pc105"\n' in keyboard
    assert "keyboard: ch (fr); language: ar" in out
    script = (SETUP / "hf-install.sh").read_text()
    # The console's keymap is made in the new system, and only its loader is
    # switched back on: the font (and a repaint under the splash) stays off.
    assert script.index('> "$T/etc/default/keyboard"') < script.index("setupcon --save-only") < script.index("grub-install")
    assert 'rm -f "$T/etc/systemd/system/keyboard-setup.service"' in script
    assert 'rm -f "$T/etc/systemd/system/console-setup.service"' not in script


def test_us_english_writes_nothing_and_odd_values_are_not_trusted(tmp_path: Path) -> None:
    out, target = _carry(tmp_path)
    assert out == "" and not (target / "etc/systemd").exists() and not (target / "etc/default/keyboard").exists()
    out, target = _carry(tmp_path, HF_KEYBOARD_LAYOUT='us"; reboot', HF_KEYBOARD_VARIANT="$(id)", HF_LANGUAGE="../../x")
    assert out == "" and not (target / "etc/systemd").exists()
    out, target = _carry(tmp_path, HF_KEYBOARD_LAYOUT="de", HF_LANGUAGE="en-US")
    dropin = (target / "etc/systemd/system/hadash-kiosk.service.d/30-homeframe-setup.conf").read_text()
    assert "XKB_DEFAULT_LAYOUT=de" in dropin and "LANGUAGE" not in dropin


def test_the_setup_program_is_built_in_whole() -> None:
    build = (LIVE / "build-in-container.sh").read_text()
    for module in ("hf_setup.py", "hf_disks.py", "hf_net.py", "hf_locale.py"):
        assert f"/src/live/setup/{module}" in build, module


def _font_faces() -> list[tuple[str, set[int]]]:
    """(file, code points of its unicode-range) of every @font-face of the screens."""
    css = (UI / "setup.css").read_text(encoding="utf-8")
    faces = []
    for block in re.findall(r"@font-face\s*\{(.*?)\}", css, re.S):
        name = re.search(r'fonts/([\w.-]+\.woff2)', block).group(1)
        points: set[int] = set()
        for lo, hi in re.findall(r"U\+([0-9A-Fa-f]+)(?:-([0-9A-Fa-f]+))?", re.search(r"unicode-range:([^;]*);", block).group(1)):
            points.update(range(int(lo, 16), int(hi or lo, 16) + 1))
        faces.append((name, points))
    return faces


def _listed_names() -> list[str]:
    return [k[3] for k in hf_locale.KEYBOARDS] + [entry["name"] for entry in hf_locale.languages(UI)]


def test_every_listed_name_is_drawn_by_one_shipped_face() -> None:
    """A name in the language or keyboard list never falls back to another
    font for a letter (Č and š in "Čeština" once did)."""
    faces = _font_faces()
    latin = {name: points for name, points in faces if name.startswith("plus-jakarta")}
    arabic = {name: points for name, points in faces if name.startswith("noto-sans-arabic")}
    for name in _listed_names():
        letters = {ord(c) for c in name if not c.isspace() and c not in "()"}
        assert letters <= set().union(*latin.values()) or letters <= set().union(*arabic.values()), name


def test_the_font_files_hold_every_letter_of_their_range_the_names_use() -> None:
    ttlib = pytest.importorskip("fontTools.ttLib")
    pytest.importorskip("brotli")
    for file, points in _font_faces():
        if not file.startswith("plus-jakarta"):
            continue
        have = set(ttlib.TTFont(UI / "fonts" / file).getBestCmap())
        for name in _listed_names():
            for char in name:
                if ord(char) in points:
                    assert ord(char) in have, f"{name}: {char!r} is not in {file}"
