"""The disks Homeframe may be installed on: the rules of the Debian-installer
path (image/pc/files/hf-disk.sh), never weaker.

A candidate is an internal disk: not removable, not USB, not the stick this
setup started from, not part of a RAID or LVM set (something holds the disk
or one of its partitions), nothing on it mounted, at least 8 GB. NVMe is
preferred, then the largest.

`root` is a test's fake /sys and /proc (image/tests); empty on a PC.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

MIN_SECTORS = 16777216  # 8 GB in 512-byte sectors
NAMES = re.compile(r"^(nvme\d+n\d+|sd[a-z]+|vd[a-z]+|mmcblk\d+|hd[a-z]+)$")
#: Where live-boot mounts the stick (and, started with toram, its copy).
MEDIUM_MOUNTS = ("/run/live/medium", "/usr/lib/live/mount/medium", "/lib/live/mount/medium")


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _whole_disk(root: str, dev: str) -> str:
    """The disk a block device is on: sdb1 -> sdb, nvme0n1p2 -> nvme0n1,
    through loop and device-mapper (its slaves)."""
    name = os.path.basename(dev)
    block = Path(root + "/sys/class/block")
    for _ in range(4):
        slaves = sorted(p.name for p in (block / name / "slaves").glob("*"))
        if not slaves:
            break
        name = slaves[0]
    if (Path(root + "/sys/block") / name).is_dir():
        return name
    try:
        parent = (block / name).resolve().parent.name
    except OSError:
        return name
    return parent if (Path(root + "/sys/block") / parent).is_dir() else name


def _mounts(root: str) -> list[tuple[str, str]]:
    out = []
    for line in _read(Path(root + "/proc/mounts")).splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("/dev/"):
            out.append((parts[0], parts[1]))
    return out


def medium_disk(root: str = "") -> str:
    """The disk this setup started from ("" when it cannot be told)."""
    for dev, where in _mounts(root):
        if where in MEDIUM_MOUNTS:
            return _whole_disk(root, dev)
    return ""


def _held(dev: Path) -> bool:
    """Something (md, LVM, dm-crypt) holds the disk or one of its partitions."""
    for holders in [dev / "holders", *dev.glob("*/holders")]:
        try:
            if any(holders.iterdir()):
                return True
        except OSError:
            continue
    return False


#: Why a disk is not offered, in the order the rules are asked (the first
#: that applies is the one said). The setup's "No disk to install on" screen
#: has words for each (image/brand/setup-ui, `disk.why.*`).
WHY = ("usb", "medium", "mounted", "removable", "raid_lvm", "unreadable", "small")


def survey(root: str = "") -> list[dict]:
    """Every disk this computer shows, each with `why`: "" for one the rules
    allow, else the first rule that keeps it out (WHY). This is the one place
    the rules are asked; `candidates` is the disks with no `why`."""
    medium = medium_disk(root)
    mounted = {_whole_disk(root, dev) for dev, _ in _mounts(root)}
    found = []
    for dev in sorted(Path(root + "/sys/block").glob("*")):
        name = dev.name
        if not NAMES.match(name):
            continue
        try:
            real = str(dev.resolve())
        except OSError:
            continue
        try:
            sectors = int(_read(dev / "size") or 0)
            readable = True
        except ValueError:
            sectors, readable = 0, False
        if sectors == 0 and readable and _read(dev / "removable") == "1":
            # An empty card reader slot: a drive with nothing in it, not a disk.
            continue
        # Never a USB disk (a backup drive, a USB SSD holding this setup).
        if "/usb" in real:
            why = "usb"
        elif name == medium:
            why = "medium"
        elif name in mounted:
            why = "mounted"
        elif _read(dev / "removable") == "1":
            why = "removable"
        elif _held(dev):
            why = "raid_lvm"
        elif not readable:
            why = "unreadable"
        elif sectors < MIN_SECTORS:
            why = "small"
        else:
            why = ""
        if name.startswith("nvme"):
            rank, bus = 1, "NVMe"
        elif name.startswith("mmcblk"):
            rank, bus = 2, "eMMC"
        elif name.startswith("vd"):
            rank, bus = 2, "virtio"
        else:
            rank, bus = 2, ("SATA" if re.search(r"/ata\d+", real) else "SCSI")
        model = _read(dev / "device" / "model") or _read(dev / "device" / "name")
        model = re.sub(r"[^\x20-\x7e]", "", model).strip()
        found.append({
            "name": name,
            "path": f"/dev/{name}",
            "model": model or "Disk",
            "bus": bus,
            "size_bytes": sectors * 512,
            "size_gb": sectors // 2097152,
            "rank": rank,
            # What is on it now, for the question that names what is lost.
            "partitions": len([p for p in dev.glob(f"{name}*") if (p / "partition").exists()]),
            "why": why,
        })
    return found


def candidates(root: str = "") -> list[dict]:
    """The disks to offer, the preferred one first."""
    found = [disk for disk in survey(root) if not disk["why"]]
    found.sort(key=lambda d: (d["rank"], -d["size_bytes"], d["name"]))
    for i, disk in enumerate(found):
        disk["preferred"] = i == 0
        del disk["rank"]
        del disk["why"]
    return found


def refused(root: str = "") -> list[dict]:
    """The disks this computer shows that the rules keep out, with why: what
    the "No disk to install on" screen lists, so a person can see whether
    the disk they meant was found at all."""
    return [{"name": d["name"], "model": d["model"], "size_bytes": d["size_bytes"], "why": d["why"]}
            for d in survey(root) if d["why"]]


def describe(disk: dict) -> str:
    """"Model - 500 GB NVMe - /dev/nvme0n1", as the installer's question."""
    return f"{disk['model']} - {disk['size_gb']} GB {disk['bus']} - {disk['path']}"



def holds_from(parts: list[dict]) -> list[str]:
    """What a disk holds, from lsblk's rows for it (the disk first, then its
    partitions): any of windows, macos, linux, files, empty, unknown. It is
    what the erase question names as lost, so when in doubt: unknown."""
    found: list[str] = []

    def add(word: str) -> None:
        if word not in found:
            found.append(word)

    rows = [r for r in parts[1:]] or parts[:1]
    seen_any = False
    for row in rows:
        fs = (row.get("fstype") or "").lower()
        kind = (row.get("parttypename") or "").lower()
        if not fs and not kind:
            continue
        seen_any = True
        if fs in ("ntfs", "bitlocker") or "microsoft reserved" in kind or "windows" in kind:
            add("windows")
        elif fs in ("apfs", "hfs", "hfsplus") or "apple" in kind:
            add("macos")
        elif fs in ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "swap", "crypto_luks", "lvm2_member",
                    "linux_raid_member", "zfs_member") or kind.startswith("linux"):
            add("linux")
        elif fs in ("vfat", "exfat", "iso9660", "udf"):
            if "efi" not in kind and "bios" not in kind:
                add("files")
        elif "efi" in kind or "bios" in kind:
            continue
        else:
            add("unknown")
    if not found:
        # Only boot partitions, or nothing lsblk could name.
        add("empty" if not seen_any and len(parts) <= 1 else "unknown")
    return found


def holds(name: str) -> list[str]:
    import json
    import subprocess  # nosec B404 - fixed argv

    try:
        done = subprocess.run(["/usr/bin/lsblk", "-J", "-l", "-o", "NAME,TYPE,FSTYPE,PARTTYPENAME", f"/dev/{name}"],  # nosec B603
                              capture_output=True, text=True, timeout=10, check=False)
        rows = json.loads(done.stdout)["blockdevices"] if done.returncode == 0 else []
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        rows = []
    return holds_from(rows) if rows else ["unknown"]


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) == 3 and sys.argv[1] == "check":
        # hf-install.sh: is this still a disk the rules allow?
        sys.exit(0 if any(d["name"] == sys.argv[2] for d in candidates()) else 1)
    print(json.dumps(candidates(), indent=2))
